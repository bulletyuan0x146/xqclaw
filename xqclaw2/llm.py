from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

from xqclaw2.config import ProviderConfig, read_api_key


@dataclass(frozen=True)
class LLMResponse:
    text: str
    provider: str
    model: str
    base_url: str


class OpenAICompatibleClient:
    def __init__(self, config: ProviderConfig) -> None:
        if config.type != "openai_compatible":
            raise ValueError(f"Unsupported provider type: {config.type}")
        self.config = config
        self.api_key = read_api_key(config)

    def complete(self, messages: list[dict[str, str]]) -> LLMResponse:
        payload = {
            "model": self.config.model,
            "messages": messages,
            "temperature": self.config.temperature,
        }
        request = urllib.request.Request(
            f"{self.config.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"LLM request failed: HTTP {error.code}: {detail}") from error

        choices = body.get("choices")
        if not isinstance(choices, list) or not choices:
            raise RuntimeError(f"LLM response missing choices: {body}")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise RuntimeError(f"LLM response missing message content: {body}")

        return LLMResponse(
            text=content,
            provider=self.config.name,
            model=self.config.model,
            base_url=self.config.base_url,
        )
