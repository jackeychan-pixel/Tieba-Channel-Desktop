"""百度贴吧吧频（Chatroom / BLCP）核心服务封装。"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

import aiohttp
import aiotieba as tb
import yarl
from aiotieba.api.get_chatroom_detail._classdef import ChatroomDetail
from aiotieba.api.get_chatroom_msgs._api import parse_body as parse_chatroom_msgs_body
from aiotieba.api.get_chatroom_msgs._classdef import ChatroomMsg
from aiotieba.api.send_chatroom_msg._api import (
    construct_request_data as construct_chatroom_msg_data,
    send_request as send_chatroom_blcp_request,
)
from aiotieba.const import APP_BASE_HOST, CHAT_VERSION
from aiotieba.core import CHAT_APPID, CHAT_SDK_VERSION
from aiotieba.enums import ChatroomBlockDuration, ReqUInfo
from aiotieba.helper import pack_json
from aiotieba.helper.crypto import APP_SALT, bduk2user_id, sign, user_id2bduk

from .config import get_app_data_dir

logger = logging.getLogger("tieba_channel.service")

PORTRAIT_BASE_URL = "https://himg.bdimg.com/sys/portrait/item/"

BLOCK_DURATION_MAP: dict[str, ChatroomBlockDuration] = {
    "1h": ChatroomBlockDuration.HOUR_1,
    "12h": ChatroomBlockDuration.HOUR_12,
    "1d": ChatroomBlockDuration.DAY_1,
    "7d": ChatroomBlockDuration.DAY_7,
    "15d": ChatroomBlockDuration.DAY_15,
    "30d": ChatroomBlockDuration.DAY_30,
}


def portrait_to_url(portrait: str | None) -> str:
    if not portrait:
        return ""
    s = str(portrait).strip()
    if s.startswith("//"):
        return "https:" + s
    if s.startswith(("http://", "https://")):
        return s
    clean = s.split("?")[0].strip()
    if not clean:
        return ""
    return f"{PORTRAIT_BASE_URL}{clean}"


def normalize_image_url(url: str | None) -> str:
    if not url:
        return ""
    s = str(url).strip()
    if not s or s.startswith("local://"):
        return ""
    if s.startswith("//"):
        return "https:" + s
    if s.startswith(("http://", "https://")):
        return s
    return portrait_to_url(s)


def _try_json_loads(val: Any) -> dict[str, Any]:
    if isinstance(val, dict):
        return val
    if isinstance(val, str):
        s = val.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                pass
    return {}


_TID_IN_URL_RE = re.compile(
    r"(?:tieba\.baidu\.com/p/|[?&](?:tid|thread_id|threadId|kz|obj_id|pb_id)=)(\d{6,})"
)
_HTTP_URL_RE = re.compile(r"https?://[^\s\"'<>]+")

DEFAULT_TIEBA_PLACEHOLDER_PATTERNS = (
    "tieba_logo",
    "default_logo",
    "tb_default",
    "share_default",
    "tieba_share",
    "default_avatar",
    "tieba-ares.cdn.bcebos.com/mis/",
    "tb2.bdstatic.com/tb/static-common",
    "imgsrc.baidu.com/forum/pic/item/0000",
)


def _is_default_tieba_logo(url: str) -> bool:
    low = url.lower()
    return any(p in low for p in DEFAULT_TIEBA_PLACEHOLDER_PATTERNS)


def _extract_share_card(
    content: dict[str, Any], inner: dict[str, Any], body: dict[str, Any], ext: dict[str, Any]
) -> dict[str, Any] | None:
    """递归提取贴吧帖子转发/外链分享卡片信息（标题、摘要、吧名、tid、可点击链接）。"""
    # 0. 专门优先解析贴吧吧频标准转发帖子结构：inner.data.service_info.thread_info (type=109 / service_type=7010)
    data_obj = inner.get("data") if isinstance(inner.get("data"), dict) else {}
    service_info = data_obj.get("service_info") if isinstance(data_obj.get("service_info"), dict) else {}
    thread_info = service_info.get("thread_info") if isinstance(service_info.get("thread_info"), dict) else {}
    if thread_info:
        t_id = _safe_int(thread_info.get("id") or thread_info.get("tid") or thread_info.get("thread_id"))
        if t_id:
            t_title = str(thread_info.get("title") or f"百度贴吧帖子 #{t_id}").strip()
            forum_info = thread_info.get("forumInfo") if isinstance(thread_info.get("forumInfo"), dict) else {}
            t_forum = str(forum_info.get("name") or forum_info.get("forum_name") or "").strip()
            author_info = thread_info.get("author") if isinstance(thread_info.get("author"), dict) else {}
            t_author = str(author_info.get("nameShow") or author_info.get("name") or "").strip()

            # 拼接 richAbstract 里的文本摘要
            abstract_parts: list[str] = []
            rich_abs = thread_info.get("richAbstract")
            if isinstance(rich_abs, list):
                for seg in rich_abs:
                    if isinstance(seg, dict) and _safe_int(seg.get("type"), -1) == 0:
                        seg_txt = str(seg.get("text") or "").strip()
                        if seg_txt:
                            abstract_parts.append(seg_txt)
            t_abstract = " ".join(abstract_parts).strip()
            if not t_abstract and t_author:
                t_abstract = f"作者：{t_author}"

            # 优先取 media 中带 tbpicau 签名的 smallPic（避免 richAbstract 无签名图触发百度默认防盗链占位图）
            t_cover = ""
            media_list = thread_info.get("media")
            if isinstance(media_list, list):
                for m_item in media_list:
                    if isinstance(m_item, dict):
                        cand = m_item.get("smallPic") or m_item.get("bigPic") or m_item.get("originPic") or m_item.get("src")
                        if isinstance(cand, str) and cand.strip():
                            norm = normalize_image_url(cand)
                            if norm and not _is_default_tieba_logo(norm):
                                t_cover = norm
                                break

            return {
                "kind": "tieba_thread",
                "tid": t_id,
                "title": t_title,
                "abstract": t_abstract if t_abstract != t_title else "",
                "forum_name": t_forum,
                "author": t_author,
                "url": f"https://tieba.baidu.com/p/{t_id}",
                "cover": t_cover,
            }

    tid = 0
    title = ""
    abstract = ""
    forum_name = ""
    url = ""
    cover = ""

    def _walk(node: Any) -> None:
        nonlocal tid, title, abstract, forum_name, url, cover
        if isinstance(node, dict):
            if not tid:
                for k in ("tid", "thread_id", "kz", "threadId", "obj_id", "pb_id", "feed_id"):
                    v = _safe_int(node.get(k))
                    if v >= 100000:
                        tid = v
                        break
            if not title:
                for k in ("title", "thread_title", "threadTitle", "share_title", "card_title", "subject"):
                    v = node.get(k)
                    if isinstance(v, str) and v.strip():
                        title = v.strip()
                        break
            if not abstract:
                for k in ("abstract", "desc", "sub_title", "summary", "share_desc", "brief", "content_text"):
                    v = node.get(k)
                    if isinstance(v, str) and v.strip():
                        abstract = v.strip()
                        break
            if not forum_name:
                for k in ("forum_name", "fname", "forumName", "bar_name"):
                    v = node.get(k)
                    if isinstance(v, str) and v.strip():
                        forum_name = v.strip()
                        break
            for k in (
                "jump_url", "share_url", "link", "link_url", "web_url", "h5_url",
                "jump_link", "redirect_url", "url", "schema", "scheme", "target_url",
            ):
                v = node.get(k)
                if isinstance(v, str) and v.strip():
                    s = v.strip()
                    if not tid:
                        m = _TID_IN_URL_RE.search(s)
                        if m:
                            tid = int(m.group(1))
                    if not url and s.startswith(("http://", "https://")) and not any(
                        ext_s in s.lower()
                        for ext_s in (".jpg", ".jpeg", ".png", ".gif", ".webp", "portrait/item", "hybrid-business-vip", "taskCenter", "forum-level")
                    ):
                        url = s
            if not cover:
                for k in ("pic_url", "cover", "img_url", "origin_src", "cdn_src", "src"):
                    v = node.get(k)
                    if isinstance(v, str) and v.strip().startswith(("http://", "https://", "//")):
                        norm = normalize_image_url(v)
                        if norm and not _is_default_tieba_logo(norm):
                            cover = norm
                            break

            for k, v in node.items():
                if k in ("main_data", "portrait", "at_data", "bubble_info"):
                    continue
                if isinstance(v, str):
                    s = v.strip()
                    if s.startswith("{") and s.endswith("}"):
                        _walk(_try_json_loads(s))
                    elif not tid:
                        m = _TID_IN_URL_RE.search(s)
                        if m:
                            tid = int(m.group(1))
                elif isinstance(v, (dict, list)):
                    _walk(v)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    # 全面扫描 body、ext（跳过 main_data）、inner（跳过 ext/content_body）、content（跳过 text）
    _walk(body)
    _walk({k: v for k, v in ext.items() if k not in ("main_data", "portrait", "bubble_info")})
    _walk({k: v for k, v in inner.items() if k not in ("ext", "content_body", "portrait", "at_data")})
    _walk({k: v for k, v in content.items() if k != "text"})

    if tid:
        final_url = f"https://tieba.baidu.com/p/{tid}"
        return {
            "kind": "tieba_thread",
            "tid": tid,
            "title": title or f"百度贴吧帖子 #{tid}",
            "abstract": abstract if abstract != title else "",
            "forum_name": forum_name,
            "url": final_url,
            "cover": cover,
        }

    if title and url:
        return {
            "kind": "link",
            "tid": 0,
            "title": title,
            "abstract": abstract if abstract != title else "",
            "forum_name": forum_name,
            "url": url,
            "cover": cover,
        }

    return None


def _is_withdrawn_msg(
    msg: ChatroomMsg, content: dict[str, Any], inner: dict[str, Any], body: dict[str, Any], ext: dict[str, Any], images: list[str], share_card: dict[str, Any] | None
) -> bool:
    """判断该条消息是否已被撤回。"""
    # 1. 显式撤回标记
    for src in (content, inner, ext, body):
        if not isinstance(src, dict):
            continue
        for k, v in src.items():
            lk = str(k).lower()
            if any(tag in lk for tag in ("withdraw", "recall", "revoke")):
                if v not in (0, "0", False, "", None):
                    return True
            if isinstance(v, str) and ("撤回了一条消息" in v or "已撤回" in v):
                return True

    # 2. 贴吧吧频撤回消息的典型特征：msg_type 或 status 变更，或者正文/图片/卡片/语音全部被服务端清空
    if msg.msg_type in (82, 83, 84, 85, 86, 100):
        if not msg.text and not images and not share_card:
            return True

    if not msg.text and not images and not share_card:
        ctype = str(inner.get("content_type") or "")
        body_raw = inner.get("content_body")
        body_empty = (not body) and (body_raw in (None, "", "{}"))
        if body_empty and ctype in ("", "0", "5", "6", "7", "8", "9", "10"):
            return True

    return False


def _extract_quote_info(
    content: dict[str, Any], inner: dict[str, Any], body: dict[str, Any], ext: dict[str, Any]
) -> dict[str, Any] | None:
    """提取贴吧吧频消息中的引用回复信息（优先解析百度吧频原生 inner.re_data）。"""
    # 0. 优先解析百度贴吧吧频真实引用结构：inner.re_data
    re_data = inner.get("re_data")
    if isinstance(re_data, str) and re_data.strip().startswith("{"):
        re_data = _try_json_loads(re_data)
    if isinstance(re_data, dict) and re_data:
        r_mid = _safe_int(re_data.get("re_msg_id") or re_data.get("msg_id"))
        r_nick = str(re_data.get("re_nickname") or re_data.get("re_name") or "").strip()
        r_uid = 0
        r_bduk = str(re_data.get("re_baidu_uk") or "").strip()
        if r_bduk:
            try:
                r_uid = int(bduk2user_id(r_bduk))
            except Exception:
                r_uid = 0
        r_body_raw = re_data.get("re_content_body")
        r_body = _try_json_loads(r_body_raw) if isinstance(r_body_raw, str) else (r_body_raw if isinstance(r_body_raw, dict) else {})
        r_text = str(r_body.get("text") or r_body.get("content") or (r_body_raw if isinstance(r_body_raw, str) and not r_body else "") or "").strip()
        # 百度 re_content_body.text 通常形如 "循循守月ヮ: [图片]"，去掉重复的 "昵称: " 前缀让展示更干净
        if r_nick and r_text:
            for sep in (": ", "：", ":"):
                prefix = f"{r_nick}{sep}"
                if r_text.startswith(prefix):
                    r_text = r_text[len(prefix):].strip()
                    break
        if r_text or r_mid:
            return {
                "msg_id": r_mid,
                "user_id": r_uid,
                "user_name": r_nick,
                "text": r_text,
            }

    quote_keys = (
        "quote", "quote_info", "quote_msg", "quote_content",
        "reply", "reply_info", "reply_msg", "reply_to",
        "refer_msg", "ref_msg", "origin_msg", "reference",
    )

    def _parse_quote_obj(q: Any) -> dict[str, Any] | None:
        if isinstance(q, str) and q.strip().startswith("{"):
            q = _try_json_loads(q)
        if not isinstance(q, dict) or not q:
            return None
        q_uid = _safe_int(q.get("user_id") or q.get("uid") or q.get("from_uid"))
        q_mid = _safe_int(q.get("msg_id") or q.get("msgid") or q.get("quote_msg_id") or q.get("reply_msg_id"))
        q_name = str(
            q.get("user_name")
            or q.get("name_show")
            or q.get("nick_name")
            or q.get("username")
            or q.get("name")
            or q.get("author")
            or ""
        ).strip()
        q_text = str(
            q.get("text")
            or q.get("content")
            or q.get("msg")
            or q.get("abstract")
            or q.get("summary")
            or ""
        ).strip()
        if q_text.startswith("{") and q_text.endswith("}"):
            sub = _try_json_loads(q_text)
            q_text = str(sub.get("text") or sub.get("content") or "").strip()
        if not q_text and not q_mid:
            return None
        return {
            "msg_id": q_mid,
            "user_id": q_uid,
            "user_name": q_name,
            "text": q_text,
        }

    # 1. 优先从 body、ext.content、ext、inner、content 中查找结构化引用对象
    ext_content = ext.get("content")
    if isinstance(ext_content, str):
        ext_content = _try_json_loads(ext_content)
    containers = [body, ext_content if isinstance(ext_content, dict) else {}, ext, inner, content]
    for c in containers:
        if not isinstance(c, dict):
            continue
        for k in quote_keys:
            if k in c and c[k]:
                parsed = _parse_quote_obj(c[k])
                if parsed:
                    return parsed

    # 2. 兼容平铺字段（quote_text / quote_user_name / quote_msg_id）
    for c in containers:
        if not isinstance(c, dict):
            continue
        qt = str(c.get("quote_text") or c.get("reply_text") or c.get("refer_text") or "").strip()
        qn = str(c.get("quote_user_name") or c.get("quote_name") or c.get("reply_user_name") or "").strip()
        qmid = _safe_int(c.get("quote_msg_id") or c.get("reply_msg_id") or c.get("refer_msg_id"))
        if qt or qmid:
            return {"msg_id": qmid, "user_id": 0, "user_name": qn, "text": qt}

    return None


def _parse_msg_envelope(content: dict[str, Any]) -> dict[str, Any]:
    """深度解析贴吧吧频消息的嵌套 JSON（content -> text -> ext / content_body）。"""
    inner = _try_json_loads(content.get("text"))
    ext = _try_json_loads(inner.get("ext"))
    body = _try_json_loads(inner.get("content_body"))

    # 0. 兼容 service_info.user_from（如 type=109 转发帖子消息）
    data_obj = inner.get("data") if isinstance(inner.get("data"), dict) else {}
    service_info = data_obj.get("service_info") if isinstance(data_obj.get("service_info"), dict) else {}
    user_from = service_info.get("user_from") if isinstance(service_info.get("user_from"), dict) else {}

    # 1. 发送者昵称
    nick_name = (
        inner.get("name")
        or inner.get("nick_name")
        or user_from.get("username")
        or user_from.get("name")
        or ext.get("user_name")
        or ext.get("nick_name")
        or content.get("nick_name")
        or content.get("name_show")
        or content.get("name")
        or ""
    )
    if not nick_name and isinstance(ext.get("main_data"), list):
        for seg in ext["main_data"]:
            if isinstance(seg, dict) and seg.get("type") == 1:
                txt_obj = seg.get("text")
                if isinstance(txt_obj, dict) and txt_obj.get("str"):
                    nick_name = str(txt_obj["str"])
                    break

    # 2. 发送者 portrait
    portrait = (
        inner.get("portrait")
        or user_from.get("avatar")
        or ext.get("portrait")
        or content.get("portrait")
        or ""
    )
    portrait_clean = str(portrait).split("?")[0].strip() if portrait else ""

    # 3. 真实贴吧 user_id（优先从 baidu_uk 解码）
    real_user_id = 0
    bduk = str(
        inner.get("baidu_uk")
        or user_from.get("uk")
        or ext.get("baidu_uk")
        or content.get("baidu_uk")
        or ""
    ).strip()
    if bduk:
        try:
            real_user_id = int(bduk2user_id(bduk))
        except Exception:
            real_user_id = 0

    # 4. 本吧等级与 VIP
    level = _safe_int(
        ext.get("level")
        or user_from.get("forum_level")
        or inner.get("level")
        or content.get("level_id")
        or content.get("level")
    )
    is_vip = bool(_safe_int(inner.get("vip") or ext.get("is_vip")))

    # 5. 识别帖子转发 / 分享卡片 与 引用回复
    share_card = _extract_share_card(content, inner, body, ext)
    quote_info = _extract_quote_info(content, inner, body, ext)

    # 6. 提取消息正文中的图片/贴纸（刻意避开 ext.main_data 中的徽章/等级小图标；如果是转发卡片则不再重复显示默认占位图）
    images: list[str] = []
    if not share_card:
        for candidate_obj in (body, {k: v for k, v in inner.items() if k not in ("ext", "portrait", "content_body")}):
            for u in _extract_images_from_content(candidate_obj):
                norm = normalize_image_url(u)
                if norm and not _is_default_tieba_logo(norm) and norm not in images:
                    images.append(norm)

    # 7. 提取可能存在的官方表态/贴表情数据与 has_reaction 标记
    has_reaction = bool(_safe_int(inner.get("has_reaction") or ext.get("has_reaction") or content.get("has_reaction")))
    reactions: list[dict[str, Any]] = []
    for src in (ext, inner, content):
        raw_reacts = src.get("reactions") or src.get("emoji_list") or src.get("emote_list")
        if isinstance(raw_reacts, list):
            for r in raw_reacts:
                if isinstance(r, dict):
                    emoji = str(r.get("emoji") or r.get("name") or r.get("desc") or "").strip()
                    count = _safe_int(r.get("count") or r.get("num"), 1)
                    if emoji:
                        reactions.append({"emoji": emoji, "count": count, "me": bool(r.get("is_self") or r.get("me"))})
            if reactions:
                break

    return {
        "inner": inner,
        "ext": ext,
        "body": body,
        "nick_name": str(nick_name).strip(),
        "portrait": portrait_clean,
        "real_user_id": real_user_id,
        "level": level,
        "is_vip": is_vip,
        "share_card": share_card,
        "quote": quote_info,
        "images": images,
        "has_reaction": has_reaction,
        "reactions": reactions,
    }


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _get_err(obj: Any) -> Any:
    """安全获取 aiotieba 返回对象的 err 字段（部分类如 UserInfo 不继承 TbErrorExt）。"""
    return getattr(obj, "err", None)


HIGH_RES_IMG_KEYS = (
    "origin_src",
    "origin_url",
    "big_cdn_src",
    "big_src",
    "cdn_src",
    "pic_url",
    "img_url",
    "image_url",
    "emotion_url",
    "gif_url",
    "sticker_url",
    "url",
    "src",
)


def _pick_best_image_urls(obj: Any) -> list[str]:
    """按高清原图优先级从消息体提取图片 URL，避免抓出重复缩略图或默认占位图。"""
    urls: list[str] = []

    def _is_valid_img_url(v: Any) -> bool:
        if not isinstance(v, str):
            return False
        s = v.strip()
        if not s or s.startswith("local://"):
            return False
        if not s.startswith(("http://", "https://", "//")):
            return False
        low = s.lower()
        if "portrait/item" in low or "tb/editor/images" in low:
            return False
        return any(
            ext in low
            for ext in (
                ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp",
                "hiphotos", "tiebapic", "imgsrc", "imgsa", "bcebos", "bdstatic", "bdimg",
            )
        )

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            # 如果当前 dict 本身是一个图片对象（包含高优先级图片键），只取最清晰的那一个 URL
            for key in HIGH_RES_IMG_KEYS:
                if key in node and _is_valid_img_url(node[key]):
                    norm = normalize_image_url(node[key])
                    if norm and norm not in urls:
                        urls.append(norm)
                    return
            for k, v in node.items():
                if k in ("ext", "main_data", "portrait", "at_data", "avatar"):
                    continue
                if isinstance(v, str) and v.strip().startswith("{") and v.strip().endswith("}"):
                    _walk(_try_json_loads(v))
                elif isinstance(v, (dict, list)):
                    _walk(v)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(obj)
    return urls


def _extract_images_from_content(content: dict[str, Any]) -> list[str]:
    return _pick_best_image_urls(content)


def _extract_readable_fallback(obj: Any) -> str:
    """当未知子类型消息没有标准 text 字段时，递归提取人类可读文本，避免冷冰冰显示 [消息类型 81]。"""
    skip_keys = {
        "room_id", "to_uid", "vip", "name", "portrait", "content_type", "baidu_uk",
        "ext", "type", "src", "url", "origin_src", "cdn_src", "big_cdn_src", "pic_url",
        "bsize", "width", "height", "size", "md5", "hash", "id", "msg_id", "forum_id",
        "user_id", "session_id", "version", "from", "at_data", "main_data",
    }
    found: list[str] = []

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            for k in ("text", "title", "desc", "abstract", "tip", "notice", "sys_msg", "content", "msg", "c", "name"):
                v = node.get(k)
                if isinstance(v, str) and v.strip() and not v.strip().startswith(("http://", "https://", "//", "{")):
                    if v.strip() not in found:
                        found.append(v.strip())
            for k, v in node.items():
                if k in skip_keys:
                    continue
                if isinstance(v, (dict, list)):
                    _walk(v)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(obj)
    return " · ".join(found[:3])


def _extract_display_text(msg: ChatroomMsg, env: dict[str, Any] | None = None) -> str:
    """尽最大可能从消息中提取可读文本（兼容文本、图片、表情贴纸、语音、引用、卡片、系统通知等）。"""
    if msg.text and msg.text.strip():
        return msg.text

    content = msg.content or {}
    if env is None:
        env = _parse_msg_envelope(content)

    inner = env["inner"]
    body = env["body"]
    ext = env["ext"]
    ctype = str(inner.get("content_type") or "")

    # 1. 优先从 body 提取正文 / 引用 / 卡片
    if isinstance(body, dict) and body:
        # 语音消息
        if any(k in body for k in ("voice_md5", "voice_url", "voice")) or ctype == "3":
            dur = _safe_int(body.get("during_time") or body.get("duration") or body.get("voice_time"))
            return f"[语音消息 {dur}秒]" if dur else "[语音消息]"

        # 帖子/分享卡片
        title = str(body.get("title") or body.get("thread_title") or "").strip()
        abstract = str(body.get("abstract") or body.get("desc") or body.get("sub_title") or "").strip()
        if title:
            return f"【分享】{title}" + (f"\n{abstract}" if abstract and abstract != title else "")

        # 正文文本（引用信息已由 quote 字段单独结构化渲染，不再重复拼入正文）
        main_txt = str(body.get("text") or body.get("content") or body.get("msg") or "").strip()
        if main_txt:
            return main_txt

        # 表情 / 贴纸描述
        emote_desc = str(body.get("c") or body.get("desc") or body.get("name") or body.get("emoticon_name") or "").strip()
        if emote_desc:
            return f"[{emote_desc}]" if not env["images"] else ""

    # 2. 纯图片/贴纸消息：前端会直接渲染图片，不再额外显示占位文字
    if env["images"]:
        return ""

    # 3. 尝试从 inner / content / ext 中找系统提示或可读文本
    for src in (inner, ext, content):
        for key in ("tip", "sys_msg", "notice", "title", "msg", "content"):
            val = src.get(key)
            if isinstance(val, str) and val.strip() and not val.strip().startswith("{"):
                return val.strip()

    fallback = _extract_readable_fallback(body or inner or content)
    if fallback:
        return fallback

    if msg.user_id == 0 or ext.get("is_sys_msg"):
        return "[系统通知]"

    if ctype == "1":
        return "[图片]"
    if ctype == "2":
        return "[贴吧表情]"
    if ctype == "4":
        return "[分享卡片]"
    return "[富媒体消息]"


class TiebaChannelService:
    """管理 aiotieba.Client 生命周期、吧频操作、消息缓存与实时推送。"""

    def __init__(self) -> None:
        self._client: tb.Client | None = None
        self._bduss: str = ""
        self._stoken: str = ""
        self._self_info: dict[str, Any] | None = None

        self._active_room_id: int | None = None
        self._active_fid: int | None = None
        self._joined_rooms: set[int] = set()

        # 缓存：user_id -> {user_id, nick_name, user_name, portrait, avatar_url}
        self._user_cache: dict[int, dict[str, Any]] = {}
        # 缓存：room_id -> {msg_id: ChatroomMsg}
        self._raw_msg_cache: dict[int, dict[int, ChatroomMsg]] = {}
        # 本地历史消息持久化目录（突破 60/500 条限制，保留高达 10000 条/房间）
        self._history_dir: Path = get_app_data_dir() / "history"
        self._history_dir.mkdir(parents=True, exist_ok=True)
        # 内存合并后的序列化历史：room_id -> {msg_id: serialized_dict}
        self._history_store: dict[int, dict[int, dict[str, Any]]] = {}
        # 已见过的消息 ID，用于增量推送去重
        self._seen_msg_ids: dict[int, set[int]] = {}

        self._blcp_task: asyncio.Task[None] | None = None
        self._poll_task: asyncio.Task[None] | None = None
        self._event_callbacks: list[Callable[[dict[str, Any]], Awaitable[None]]] = []
        self._poll_interval: float = 3.5
        self._auto_poll: bool = True
        self._blcp_connected: bool = False
        self._lock = asyncio.Lock()

    def on_event(self, cb: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        self._event_callbacks.append(cb)

    async def _emit(self, event: dict[str, Any]) -> None:
        for cb in list(self._event_callbacks):
            try:
                await cb(event)
            except Exception as exc:
                logger.warning("Broadcast callback error: %s", exc)

    @property
    def is_logged_in(self) -> bool:
        return self._client is not None and bool(self._bduss)

    def get_status(self) -> dict[str, Any]:
        return {
            "logged_in": self.is_logged_in,
            "self_info": self._self_info,
            "active_room_id": self._active_room_id,
            "active_fid": self._active_fid,
            "blcp_connected": self._blcp_connected,
            "auto_poll": self._auto_poll,
            "poll_interval": self._poll_interval,
        }

    def set_poll_options(self, auto_poll: bool | None = None, poll_interval: float | None = None) -> None:
        if auto_poll is not None:
            self._auto_poll = bool(auto_poll)
        if poll_interval is not None:
            self._poll_interval = max(1.5, min(30.0, float(poll_interval)))

    async def login(self, bduss: str, stoken: str = "") -> dict[str, Any]:
        """使用 BDUSS / STOKEN 登录并初始化 aiotieba.Client。"""
        bduss = bduss.strip()
        stoken = stoken.strip()
        if not bduss:
            raise ValueError("BDUSS 不能为空")

        async with self._lock:
            await self._close_internal()

            client = tb.Client(BDUSS=bduss, STOKEN=stoken)
            await client.__aenter__()
            try:
                self_user = await client.get_self_info()
                err = _get_err(self_user)
                if err:
                    raise RuntimeError(f"账号校验失败：{err}")
                if not self_user.user_id and not self_user.user_name and not self_user.nick_name:
                    raise RuntimeError("无法获取用户信息，请检查 BDUSS 是否有效或已过期")

                self._client = client
                self._bduss = bduss
                self._stoken = stoken
                self._self_info = {
                    "user_id": self_user.user_id,
                    "user_name": self_user.user_name,
                    "nick_name": self_user.nick_name or self_user.user_name,
                    "portrait": self_user.portrait,
                    "avatar_url": portrait_to_url(self_user.portrait),
                    "has_stoken": bool(stoken),
                }
                if self_user.user_id:
                    self._user_cache[self_user.user_id] = dict(self._self_info)

                self._start_background_tasks()
                return self._self_info
            except Exception:
                await client.__aexit__(None, None, None)
                raise

    async def logout(self) -> None:
        async with self._lock:
            await self._close_internal()
        await self._emit({"type": "status", "data": self.get_status()})

    async def close(self) -> None:
        async with self._lock:
            await self._close_internal()

    async def _close_internal(self) -> None:
        for task in (self._blcp_task, self._poll_task):
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._blcp_task = None
        self._poll_task = None
        self._blcp_connected = False
        self._active_room_id = None
        self._active_fid = None
        self._joined_rooms.clear()

        if self._client is not None:
            try:
                await self._client.__aexit__(None, None, None)
            except Exception as exc:
                logger.warning("Error closing aiotieba client: %s", exc)
            self._client = None

        self._bduss = ""
        self._stoken = ""
        self._self_info = None

    def _require_client(self) -> tb.Client:
        if self._client is None:
            raise RuntimeError("尚未登录，请先配置 BDUSS 登录百度贴吧账号")
        return self._client

    def _start_background_tasks(self) -> None:
        self._blcp_task = asyncio.create_task(self._blcp_listener_loop(), name="blcp-listener")
        self._poll_task = asyncio.create_task(self._poll_loop(), name="chatroom-poller")

    async def _blcp_listener_loop(self) -> None:
        """监听 aiotieba BLCP 长连接实时推送队列。"""
        while True:
            try:
                client = self._client
                if client is None:
                    await asyncio.sleep(1.0)
                    continue

                queue = client.get_chat_message_queue()
                notify = await queue.get()
                self._blcp_connected = True

                # 收到任何实时推送通知，如果当前在某个房间内，立即同步一次最新消息
                payload: dict[str, Any] = {}
                try:
                    payload = notify.payload if hasattr(notify, "payload") else {}
                except Exception:
                    payload = {}

                logger.debug(
                    "BLCP notify received: service=%s method=%s",
                    getattr(notify, "service_id", 0),
                    getattr(notify, "method_id", 0),
                )

                if self._active_room_id:
                    await self._sync_room_messages(self._active_room_id, push_new=True)
                else:
                    await self._emit({"type": "blcp_notify", "data": {"payload": payload}})
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.debug("BLCP listener exception: %s", exc)
                await asyncio.sleep(1.5)

    async def _poll_loop(self) -> None:
        """增量轮询兜底：保证即使 BLCP 通知格式变化或波动也能实时看到新消息。"""
        while True:
            try:
                await asyncio.sleep(self._poll_interval)
                if not self._auto_poll or not self._active_room_id or self._client is None:
                    continue
                await self._sync_room_messages(self._active_room_id, push_new=True)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.debug("Poll loop exception: %s", exc)
                await asyncio.sleep(2.0)

    # ---------- 贴吧与吧频列表 ----------

    async def get_follow_forums(self) -> list[dict[str, Any]]:
        """获取当前账号关注的贴吧列表（自动重试 + get_follow_forums 备用接口兜底）。"""
        client = self._require_client()
        last_err: Any = None

        # 1. 主接口 get_self_follow_forums，失败时自动重试一次
        for attempt in range(2):
            try:
                res = await client.get_self_follow_forums()
                if not _get_err(res) and res.objs:
                    forums = [
                        {
                            "fid": f.fid,
                            "fname": f.fname,
                            "level": f.level,
                            "is_signed": f.is_signed,
                            "member_count": f.member_count,
                            "thread_num": f.thread_num,
                            "hot_num": f.hot_num,
                        }
                        for f in res.objs
                    ]
                    forums.sort(key=lambda x: (-x["level"], -x["hot_num"]))
                    return forums
                last_err = _get_err(res) or "返回列表为空"
            except Exception as exc:
                last_err = exc
            if attempt == 0:
                await asyncio.sleep(0.8)

        # 2. 备用接口：通过当前登录用户 user_id / portrait 分页拉取 get_follow_forums
        uid_or_portrait = (
            (self._self_info or {}).get("user_id")
            or (self._self_info or {}).get("portrait")
            or ""
        )
        if uid_or_portrait:
            try:
                fallback_forums: list[dict[str, Any]] = []
                seen_fids: set[int] = set()
                for pn in range(1, 5):
                    fres = await client.get_follow_forums(uid_or_portrait, pn=pn, rn=50)
                    if _get_err(fres):
                        last_err = _get_err(fres)
                        break
                    for f in fres.objs:
                        if f.fid in seen_fids:
                            continue
                        seen_fids.add(f.fid)
                        fallback_forums.append(
                            {
                                "fid": f.fid,
                                "fname": f.fname,
                                "level": f.level,
                                "is_signed": False,
                                "member_count": 0,
                                "thread_num": 0,
                                "hot_num": 0,
                            }
                        )
                    if not fres.has_more:
                        break
                if fallback_forums:
                    fallback_forums.sort(key=lambda x: (-x["level"], x["fname"]))
                    return fallback_forums
            except Exception as exc:
                last_err = exc

        raise RuntimeError(f"获取关注贴吧失败：{last_err}")

    async def resolve_forum(self, fname: str) -> dict[str, Any]:
        """根据吧名解析贴吧基础信息（支持搜索任意贴吧）。"""
        client = self._require_client()
        clean_name = fname.strip()
        if clean_name.endswith("吧") and len(clean_name) > 1:
            # 先按原名查，查不到再去掉末尾的“吧”
            fid_res = await client.get_fid(clean_name)
            if _get_err(fid_res) or not int(fid_res):
                clean_name = clean_name[:-1]

        forum = await client.get_forum(clean_name)
        if _get_err(forum) or not forum.fid:
            fid_res = await client.get_fid(clean_name)
            if _get_err(fid_res) or not int(fid_res):
                raise RuntimeError(f"未找到贴吧「{fname}」：{_get_err(forum) or _get_err(fid_res)}")
            return {
                "fid": int(fid_res),
                "fname": clean_name,
                "avatar": "",
                "slogan": "",
                "member_num": 0,
            }

        return {
            "fid": forum.fid,
            "fname": forum.fname or clean_name,
            "avatar": getattr(forum, "small_avatar", "") or "",
            "slogan": getattr(forum, "slogan", "") or "",
            "member_num": getattr(forum, "member_num", 0) or 0,
        }

    async def get_room_list(self, fid: int, fname: str = "") -> list[dict[str, Any]]:
        """获取指定贴吧下的全部吧频列表。"""
        client = self._require_client()
        res = await client.get_roomlist_by_fid(fid)
        if _get_err(res):
            raise RuntimeError(f"获取吧频列表失败：{_get_err(res)}")

        rooms: list[dict[str, Any]] = []
        for item in res.room_list:
            if not isinstance(item, dict):
                continue
            info = item.get("room_info") if isinstance(item.get("room_info"), dict) else {}
            room_id = _safe_int(
                item.get("room_id")
                or info.get("room_id")
                or info.get("id")
                or item.get("id")
                or item.get("chatroom_id")
            )
            if not room_id:
                continue
            name = (
                info.get("room_name")
                or info.get("name")
                or item.get("room_name")
                or item.get("name")
                or item.get("title")
                or f"吧频 #{room_id}"
            )
            raw_avatar = (
                info.get("room_image")
                or info.get("avatar")
                or info.get("room_avatar")
                or info.get("head_img")
                or item.get("room_image")
                or item.get("avatar")
                or item.get("room_avatar")
                or item.get("portrait")
                or ""
            )
            avatar = normalize_image_url(raw_avatar)
            member_num = _safe_int(
                info.get("user_count")
                or info.get("discuss_num")
                or info.get("member_num")
                or info.get("online_num")
                or item.get("user_count")
                or item.get("discuss_num")
                or item.get("member_num")
                or item.get("online_num")
            )
            hot_num = _safe_int(
                info.get("hot_num")
                or info.get("heat")
                or info.get("hot")
                or info.get("hot_score")
                or info.get("active_num")
                or item.get("hot_num")
                or item.get("heat")
                or item.get("hot")
                or item.get("hot_score")
                or member_num
            )
            announce = (
                info.get("room_notice")
                or info.get("announce")
                or info.get("desc")
                or item.get("room_notice")
                or item.get("announce")
                or item.get("desc")
                or item.get("intro")
                or ""
            )
            rooms.append(
                {
                    "room_id": room_id,
                    "fid": _safe_int(info.get("forum_id") or item.get("forum_id"), fid),
                    "fname": info.get("forum_name") or item.get("forum_name") or fname,
                    "name": str(name),
                    "avatar": avatar,
                    "member_num": member_num,
                    "hot_num": hot_num,
                    "announce": str(announce),
                }
            )
        rooms.sort(key=lambda r: (-r["hot_num"], -r["member_num"]))
        return rooms

    # ---------- 吧频详情、加入与消息 ----------

    async def enter_room(self, room_id: int, fid: int = 0) -> dict[str, Any]:
        """进入吧频：建立 BLCP 频道连接、拉取详情与历史消息。"""
        client = self._require_client()

        join_ok = True
        join_err = ""
        try:
            join_res = await client.join_chatroom(room_id)
            if _get_err(join_res):
                join_ok = False
                join_err = str(_get_err(join_res))
            else:
                self._joined_rooms.add(room_id)
                self._blcp_connected = True
        except Exception as exc:
            join_ok = False
            join_err = str(exc)

        detail_dict = await self.get_room_detail(room_id)
        resolved_fid = detail_dict.get("fid") or fid
        self._active_room_id = room_id
        self._active_fid = resolved_fid

        messages = await self._sync_room_messages(room_id, push_new=False)

        await self._emit({"type": "status", "data": self.get_status()})
        return {
            "detail": detail_dict,
            "messages": messages,
            "join_ok": join_ok,
            "join_err": join_err,
        }

    async def _fetch_raw_chatroom_detail(self, room_id: int) -> dict[str, Any]:
        """直接请求 /c/f/chat/getChatRoomDetail 获取完整原始 data JSON，避免丢弃热度、管理员与多条公告字段。"""
        client = self._require_client()
        http_core = client._http_core
        params = [
            ("_client_version", CHAT_VERSION),
            ("chatroom_id", str(room_id)),
        ]
        params = sign(params, salt=APP_SALT)
        req = http_core.pack_web_get_request(
            yarl.URL.build(scheme="https", host=APP_BASE_HOST, path="/c/f/chat/getChatRoomDetail"),
            params,
        )
        body = await http_core.net_core.send(req)
        res_json = json.loads(body)
        if code := _safe_int(res_json.get("error_code")):
            raise RuntimeError(f"获取吧频详情失败（{code}）：{res_json.get('error_msg') or ''}")
        data_map = res_json.get("data")
        return data_map if isinstance(data_map, dict) else {}

    def _extract_announcements(self, raw_data: dict[str, Any], primary_announce: str) -> list[dict[str, Any]]:
        """从吧频原始详情中提取全部公告（置顶公告优先排在第一条）。"""
        basic_info = raw_data.get("basic_info") if isinstance(raw_data.get("basic_info"), dict) else {}
        extra_info = raw_data.get("extra_info") if isinstance(raw_data.get("extra_info"), dict) else {}

        items: list[dict[str, Any]] = []
        seen_texts: set[str] = set()

        def _add(text: str, is_top: bool = False, op_time: int = 0, author: str = "") -> None:
            clean = str(text or "").strip()
            if not clean or clean in seen_texts:
                return
            seen_texts.add(clean)
            items.append(
                {
                    "content": clean,
                    "is_top": bool(is_top),
                    "op_time": _safe_int(op_time),
                    "author": str(author or "").strip(),
                }
            )

        # 1. 尝试从各层提取多条公告数组
        for container in (extra_info, basic_info, raw_data):
            if not isinstance(container, dict):
                continue
            for list_key in ("announce_list", "notice_list", "announcements", "announce_history", "notices", "top_announce_list"):
                arr = container.get(list_key)
                if isinstance(arr, list):
                    for idx, entry in enumerate(arr):
                        if isinstance(entry, str):
                            _add(entry, is_top=(idx == 0 and "top" in list_key))
                        elif isinstance(entry, dict):
                            txt = entry.get("content") or entry.get("announce") or entry.get("notice") or entry.get("text") or ""
                            is_top = bool(_safe_int(entry.get("is_top") or entry.get("top") or entry.get("is_sticky")))
                            op_t = _safe_int(entry.get("op_time") or entry.get("update_time") or entry.get("create_time"))
                            author = entry.get("author") or entry.get("op_user_name") or entry.get("user_name") or ""
                            _add(str(txt), is_top=is_top, op_time=op_t, author=str(author))

        # 2. 补充 top_announce / extra_info.announce（视为置顶公告）
        op_time_default = _safe_int(extra_info.get("announce_op_time"))
        for top_key in ("top_announce", "sticky_announce"):
            val = extra_info.get(top_key) or raw_data.get(top_key)
            if isinstance(val, str) and val.strip():
                _add(val, is_top=True, op_time=op_time_default)
            elif isinstance(val, dict):
                _add(str(val.get("content") or val.get("announce") or ""), is_top=True, op_time=_safe_int(val.get("op_time"), op_time_default))

        if primary_announce and primary_announce.strip():
            if primary_announce.strip() in seen_texts:
                for it in items:
                    if it["content"] == primary_announce.strip():
                        it["is_top"] = True
            else:
                items.insert(
                    0,
                    {
                        "content": primary_announce.strip(),
                        "is_top": True,
                        "op_time": op_time_default,
                        "author": "",
                    },
                )
                seen_texts.add(primary_announce.strip())

        # 确保置顶的排在最前面
        items.sort(key=lambda x: (0 if x["is_top"] else 1, -x["op_time"]))
        if items and not any(x["is_top"] for x in items):
            items[0]["is_top"] = True
        return items

    async def _extract_admins(self, raw_data: dict[str, Any], fid: int) -> list[dict[str, Any]]:
        """提取吧频管理员（优先取频道自带管理员/房主，再补充所属贴吧的大吧主与小吧主）。"""
        admins: list[dict[str, Any]] = []
        seen_keys: set[str] = set()

        def _add_admin(user_id: int, nick_name: str, portrait: str, role: str, level: int = 0) -> None:
            clean_p = str(portrait or "").split("?")[0].strip()
            key = f"uid:{user_id}" if user_id else (f"p:{clean_p}" if clean_p else f"n:{nick_name}")
            if not nick_name and not user_id:
                return
            if key in seen_keys:
                return
            seen_keys.add(key)
            admins.append(
                {
                    "user_id": user_id,
                    "nick_name": nick_name or f"吧友 {user_id}",
                    "portrait": clean_p,
                    "avatar_url": portrait_to_url(clean_p),
                    "role": role,
                    "level": level,
                }
            )

        # 1. 从原始详情中提取频道自带的房主/管理员
        basic_info = raw_data.get("basic_info") if isinstance(raw_data.get("basic_info"), dict) else {}
        extra_info = raw_data.get("extra_info") if isinstance(raw_data.get("extra_info"), dict) else {}
        for container in (raw_data, basic_info, extra_info):
            if not isinstance(container, dict):
                continue
            for key, role_label in (
                ("owner", "频道主"),
                ("owner_info", "频道主"),
                ("admins", "频道管理员"),
                ("admin_list", "频道管理员"),
                ("managers", "频道管理员"),
                ("manager_list", "频道管理员"),
                ("moderators", "频道管理员"),
            ):
                val = container.get(key)
                entries = val if isinstance(val, list) else ([val] if isinstance(val, dict) else [])
                for u in entries:
                    if not isinstance(u, dict):
                        continue
                    uid = _safe_int(u.get("user_id") or u.get("id"))
                    if not uid and u.get("uk"):
                        try:
                            uid = int(bduk2user_id(str(u["uk"])))
                        except Exception:
                            uid = 0
                    nick = str(u.get("name_show") or u.get("nick_name") or u.get("username") or u.get("name") or "").strip()
                    p = str(u.get("portrait") or u.get("avatar") or "").strip()
                    lvl = _safe_int(u.get("level") or u.get("forum_level"))
                    _add_admin(uid, nick, p, role_label, lvl)

        # 2. 补充贴吧吧务（大吧主、小吧主天然具备本吧吧频管理权）
        client = self._client
        if client is not None and fid:
            try:
                bawu = await client.get_bawu_info(fid)
                if not _get_err(bawu):
                    for u in bawu.admin:
                        _add_admin(u.user_id, u.show_name, u.portrait, "大吧主", u.level)
                    for u in bawu.manager[:20]:
                        _add_admin(u.user_id, u.show_name, u.portrait, "小吧主", u.level)
            except Exception as exc:
                logger.debug("Fetch bawu info for fid %s failed: %s", fid, exc)

        return admins

    async def get_room_detail(self, room_id: int) -> dict[str, Any]:
        client = self._require_client()
        raw_data: dict[str, Any] = {}
        try:
            raw_data = await self._fetch_raw_chatroom_detail(room_id)
            detail = ChatroomDetail.from_json(raw_data)
        except Exception:
            detail = await client.get_chatroom_detail(room_id)
            if _get_err(detail):
                raise RuntimeError(f"获取吧频详情失败：{_get_err(detail)}")

        robots = []
        for bot in detail.robots:
            skills = [
                {
                    "type": s.type,
                    "name": s.name,
                    "alias": s.alias,
                    "desc": s.desc,
                    "is_show": s.is_show,
                    "items": s.items,
                }
                for s in bot.skills
            ]
            robots.append(
                {
                    "user_id": bot.user_id,
                    "user_name": bot.user_name,
                    "name_show": bot.name_show or bot.user_name,
                    "portrait": bot.portrait,
                    "avatar_url": portrait_to_url(bot.portrait),
                    "robot_role": bot.robot_role,
                    "skills": skills,
                }
            )

        basic_info = raw_data.get("basic_info") if isinstance(raw_data.get("basic_info"), dict) else {}
        extra_info = raw_data.get("extra_info") if isinstance(raw_data.get("extra_info"), dict) else {}
        hot_num = _safe_int(
            basic_info.get("hot_num")
            or basic_info.get("heat")
            or basic_info.get("hot")
            or extra_info.get("hot_num")
            or extra_info.get("heat")
            or detail.member_num
        )
        announcements = self._extract_announcements(raw_data, detail.announce)
        admins = await self._extract_admins(raw_data, detail.fid)

        return {
            "room_id": detail.room_id or room_id,
            "fid": detail.fid,
            "fname": detail.fname,
            "name": detail.name or f"吧频 #{room_id}",
            "avatar": normalize_image_url(detail.avatar),
            "announce": detail.announce,
            "announcements": announcements,
            "member_num": detail.member_num,
            "hot_num": hot_num,
            "chat_threshold": detail.chat_threshold,
            "is_talk_banned": bool(_safe_int(extra_info.get("is_talk_banned"))),
            "admins": admins,
            "robots": robots,
        }

    async def _resolve_user_brief(
        self, user_id: int, env: dict[str, Any]
    ) -> dict[str, Any]:
        """优先从嵌套消息体中提取发送者真实信息，缺失时通过真实 user_id / portrait 查表并缓存。"""
        real_uid = env["real_user_id"] or user_id
        if real_uid == 0 and not env["nick_name"] and not env["portrait"]:
            return {
                "user_id": 0,
                "nick_name": "系统消息",
                "user_name": "",
                "portrait": "",
                "avatar_url": "",
                "level": 0,
                "is_vip": False,
            }

        nick = env["nick_name"]
        portrait = env["portrait"]
        level = env["level"]
        is_vip = env["is_vip"]

        cached = self._user_cache.get(real_uid) if real_uid else None
        if cached:
            result = dict(cached)
            if nick:
                result["nick_name"] = nick
            if portrait:
                result["portrait"] = portrait
                result["avatar_url"] = portrait_to_url(portrait)
            if level:
                result["level"] = level
            result["is_vip"] = is_vip
            return result

        if nick and portrait:
            info = {
                "user_id": real_uid,
                "nick_name": nick,
                "user_name": "",
                "portrait": portrait,
                "avatar_url": portrait_to_url(portrait),
                "level": level,
                "is_vip": is_vip,
            }
            if real_uid:
                self._user_cache[real_uid] = info
            return info

        # 缺失时优先用 portrait 或 real_uid 查表并缓存
        client = self._client
        lookup_key: str | int = portrait or real_uid
        if client is not None and lookup_key:
            try:
                u = await client.get_user_info(
                    lookup_key, ReqUInfo.NICK_NAME_NEW | ReqUInfo.USER_NAME | ReqUInfo.PORTRAIT | ReqUInfo.USER_ID
                )
                if not _get_err(u) and (u.nick_name or u.user_name or u.portrait):
                    resolved_uid = u.user_id or real_uid
                    resolved_portrait = u.portrait or portrait
                    info = {
                        "user_id": resolved_uid,
                        "nick_name": nick or u.nick_name or u.user_name or f"吧友 {resolved_uid}",
                        "user_name": u.user_name,
                        "portrait": resolved_portrait,
                        "avatar_url": portrait_to_url(resolved_portrait),
                        "level": level,
                        "is_vip": is_vip,
                    }
                    if resolved_uid:
                        self._user_cache[resolved_uid] = info
                    return info
            except Exception:
                pass

        return {
            "user_id": real_uid,
            "nick_name": nick or (f"吧友 {real_uid}" if real_uid else "未知用户"),
            "user_name": "",
            "portrait": portrait,
            "avatar_url": portrait_to_url(portrait),
            "level": level,
            "is_vip": is_vip,
        }

    async def _serialize_msg(self, msg: ChatroomMsg, room_id: int = 0) -> dict[str, Any]:
        content = msg.content or {}
        env = _parse_msg_envelope(content)
        sender = await self._resolve_user_brief(msg.user_id, env)
        images = env["images"]
        share_card = env["share_card"]
        quote = dict(env["quote"]) if isinstance(env.get("quote"), dict) else None
        # 如果引用里只有 msg_id 缺少正文或昵称，尝试从本频道历史缓存中补全
        if quote and quote.get("msg_id") and room_id:
            ref_msg = self._history_store.get(room_id, {}).get(int(quote["msg_id"]))
            if ref_msg:
                if not quote.get("user_name"):
                    quote["user_name"] = ref_msg.get("sender", {}).get("nick_name", "")
                if not quote.get("text"):
                    quote["text"] = ref_msg.get("text") or ("[图片]" if ref_msg.get("images") else "")

        is_withdrawn = _is_withdrawn_msg(msg, content, env["inner"], env["body"], env["ext"], images, share_card)

        if is_withdrawn:
            nick = sender.get("nick_name") or ""
            text = f"{nick} 撤回了一条消息" if nick and nick != "系统消息" else "一条消息已被撤回"
            is_system = True
        else:
            text = "" if share_card else _extract_display_text(msg, env)
            is_system = (msg.user_id == 0 and not sender["portrait"]) or bool(env["ext"].get("is_sys_msg"))

        real_uid = sender["user_id"]
        is_self = bool(
            self._self_info
            and (
                (real_uid and real_uid == self._self_info.get("user_id"))
                or (sender["portrait"] and sender["portrait"] == str(self._self_info.get("portrait", "")).split("?")[0])
            )
        )
        return {
            "msg_id": msg.msg_id,
            "msg_key": msg.msg_key,
            "msg_type": msg.msg_type,
            "user_id": real_uid,
            "sender": sender,
            "text": text,
            "images": images,
            "share_card": share_card,
            "quote": quote,
            "has_reaction": env["has_reaction"],
            "reactions": env["reactions"],
            "create_time": msg.create_time or int(time.time()),
            "is_self": is_self,
            "is_system": is_system,
            "is_withdrawn": is_withdrawn,
            "can_withdraw": bool(not is_withdrawn and msg.msg_key and (content.get("portrait") or sender["portrait"])),
        }

    def _history_file(self, room_id: int) -> Path:
        return self._history_dir / f"room_{room_id}.json"

    def _load_room_history(self, room_id: int) -> dict[int, dict[str, Any]]:
        if room_id in self._history_store:
            return self._history_store[room_id]
        store: dict[int, dict[str, Any]] = {}
        path = self._history_file(room_id)
        if path.exists():
            try:
                items = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, dict) and item.get("msg_id"):
                            mid = int(item["msg_id"])
                            store[mid] = item
            except Exception as exc:
                logger.debug("Load history %s failed: %s", room_id, exc)
        self._history_store[room_id] = store
        seen = self._seen_msg_ids.setdefault(room_id, set())
        seen.update(store.keys())
        return store

    def _save_room_history(self, room_id: int) -> None:
        store = self._history_store.get(room_id)
        if not store:
            return
        # 保留最多 10000 条，按时间正序存储
        ordered = sorted(store.values(), key=lambda m: (m.get("create_time", 0), m.get("msg_id", 0)))
        if len(ordered) > 10000:
            ordered = ordered[-10000:]
            self._history_store[room_id] = {int(m["msg_id"]): m for m in ordered}
        try:
            self._history_file(room_id).write_text(
                json.dumps(ordered, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception as exc:
            logger.debug("Save history %s failed: %s", room_id, exc)

    async def _sync_room_messages(self, room_id: int, push_new: bool = False) -> list[dict[str, Any]]:
        client = self._require_client()
        store = self._load_room_history(room_id)
        prev_max_id = max(store.keys()) if store else 0

        res = await client.get_chatroom_msgs(room_id)
        if _get_err(res):
            if push_new:
                logger.debug("Sync room %s msgs failed: %s", room_id, _get_err(res))
                return []
            if store:
                return sorted(store.values(), key=lambda m: (m.get("create_time", 0), m.get("msg_id", 0)))
            raise RuntimeError(f"拉取消息失败：{_get_err(res)}")

        raw_map = self._raw_msg_cache.setdefault(room_id, {})
        seen = self._seen_msg_ids.setdefault(room_id, set())

        sorted_objs = sorted(res.objs, key=lambda m: (m.create_time, m.msg_id))
        new_items: list[dict[str, Any]] = []
        changed = False

        for m in sorted_objs:
            raw_map[m.msg_id] = m
            if len(raw_map) > 2000:
                oldest_key = next(iter(raw_map))
                raw_map.pop(oldest_key, None)

            item = await self._serialize_msg(m, room_id=room_id)
            if m.msg_id not in store:
                changed = True
            store[m.msg_id] = item
            if m.msg_id not in seen:
                seen.add(m.msg_id)
                new_items.append(item)

        # 自动补洞机制：若离开频道期间产生超过 60 条消息断层（min_fetched_id > prev_max_id），自动向前无缝补齐！
        if prev_max_id > 0 and sorted_objs:
            min_fetched_id = sorted_objs[0].msg_id
            if min_fetched_id > prev_max_id:
                cursor_id = min_fetched_id
                for _ in range(15):  # 最多补 15 页（约 900 条），防止无限请求
                    try:
                        older_res = await self.load_older_messages(room_id, cursor_id, count=60)
                        older_msgs = older_res.get("messages") or []
                        if not older_msgs:
                            break
                        changed = True
                        for om in older_msgs:
                            if om["msg_id"] > prev_max_id:
                                new_items.append(om)
                        next_cursor = older_msgs[0]["msg_id"]
                        if next_cursor <= prev_max_id or next_cursor >= cursor_id:
                            break
                        cursor_id = next_cursor
                        await asyncio.sleep(0.15)
                    except Exception as exc:
                        logger.debug("Gap fill for room %s stopped: %s", room_id, exc)
                        break

        if changed:
            self._save_room_history(room_id)

        if push_new and new_items:
            new_items.sort(key=lambda m: (m.get("create_time", 0), m.get("msg_id", 0)))
            await self._emit(
                {
                    "type": "new_messages",
                    "room_id": room_id,
                    "messages": new_items,
                }
            )

        return sorted(store.values(), key=lambda m: (m.get("create_time", 0), m.get("msg_id", 0)))

    async def load_older_messages(self, room_id: int, before_msg_id: int, count: int = 60) -> dict[str, Any]:
        """向上翻页拉取更早的历史消息，突破单次 60 条上限。"""
        client = self._require_client()
        if before_msg_id <= 1:
            return {"messages": [], "has_more": False}

        count = max(10, min(100, int(count)))
        http_core = client._http_core
        data = [
            ("appid", CHAT_APPID),
            ("mcast_id", room_id),
            ("msgid_end", before_msg_id - 1),
            ("count", -count),
            ("category", 4),
            ("app_version", CHAT_VERSION),
            ("sdk_version", CHAT_SDK_VERSION),
            ("device_id", http_core.account.cuid_galaxy2),
            ("timestamp", int(time.time())),
        ]
        data = sign(data, salt=b"")
        req = http_core.pack_pim_request("/rest/3.0/im/fetch_mcast_msg_client", data, with_cookie=True)
        body = await http_core.net_core.send(req)
        res = parse_chatroom_msgs_body(body)

        store = self._load_room_history(room_id)
        raw_map = self._raw_msg_cache.setdefault(room_id, {})
        seen = self._seen_msg_ids.setdefault(room_id, set())

        sorted_objs = sorted(res.objs, key=lambda m: (m.create_time, m.msg_id))
        older_items: list[dict[str, Any]] = []
        for m in sorted_objs:
            if m.msg_id >= before_msg_id:
                continue
            raw_map[m.msg_id] = m
            item = await self._serialize_msg(m, room_id=room_id)
            store[m.msg_id] = item
            seen.add(m.msg_id)
            older_items.append(item)

        if older_items:
            self._save_room_history(room_id)

        return {
            "messages": older_items,
            "has_more": len(sorted_objs) >= count // 2 and len(older_items) > 0,
        }

    async def fetch_image_bytes(self, url: str) -> bytes:
        client = self._client
        if client is None:
            return b""
        res = await client.get_image_bytes(url)
        if _get_err(res):
            return b""
        return bytes(res.data) if getattr(res, "data", None) else b""

    async def get_messages(self, room_id: int) -> list[dict[str, Any]]:
        return await self._sync_room_messages(room_id, push_new=False)

    def get_raw_message_debug(self, room_id: int, msg_id: int) -> dict[str, Any]:
        """返回单条消息的原始结构（不含账号凭证），便于排查转发帖子与贴表情等特殊消息格式。"""
        raw_msg = self._raw_msg_cache.get(room_id, {}).get(msg_id)
        if raw_msg is None:
            raise RuntimeError("该消息不在本次会话缓存中，请先刷新或向上加载后再查看")
        content = raw_msg.content or {}
        inner = _try_json_loads(content.get("text"))
        ext = _try_json_loads(inner.get("ext"))
        body = _try_json_loads(inner.get("content_body"))
        content_extra: dict[str, Any] = {}
        for k, v in content.items():
            if k == "text":
                continue
            parsed = _try_json_loads(v)
            content_extra[k] = parsed if parsed else v
        return {
            "msg_id": raw_msg.msg_id,
            "msg_type": raw_msg.msg_type,
            "user_id": raw_msg.user_id,
            "text": raw_msg.text,
            "content_keys": list(content.keys()),
            "content_extra": content_extra,
            "inner": {k: v for k, v in inner.items() if k not in ("ext", "content_body")},
            "body": body if body else inner.get("content_body"),
            "ext": {k: v for k, v in ext.items() if k != "main_data"},
        }

    async def send_message(
        self,
        room_id: int,
        fid: int,
        text: str,
        at_user_ids: list[int] | None = None,
        robot: int = -1,
        reply_to_msg_id: int = 0,
    ) -> dict[str, Any]:
        client = self._require_client()
        clean_text = text.strip()
        if not clean_text:
            raise ValueError("消息内容不能为空")

        if room_id not in self._joined_rooms:
            try:
                await client.join_chatroom(room_id)
                self._joined_rooms.add(room_id)
                self._blcp_connected = True
            except Exception:
                pass

        # 若为引用回复某条特定消息，构造带原生 inner.re_data 的 BLCP 消息包
        if reply_to_msg_id:
            return await self._send_reply_message(
                room_id=room_id,
                fid=fid,
                text=clean_text,
                reply_to_msg_id=reply_to_msg_id,
                at_user_ids=at_user_ids,
                robot=robot,
            )

        res = await client.send_chatroom_msg(
            chatroom_id=room_id,
            fid=fid,
            text=clean_text,
            at_user_ids=at_user_ids or None,
            robot=robot,
        )
        if _get_err(res):
            raise RuntimeError(f"发送失败：{_get_err(res)}")

        # 立即触发一次同步，确保自己发送的消息立刻显示真实 msg_id
        await asyncio.sleep(0.25)
        await self._sync_room_messages(room_id, push_new=True)
        return {"ok": True}

    async def _send_reply_message(
        self,
        room_id: int,
        fid: int,
        text: str,
        reply_to_msg_id: int,
        at_user_ids: list[int] | None = None,
        robot: int = -1,
    ) -> dict[str, Any]:
        """发送带有百度原生 re_data 引用字段的吧频回复消息（手机端与电脑端均可原生显示灰字引用）。"""
        client = self._require_client()
        target_ser = self._load_room_history(room_id).get(int(reply_to_msg_id))
        target_raw = self._raw_msg_cache.get(room_id, {}).get(int(reply_to_msg_id))
        if not target_ser and not target_raw:
            raise RuntimeError("未找到要引用的原消息")

        target_uid = int((target_ser or {}).get("user_id") or (target_raw.user_id if target_raw else 0))
        target_nick = str(
            (target_ser or {}).get("sender", {}).get("nick_name")
            or f"吧友 {target_uid}"
        ).strip()
        target_msg_key = str(
            (target_ser or {}).get("msg_key")
            or (target_raw.msg_key if target_raw else "")
        )
        is_target_img = bool((target_ser or {}).get("images"))
        target_preview = str((target_ser or {}).get("text") or "").strip()
        if not target_preview:
            if is_target_img:
                target_preview = "[图片]"
            elif (target_ser or {}).get("share_card"):
                target_preview = f"[贴子]{(target_ser or {})['share_card'].get('title', '')}"
            else:
                target_preview = "[消息]"
        target_preview = target_preview.replace("\n", " ")[:60]

        # 提取或计算被引用者的 baidu_uk
        target_bduk = ""
        if target_raw and target_raw.content:
            env = _parse_msg_envelope(target_raw.content)
            target_bduk = str(env["inner"].get("baidu_uk") or "").strip()
        if not target_bduk and target_uid:
            try:
                target_bduk = user_id2bduk(target_uid)
            except Exception:
                target_bduk = ""

        # 确保 BLCP 与账号基础信息初始化
        if not client.account.user.user_id:
            await client.get_self_info(ReqUInfo.BASIC | ReqUInfo.NICK_NAME_NEW)
        if not client.account.user.nick_name_new:
            await client.get_self_info(ReqUInfo.NICK_NAME_NEW)
        if getattr(client._blcp_core.status, "name", "") != "LOGGED_IN":
            await client.join_chatroom(room_id)
            self._joined_rooms.add(room_id)
            self._blcp_connected = True

        # 获取本吧等级
        level = 1
        try:
            uinfo = await client.get_user_forum_info(fid, client.account.user.user_id)
            if not _get_err(uinfo) and getattr(uinfo, "level", 0):
                level = int(uinfo.level)
        except Exception:
            pass

        # 构造 @ 数据（自动包含被回复人）
        merged_at_uids: list[int] = list(at_user_ids or [])
        if target_uid and target_uid not in merged_at_uids:
            merged_at_uids.insert(0, target_uid)

        at_data = []
        for idx, uid in enumerate(merged_at_uids):
            try:
                u = await client.get_user_info(uid, ReqUInfo.NICK_NAME_NEW | ReqUInfo.PORTRAIT)
                at_data.append({
                    "at_type": "user",
                    "at_baidu_uk": user_id2bduk(uid),
                    "at_name": u.nick_name or target_nick,
                    "at_portrait": u.portrait,
                    "position": str(idx),
                })
            except Exception:
                pass

        # 与手机端一致：若正文未以 @被回复人 开头，自动补上 @昵称 前缀
        final_text = text
        if target_nick and not final_text.startswith(f"@{target_nick}"):
            final_text = f"@{target_nick} {final_text}"

        req_data = construct_chatroom_msg_data(
            client._blcp_core,
            chatroom_id=room_id,
            text=final_text,
            fid=fid,
            level=level,
            atdata=at_data or None,
            robot=robot,
        )

        # 注入百度原生 inner.re_data 引用结构
        outer_content = json.loads(req_data["content"])
        inner_text = json.loads(outer_content["text"])
        inner_text["re_data"] = {
            "re_ext": pack_json({"msg_type": 2 if is_target_img else 1}, ensure_ascii=False),
            "re_baidu_uk": target_bduk,
            "re_msg_id": str(reply_to_msg_id),
            "re_nickname": target_nick,
            "re_content_body": pack_json({"text": f"{target_nick}: {target_preview}"}, ensure_ascii=False),
            "re_content_type": "0",
            "re_msg_key": target_msg_key,
        }
        outer_content["text"] = pack_json(inner_text, ensure_ascii=False)
        req_data["content"] = pack_json(outer_content, ensure_ascii=False)

        res = await send_chatroom_blcp_request(client._blcp_core, req_data)
        if _get_err(res):
            raise RuntimeError(f"发送引用回复失败：{_get_err(res)}")

        await asyncio.sleep(0.25)
        await self._sync_room_messages(room_id, push_new=True)
        return {"ok": True}

    async def upload_image_to_tieba(
        self, image_bytes: bytes, filename: str = "image.jpg", content_type: str = "image/jpeg", fid: int = 0
    ) -> dict[str, Any]:
        """上传本地图片到百度贴吧图床，返回图片 URL 与宽高。"""
        if not self._bduss:
            raise RuntimeError("请先登录百度贴吧账号")
        if not image_bytes:
            raise ValueError("图片内容为空")
        if len(image_bytes) > 10 * 1024 * 1024:
            raise ValueError("单张图片大小不能超过 10MB")

        cookies = {"BDUSS": self._bduss}
        if self._stoken:
            cookies["STOKEN"] = self._stoken

        headers = {
            "Referer": "https://tieba.baidu.com/",
            "Origin": "https://tieba.baidu.com",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
        }

        async with aiohttp.ClientSession(
            cookies=cookies,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=30),
        ) as session:
            # 1. 获取实时 tbs
            async with session.get("https://tieba.baidu.com/dc/common/tbs") as tbs_resp:
                tbs_data = await tbs_resp.json(content_type=None)
            tbs = str(tbs_data.get("tbs") or "").strip()
            if not tbs:
                raise RuntimeError("获取贴吧上传令牌 tbs 失败，请检查登录状态")

            # 2. 上传到百度贴吧图床
            upload_url = (
                f"https://uploadphotos.baidu.com/upload/pic"
                f"?tbs={tbs}&fid={fid}&save_yun_album=1&picWaterType=1039999"
            )
            form = aiohttp.FormData()
            form.add_field("file", image_bytes, filename=filename or "image.jpg", content_type=content_type or "image/jpeg")

            async with session.post(upload_url, data=form) as up_resp:
                raw_text = await up_resp.text()
            try:
                up_json = json.loads(raw_text)
            except Exception as exc:
                raise RuntimeError(f"图床返回异常数据：{raw_text[:120]}") from exc

            errno = _safe_int(up_json.get("errno"), -1)
            if errno != 0:
                raise RuntimeError(f"图片上传失败（errno={errno}）：{up_json.get('errmsg') or '未知错误'}")

            info = up_json.get("info") if isinstance(up_json.get("info"), dict) else {}
            pic_id_encode = str(info.get("pic_id_encode") or info.get("pic_id") or "").strip()
            pic_water = str(info.get("pic_water") or info.get("pic_url") or info.get("fullpic_url") or "").strip()
            width = _safe_int(info.get("fullpic_width") or info.get("width"), 0)
            height = _safe_int(info.get("fullpic_height") or info.get("height"), 0)

            img_url = ""
            if pic_id_encode:
                img_url = f"https://imgsa.baidu.com/forum/pic/item/{pic_id_encode}.jpg"
            elif pic_water:
                img_url = normalize_image_url(pic_water)

            if not img_url:
                raise RuntimeError("图片上传成功但未返回有效图片地址")

            return {
                "url": img_url,
                "pic_water": normalize_image_url(pic_water) or img_url,
                "pic_id": pic_id_encode,
                "width": width,
                "height": height,
            }

    async def send_image_message(
        self,
        room_id: int,
        fid: int,
        image_bytes: bytes,
        filename: str = "image.jpg",
        content_type: str = "image/jpeg",
    ) -> dict[str, Any]:
        """上传图片到百度贴吧图床，并通过 BLCP 协议向吧频发送图片消息。"""
        client = self._require_client()

        # 1. 上传图片获取百度图床 URL
        uploaded = await self.upload_image_to_tieba(
            image_bytes=image_bytes,
            filename=filename,
            content_type=content_type,
            fid=fid,
        )
        img_url = uploaded["url"]
        width = uploaded["width"] or 800
        height = uploaded["height"] or 600

        # 2. 确保 BLCP 与账号基础信息初始化
        if not client.account.user.user_id:
            await client.get_self_info(ReqUInfo.BASIC | ReqUInfo.NICK_NAME_NEW)
        if not client.account.user.nick_name_new:
            await client.get_self_info(ReqUInfo.NICK_NAME_NEW)
        if getattr(client._blcp_core.status, "name", "") != "LOGGED_IN":
            await client.join_chatroom(room_id)
            self._joined_rooms.add(room_id)
            self._blcp_connected = True
        elif room_id not in self._joined_rooms:
            try:
                await client.join_chatroom(room_id)
                self._joined_rooms.add(room_id)
            except Exception:
                pass

        # 获取本吧等级
        level = 1
        try:
            uinfo = await client.get_user_forum_info(fid, client.account.user.user_id)
            if not _get_err(uinfo) and getattr(uinfo, "level", 0):
                level = int(uinfo.level)
        except Exception:
            pass

        # 3. 复用官方 BLCP 请求构造器，并将 content_type 设为 "1"（图片消息）
        req_data = construct_chatroom_msg_data(
            client._blcp_core,
            chatroom_id=room_id,
            text="",
            fid=fid,
            level=level,
            atdata=None,
            robot=-1,
        )
        outer_content = json.loads(req_data["content"])
        inner_text = json.loads(outer_content["text"])
        inner_text["content_type"] = "1"
        inner_text["src"] = img_url
        inner_text["content_body"] = pack_json(
            {
                "origin_src": img_url,
                "big_cdn_src": img_url,
                "cdn_src": uploaded["pic_water"],
                "pic_url": img_url,
                "src": img_url,
                "url": img_url,
                "width": width,
                "height": height,
                "bsize": f"{width},{height}",
                "pic_id": uploaded["pic_id"],
            },
            ensure_ascii=False,
        )
        outer_content["text"] = pack_json(inner_text, ensure_ascii=False)
        req_data["content"] = pack_json(outer_content, ensure_ascii=False)

        res = await send_chatroom_blcp_request(client._blcp_core, req_data)
        if _get_err(res):
            raise RuntimeError(f"发送图片失败：{_get_err(res)}")

        await asyncio.sleep(0.35)
        await self._sync_room_messages(room_id, push_new=True)
        return {"ok": True, "image": uploaded}

    async def withdraw_message(self, fid: int, room_id: int, msg_id: int) -> dict[str, Any]:
        client = self._require_client()
        raw_msg = self._raw_msg_cache.get(room_id, {}).get(msg_id)
        if raw_msg is None:
            raise RuntimeError("未在缓存中找到该消息，请刷新后重试")
        # 补齐顶层 portrait，兼容 aiotieba withdraw_chatroom_msg 内部读取
        if not raw_msg.content.get("portrait"):
            env = _parse_msg_envelope(raw_msg.content or {})
            if env["portrait"]:
                raw_msg.content["portrait"] = env["portrait"]
        res = await client.withdraw_chatroom_msg(fid, room_id, raw_msg)
        if _get_err(res):
            raise RuntimeError(f"撤回失败：{_get_err(res)}")
        await self._emit(
            {"type": "message_withdrawn", "room_id": room_id, "msg_id": msg_id}
        )
        return {"ok": True}

    async def withdraw_batch(self, fid: int, room_id: int, msg_ids: list[int]) -> dict[str, Any]:
        """管理员批量撤回指定消息（带限流保护间隔）。"""
        client = self._require_client()
        raw_map = self._raw_msg_cache.get(room_id, {})
        success = 0
        failed = 0
        errors: list[str] = []

        for idx, mid in enumerate(msg_ids):
            raw_msg = raw_map.get(int(mid))
            if raw_msg is None:
                failed += 1
                errors.append(f"#{mid}: 不在当前会话缓存中")
                continue
            try:
                if not raw_msg.content.get("portrait"):
                    env = _parse_msg_envelope(raw_msg.content or {})
                    if env["portrait"]:
                        raw_msg.content["portrait"] = env["portrait"]
                res = await client.withdraw_chatroom_msg(fid, room_id, raw_msg)
                if _get_err(res):
                    failed += 1
                    errors.append(f"#{mid}: {_get_err(res)}")
                else:
                    success += 1
                    await self._emit({"type": "message_withdrawn", "room_id": room_id, "msg_id": int(mid)})
            except Exception as exc:
                failed += 1
                errors.append(f"#{mid}: {exc}")
            if idx < len(msg_ids) - 1:
                await asyncio.sleep(0.35)

        return {
            "total": len(msg_ids),
            "success": success,
            "failed": failed,
            "errors": errors[:5],
        }

    # ---------- 禁言与封禁管理 ----------

    async def get_blocks(self, room_id: int, pn: int = 1, rn: int = 20) -> dict[str, Any]:
        client = self._require_client()
        res = await client.get_chatroom_blocks(room_id, pn=pn, rn=rn)
        if _get_err(res):
            raise RuntimeError(f"获取禁言列表失败：{_get_err(res)}")

        items = [
            {
                "user_name": b.user_name,
                "nick_name": b.nick_name_new or b.user_name,
                "portrait": b.portrait,
                "avatar_url": portrait_to_url(b.portrait),
                "approx_end_dt": b.approx_end_dt.strftime("%Y-%m-%d %H:%M"),
            }
            for b in res.objs
        ]
        return {
            "items": items,
            "total": res.page.total_count,
            "current_page": res.page.current_page,
            "has_more": res.has_more,
        }

    async def block_user(
        self,
        fid: int,
        room_id: int,
        user_id: int,
        duration_key: str = "1d",
    ) -> dict[str, Any]:
        """频道内禁言（仅限制在当前吧频内发言，不影响贴吧发帖）。"""
        client = self._require_client()
        mapped_key = "30d" if duration_key == "long" else duration_key
        duration = BLOCK_DURATION_MAP.get(mapped_key, ChatroomBlockDuration.DAY_1)
        res = await client.block_chatroom_user(fid, room_id, user_id, duration=duration)
        if _get_err(res):
            raise RuntimeError(f"频道内禁言失败：{_get_err(res)}")
        return {"ok": True}

    async def forum_block_user(
        self,
        fid: int,
        user_id: int,
        day: int = 1,
        reason: str = "",
    ) -> dict[str, Any]:
        """贴吧封禁（限制在该贴吧内发帖与回帖，支持 1 / 3 / 10 天，需吧务权限）。"""
        client = self._require_client()
        if not fid or not user_id:
            raise ValueError("缺少贴吧 fid 或用户 user_id")
        valid_day = 10 if day >= 10 else (3 if day >= 3 else 1)
        res = await client.block(fid, user_id, day=valid_day, reason=reason.strip() or "违反吧规")
        if _get_err(res):
            raise RuntimeError(f"贴吧封禁失败：{_get_err(res)}")
        return {"ok": True, "day": valid_day}

    async def unblock_user(self, fid: int, room_id: int, user_id: int = 0, portrait: str = "") -> dict[str, Any]:
        client = self._require_client()
        target_uid = user_id
        if not target_uid and portrait:
            u = await client.get_user_info(portrait, ReqUInfo.USER_ID)
            if _get_err(u) or not u.user_id:
                raise RuntimeError(f"无法解析目标用户 ID：{_get_err(u)}")
            target_uid = u.user_id
        if not target_uid:
            raise ValueError("缺少目标用户标识")

        res = await client.unblock_chatroom_user(fid, room_id, target_uid)
        if _get_err(res):
            raise RuntimeError(f"解禁失败：{_get_err(res)}")
        return {"ok": True}
