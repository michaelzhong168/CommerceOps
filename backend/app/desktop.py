"""Launch the packaged service and tie its lifetime to the macOS client."""

import asyncio
import re
import socket
import sys
from pathlib import Path
from threading import Thread

import uvicorn

from app.main import create_app


def main(frontend: Path, database: Path) -> None:
    token = sys.stdin.readline(100).strip()
    if not re.fullmatch(r"[a-f0-9]{64}", token):
        raise SystemExit("Missing desktop session")
    if not (frontend / "index.html").is_file():
        raise SystemExit("Missing desktop frontend")
    app = create_app(database, frontend=frontend, desktop_token=token)

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))

        class DesktopServer(uvicorn.Server):
            async def startup(self, sockets: list[socket.socket] | None = None) -> None:
                await super().startup(sockets)
                if not self.started or self.should_exit:
                    return
                print(listener.getsockname()[1], flush=True)
                loop = asyncio.get_running_loop()

                def stop_on_parent_exit() -> None:
                    sys.stdin.read()
                    loop.call_soon_threadsafe(setattr, self, "should_exit", True)

                Thread(target=stop_on_parent_exit, daemon=True).start()

        DesktopServer(
            uvicorn.Config(app, access_log=False, timeout_graceful_shutdown=2, lifespan="on")
        ).run(sockets=[listener])


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
