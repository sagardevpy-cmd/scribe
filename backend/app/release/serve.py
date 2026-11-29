"""Container start command: optional advisory-locked migrations, then uvicorn on $PORT (Render) or 8000.

RUN_MIGRATIONS_ON_START=true  run `python -m app.migrate` first and refuse to serve if it fails
PORT                          listen port (default 8000, the fixed local port of D21)
TRUST_PROXY_HEADERS=true      honour X-Forwarded-Proto/For from the hosting proxy
"""

from __future__ import annotations

import os
import sys

TRUE = {"1", "true", "yes", "on"}


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in TRUE


def listen_port() -> int:
    raw = os.environ.get("PORT", "").strip() or "8000"
    port = int(raw)
    if not 0 < port < 65536:
        raise ValueError(f"PORT out of range: {raw}")
    return port


def uvicorn_args() -> list[str]:
    args = [
        "uvicorn",
        "app.main:app",
        "--host",
        "0.0.0.0",  # noqa: S104 - container listens on all interfaces (D21)
        "--port",
        str(listen_port()),
    ]
    # Client IPs come from app.deps.client_ip (hop-counted X-Forwarded-For); uvicorn must not
    # rewrite request.client from the client-controlled leftmost entry.
    args.append("--no-proxy-headers")
    return args


def main() -> int:
    if _flag("RUN_MIGRATIONS_ON_START"):
        from app import migrate

        rc = migrate.main()
        if rc != 0:
            return rc
    args = uvicorn_args()
    os.execvp(args[0], args)  # noqa: S606 - fixed argv, no shell
    return 0  # pragma: no cover


if __name__ == "__main__":
    sys.exit(main())
