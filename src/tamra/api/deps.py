"""Request-scoped dependencies shared by the API routers."""

from fastapi import Request

from tamra.embedding import EmbeddingProvider, get_provider
from tamra.ingest.queue import Enqueuer
from tamra.storage import StorageBackend, get_storage


def get_enqueuer(request: Request) -> Enqueuer:
    enqueuer: Enqueuer = request.app.state.enqueuer
    return enqueuer


def storage_dep() -> StorageBackend:
    return get_storage()


def provider_dep() -> EmbeddingProvider:
    return get_provider()


__all__ = ["get_enqueuer", "provider_dep", "storage_dep"]
