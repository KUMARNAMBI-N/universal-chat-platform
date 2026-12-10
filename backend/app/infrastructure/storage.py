from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


def build_tenant_storage_key(tenant_id: UUID, module: str, filename: str) -> str:
    """Enforce tenant-isolated S3 object key prefixing and prevent path traversal."""
    safe_module = module.replace("..", "").strip("/")
    safe_name = filename.replace("..", "").strip("/")
    return f"tenants/{tenant_id}/{safe_module}/{safe_name}"


def build_erp_storage_key(company_id: UUID, module: str, entity_id: UUID, filename: str) -> str:
    """Build traversal-safe S3 object key for Plane 1 Internal ERP documents."""
    safe_module = module.replace("..", "").strip("/")
    safe_name = filename.replace("..", "").replace("\\", "/").strip("/")
    base_name = safe_name.split("/")[-1] or "document"
    return f"erp/{company_id}/{safe_module}/{entity_id}/{base_name}"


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
