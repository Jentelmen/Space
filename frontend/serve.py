"""Независимый локальный HTTP-сервер только для Frontend-сайта SpaceMonitor.

Не импортирует Backend API, SQLAlchemy и FastAPI — раздаёт исключительно
статические файлы каталога frontend/ и динамически подставляет адрес API в /config.js.
"""

from __future__ import annotations

import argparse
import os
import threading
import webbrowser
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FRONTEND_DIR: Path = Path(__file__).resolve().parent


class FrontendRequestHandler(SimpleHTTPRequestHandler):
    """HTTP-обработчик статических файлов фронтенда с динамическим /config.js."""

    def __init__(
        self,
        *args,
        directory: str,
        api_base_url: str,
        **kwargs,
    ) -> None:
        self.api_base_url = api_base_url.rstrip("/")
        super().__init__(*args, directory=directory, **kwargs)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] == "/config.js":
            body = f'window.SPACEMONITOR_API_BASE = "{self.api_base_url}";\n'.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()


def create_frontend_server(
    host: str = "127.0.0.1",
    port: int = 3000,
    *,
    api_base_url: str = "http://127.0.0.1:8000",
) -> ThreadingHTTPServer:
    """Создаёт экземпляр ThreadingHTTPServer для раздачи фронтенда."""
    handler = partial(
        FrontendRequestHandler,
        directory=str(FRONTEND_DIR),
        api_base_url=api_base_url,
    )
    return ThreadingHTTPServer((host, port), handler)


def run_frontend(
    *,
    host: str = "127.0.0.1",
    port: int = 3000,
    api_base_url: str = "http://127.0.0.1:8000",
    open_browser: bool = False,
) -> None:
    """Запускает отдельный сервер фронтенда SpaceMonitor."""
    server = create_frontend_server(host=host, port=port, api_base_url=api_base_url)
    url = f"http://{host}:{port}"
    print(f"SpaceMonitor Frontend запущен: {url}")
    print(f"Подключённый Backend API:      {api_base_url}")
    print("Для остановки нажмите Ctrl+C.")

    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nFrontend-сервер остановлен.")
    finally:
        server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="SpaceMonitor Frontend static server")
    parser.add_argument("--host", default=os.getenv("SPACEMONITOR_FRONTEND_HOST", "127.0.0.1"))
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("SPACEMONITOR_FRONTEND_PORT", "3000")),
    )
    parser.add_argument(
        "--api-url",
        default=os.getenv("SPACEMONITOR_API_BASE_URL", "http://127.0.0.1:8000"),
    )
    parser.add_argument("--open-browser", action="store_true")
    args = parser.parse_args()
    run_frontend(
        host=args.host,
        port=args.port,
        api_base_url=args.api_url,
        open_browser=args.open_browser,
    )


if __name__ == "__main__":
    main()
