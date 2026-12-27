"""python -m app: one server process on PORT, so Genie's loopback MCP address always matches."""
import os
import sys

import uvicorn

from . import logs, preflight
from .config import env, settings

if found := preflight.problems():
    print("Twiggy will not start:\n" + "\n".join(f"- {line}" for line in found), file=sys.stderr)
    sys.exit(78)  # EX_CONFIG
os.umask(0o077)  # the database, its journal and its backups are for this account only
# workers is given, or uvicorn would take WEB_CONCURRENCY. Open chats get 25 s to finish when the process is told to stop.
uvicorn.run("app.main:app", host=env("HOST", "127.0.0.1"), port=settings.port, proxy_headers=False, workers=1,
            timeout_graceful_shutdown=25, log_config=logs.config())
