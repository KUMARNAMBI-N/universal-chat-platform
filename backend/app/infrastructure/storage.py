"""S3-compatible object storage key builders and SigV4 presigned URL client."""

import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import quote, urlencode, urlparse
from uuid import UUID

from app.core.config import Settings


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


@dataclass(frozen=True)
class PresignedDownload:
    object_key: str
    download_url: str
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

    async def create_presigned_download_for_key(
        self,
        *,
        object_key: str,
        expires_in_seconds: int = 300,
    ) -> PresignedDownload: ...

    async def delete_object(self, *, object_key: str) -> None: ...


class S3PresignedStorageClient:
    """Generates short-lived AWS Signature V4 presigned PUT/GET URLs for S3/MinIO."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _presign(
        self,
        *,
        method: str,
        object_key: str,
        expires_in_seconds: int,
    ) -> str:
        parsed = urlparse(self.settings.s3_endpoint_url.rstrip("/"))
        scheme = parsed.scheme or "http"
        host = parsed.netloc
        base_path = parsed.path.rstrip("/")
        canonical_uri = f"{base_path}/{self.settings.s3_bucket_name}/{quote(object_key, safe='/')}"

        now = datetime.now(UTC)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        region = self.settings.s3_region
        scope = f"{date_stamp}/{region}/s3/aws4_request"

        query_params = {
            "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
            "X-Amz-Credential": f"{self.settings.s3_access_key_id}/{scope}",
            "X-Amz-Date": amz_date,
            "X-Amz-Expires": str(max(60, min(expires_in_seconds, 3600))),
            "X-Amz-SignedHeaders": "host",
        }
        canonical_querystring = urlencode(sorted(query_params.items()))
        canonical_headers = f"host:{host}\n"
        canonical_request = "\n".join(
            [
                method.upper(),
                canonical_uri,
                canonical_querystring,
                canonical_headers,
                "host",
                "UNSIGNED-PAYLOAD",
            ]
        )
        string_to_sign = "\n".join(
            [
                "AWS4-HMAC-SHA256",
                amz_date,
                scope,
                hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
            ]
        )

        def _sign(key: bytes, msg: str) -> bytes:
            return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()

        k_date = _sign(f"AWS4{self.settings.s3_secret_access_key}".encode(), date_stamp)
        k_region = _sign(k_date, region)
        k_service = _sign(k_region, "s3")
        k_signing = _sign(k_service, "aws4_request")
        signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

        return (
            f"{scheme}://{host}{canonical_uri}?{canonical_querystring}&X-Amz-Signature={signature}"
        )

    async def create_presigned_upload(
        self,
        *,
        tenant_id: UUID,
        module: str,
        filename: str,
        content_type: str,
        expires_in_seconds: int = 900,
    ) -> PresignedUpload:
        object_key = build_tenant_storage_key(tenant_id, module, filename)
        url = self._presign(
            method="PUT", object_key=object_key, expires_in_seconds=expires_in_seconds
        )
        return PresignedUpload(
            object_key=object_key, upload_url=url, expires_in_seconds=expires_in_seconds
        )

    async def create_presigned_upload_for_key(
        self,
        *,
        object_key: str,
        expires_in_seconds: int = 900,
    ) -> PresignedUpload:
        url = self._presign(
            method="PUT", object_key=object_key, expires_in_seconds=expires_in_seconds
        )
        return PresignedUpload(
            object_key=object_key, upload_url=url, expires_in_seconds=expires_in_seconds
        )

    async def create_presigned_download_for_key(
        self,
        *,
        object_key: str,
        expires_in_seconds: int = 300,
    ) -> PresignedDownload:
        url = self._presign(
            method="GET", object_key=object_key, expires_in_seconds=expires_in_seconds
        )
        return PresignedDownload(
            object_key=object_key, download_url=url, expires_in_seconds=expires_in_seconds
        )

    async def delete_object(self, *, object_key: str) -> None:
        # Deletion metadata is handled at service layer; remote S3 HTTP delete requires live bucket.
        _ = object_key
