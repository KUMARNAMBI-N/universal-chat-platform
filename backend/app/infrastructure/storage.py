from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


def build_tenant_storage_key(tenant_id: UUID, module: str, filename: str) -> str:
    """Enforce tenant-isolated S3 object key prefixing and prevent path traversal."""
    safe_module = module.replace("..", "").strip("/")
    safe_name = filename.replace("..", "").strip("/")
    return f"tenants/{tenant_id}/{safe_module}/{safe_name}"


@dataclass(frozen=True)
class PresignedUpload:
    object_key: str
    upload_url: str
    expires_in_seconds: int


class ObjectStorageClient(Protocol):
    """Contract for S3-compatible object storage (MinIO / AWS S3 / Cloudflare R2)."""

    async def create_presigned_upload(
        self,
        *,
        tenant_id: UUID,
        module: str,
        filename: str,
        content_type: str,
        expires_in_seconds: int = 900,
    ) -> PresignedUpload: ...

    async def delete_object(self, *, object_key: str) -> None: ...
