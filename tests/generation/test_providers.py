"""The HTTP generators, against a transport that plays the server's part."""

import json

import httpx
import pytest

from tamra.generation import GeneratorError, get_generator
from tamra.generation.providers import FakeGenerator, OllamaGenerator, OpenAICompatibleGenerator


async def _collect(stream) -> list[str]:  # type: ignore[no-untyped-def]
    return [piece async for piece in stream]


async def test_ollama_streams_ndjson_and_sends_num_ctx() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        lines = [{"message": {"content": "ตอบ "}}, {"message": {"content": "[1]"}}, {"done": True}]
        return httpx.Response(200, text="\n".join(json.dumps(x) for x in lines))

    generator = OllamaGenerator(
        base_url="http://o", model="m", num_ctx=4096, transport=httpx.MockTransport(handler)
    )
    assert await _collect(generator.stream("s", "p")) == ["ตอบ ", "[1]"]
    assert seen["options"] == {"temperature": 0, "num_ctx": 4096, "num_predict": 512}
    assert generator.name == "ollama/m"


@pytest.mark.parametrize(
    "response",
    [httpx.Response(404, text="model not found"), httpx.Response(200, text='{"error": "boom"}')],
)
async def test_ollama_errors_are_generator_errors(response: httpx.Response) -> None:
    generator = OllamaGenerator(
        base_url="http://o", model="m", num_ctx=1, transport=httpx.MockTransport(lambda r: response)
    )
    with pytest.raises(GeneratorError):
        await _collect(generator.stream("s", "p"))


async def test_an_unreachable_server_is_a_generator_error() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    generator = OllamaGenerator(
        base_url="http://o", model="m", num_ctx=1, transport=httpx.MockTransport(refuse)
    )
    with pytest.raises(GeneratorError, match="unreachable"):
        await _collect(generator.stream("s", "p"))


async def test_openai_compatible_streams_sse_with_a_bearer_key() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["authorization"]
        body = (
            "".join(
                f"data: {json.dumps({'choices': [{'delta': {'content': c}}]})}\n\n"
                for c in ["a", "b"]
            )
            + "data: [DONE]\n\n"
        )
        return httpx.Response(200, text=body)

    generator = OpenAICompatibleGenerator(
        base_url="http://h/v1", model="m", api_key="k", transport=httpx.MockTransport(handler)
    )
    assert await _collect(generator.stream("s", "p")) == ["a", "b"]
    assert seen["auth"] == "Bearer k"


async def test_openai_compatible_errors_are_generator_errors() -> None:
    generator = OpenAICompatibleGenerator(
        base_url="http://h",
        model="m",
        api_key=None,
        transport=httpx.MockTransport(lambda r: httpx.Response(401, text="bad key")),
    )
    with pytest.raises(GeneratorError, match="401"):
        await _collect(generator.stream("s", "p"))


async def test_closing_the_stream_early_is_observable() -> None:
    generator = FakeGenerator(["a", "b", "c"])
    stream = generator.stream("s", "p")
    assert await anext(stream) == "a"
    await stream.aclose()
    assert generator.closed_early


def test_the_factory_follows_configuration(configure) -> None:  # type: ignore[no-untyped-def]
    get_generator.cache_clear()
    configure(llm_provider="openai", llm_api_key="k", llm_model="x")
    assert get_generator().name == "openai-compatible/x"
    get_generator.cache_clear()
    configure(llm_provider="ollama", llm_model="y")
    assert get_generator().name == "ollama/y"
    get_generator.cache_clear()
