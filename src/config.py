"""本地配置管理模块：持久化账号凭证、收藏贴吧与界面偏好设置。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any


def get_app_data_dir() -> Path:
    """获取跨打包环境稳定的用户数据目录，若系统目录不可写则回退到本地 data 目录。"""
    candidates: list[Path] = []
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home())
        candidates.append(Path(base) / "TiebaChannel")
    else:
        candidates.append(Path.home() / ".tieba_channel")

    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "data")
    else:
        candidates.append(Path(__file__).resolve().parent.parent / "data")

    for data_dir in candidates:
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
            probe = data_dir / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return data_dir
        except OSError:
            continue

    return candidates[-1]


def get_resource_path(relative_path: str) -> Path:
    """获取静态资源路径，兼容源码运行与 PyInstaller 单文件打包。"""
    if hasattr(sys, "_MEIPASS"):
        base_dir = Path(sys._MEIPASS)  # type: ignore[attr-defined]
    else:
        base_dir = Path(__file__).resolve().parent.parent
    return base_dir / relative_path


DEFAULT_CONFIG: dict[str, Any] = {
    "bduss": "",
    "stoken": "",
    "theme": "dark",
    "pinned_forums": [],
    "recent_rooms": [],
    "favorite_stickers": [],
    "cached_follow_forums": [],
    "loop_forum_blocks": [],
    "poll_interval": 3.5,
    "auto_poll": True,
}


class ConfigStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (get_app_data_dir() / "config.json")
        self._data: dict[str, Any] = dict(DEFAULT_CONFIG)
        self.load()

    def load(self) -> dict[str, Any]:
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._data = {**DEFAULT_CONFIG, **raw}
            except Exception:
                self._data = dict(DEFAULT_CONFIG)
        return self._data

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @property
    def data(self) -> dict[str, Any]:
        return self._data

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def update(self, **kwargs: Any) -> dict[str, Any]:
        self._data.update(kwargs)
        self.save()
        return self._data

    def add_pinned_forum(self, fid: int, fname: str) -> list[dict[str, Any]]:
        pinned: list[dict[str, Any]] = list(self._data.get("pinned_forums", []))
        pinned = [item for item in pinned if item.get("fid") != fid]
        pinned.insert(0, {"fid": fid, "fname": fname})
        self._data["pinned_forums"] = pinned[:30]
        self.save()
        return self._data["pinned_forums"]

    def remove_pinned_forum(self, fid: int) -> list[dict[str, Any]]:
        pinned: list[dict[str, Any]] = [
            item for item in self._data.get("pinned_forums", []) if item.get("fid") != fid
        ]
        self._data["pinned_forums"] = pinned
        self.save()
        return pinned

    def add_recent_room(self, room: dict[str, Any]) -> list[dict[str, Any]]:
        recent: list[dict[str, Any]] = list(self._data.get("recent_rooms", []))
        rid = room.get("room_id")
        recent = [item for item in recent if item.get("room_id") != rid]
        recent.insert(0, room)
        self._data["recent_rooms"] = recent[:15]
        self.save()
        return self._data["recent_rooms"]

    def get_favorite_stickers(self) -> list[dict[str, Any]]:
        return list(self._data.get("favorite_stickers", []))

    def add_favorite_sticker(self, url: str, name: str = "") -> list[dict[str, Any]]:
        import hashlib
        import time

        clean_url = url.strip()
        if not clean_url:
            return self.get_favorite_stickers()
        sid = hashlib.md5(clean_url.encode("utf-8")).hexdigest()[:12]
        stickers: list[dict[str, Any]] = [
            item for item in self._data.get("favorite_stickers", [])
            if item.get("id") != sid and item.get("url") != clean_url
        ]
        stickers.insert(
            0,
            {
                "id": sid,
                "url": clean_url,
                "name": name.strip() or "收藏表情",
                "created_at": int(time.time()),
            },
        )
        self._data["favorite_stickers"] = stickers[:200]
        self.save()
        return self._data["favorite_stickers"]

    def remove_favorite_sticker(self, sticker_id: str) -> list[dict[str, Any]]:
        stickers: list[dict[str, Any]] = [
            item for item in self._data.get("favorite_stickers", [])
            if item.get("id") != sticker_id
        ]
        self._data["favorite_stickers"] = stickers
        self.save()
        return stickers

    # ---------- 贴吧 10 天循环封禁任务 ----------

    def get_loop_forum_blocks(self, fid: int = 0) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = list(self._data.get("loop_forum_blocks", []))
        if fid:
            return [x for x in items if int(x.get("fid") or 0) == int(fid)]
        return items

    def upsert_loop_forum_block(self, entry: dict[str, Any]) -> list[dict[str, Any]]:
        fid = int(entry["fid"])
        uid = int(entry["user_id"])
        key = f"{fid}:{uid}"
        entry["id"] = key
        items: list[dict[str, Any]] = [
            x for x in self._data.get("loop_forum_blocks", []) if x.get("id") != key
        ]
        items.insert(0, entry)
        self._data["loop_forum_blocks"] = items
        self.save()
        return items

    def remove_loop_forum_block(self, task_id: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = [
            x for x in self._data.get("loop_forum_blocks", []) if x.get("id") != task_id
        ]
        self._data["loop_forum_blocks"] = items
        self.save()
        return items
