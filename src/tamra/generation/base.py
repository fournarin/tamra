"""The generator contract — record 013.

Nothing outside this package names a concrete generator. Record 001 keeps a
hosted provider one configuration change away, which is only true while the
choice stays behind the protocol.
"""

from collections.abc import AsyncGenerator
from typing import Protocol


class GeneratorError(Exception):
    """The generator could not produce an answer — unreachable, refused, timed out.

    An infrastructure failure, not an abstention: it says nothing about the
    evidence, so it is never recorded as one of the gate outcomes (record 014).
    """


class Generator(Protocol):
    @property
    def name(self) -> str:
        """``provider/model``, recorded in the retrieval report."""
        ...

    def stream(self, system: str, prompt: str) -> AsyncGenerator[str]:
        """Yield the answer as it is produced. Closing the iterator must stop it."""
        ...


__all__ = ["Generator", "GeneratorError"]
