"""Generators over HTTP, and a scripted one for tests — record 013.

Both real providers are one streamed POST. The client is opened inside the
iterator, so closing the iterator — which is what a cancelled request does —
closes the connection, and a generator server stops when its client goes away.
"""

import asyncio
import json
from collections.abc import AsyncGenerator, Sequence

import httpx

from tamra.generation.base import GeneratorError


def _timeout(read_seconds: float) -> httpx.Timeout:
    return httpx.Timeout(connect=5.0, read=read_seconds, write=10.0, pool=5.0)


class OllamaGenerator:
    """Ollama's native ``/api/chat``: the OpenAI-compatible route cannot set ``num_ctx``."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        num_ctx: int,
        max_tokens: int = 512,
        read_timeout: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._num_ctx = num_ctx
        self._max_tokens = max_tokens
        self._read_timeout = read_timeout
        self._transport = transport

    @property
    def name(self) -> str:
        return f"ollama/{self._model}"

    async def stream(self, system: str, prompt: str) -> AsyncGenerator[str]:
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "stream": True,
            # Deterministic, so the harness measures the change and not the dice.
            "options": {
                "temperature": 0,
                "num_ctx": self._num_ctx,
                "num_predict": self._max_tokens,
            },
        }
        try:
            async with (
                httpx.AsyncClient(
                    timeout=_timeout(self._read_timeout), transport=self._transport
                ) as client,
                client.stream("POST", f"{self._base_url}/api/chat", json=payload) as response,
            ):
                if response.status_code != 200:
                    body = (await response.aread()).decode(errors="replace")[:300]
                    raise GeneratorError(f"ollama returned {response.status_code}: {body}")
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if "error" in data:
                        raise GeneratorError(f"ollama: {data['error']}")
                    piece = data.get("message", {}).get("content", "")
                    if piece:
                        yield piece
                    if data.get("done"):
                        return
        except httpx.HTTPError as exc:
            raise GeneratorError(f"ollama unreachable at {self._base_url}: {exc!r}") from exc


class OpenAICompatibleGenerator:
    """``/chat/completions`` with server-sent events — any hosted or self-hosted
    server that speaks the protocol (record 001's "hosted by configuration")."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None,
        max_tokens: int = 512,
        read_timeout: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._max_tokens = max_tokens
        self._read_timeout = read_timeout
        self._transport = transport

    @property
    def name(self) -> str:
        return f"openai-compatible/{self._model}"

    async def stream(self, system: str, prompt: str) -> AsyncGenerator[str]:
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "stream": True,
            "temperature": 0,
            "max_tokens": self._max_tokens,
        }
        try:
            async with (
                httpx.AsyncClient(
                    timeout=_timeout(self._read_timeout), transport=self._transport
                ) as client,
                client.stream(
                    "POST", f"{self._base_url}/chat/completions", json=payload, headers=headers
                ) as response,
            ):
                if response.status_code != 200:
                    body = (await response.aread()).decode(errors="replace")[:300]
                    raise GeneratorError(f"provider returned {response.status_code}: {body}")
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line.removeprefix("data:").strip()
                    if data == "[DONE]":
                        return
                    choices = json.loads(data).get("choices") or [{}]
                    piece = (choices[0].get("delta") or {}).get("content") or ""
                    if piece:
                        yield piece
        except httpx.HTTPError as exc:
            raise GeneratorError(f"provider unreachable at {self._base_url}: {exc!r}") from exc


class FakeGenerator:
    """Scripted output. Records what it was asked and whether it was closed early."""

    def __init__(
        self,
        pieces: Sequence[str] | str = (),
        *,
        error: Exception | None = None,
        delay: float = 0.0,
    ) -> None:
        self._pieces = [pieces] if isinstance(pieces, str) else list(pieces)
        self._error = error
        self._delay = delay
        self.prompts: list[tuple[str, str]] = []
        self.closed_early = False

    @property
    def name(self) -> str:
        return "fake/scripted"

    async def stream(self, system: str, prompt: str) -> AsyncGenerator[str]:
        self.prompts.append((system, prompt))
        if self._error is not None:
            raise self._error
        finished = False
        try:
            for piece in self._pieces:
                if self._delay:
                    await asyncio.sleep(self._delay)
                yield piece
            finished = True
        finally:
            if not finished:
                self.closed_early = True


__all__ = ["FakeGenerator", "OllamaGenerator", "OpenAICompatibleGenerator"]
