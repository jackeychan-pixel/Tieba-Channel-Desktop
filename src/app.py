"""贴吧吧频 Desktop 桌面应用主入口。"""
from __future__ import annotations

import argparse
import asyncio
import logging
import socket
import sys
import threading
import time
import webbrowser
from typing import Any, Callable

from aiohttp import web

from .config import ConfigStore
from .server import ChannelWebServer
from .tieba_service import TiebaChannelService

logger = logging.getLogger("tieba_channel.app")

BAIDU_LOGIN_URL = "https://passport.baidu.com/v2/?login&u=https%3A%2F%2Ftieba.baidu.com%2F"
TIEBA_HOME_URL = "https://tieba.baidu.com/"


def _find_free_port(host: str = "127.0.0.1") -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def _extract_baidu_cookies(raw_cookies: list[Any]) -> tuple[str, str]:
    """从 pywebview get_cookies() 返回的 SimpleCookie 列表中提取 BDUSS 和 STOKEN。"""
    bduss = ""
    stoken = ""
    for item in raw_cookies or []:
        try:
            for name, morsel in item.items():
                key = str(name).upper()
                val = str(getattr(morsel, "value", "") or "").strip()
                if not val:
                    continue
                if key == "BDUSS":
                    bduss = val
                elif key == "STOKEN":
                    stoken = val
        except Exception:
            continue
    return bduss, stoken


class BackgroundServerThread(threading.Thread):
    """在独立线程中运行 aiohttp asyncio 事件循环。"""

    def __init__(
        self,
        host: str,
        port: int,
        native_login_launcher: Callable[[bool, bool], None] | None = None,
    ) -> None:
        super().__init__(daemon=True, name="aiohttp-server")
        self.host = host
        self.port = port
        self._native_login_launcher = native_login_launcher
        self.ready = threading.Event()
        self.error: Exception | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event: asyncio.Event | None = None
        self.web_server: ChannelWebServer | None = None

    def run(self) -> None:
        if sys.platform == "win32":
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._serve())
        except Exception as exc:
            self.error = exc
            self.ready.set()
        finally:
            try:
                loop.close()
            except Exception:
                pass

    async def _serve(self) -> None:
        config = ConfigStore()
        service = TiebaChannelService()
        server = ChannelWebServer(
            config,
            service,
            native_login_launcher=self._native_login_launcher,
        )
        self.web_server = server
        app = server.build_app()

        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, self.host, self.port)
        await site.start()

        self._stop_event = asyncio.Event()
        self.ready.set()
        try:
            await self._stop_event.wait()
        finally:
            await runner.cleanup()

    def submit_native_login(self, bduss: str, stoken: str, remember: bool = True) -> None:
        if self._loop and self.web_server:
            asyncio.run_coroutine_threadsafe(
                self.web_server.complete_native_login(bduss, stoken, remember),
                self._loop,
            )

    def notify_native_login_cancelled(self) -> None:
        if self._loop and self.web_server:
            asyncio.run_coroutine_threadsafe(
                self.web_server.notify_native_login_cancelled(),
                self._loop,
            )

    def stop(self) -> None:
        if self._loop and self._stop_event:
            try:
                self._loop.call_soon_threadsafe(self._stop_event.set)
            except Exception:
                pass


