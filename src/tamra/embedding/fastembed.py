"""The default provider: quantised ONNX on CPU — design record 009.

`fastembed` rather than `sentence-transformers` because the latter arrives
behind roughly 900 MB of PyTorch to run one small encoder on CPU, and record
001's five-minute quickstart is spent before any weights are fetched.

The model is loaded lazily and once. Constructing this class must stay cheap
enough that importing it in a worker that never embeds anything costs nothing.
"""

from collections.abc import Sequence
from functools import cached_property
from typing import Any

from tamra.embedding.base import Vector, check_width, normalise

#: Prefixes are a property of the profile, not of the caller. E5 models are
#: trained with them and degrade without; the default model has none. Record 009
#: keeps the pair here so neither ingest nor retrieval can apply one and not the
#: other — record 005's failure, one layer along.
PREFIXES: dict[str, tuple[str, str]] = {
    "intfloat/multilingual-e5-large": ("query: ", "passage: "),
}

#: Widths the column may be built for. Switching between them is DDL plus a full
#: re-embed, which is why `documents.embedding_profile` records which produced a
#: row.
DIMENSIONS: dict[str, int] = {
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2": 384,
    "intfloat/multilingual-e5-large": 1024,
}


class FastEmbedProvider:
    def __init__(self, *, model: str, cache_dir: str | None = None) -> None:
        self._model_name = model
        self._cache_dir = cache_dir
        self._query_prefix, self._passage_prefix = PREFIXES.get(model, ("", ""))

    @cached_property
    def _model(self) -> Any:
        from fastembed import TextEmbedding

        return TextEmbedding(self._model_name, cache_dir=self._cache_dir)

    @cached_property
    def _tokenizer(self) -> Any:
        return self._model.model.tokenizer

    @cached_property
    def _counter(self) -> Any:
        """An untruncated copy of the model's tokenizer, for counting only.

        The model's own tokenizer truncates at its input limit, so counting
        with it can never report more than 128 — measured: a 1,000-token text
        counted as exactly 128. The chunker would then see every oversize
        child as fitting, and the embedder would silently drop its tail: the
        failure record 009 exists to prevent, reintroduced by the counter.
        """
        from tokenizers import Tokenizer

        counter = Tokenizer.from_str(self._tokenizer.to_str())
        counter.no_truncation()
        counter.no_padding()
        return counter

    @property
    def dimensions(self) -> int:
        # From the table rather than from the loaded model: the width decides
        # whether this provider may be used at all, and finding that out should
        # not require downloading two gigabytes first.
        return DIMENSIONS[self._model_name]

    @property
    def profile(self) -> str:
        import fastembed

        short = self._model_name.rsplit("/", 1)[-1]
        return f"{short}/{self.dimensions}/fastembed-{fastembed.__version__}"

    @property
    def max_input_tokens(self) -> int:
        """What the tokenizer truncates at.

        Measured at 128 for the default profile — well under the 300-token
        children records 002 and 008 carried, which is why record 009 makes the
        budget the smaller of the two.
        """
        truncation = self._tokenizer.truncation
        return int(truncation["max_length"]) if truncation else 512

    def embed_passages(self, texts: Sequence[str]) -> list[Vector]:
        prefixed = [self._passage_prefix + text for text in texts]
        return [normalise(vector.tolist()) for vector in self._model.embed(prefixed)]

    def embed_query(self, text: str) -> Vector:
        vectors = list(self._model.embed([self._query_prefix + text]))
        return normalise(vectors[0].tolist())

    def count_tokens(self, text: str) -> int:
        return len(self._counter.encode(text).ids)

    def check_width(self, *, expected: int) -> None:
        check_width(self, expected=expected)


__all__ = ["DIMENSIONS", "PREFIXES", "FastEmbedProvider"]
