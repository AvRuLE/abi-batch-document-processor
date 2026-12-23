"""Start the local database and supervise the development servers."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from abi_batch_document_processor.config import Settings

ROOT = Path(__file__).resolve().parents[1]
DATABASE = ("docker", "compose", "up", "-d", "--wait", "db")
MIGRATE = ("uv", "run", "--locked", "alembic", "upgrade", "head")
API = (
    "uv",
    "run",
    "--locked",
    "uvicorn",
    "abi_batch_document_processor.main:app",
    "--host",
    os.environ.get("UVICORN_HOST", "127.0.0.1"),
    "--port",
    "8000",
    "--no-access-log",
)
UI = ("npm", "--prefix", "ui", "run", "dev")


def interrupt(signum: int, _frame: object) -> None:
    raise SystemExit(128 + signum)


def stop(processes: list[subprocess.Popen[bytes]]) -> None:
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for process in processes:
            try:
                os.killpg(process.pid, sig)
            except ProcessLookupError:
                continue
        if sig == signal.SIGTERM:
            deadline = time.monotonic() + 5
            for process in processes:
                try:
                    process.wait(timeout=max(0, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    break
    for process in processes:
        process.wait()


def main(mode: str) -> int:
    processes: list[subprocess.Popen[bytes]] = []
    signal.signal(signal.SIGINT, interrupt)
    signal.signal(signal.SIGTERM, interrupt)
    try:
        settings = Settings(_env_file=ROOT / ".env")
        compose_settings = Settings(
            _env_file=ROOT / ".env", app_env="local", database_url=None
        )
        if (
            settings.app_env == "local"
            and settings.database_conninfo == compose_settings.database_conninfo
        ):
            for command in (DATABASE, MIGRATE):
                process = subprocess.Popen(command, cwd=ROOT, start_new_session=True)
                processes.append(process)
                status = process.wait()
                processes.remove(process)
                if status:
                    return status if status >= 0 else 128 - status
        else:
            print(
                "Using the configured database. Apply schema migrations separately "
                "with make migrate.",
                flush=True,
            )

        commands = (API, UI) if mode == "dev" else (API,)
        for command in commands:
            process = subprocess.Popen(command, cwd=ROOT, start_new_session=True)
            processes.append(process)
        while True:
            for process in processes:
                status = process.poll()
                if status is not None:
                    return status if status >= 0 else 128 - status
            time.sleep(0.1)
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        stop(processes)


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in {"api", "dev"}:
        raise SystemExit("Usage: dev.py {api|dev}")
    raise SystemExit(main(sys.argv[1]))