class NativeBaiduLoginManager:
    """使用 pywebview 弹出内置百度官方登录窗口并自动捕获 BDUSS/STOKEN。"""

    def __init__(self, get_server_thread: Callable[[], BackgroundServerThread]) -> None:
        self._get_server_thread = get_server_thread
        self._lock = threading.Lock()
        self._login_window: Any = None
        self._completed = False
        self._closed = False

    def open_login(self, remember: bool = True, clear_cookies: bool = False) -> None:
        import webview

        with self._lock:
            if self._login_window is not None and not self._closed:
                try:
                    self._login_window.show()
                    return
                except Exception:
                    self._login_window = None

            self._completed = False
            self._closed = False
            win = webview.create_window(
                title="百度账号登录 - 贴吧吧频",
                url=BAIDU_LOGIN_URL,
                width=500,
                height=650,
                min_size=(420, 520),
                background_color="#ffffff",
            )
            self._login_window = win

        def _on_closed() -> None:
            with self._lock:
                self._closed = True
                self._login_window = None
                was_completed = self._completed
            if not was_completed:
                self._get_server_thread().notify_native_login_cancelled()

        win.events.closed += _on_closed

        watcher = threading.Thread(
            target=self._watch_cookies,
            args=(win, remember, clear_cookies),
            daemon=True,
            name="baidu-login-watcher",
        )
        watcher.start()

    def _watch_cookies(self, win: Any, remember: bool, clear_cookies: bool) -> None:
        # 等待窗口加载就绪
        time.sleep(1.2)
        if clear_cookies:
            try:
                win.clear_cookies()
                win.load_url(BAIDU_LOGIN_URL)
                time.sleep(1.2)
            except Exception as exc:
                logger.debug("Clear login window cookies failed: %s", exc)

        navigated_tieba = False
        bduss_found_at: float | None = None
        last_bduss = ""
        last_stoken = ""

        while not self._closed:
            try:
                raw_cookies = win.get_cookies()
                bduss, stoken = _extract_baidu_cookies(raw_cookies)
                if bduss:
                    last_bduss = bduss
                    if stoken:
                        last_stoken = stoken

                    if bduss_found_at is None:
                        bduss_found_at = time.monotonic()

                    # 如果拿到了 BDUSS 和 STOKEN，或者已跳转到 tieba.baidu.com 等待超过 3.5 秒，立即完成登录
                    if last_stoken or (navigated_tieba and time.monotonic() - bduss_found_at >= 3.5):
                        with self._lock:
                            self._completed = True
                        self._get_server_thread().submit_native_login(
                            last_bduss, last_stoken, remember
                        )
                        try:
                            win.destroy()
                        except Exception:
                            pass
                        return

                    # 刚拿到 BDUSS 但还没有 STOKEN，引导跳转到贴吧首页以获取 tieba 专属 STOKEN
                    if not navigated_tieba:
                        current_url = ""
                        try:
                            current_url = str(win.get_current_url() or "")
                        except Exception:
                            pass
                        if "tieba.baidu.com" not in current_url:
                            try:
                                win.load_url(TIEBA_HOME_URL)
                            except Exception:
                                pass
                        navigated_tieba = True
            except Exception as exc:
                logger.debug("Polling login cookies: %s", exc)

            time.sleep(0.8)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="百度贴吧吧频电脑客户端")
    parser.add_argument("--web", action="store_true", help="使用默认浏览器打开而非桌面窗口")
    parser.add_argument("--port", type=int, default=0, help="指定本地服务端口（默认自动分配）")
    parser.add_argument("--debug", action="store_true", help="启用调试日志")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    host = "127.0.0.1"
    port = args.port or _find_free_port(host)
    url = f"http://{host}:{port}"

    server_thread_holder: list[BackgroundServerThread] = []
    login_manager: NativeBaiduLoginManager | None = None

    if not args.web:
        login_manager = NativeBaiduLoginManager(lambda: server_thread_holder[0])

    server_thread = BackgroundServerThread(
        host,
        port,
        native_login_launcher=login_manager.open_login if login_manager else None,
    )
    server_thread_holder.append(server_thread)
    server_thread.start()
    if not server_thread.ready.wait(timeout=10):
        print("启动本地服务超时", file=sys.stderr)
        return 1
    if server_thread.error:
        print(f"启动本地服务失败：{server_thread.error}", file=sys.stderr)
        return 1

    if args.web:
        print(f"贴吧吧频服务已启动：{url}")
        webbrowser.open(url)
        try:
            while server_thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            server_thread.stop()
            server_thread.join(timeout=3)
        return 0

    try:
        import webview

        webview.create_window(
            title="贴吧吧频 Desktop",
            url=url,
            width=1260,
            height=820,
            min_size=(960, 620),
            background_color="#14171f",
        )
        webview.start(debug=args.debug)
    except Exception as exc:
        logging.warning("桌面窗口启动失败（%s），自动切换为浏览器模式：%s", exc, url)
        webbrowser.open(url)
        try:
            while server_thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
    finally:
        server_thread.stop()
        server_thread.join(timeout=3)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
