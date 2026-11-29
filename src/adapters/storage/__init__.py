"""Adaptadores concretos de armazenamento de arquivos e mídia."""

from src.adapters.storage.media_storage import (
    LocalMediaStorageAdapter,
    S3MediaStorageAdapter,
    get_media_storage,
)

__all__ = [
    "LocalMediaStorageAdapter",
    "S3MediaStorageAdapter",
    "get_media_storage",
]
