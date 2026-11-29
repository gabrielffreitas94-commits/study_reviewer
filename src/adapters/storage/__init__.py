"""Adaptadores concretos de armazenamento de arquivos e mídia."""

from src.adapters.storage.media_storage import (
    DatabaseMediaStorageAdapter,
    LocalMediaStorageAdapter,
    get_media_storage,
)

__all__ = [
    "DatabaseMediaStorageAdapter",
    "LocalMediaStorageAdapter",
    "get_media_storage",
]
