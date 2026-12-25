"""The application configured for Claude Haiku through the Claude Code CLI. For evaluations.

    python -m evals.claude_server --port 8000
"""
from __future__ import annotations

import argparse
import os

from .claude_cli import EFFORT, MODEL


def configure() -> None:
    os.environ.update({
        "TWIGGY_SKIP_DOTENV": "1",  # the real .env holds another provider's key, which this run has no use for
        "LLM_PROVIDER": "claude_cli", "LLM_MODEL": MODEL, "LLM_EFFORT": EFFORT, "TWIGGY_LOCAL_CLAUDE": "1",
        "TWIGGY_CLAUDE_EVALUATION": "1",  # each case is a new account
    })
    os.environ.pop("LLM_BASE_URL", None)


def main() -> None:
    configure()
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    uvicorn.run("app.main:app", port=parser.parse_args().port)


if __name__ == "__main__":
    main()
