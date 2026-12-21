"""基于 aiohttp.web 的本地 HTTP + WebSocket 服务层。"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import webbrowser
from typing import Any, Callable
from urllib.parse import urlparse

import aiohttp
from aiohttp import web

from .config import ConfigStore, get_resource_path
from .tieba_service import TiebaChannelService

logger = logging.getLogger("tieba_channel.server")

ALLOWED_IMAGE_DOMAINS = (
    "bdstatic.com",
    "baidu.com",
    "tiebapic.com",
    "bdimg.com",
    "bcebos.com",
    "baidubce.com",
    "baidu-img.cn",
    "hiphotos.baidu.com",
)


def _json_ok(data: Any = None) -> web.Response:
    return web.json_response({"ok": True, "data": data})


def _json_err(message: str, status: int = 400) -> web.Response:
    return web.json_response({"ok": False, "error": message}, status=status)


class ChannelWebServer:
    def __init__(
        self,
        config: ConfigStore,
        service: TiebaChannelService,
        native_login_launcher: Callable[[bool, bool], None] | None = None,
    ) -> None:
        self.config = config
        self.service = service
        self._native_login_launcher = native_login_launcher
        self._ws_clients: set[web.WebSocketResponse] = set()
        self._img_session: aiohttp.ClientSession | None = None
        self._auto_logging_in: bool = False
        self._auto_login_task: asyncio.Task[None] | None = None
        self._loop_block_task: asyncio.Task[None] | None = None
        self.service.on_event(self.broadcast)

    async def broadcast(self, event: dict[str, Any]) -> None:
        if not self._ws_clients:
            return
        payload = json.dumps(event, ensure_ascii=False)
        dead: list[web.WebSocketResponse] = []
        for ws in list(self._ws_clients):
            try:
                await ws.send_str(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._ws_clients.discard(ws)

    def build_app(self) -> web.Application:
        app = web.Application(client_max_size=15 * 1024 * 1024)
        app.on_startup.append(self._on_startup)
        app.on_cleanup.append(self._on_cleanup)

        web_dir = get_resource_path("web")

        # 页面与静态资源
        app.router.add_get("/", self._handle_index)
        app.router.add_static("/static", web_dir, show_index=False)
        app.router.add_get("/ws", self._handle_ws)

        # 状态与认证
        app.router.add_get("/api/status", self._handle_status)
        app.router.add_post("/api/auth/login", self._handle_login)
        app.router.add_post("/api/auth/baidu_login", self._handle_baidu_login)
        app.router.add_post("/api/auth/logout", self._handle_logout)
        app.router.add_post("/api/settings", self._handle_settings)

        # 贴吧与吧频
        app.router.add_get("/api/forums/follow", self._handle_follow_forums)
        app.router.add_get("/api/forums/search", self._handle_search_forum)
        app.router.add_post("/api/forums/pin", self._handle_pin_forum)
        app.router.add_delete("/api/forums/pin/{fid}", self._handle_unpin_forum)
        app.router.add_get("/api/forums/{fid}/rooms", self._handle_room_list)

        # 房间交互
        app.router.add_post("/api/rooms/{room_id}/enter", self._handle_enter_room)
        app.router.add_get("/api/rooms/{room_id}/messages", self._handle_get_messages)
        app.router.add_get("/api/rooms/{room_id}/messages/older", self._handle_get_older_messages)
        app.router.add_get("/api/rooms/{room_id}/messages/{msg_id}/raw", self._handle_get_raw_message)
        app.router.add_post("/api/rooms/{room_id}/send", self._handle_send_message)
        app.router.add_post("/api/rooms/{room_id}/send_image", self._handle_send_image)
        app.router.add_post("/api/rooms/{room_id}/send_image_url", self._handle_send_image_url)
        app.router.add_post("/api/rooms/{room_id}/withdraw", self._handle_withdraw)
        app.router.add_post("/api/rooms/{room_id}/withdraw_batch", self._handle_withdraw_batch)

        # 表情收藏夹
        app.router.add_get("/api/stickers", self._handle_get_stickers)
        app.router.add_post("/api/stickers", self._handle_add_sticker)
        app.router.add_delete("/api/stickers/{sticker_id}", self._handle_delete_sticker)
        app.router.add_get("/api/rooms/{room_id}/blocks", self._handle_get_blocks)
        app.router.add_post("/api/rooms/{room_id}/block", self._handle_block_user)
        app.router.add_post("/api/rooms/{room_id}/unblock", self._handle_unblock_user)

        # 贴吧封禁与 10 天循环贴吧封禁
        app.router.add_post("/api/forums/{fid}/block", self._handle_forum_block)
        app.router.add_get("/api/forums/{fid}/loop_blocks", self._handle_get_loop_blocks)
        app.router.add_post("/api/forums/{fid}/loop_blocks", self._handle_add_loop_block)
        app.router.add_post("/api/forums/{fid}/loop_blocks/{task_id}/run", self._handle_run_loop_block_now)
        app.router.add_delete("/api/forums/loop_blocks/{task_id}", self._handle_delete_loop_block)

        # 图片防盗链代理与外链打开
        app.router.add_get("/api/proxy/image", self._handle_image_proxy)
        app.router.add_post("/api/open_url", self._handle_open_url)
        return app

    async def _on_startup(self, app: web.Application) -> None:
        self._img_session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=15),
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                ),
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            },
        )
        # 应用持久化的轮询设置
        self.service.set_poll_options(
            auto_poll=self.config.get("auto_poll", True),
            poll_interval=self.config.get("poll_interval", 3.5),
        )
        # 启动 10 天循环贴吧封禁后台守护协程
        self._loop_block_task = asyncio.create_task(self._loop_block_scheduler(), name="loop-forum-blocker")

        # 如果已保存 BDUSS，尝试后台自动登录（带重试）
        saved_bduss = self.config.get("bduss", "")
        saved_stoken = self.config.get("stoken", "")
        if saved_bduss:
            self._auto_logging_in = True
            self._auto_login_task = asyncio.create_task(self._try_auto_login(saved_bduss, saved_stoken))

    async def _loop_block_scheduler(self) -> None:
        """每 10 分钟检查一次 10 天循环贴吧封禁列表，到期（9天23小时）自动无缝续封。"""
        RENEW_INTERVAL = 10 * 86400 - 3600  # 提前 1 小时续封，避免空窗
        while True:
            try:
                await asyncio.sleep(30)
                if not self.service.is_logged_in:
                    continue
                now = int(time.time())
                tasks = self.config.get_loop_forum_blocks()
                for item in tasks:
                    next_ts = int(item.get("next_block_time") or 0)
                    if next_ts <= now:
                        fid = int(item["fid"])
                        uid = int(item["user_id"])
                        reason = str(item.get("reason") or "循环封禁")
                        try:
                            await self.service.forum_block_user(fid, uid, day=10, reason=reason)
                            item["last_block_time"] = now
                            item["next_block_time"] = now + RENEW_INTERVAL
                            item["last_error"] = ""
                            item["run_count"] = int(item.get("run_count") or 0) + 1
                            self.config.upsert_loop_forum_block(item)
                            logger.info("Auto-renewed 10d forum block for uid=%s in fid=%s", uid, fid)
                        except Exception as exc:
                            item["last_error"] = str(exc)
                            # 失败后 30 分钟后重试，不死循环刷请求
                            item["next_block_time"] = now + 1800
                            self.config.upsert_loop_forum_block(item)
                            logger.warning("Auto-renew 10d forum block failed uid=%s: %s", uid, exc)
                        await asyncio.sleep(1.0)
                await asyncio.sleep(570)  # 合计约 10 分钟巡检一次
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.debug("Loop block scheduler error: %s", exc)
                await asyncio.sleep(60)

    async def _try_auto_login(self, bduss: str, stoken: str) -> None:
        self._auto_logging_in = True
        try:
            for attempt in range(3):
                try:
                    await self.service.login(bduss, stoken)
                    self._auto_logging_in = False
                    await self.broadcast({"type": "status", "data": self._build_status_payload()})
                    return
                except Exception as exc:
                    logger.warning("Auto login attempt %d failed: %s", attempt + 1, exc)
                    if attempt < 2:
                        await asyncio.sleep(1.5 * (attempt + 1))
        finally:
            self._auto_logging_in = False
            await self.broadcast({"type": "status", "data": self._build_status_payload()})

    async def _on_cleanup(self, app: web.Application) -> None:
        if self._loop_block_task and not self._loop_block_task.done():
            self._loop_block_task.cancel()
            try:
                await self._loop_block_task
            except asyncio.CancelledError:
                pass
        for ws in list(self._ws_clients):
            await ws.close()
        self._ws_clients.clear()
        await self.service.close()
        if self._img_session:
            await self._img_session.close()
            self._img_session = None

    # ---------- Handlers ----------

    async def _handle_index(self, request: web.Request) -> web.StreamResponse:
        index_path = get_resource_path("web/index.html")
        return web.FileResponse(index_path)

    async def _handle_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=25.0)
        await ws.prepare(request)
        self._ws_clients.add(ws)
        try:
            await ws.send_str(
                json.dumps({"type": "status", "data": self.service.get_status()}, ensure_ascii=False)
            )
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    if msg.data == "ping":
                        await ws.send_str("pong")
                elif msg.type == aiohttp.WSMsgType.ERROR:
                    break
        finally:
            self._ws_clients.discard(ws)
        return ws

    def _build_status_payload(self) -> dict[str, Any]:
        status = self.service.get_status()
        status["auto_logging_in"] = self._auto_logging_in
        status["supports_native_login"] = self._native_login_launcher is not None
        status["config"] = {
            "theme": self.config.get("theme", "dark"),
            "pinned_forums": self.config.get("pinned_forums", []),
            "recent_rooms": self.config.get("recent_rooms", []),
            "favorite_stickers": self.config.get_favorite_stickers(),
            "has_saved_bduss": bool(self.config.get("bduss")),
            "auto_poll": self.config.get("auto_poll", True),
            "poll_interval": self.config.get("poll_interval", 3.5),
        }
        return status

    async def _handle_status(self, request: web.Request) -> web.Response:
        return _json_ok(self._build_status_payload())

    async def _handle_baidu_login(self, request: web.Request) -> web.Response:
        if self._native_login_launcher is None:
            return _json_err("当前为浏览器模式，请使用手动 Cookie 方式登录，或直接运行桌面客户端", status=400)
        try:
            body = await request.json() if request.can_read_body else {}
            remember = bool(body.get("remember", True))
            clear_cookies = bool(body.get("clear_cookies", False))
            self._native_login_launcher(remember, clear_cookies)
            return _json_ok({"started": True})
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def complete_native_login(self, bduss: str, stoken: str, remember: bool = True) -> None:
        """由内置百度登录窗口自动提取 Cookie 后调用，完成登录并通知前端。"""
        try:
            user_info = await self.service.login(bduss, stoken)
            if remember:
                self.config.update(bduss=bduss, stoken=stoken)
            else:
                self.config.update(bduss="", stoken="")
            await self.broadcast({"type": "status", "data": self.service.get_status()})
            await self.broadcast({"type": "baidu_login_result", "ok": True, "user": user_info})
        except Exception as exc:
            await self.broadcast({"type": "baidu_login_result", "ok": False, "error": str(exc)})

    async def notify_native_login_cancelled(self) -> None:
        await self.broadcast({"type": "baidu_login_result", "ok": False, "cancelled": True})

    async def _handle_login(self, request: web.Request) -> web.Response:
        try:
            body = await request.json()
            bduss = str(body.get("bduss") or "").strip()
            stoken = str(body.get("stoken") or "").strip()
            remember = bool(body.get("remember", True))
            if not bduss:
                return _json_err("请输入 BDUSS")

            user_info = await self.service.login(bduss, stoken)
            if remember:
                self.config.update(bduss=bduss, stoken=stoken)
            else:
                self.config.update(bduss="", stoken="")
            await self.broadcast({"type": "status", "data": self.service.get_status()})
            return _json_ok({"user": user_info})
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_logout(self, request: web.Request) -> web.Response:
        try:
            clear_saved = True
            if request.can_read_body:
                try:
                    body = await request.json()
                    clear_saved = bool(body.get("clear_saved", True))
                except Exception:
                    pass
            await self.service.logout()
            if clear_saved:
                self.config.update(bduss="", stoken="")
            return _json_ok()
        except Exception as exc:
            return _json_err(str(exc), status=500)

    async def _handle_settings(self, request: web.Request) -> web.Response:
        try:
            body = await request.json()
            updates: dict[str, Any] = {}
            if "theme" in body and body["theme"] in ("dark", "light"):
                updates["theme"] = body["theme"]
            if "auto_poll" in body:
                updates["auto_poll"] = bool(body["auto_poll"])
            if "poll_interval" in body:
                updates["poll_interval"] = max(1.5, min(30.0, float(body["poll_interval"])))

            if updates:
                self.config.update(**updates)
                self.service.set_poll_options(
                    auto_poll=updates.get("auto_poll"),
                    poll_interval=updates.get("poll_interval"),
                )
            return _json_ok(updates)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_follow_forums(self, request: web.Request) -> web.Response:
        # 如果启动时正在自动登录，最多等待 6 秒让自动登录完成，避免竞态导致“尚未登录”报错
        if not self.service.is_logged_in and self._auto_login_task and not self._auto_login_task.done():
            try:
                await asyncio.wait_for(asyncio.shield(self._auto_login_task), timeout=6.0)
            except Exception:
                pass
        try:
            forums = await self.service.get_follow_forums()
            if forums:
                self.config.update(cached_follow_forums=forums)
            return _json_ok(forums)
        except Exception as exc:
            cached = self.config.get("cached_follow_forums", [])
            if cached and self.service.is_logged_in:
                return _json_ok(cached)
            return _json_err(str(exc), status=400)

    async def _handle_search_forum(self, request: web.Request) -> web.Response:
        fname = request.query.get("fname", "").strip()
        if not fname:
            return _json_err("请输入贴吧名称")
        try:
            forum = await self.service.resolve_forum(fname)
            return _json_ok(forum)
        except Exception as exc:
            return _json_err(str(exc), status=404)

    async def _handle_pin_forum(self, request: web.Request) -> web.Response:
        try:
            body = await request.json()
            fid = int(body["fid"])
            fname = str(body["fname"]).strip()
            pinned = self.config.add_pinned_forum(fid, fname)
            return _json_ok(pinned)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_unpin_forum(self, request: web.Request) -> web.Response:
        try:
            fid = int(request.match_info["fid"])
            pinned = self.config.remove_pinned_forum(fid)
            return _json_ok(pinned)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_room_list(self, request: web.Request) -> web.Response:
        try:
            fid = int(request.match_info["fid"])
            fname = request.query.get("fname", "")
            rooms = await self.service.get_room_list(fid, fname)
            return _json_ok(rooms)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_enter_room(self, request: web.Request) -> web.Response:
        try:
            room_id = int(request.match_info["room_id"])
            body = await request.json() if request.can_read_body else {}
            fid = int(body.get("fid") or 0)
            result = await self.service.enter_room(room_id, fid=fid)
            detail = result["detail"]
            self.config.add_recent_room(
                {
                    "room_id": detail["room_id"],
                    "fid": detail["fid"],
                    "fname": detail["fname"],
                    "name": detail["name"],
                    "avatar": detail["avatar"],
                }
            )
            return _json_ok(result)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_get_messages(self, request: web.Request) -> web.Response:
        try:
            room_id = int(request.match_info["room_id"])
            msgs = await self.service.get_messages(room_id)
            return _json_ok(msgs)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_get_older_messages(self, request: web.Request) -> web.Response:
        try:
            room_id = int(request.match_info["room_id"])
            before_msg_id = int(request.query.get("before_msg_id", "0"))
            count = int(request.query.get("count", "60"))
            result = await self.service.load_older_messages(room_id, before_msg_id, count=count)
            return _json_ok(result)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_get_raw_message(self, request: web.Request) -> web.Response:
        try:
            room_id = int(request.match_info["room_id"])
            msg_id = int(request.match_info["msg_id"])
            data = self.service.get_raw_message_debug(room_id, msg_id)
            return _json_ok(data)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_send_message(self, request: web.Request) -> web.Response:
        try:
            room_id = int(request.match_info["room_id"])
            body = await request.json()
            fid = int(body.get("fid") or self.service.get_status().get("active_fid") or 0)
            text = str(body.get("text") or "")
            at_user_ids = [int(uid) for uid in (body.get("at_user_ids") or []) if int(uid) > 0]
            robot = int(body.get("robot") if body.get("robot") is not None else -1)
            reply_to_msg_id = int(body.get("reply_to_msg_id") or 0)
            result = await self.service.send_message(
                room_id=room_id,
                fid=fid,
                text=text,
                at_user_ids=at_user_ids,
                robot=robot,
                reply_to_msg_id=reply_to_msg_id,
            )
            return _json_ok(result)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_send_image(self, request: web.Request) -> web.Response:
        try:
            room_id = int(request.match_info["room_id"])
            reader = await request.multipart()
            image_bytes = b""
            filename = "image.jpg"
            content_type = "image/jpeg"
            fid = int(self.service.get_status().get("active_fid") or 0)

            while True:
                part = await reader.next()
                if part is None:
                    break
                if part.name == "fid":
                    val = (await part.text()).strip()
                    if val.isdigit():
                        fid = int(val)
                elif part.name == "file":
                    filename = part.filename or "image.jpg"
                    content_type = part.headers.get("Content-Type", "image/jpeg")
                    image_bytes = await part.read(decode=False)

            if not image_bytes:
                return _json_err("请选择要发送的图片文件")

            result = await self.service.send_image_message(
                room_id=room_id,
                fid=fid,
                image_bytes=image_bytes,
                filename=filename,
                content_type=content_type,
            )
            return _json_ok(result)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_send_image_url(self, request: web.Request) -> web.Response:
        """根据收藏的表情图片 URL 拉取图片字节并发送到当前吧频。"""
        try:
            room_id = int(request.match_info["room_id"])
            body = await request.json()
            url = str(body.get("url") or "").strip()
            fid = int(body.get("fid") or self.service.get_status().get("active_fid") or 0)
            if not url:
                return _json_err("缺少图片地址")
            if url.startswith("//"):
                url = "https:" + url

            data, content_type = await self._download_proxied_image_bytes(url)
            if not data:
                return _json_err("拉取收藏图片失败，请稍后重试")

            ext = "gif" if "gif" in content_type else ("png" if "png" in content_type else ("webp" if "webp" in content_type else "jpg"))
            result = await self.service.send_image_message(
                room_id=room_id,
                fid=fid,
                image_bytes=data,
                filename=f"sticker.{ext}",
                content_type=content_type,
            )
            return _json_ok(result)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_get_stickers(self, request: web.Request) -> web.Response:
        return _json_ok(self.config.get_favorite_stickers())

    async def _handle_add_sticker(self, request: web.Request) -> web.Response:
        try:
            body = await request.json()
            url = str(body.get("url") or "").strip()
            name = str(body.get("name") or "").strip()
            if not url:
                return _json_err("图片地址不能为空")
            stickers = self.config.add_favorite_sticker(url, name)
            return _json_ok(stickers)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_delete_sticker(self, request: web.Request) -> web.Response:
        try:
            sid = request.match_info["sticker_id"]
            stickers = self.config.remove_favorite_sticker(sid)
            return _json_ok(stickers)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_withdraw(self, request: web.Request) -> web.Response:
        try:
            room_id = int(request.match_info["room_id"])
            body = await request.json()
            fid = int(body.get("fid") or self.service.get_status().get("active_fid") or 0)
            msg_id = int(body["msg_id"])
            result = await self.service.withdraw_message(fid, room_id, msg_id)
            return _json_ok(result)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_withdraw_batch(self, request: web.Request) -> web.Response:
        try:
            room_id = int(request.match_info["room_id"])
            body = await request.json()
            fid = int(body.get("fid") or self.service.get_status().get("active_fid") or 0)
            msg_ids = [int(x) for x in (body.get("msg_ids") or []) if int(x) > 0]
            if not msg_ids:
                return _json_err("请选择要撤回的消息")
            result = await self.service.withdraw_batch(fid, room_id, msg_ids[:50])
            return _json_ok(result)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_get_blocks(self, request: web.Request) -> web.Response:
        try:
            room_id = int(request.match_info["room_id"])
            pn = int(request.query.get("pn", "1"))
            rn = int(request.query.get("rn", "20"))
            result = await self.service.get_blocks(room_id, pn=pn, rn=rn)
            return _json_ok(result)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_block_user(self, request: web.Request) -> web.Response:
        """频道内禁言（仅限制在吧频发言）。"""
        try:
            room_id = int(request.match_info["room_id"])
            body = await request.json()
            fid = int(body.get("fid") or self.service.get_status().get("active_fid") or 0)
            user_id = int(body["user_id"])
            duration = str(body.get("duration") or "1d")
            result = await self.service.block_user(fid, room_id, user_id, duration)
            return _json_ok(result)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_forum_block(self, request: web.Request) -> web.Response:
        """贴吧单次封禁（1 / 3 / 10 天，限制在吧内发帖回帖）。"""
        try:
            fid = int(request.match_info["fid"])
            body = await request.json()
            user_id = int(body["user_id"])
            day = int(body.get("day") or 1)
            reason = str(body.get("reason") or "")
            result = await self.service.forum_block_user(fid, user_id, day=day, reason=reason)
            return _json_ok(result)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_get_loop_blocks(self, request: web.Request) -> web.Response:
        try:
            fid = int(request.match_info["fid"])
            return _json_ok(self.config.get_loop_forum_blocks(fid))
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_add_loop_block(self, request: web.Request) -> web.Response:
        """添加 10 天循环贴吧封禁任务，并立即执行首次 10 天封禁。"""
        try:
            fid = int(request.match_info["fid"])
            body = await request.json()
            user_id = int(body["user_id"])
            nick_name = str(body.get("nick_name") or f"吧友 {user_id}").strip()
            fname = str(body.get("fname") or "").strip()
            reason = str(body.get("reason") or "违反吧规（10天循环封禁）").strip()

            # 立刻执行首次 10 天贴吧封禁
            await self.service.forum_block_user(fid, user_id, day=10, reason=reason)
            now = int(time.time())
            entry = {
                "fid": fid,
                "fname": fname,
                "user_id": user_id,
                "nick_name": nick_name,
                "reason": reason,
                "day": 10,
                "last_block_time": now,
                "next_block_time": now + (10 * 86400 - 3600),
                "run_count": 1,
                "last_error": "",
            }
            self.config.upsert_loop_forum_block(entry)
            return _json_ok(self.config.get_loop_forum_blocks(fid))
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_run_loop_block_now(self, request: web.Request) -> web.Response:
        """手动立即续封一次 10 天。"""
        try:
            fid = int(request.match_info["fid"])
            task_id = request.match_info["task_id"]
            tasks = self.config.get_loop_forum_blocks(fid)
            target = next((x for x in tasks if x.get("id") == task_id), None)
            if not target:
                return _json_err("未找到该循环封禁任务", status=404)
            await self.service.forum_block_user(
                int(target["fid"]), int(target["user_id"]), day=10, reason=str(target.get("reason") or "")
            )
            now = int(time.time())
            target["last_block_time"] = now
            target["next_block_time"] = now + (10 * 86400 - 3600)
            target["run_count"] = int(target.get("run_count") or 0) + 1
            target["last_error"] = ""
            self.config.upsert_loop_forum_block(target)
            return _json_ok(self.config.get_loop_forum_blocks(fid))
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_delete_loop_block(self, request: web.Request) -> web.Response:
        try:
            task_id = request.match_info["task_id"]
            self.config.remove_loop_forum_block(task_id)
            return _json_ok({"removed": task_id})
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _handle_unblock_user(self, request: web.Request) -> web.Response:
        try:
            room_id = int(request.match_info["room_id"])
            body = await request.json()
            fid = int(body.get("fid") or self.service.get_status().get("active_fid") or 0)
            user_id = int(body.get("user_id") or 0)
            portrait = str(body.get("portrait") or "")
            result = await self.service.unblock_user(fid, room_id, user_id=user_id, portrait=portrait)
            return _json_ok(result)
        except Exception as exc:
            return _json_err(str(exc), status=400)

    async def _download_proxied_image_bytes(self, url: str) -> tuple[bytes, str]:
        if url.startswith("//"):
            url = "https:" + url
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("http", "https") or not any(
            host == d or host.endswith("." + d) for d in ALLOWED_IMAGE_DOMAINS
        ):
            raise PermissionError("不支持的图片域名")

        if not self._img_session:
            raise RuntimeError("图片代理会话未就绪")

        header_variants = [
            {},
            {"Referer": "tieba.baidu.com"},
            {"Referer": "https://tieba.baidu.com/"},
        ]
        for extra_headers in header_variants:
            try:
                async with self._img_session.get(
                    url, headers=extra_headers, allow_redirects=True
                ) as resp:
                    if resp.status != 200:
                        continue
                    data = await resp.read()
                    content_type = resp.headers.get("Content-Type", "image/jpeg")
                    final_url = str(resp.url).lower()
                    if data and "image" in content_type.lower() and "anti" not in final_url:
                        return data, content_type
            except Exception:
                continue

        try:
            raw_bytes = await self.service.fetch_image_bytes(url)
            if raw_bytes:
                return raw_bytes, "image/jpeg"
        except Exception:
            pass
        return b"", "image/jpeg"

    async def _handle_image_proxy(self, request: web.Request) -> web.StreamResponse:
        url = request.query.get("url", "").strip()
        download = request.query.get("download", "") == "1"
        if not url:
            return web.Response(status=400)
        try:
            data, content_type = await self._download_proxied_image_bytes(url)
        except PermissionError:
            return web.Response(status=403)
        except RuntimeError:
            return web.Response(status=503)

        if not data:
            return web.Response(status=502)

        headers = {"Cache-Control": "public, max-age=3600"}
        if download:
            ext = "gif" if "gif" in content_type else ("png" if "png" in content_type else ("webp" if "webp" in content_type else "jpg"))
            headers["Content-Disposition"] = f'attachment; filename="tieba_image.{ext}"'

        return web.Response(
            body=data,
            content_type=content_type,
            headers=headers,
        )

    async def _handle_open_url(self, request: web.Request) -> web.Response:
        try:
            body = await request.json()
            url = str(body.get("url") or "").strip()
            parsed = urlparse(url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                return _json_err("无效的链接地址")
            webbrowser.open(url)
            return _json_ok({"opened": url})
        except Exception as exc:
            return _json_err(str(exc), status=400)
