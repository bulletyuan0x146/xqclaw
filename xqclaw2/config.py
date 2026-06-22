from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from xqclaw2.paths import CONFIG_FILE, PROJECT_ENV_FILE, STATE_ENV_FILE


DEFAULT_CONFIG = """# xqclaw2 local configuration. Do not commit real API keys.

[llm]
default_provider = "openai"
temperature = 0.2

[llm.providers.openai]
type = "openai_compatible"
base_url = "https://api.openai.com/v1"
api_key_env = "OPENAI_API_KEY"
model = "gpt-4.1-mini"

[llm.providers.deepseek]
type = "openai_compatible"
base_url = "https://api.deepseek.com/v1"
api_key_env = "DEEPSEEK_API_KEY"
model = "deepseek-chat"

[llm.providers.qwen]
type = "openai_compatible"
base_url = "https://dashscope.aliyuncs.com/compatible-mode/v1"
api_key_env = "DASHSCOPE_API_KEY"
model = "qwen-plus"
"""


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    type: str
    base_url: str
    api_key_env: str
    model: str
    temperature: float


def ensure_config(path: Path = CONFIG_FILE) -> Path:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(DEFAULT_CONFIG, encoding="utf-8")
    return path


def load_config(path: Path = CONFIG_FILE) -> dict[str, Any]:
    ensure_config(path)
    return tomllib.loads(path.read_text(encoding="utf-8"))


def load_env_files() -> None:
    load_dotenv(PROJECT_ENV_FILE, override=False)
    load_dotenv(STATE_ENV_FILE, override=False)


def get_provider_config(
    *,
    provider: str | None = None,
    model: str | None = None,
    config_path: Path = CONFIG_FILE,
) -> ProviderConfig:
    config = load_config(config_path)
    llm = config.get("llm", {})
    provider_name = provider or llm.get("default_provider")
    providers = llm.get("providers", {})
    if not provider_name or provider_name not in providers:
        available = ", ".join(sorted(providers.keys()))
        raise ValueError(f"Unknown LLM provider {provider_name!r}. Available: {available}")

    provider_data = providers[provider_name]
    return ProviderConfig(
        name=provider_name,
        type=provider_data.get("type", "openai_compatible"),
        base_url=provider_data["base_url"].rstrip("/"),
        api_key_env=provider_data["api_key_env"],
        model=model or provider_data["model"],
        temperature=float(llm.get("temperature", 0.2)),
    )


def read_api_key(config: ProviderConfig) -> str:
    load_env_files()
    api_key = os.environ.get(config.api_key_env)
    if not api_key:
        raise RuntimeError(
            f"Missing API key. Set environment variable {config.api_key_env} "
            f"for provider {config.name!r}, or add it to .env / .xueqiu/.env."
        )
    return api_key
