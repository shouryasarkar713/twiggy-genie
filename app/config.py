"""Settings, read from the environment (and an optional .env file) when accessed."""
from __future__ import annotations

import json
import math
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

OPENAI_COMPATIBLE = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "nvidia": "https://integrate.api.nvidia.com/v1",  # NVIDIA NIM, hosted
}
# Providers without an entry need LLM_MODEL.
DEFAULT_MODELS = {"claude_cli": "claude-haiku-5-5", "nvidia": "nvidia/nemotron-3.5-super-vl-120b-a12b", "anthropic": "claude-opus-5-6", "gemini": "gemini-3.8-flash", "groq": "llama-3.3-70b-versatile"}


def _load_dotenv() -> None:
    path = ROOT / ".env"
    if os.environ.get("TWIGGY_SKIP_DOTENV") or not path.exists():  # tests stay independent of local secrets
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


_load_dotenv()


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, "").strip() or default


class Settings:
    """Properties, not constants, so tests can change the environment between app instances."""

    timezone = "Asia/Kolkata"

    @property
    def db_path(self) -> Path:
        path = Path(env("DATABASE_PATH", "var/twiggy.db"))
        return path if path.is_absolute() else ROOT / path

    @property
    def data_dir(self) -> Path:
        return Path(env("DATA_DIR", str(ROOT / "data")))

    @property
    def port(self) -> int:
        return int(env("PORT", "8000"))

    @property
    def jwt_secret(self) -> str:
        """JWT_SECRET, or a random secret generated once and kept next to the database.
        There is deliberately no built-in default: a public default lets anyone forge tokens."""
        value = env("JWT_SECRET")
        if value:
            if len(value) < 32:
                raise RuntimeError("JWT_SECRET must be at least 32 characters")
            return value
        path = self.db_path.parent / ".jwt_secret"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                with open(path, "x", encoding="ascii") as handle:
                    handle.write(secrets.token_urlsafe(48))
                path.chmod(0o600)
            except FileExistsError:
                pass
        return path.read_text(encoding="ascii").strip()

    jwt_ttl_seconds = property(lambda self: int(env("JWT_TTL_SECONDS", str(7 * 86400))))
    confirmation_ttl_seconds = property(lambda self: int(env("CONFIRMATION_TTL_SECONDS", "600")))
    high_value_threshold = property(lambda self: int(env("HIGH_VALUE_THRESHOLD", "2000")))
    # simulated minutes per real minute (12 => a 40 minute order is delivered in 3 minutes 20 seconds)
    sim_speed = property(lambda self: float(env("ORDER_SIM_SPEED", "12")))
    speed_kmph = property(lambda self: float(env("AVG_SPEED_KMPH", "25")))
    environment = property(lambda self: env("TWIGGY_ENV", "development").lower())
    # abuse limits for a public deployment (the model costs money and eval tokens are unauthenticated)
    eval_tokens_per_minute = property(lambda self: int(env("EVAL_TOKENS_PER_MINUTE", "60")))
    chat_per_user_per_minute = property(lambda self: int(env("CHAT_PER_USER_PER_MINUTE", "20")))
    llm_turns_per_hour = property(lambda self: int(env("LLM_TURNS_PER_HOUR", "600")))
    llm_turns_per_user_per_hour = property(lambda self: int(env("LLM_TURNS_PER_USER_PER_HOUR", "60")))
    llm_turns_per_address_per_hour = property(lambda self: int(env("LLM_TURNS_PER_ADDRESS_PER_HOUR", "120")))
    registrations_per_hour = property(lambda self: int(env("REGISTRATIONS_PER_HOUR", "20")))
    # how many reverse proxies in front of the app append to X-Forwarded-For
    trusted_proxy_hops = property(lambda self: int(env("TRUSTED_PROXY_HOPS", "0")))
    # A write without a key cannot be retried safely, so production refuses it unless this is set to 0 on purpose.
    require_idempotency_key = property(lambda self: env("REQUIRE_IDEMPOTENCY_KEY", "1" if self.hosted else "0") != "0")
    idempotency_retention_hours = property(lambda self: float(env("IDEMPOTENCY_RETENTION_HOURS", "48")))
    group_joins_per_minute = property(lambda self: int(env("GROUP_JOINS_PER_MINUTE", "30")))
    demo_login = property(lambda self: env("DEMO_LOGIN"))  # a public test account, "email:password"; empty: none
    # hands out accounts without a sign-up, so a hosted server has it only when it is switched on by name
    eval_token_enabled = property(lambda self: env("EVAL_TOKEN_ENABLED", "0" if self.hosted else "1") == "1")
    # Render provides the public hostname itself, so /mcp is locked to it without extra setup.
    allowed_hosts = property(lambda self: [h.strip() for h in env("MCP_ALLOWED_HOSTS", env("RENDER_EXTERNAL_HOSTNAME")).split(",") if h.strip()])
    # "llm" (default) uses the configured model; "rules" is the explicit offline planner, no model.
    genie_planner = property(lambda self: env("GENIE_PLANNER", "llm").lower())
    # Stage 1 shadow-mode IntentFrame interpreter (disabled by default; never mutates state).
    intent_shadow_enabled = property(lambda self: env("GENIE_INTENT_SHADOW", "0") == "1")
    @property
    def intent_shadow_timeout_seconds(self) -> float:
        raw = float(env("GENIE_INTENT_SHADOW_TIMEOUT", "15"))
        if not math.isfinite(raw) or raw <= 0:
            raise ValueError("GENIE_INTENT_SHADOW_TIMEOUT must be a positive finite number")
        return raw
    # Stage 2 deterministic conversation FSM (disabled by default until validated).
    fsm_enabled = property(lambda self: env("GENIE_FSM_ENABLED", "0") == "1")
    # One row per chat turn, of categories only (docs/deployment/DEPLOYMENT.md). Off by default.
    telemetry_enabled = property(lambda self: env("GENIE_TELEMETRY_ENABLED", "0") == "1")
    telemetry_retention_days = property(lambda self: int(env("GENIE_TELEMETRY_RETENTION_DAYS", "30")))

    @property
    def telemetry_hmac_secret(self) -> str | None:
        """The key that turns an account id into a pseudonym, from TELEMETRY_HMAC_SECRET or the file named by
        TELEMETRY_HMAC_SECRET_FILE. It is never made up and never read from beside the database, where one stolen volume
        would give both. None: rows carry no user or chat reference."""
        value = env("TELEMETRY_HMAC_SECRET").strip()
        if not value and (name := env("TELEMETRY_HMAC_SECRET_FILE")):
            path = Path(name).resolve()
            if self.db_path.resolve().parent in path.parents:
                return None
            try:
                value = path.read_text(encoding="utf-8").strip()
            except (OSError, UnicodeDecodeError):
                return None
        return value if len(value) >= 16 else None
    # What one structured answer may cost in output tokens, thinking included. NIM has its own setting below.
    structured_max_tokens = property(lambda self: int(env("LLM_STRUCTURED_MAX_TOKENS", "4096")))
    # the Claude Code CLI under your own subscription login: opt-in, and never on a hosted server
    local_claude = property(lambda self: env("TWIGGY_LOCAL_CLAUDE") == "1")
    hosted = property(lambda self: bool(env("RENDER")) or env("TWIGGY_ENV").lower() == "production")
    llm_provider = property(lambda self: env("LLM_PROVIDER", "claude_cli" if self.local_claude else "gemini").lower())
    # evaluations create many throwaway accounts on the developer's own machine; ordinary runs never set this
    claude_all_accounts = property(lambda self: env("TWIGGY_CLAUDE_EVALUATION") == "1" and not self.hosted)
    secrets_key = property(lambda self: env("TWIGGY_SECRETS_KEY"))  # base64, 32 bytes; encrypts users' API keys
    # NVIDIA has its own variable, and no key is ever sent to the other side: LLM_API_KEY belongs to other providers.
    llm_api_key = property(lambda self: env("NVIDIA_API_KEY") if self.llm_provider == "nvidia" else env("LLM_API_KEY"))
    llm_temperature = property(lambda self: env("LLM_TEMPERATURE"))
    llm_extra_body = property(lambda self: json.loads(env("LLM_EXTRA_BODY", "{}")))  # model-specific request fields
    llm_model = property(lambda self: env("LLM_MODEL", DEFAULT_MODELS.get(self.llm_provider, "")))

    @property
    def llm_base_url(self) -> str:
        url = env("LLM_BASE_URL").rstrip("/")
        if self.llm_provider == "nvidia":
            # A generic URL left over from another provider, local ones included, never receives the NVIDIA key.
            # A self-hosted NIM is named on purpose with NVIDIA_BASE_URL.
            return env("NVIDIA_BASE_URL").rstrip("/") or (url if url == OPENAI_COMPATIBLE["nvidia"] else "")
        # left behind in .env after switching provider: it must not receive the new provider's key
        return "" if url == OPENAI_COMPATIBLE["nvidia"] and self.llm_provider != "nvidia" else url

    # Left to the model by default. "none" is much faster on NIM's default model, but it then asks "shall I add it?"
    # instead of adding for requests like "a vegetarian dinner under 350" (docs/EVALUATION.md).
    llm_effort = property(lambda self: env("LLM_EFFORT"))
    # reasoning shares this budget with the answer; NIM only, so other providers keep their own limit
    nvidia_max_tokens = property(lambda self: int(env("NVIDIA_MAX_TOKENS", "16384")))
    llm_price_in = property(lambda self: env("LLM_PRICE_INPUT_PER_MTOK"))
    llm_price_out = property(lambda self: env("LLM_PRICE_OUTPUT_PER_MTOK"))

    @property
    def llm_problem(self) -> str | None:
        """Why the server's own model setting cannot be used, or None when it can."""
        from .genie.model_config import server_default

        return server_default().problem()

    @property
    def internal_mcp_url(self) -> str:
        return env("MCP_INTERNAL_URL", f"http://127.0.0.1:{self.port}/mcp")


settings = Settings()
