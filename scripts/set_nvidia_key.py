"""Save your NVIDIA NIM API key to .env without showing it anywhere.

    python scripts/set_nvidia_key.py

The key is read with hidden input, so it is not echoed, not part of any command line and not in
shell history. .env is ignored by Git."""
from __future__ import annotations

import getpass
import sys
import warnings
from pathlib import Path

ENV = Path(__file__).resolve().parent.parent / ".env"
BASE_URL = "https://integrate.api.nvidia.com/v1"


def upsert(lines: list[str], values: dict[str, str]) -> list[str]:
    kept = [line for line in lines if line.split("=", 1)[0].strip() not in values]
    return kept + [f"{key}={value}" for key, value in values.items()]


def main() -> int:
    warnings.simplefilter("error", getpass.GetPassWarning)  # refuse to fall back to visible input
    print("Create a key at https://build.nvidia.com (sign in, open a model, 'Get API Key').")
    print("Paste it below and press Enter. Nothing will appear while you type or paste.\n")
    try:
        key = getpass.getpass("NVIDIA API key (hidden): ").strip()
    except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
        print("No key saved: hidden input is not available or was cancelled.")
        return 1
    if len(key) < 20 or any(c.isspace() for c in key):
        print("No key saved: that does not look like an API key (on Windows, paste with right-click).")
        return 1
    old = ENV.read_text(encoding="utf-8").splitlines() if ENV.exists() else []
    values = {"LLM_PROVIDER": "nvidia", "NVIDIA_API_KEY": key, "LLM_BASE_URL": BASE_URL}
    ENV.write_text("\n".join(upsert(old, values)) + "\n", encoding="utf-8")
    print(f"Saved to {ENV}. " + ("" if key.startswith("nvapi-") else "Note: NVIDIA keys usually start with 'nvapi-'."))
    print("The key is saved. Start or restart the server to use it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
