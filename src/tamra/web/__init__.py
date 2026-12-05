"""The static web app — design record 015. Served by the API at ``/``."""

from pathlib import Path

STATIC = Path(__file__).parent / "static"

__all__ = ["STATIC"]
