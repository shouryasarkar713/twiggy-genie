"""python -m app: serve on PORT, so Genie's loopback MCP address always matches."""
import uvicorn

from .config import env, settings

uvicorn.run("app.main:app", host=env("HOST", "127.0.0.1"), port=settings.port, proxy_headers=False)
