"""Which model answers one chat turn: the user's own connection when they chose one, else the server's setting.

Nothing here ever substitutes another provider. A connection that cannot be used is a reason, not a fallback."""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..config import OPENAI_COMPATIBLE, settings

PROVIDERS = ("claude_cli", "anthropic", *OPENAI_COMPATIBLE)


@dataclass(frozen=True)
class ModelConfig:
    provider: str
    model: str
    api_key: str = ""
    base_url: str = ""
    effort: str = ""
    source: str = "server"  # "server": the operator's environment; "user": this user's own connection

    def __repr__(self) -> str:  # a key must never reach a log through a traceback or a debug print
        return f"ModelConfig({self.provider}, {self.model}, {self.source})"

    def problem(self) -> str | None:
        """Why this model cannot be used, or None."""
        if self.provider not in PROVIDERS:
            return f"LLM_PROVIDER '{self.provider}' is not supported"
        if self.provider == "claude_cli":
            return claude_blocked()
        if not self.api_key:
            return ("NVIDIA_API_KEY" if self.provider == "nvidia" else "LLM_API_KEY") + " is not set"
        if not re.fullmatch(r"[!-~]+", self.api_key):  # a broken key would be quoted back by the HTTP library
            return "the API key is malformed (it contains a space or an unprintable character)"
        if not self.model:
            return f"LLM_MODEL is required for provider '{self.provider}'"
        return None


def claude_blocked() -> str | None:
    """The CLI runs on this computer under its owner's own login, so it is off unless they turn it on here."""
    if settings.hosted:
        return "the Claude CLI runtime is for a copy of Twiggy running on your own computer, not a hosted server"
    if not settings.local_claude:
        return "the Claude CLI runtime is off; set TWIGGY_LOCAL_CLAUDE=1 on your own computer to use your subscription"
    return None


def server_default() -> ModelConfig:
    provider = settings.llm_provider
    if provider == "claude_cli":
        return ModelConfig(provider, settings.llm_model, effort=settings.llm_effort or "medium")
    return ModelConfig(provider, settings.llm_model, settings.llm_api_key, settings.llm_base_url, settings.llm_effort)
