"""List the models your NVIDIA key can see (ids only; the key is never printed)."""
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.config import OPENAI_COMPATIBLE, env  # noqa: E402  (loads .env)

response = httpx.get(OPENAI_COMPATIBLE["nvidia"] + "/models", headers={"Authorization": f"Bearer {env('NVIDIA_API_KEY')}"}, timeout=60)
print("HTTP", response.status_code, file=sys.stderr)
response.raise_for_status()
ids = sorted(m["id"] for m in response.json()["data"])
print("\n".join(i for i in ids if not sys.argv[1:] or any(a in i for a in sys.argv[1:])))
print(f"{len(ids)} models in total", file=sys.stderr)
