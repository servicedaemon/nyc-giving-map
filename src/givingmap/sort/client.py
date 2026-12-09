"""One structured question to one model. The real client and the shape tests fake."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import anthropic

from .. import envfile

FALLBACK_MODELS = ("claude-sonnet-5-5",)  # these answer through server-side fallback


@dataclass(frozen=True)
class Answer:
    data: dict | None
    input_tokens: int
    output_tokens: int
    refused: bool


class ModelClient(Protocol):
    def ask(self, model: str, system: str, user: str, schema: dict) -> Answer: ...


class AnswerError(RuntimeError):
    """The model answered, but not with usable JSON (cut off, or malformed)."""


class AnthropicClient:
    def __init__(self, api_key: str, max_tokens: int = 2000):
        # The SDK retries rate limits and connection errors twice, with backoff.
        self._client = anthropic.Anthropic(api_key=api_key, max_retries=2)
        self._max_tokens = max_tokens

    def ask(self, model: str, system: str, user: str, schema: dict) -> Answer:
        request = dict(
            model=model,
            max_tokens=self._max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
        )
        if model.startswith(FALLBACK_MODELS):
            # If a safety check declines the listing, another model answers.
            response = self._client.beta.messages.create(**request, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        else:
            response = self._client.messages.create(**request)
        tokens = (response.usage.input_tokens, response.usage.output_tokens)
        if response.stop_reason == "refusal":
            return Answer(None, *tokens, refused=True)
        if response.stop_reason != "end_turn":
            raise AnswerError(f"stopped early: {response.stop_reason}")
        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            raise AnswerError("no text in the answer")
        try:
            return Answer(json.loads(text), *tokens, refused=False)
        except json.JSONDecodeError as error:
            raise AnswerError(f"not JSON: {error}") from error


def load_key(env: Path) -> str:
    """ANTHROPIC_API_KEY from the environment (the GitHub job), else from the .env file. Never printed."""
    key = envfile.value("ANTHROPIC_API_KEY", env)
    if not key:
        raise SystemExit(f"No API key: put ANTHROPIC_API_KEY=... in {env}")
    return key
