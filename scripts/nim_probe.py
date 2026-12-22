"""One identical tool-calling request per model: does it return a real, well-formed tool call, and how fast?

    python scripts/nim_probe.py MODEL_ID [MODEL_ID ...]"""
import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.config import OPENAI_COMPATIBLE, env  # noqa: E402  (loads .env)

TOOL = {"type": "function", "function": {"name": "search_restaurants", "description": "Find open restaurants.", "parameters": {
    "type": "object", "properties": {"max_total": {"type": "integer"}, "exclude_allergens": {"type": "array", "items": {"type": "string"}},
                                     "require_diet": {"type": "string", "enum": ["veg", "jain", "eggetarian", "nonveg"]}}}}}
MESSAGES = [{"role": "system", "content": "You order food. Use the tools."},
            {"role": "user", "content": "Something under 300 rupees, I'm vegetarian and allergic to peanuts."}]

for model in sys.argv[1:]:
    started = time.perf_counter()
    try:
        r = httpx.post(OPENAI_COMPATIBLE["nvidia"] + "/chat/completions", headers={"Authorization": f"Bearer {env('NVIDIA_API_KEY')}"},
                       json={"model": model, "messages": MESSAGES, "tools": [TOOL], "max_tokens": 2048, "temperature": 0.1}, timeout=120)
    except httpx.HTTPError as error:
        print(f"{model}: {type(error).__name__} after {time.perf_counter() - started:.0f}s", flush=True)
        continue
    seconds = time.perf_counter() - started
    if r.status_code != 200:
        print(f"{model}: HTTP {r.status_code} {r.text[:160]}", flush=True)
        continue
    body = r.json()
    message = body["choices"][0]["message"]
    calls = [(c["function"]["name"], c["function"]["arguments"]) for c in message.get("tool_calls") or []]
    print(f"{model}: {seconds:.1f}s usage={body.get('usage', {}).get('prompt_tokens')}/{body.get('usage', {}).get('completion_tokens')} "
          f"calls={calls} reasoning={'yes' if message.get('reasoning_content') or message.get('reasoning') else 'no'} "
          f"text={(message.get('content') or '')[:80]!r}", flush=True)
