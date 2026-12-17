"""Security utilities for OIDC and SAML 2.0: SSRF prevention, XXE-safe XML, PKCE, and X.509."""

import base64
import hashlib
import ipaddress
import secrets
import socket
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

import defusedxml.ElementTree as DefusedET
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from lxml import etree

from app.core.config import Settings
from app.core.exceptions import AppError

_APPROVED_RSA_SHA_DIGESTS = ("sha256", "sha384", "sha512")


def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_external_url(url: str, *, settings: Settings, purpose: str = "SSO URL") -> str:
    """Validate an external SSO/metadata URL against SSRF (scheme + non-internal IP check)."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("https", "http"):
        raise AppError("INVALID_SSO_URL", f"{purpose} must use HTTP/HTTPS.")
    if parsed.scheme != "https" and not settings.sso_allow_insecure_test_urls:
        raise AppError("INVALID_SSO_URL", f"{purpose} must use HTTPS.")
    hostname = parsed.hostname
    if not hostname:
        raise AppError("INVALID_SSO_URL", f"{purpose} is missing a valid hostname.")

    if settings.sso_allow_insecure_test_urls:
        return url.strip()

    lowered = hostname.lower()
    if lowered in ("localhost", "127.0.0.1", "::1", "0.0.0.0") or lowered.endswith(".local"):  # noqa: S104
        raise AppError("SSRF_BLOCKED", f"{purpose} cannot target localhost or internal hosts.")

    # Literal IP check
    try:
        ip_literal = ipaddress.ip_address(hostname)
        if _is_disallowed_ip(ip_literal):
            raise AppError("SSRF_BLOCKED", f"{purpose} resolves to a restricted IP range.")
        return url.strip()
    except ValueError:
        pass

    # Hostname DNS resolution check
    try:
        addr_infos = socket.getaddrinfo(hostname, None)
    except OSError as exc:
        raise AppError("SSO_DNS_ERROR", f"Unable to resolve {purpose} hostname.") from exc

    for info in addr_infos:
        sockaddr = info[4]
        ip_str = str(sockaddr[0])
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if _is_disallowed_ip(ip_obj):
            raise AppError("SSRF_BLOCKED", f"{purpose} resolves to a restricted network address.")
    return url.strip()


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 PKCE verifier and S256 code_challenge."""
    code_verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return code_verifier, code_challenge


def parse_safe_xml(raw_xml: bytes | str) -> etree._Element:
    """Parse XML strictly rejecting DTDs, external entities (XXE), and billion-laughs payloads."""
    xml_bytes = raw_xml.encode("utf-8") if isinstance(raw_xml, str) else raw_xml
    if len(xml_bytes) > 2 * 1024 * 1024:
        raise AppError("INVALID_SAML_XML", "XML payload exceeds maximum allowed size.")
    if b"<!DOCTYPE" in xml_bytes.upper() or b"<!ENTITY" in xml_bytes.upper():
        raise AppError("MALICIOUS_XML", "DTD and ENTITY declarations are strictly prohibited.")
    try:
        # 1. Pre-validate with defusedxml (blocks external entities and entity expansion)
        DefusedET.fromstring(xml_bytes, forbid_dtd=True, forbid_entities=True, forbid_external=True)
        # 2. Parse into lxml with network/DTD/entity resolution disabled
        parser = etree.XMLParser(
            resolve_entities=False,
            no_network=True,
            dtd_validation=False,
            load_dtd=False,
            huge_tree=False,
        )
        root = etree.fromstring(xml_bytes, parser=parser)
        if root is None:
            raise AppError("INVALID_SAML_XML", "Empty XML document.")
        return root
    except AppError:
        raise
    except Exception as exc:
        raise AppError("INVALID_SAML_XML", "Malformed or unsafe XML payload.") from exc


def validate_x509_certificate(cert_pem: str) -> tuple[str, str, datetime]:
    """Parse an X.509 PEM certificate and return (normalized_pem, sha256_fingerprint, not_after)."""
    try:
        cert = x509.load_pem_x509_certificate(cert_pem.encode("utf-8"))
    except ValueError as exc:
        raise AppError("INVALID_CERTIFICATE", "Invalid X.509 PEM certificate.") from exc
    fingerprint = cert.fingerprint(hashes.SHA256()).hex()
    normalized = cert.public_bytes(serialization.Encoding.PEM).decode("utf-8")
    not_after = cert.not_valid_after_utc
    if not_after <= datetime.now(UTC):
        raise AppError("EXPIRED_CERTIFICATE", "X.509 certificate has already expired.")
    return normalized, fingerprint, not_after


def generate_sp_signing_keypair(*, common_name: str, valid_days: int = 730) -> tuple[str, str, str]:
    """Generate an RSA-2048 X.509 signing keypair for SAML Service Provider operations.

    Returns (private_key_pem, cert_pem, sha256_fingerprint).
    """
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Universal Business Platform"),
            x509.NameAttribute(NameOID.COMMON_NAME, common_name[:64]),
        ]
    )
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=valid_days))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(private_key, hashes.SHA256())
    )
    priv_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    cert_pem = cert.public_bytes(serialization.Encoding.PEM).decode("utf-8")
    fingerprint = cert.fingerprint(hashes.SHA256()).hex()
    return priv_pem, cert_pem, fingerprint
