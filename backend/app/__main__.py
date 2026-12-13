"""Run the platform: ``python -m app [--env-file PATH] [--host H] [--port P]``.

``--env-file`` loads UTP_* variables from a file before settings are read (useful for staging
or throwaway test environments); real environment variables still take precedence.
"""
import argparse
import os
from pathlib import Path


def _load_env_file(path: Path) -> None:
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app", description="Unified Trading Platform server")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    if args.env_file:
        _load_env_file(args.env_file)
    if args.host:
        os.environ["UTP_HOST"] = args.host
    if args.port:
        os.environ["UTP_PORT"] = str(args.port)

    import uvicorn

    from app.core.config import get_settings
    s = get_settings()
    uvicorn.run("app.asgi:app", host=s.host, port=s.port, log_config=None, ws="websockets")


if __name__ == "__main__":
    main()
