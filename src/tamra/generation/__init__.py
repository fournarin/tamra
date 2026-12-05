"""Grounded generation — record 013.

Import `Generator` for the type and `get_generator()` for an instance; nothing
outside this package names a concrete provider.
"""

from functools import lru_cache

from tamra.core.config import get_settings
from tamra.generation.base import Generator, GeneratorError


@lru_cache
def get_generator() -> Generator:
    from tamra.generation.providers import OllamaGenerator, OpenAICompatibleGenerator

    settings = get_settings()
    if settings.llm_provider == "openai":
        key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else None
        return OpenAICompatibleGenerator(
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            api_key=key,
            max_tokens=settings.llm_max_tokens,
            read_timeout=settings.llm_read_timeout_seconds,
        )
    return OllamaGenerator(
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        num_ctx=settings.llm_num_ctx,
        max_tokens=settings.llm_max_tokens,
        read_timeout=settings.llm_read_timeout_seconds,
    )


__all__ = ["Generator", "GeneratorError", "get_generator"]
