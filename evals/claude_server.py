"""The application, with the evaluation-only Claude CLI provider swapped in. For evaluations only.

    python -m evals.claude_server --port 8000
"""
from __future__ import annotations

import argparse
import os

from .claude_cli import EFFORT, MODEL


def configure() -> None:
    os.environ.update({
        "TWIGGY_SKIP_DOTENV": "1",  # the real .env holds the NVIDIA key, which this run has no use for
        "LLM_PROVIDER": "anthropic", "LLM_MODEL": MODEL, "LLM_EFFORT": EFFORT,
        # satisfies the app's "is a model configured" check; it is not a key and no request is ever sent with it
        "LLM_API_KEY": "unused-claude-cli-uses-its-own-login",
    })
    os.environ.pop("LLM_BASE_URL", None)


def main() -> None:
    configure()
    import uvicorn

    from app.genie import llm

    from .claude_cli import ClaudeCLIConversation

    llm.conversation = ClaudeCLIConversation
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    uvicorn.run("app.main:app", port=parser.parse_args().port)


if __name__ == "__main__":
    main()
