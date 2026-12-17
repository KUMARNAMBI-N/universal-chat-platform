"""Standards-based SAML 2.0 Service Provider: metadata, rollover, XXE/XSW safety & SLO."""

import base64
import uuid as uuid_lib
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import httpx
import structlog
from cryptography import x509
from lxml import etree
from signxml.algorithms import (
    CanonicalizationMethod,
    DigestAlgorithm,
    SignatureConstructionMethod,
    SignatureMethod,
)
from signxml.signer import XMLSigner
from signxml.verifier import SignatureConfiguration, XMLVerifier
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import (
    AppError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from app.core.security import (
    decrypt_secret,
    encrypt_secret,
    generate_opaque_token,
    hash_opaque_token,
)
from app.core.tenant_context import apply_tenant_rls_context
from app.modules.identity.models import (
    ExternalIdentityProvider,
    SSOAuthTransaction,
    SSOReplayCache,
    UserSession,
)
from app.modules.identity.schemas import AuthTokenResponse
from app.modules.identity.security_events import record_security_event
from app.modules.identity.sso_security import (
    generate_sp_signing_keypair,
    parse_safe_xml,
    validate_external_url,
    validate_x509_certificate,
)
from app.modules.identity.sso_unified import UnifiedSSOService, extract_mapped_attributes

NS_SAML2P = "urn:oasis:names:tc:SAML:2.0:protocol"
NS_SAML2 = "urn:oasis:names:tc:SAML:2.0:assertion"
NS_MD = "urn:oasis:names:tc:SAML:2.0:metadata"
NS_DS = "http://www.w3.org/2000/09/xmldsig#"
STATUS_SUCCESS = "urn:oasis:names:tc:SAML:2.0:status:Success"

_STRICT_SAML_SIG_CONFIG = SignatureConfiguration(
    require_x509=True,
    location="./",
    expect_references=1,
    signature_methods=frozenset(
        {
            SignatureMethod.RSA_SHA256,
            SignatureMethod.RSA_SHA384,
            SignatureMethod.RSA_SHA512,
            SignatureMethod.ECDSA_SHA256,
            SignatureMethod.ECDSA_SHA384,
            SignatureMethod.ECDSA_SHA512,
        }
    ),
    digest_algorithms=frozenset(
        {
            DigestAlgorithm.SHA256,
            DigestAlgorithm.SHA384,
            DigestAlgorithm.SHA512,
        }
    ),
    default_reference_c14n_method=CanonicalizationMethod.EXCLUSIVE_XML_CANONICALIZATION_1_0,
)


def _strip_pem_headers(pem: str) -> str:
    lines = [
        line.strip()
        for line in pem.splitlines()
        if line.strip() and not line.strip().startswith("-----")
    ]
    return "".join(lines)


def _wrap_cert_b64_as_pem(b64_text: str) -> str:
    clean = "".join(b64_text.split())
    der = base64.b64decode(clean, validate=True)
    cert = x509.load_der_x509_certificate(der)
    from cryptography.hazmat.primitives import serialization

    return cert.public_bytes(serialization.Encoding.PEM).decode("utf-8")


def _parse_saml_datetime(raw: str | None) -> datetime | None:
    if not raw:
        return None
    text_val = raw.strip()
    if text_val.endswith("Z"):
        text_val = text_val[:-1] + "+00:00"
    dt = datetime.fromisoformat(text_val)
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


class SAMLService:
    """Standards-based SAML 2.0 Service Provider with XSW/XXE protection and cert rollover."""

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        *,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self._http_transport = http_transport
        self.unified = UnifiedSSOService(session, settings)

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=self._http_transport,
            timeout=float(self.settings.oidc_http_timeout_seconds),
            follow_redirects=False,
        )

    def _default_sp_entity_id(self, provider: ExternalIdentityProvider, base_url: str = "") -> str:
        if provider.sp_entity_id:
            return provider.sp_entity_id
        prefix = base_url.rstrip("/") if base_url else "https://platform.ubp.local"
        return f"{prefix}/api/v1/auth/sso/saml/{provider.id}/metadata"

    def _default_acs_url(self, provider: ExternalIdentityProvider, base_url: str = "") -> str:
        prefix = base_url.rstrip("/") if base_url else "https://platform.ubp.local"
        return f"{prefix}/api/v1/auth/sso/saml/acs/{provider.id}"

    def _default_slo_url(self, provider: ExternalIdentityProvider, base_url: str = "") -> str:
        prefix = base_url.rstrip("/") if base_url else "https://platform.ubp.local"
        return f"{prefix}/api/v1/auth/sso/saml/{provider.id}/slo"

    async def ensure_sp_signing_keypair(
        self, provider: ExternalIdentityProvider, *, force_rotate: bool = False
    ) -> tuple[str, str]:
        """Generate or rotate RSA-2048 X.509 signing keypair for this SAML SP."""
        if not force_rotate and provider.sp_private_key_encrypted and provider.sp_certificate_pem:
            return (
                decrypt_secret(provider.sp_private_key_encrypted, self.settings),
                provider.sp_certificate_pem,
            )

        priv_pem, cert_pem, fingerprint = generate_sp_signing_keypair(
            common_name=f"ubp-sp-{provider.code}"
        )
        provider.sp_private_key_encrypted = encrypt_secret(priv_pem, self.settings)
        provider.sp_certificate_pem = cert_pem
        meta = dict(provider.metadata_json or {})
        meta["sp_cert_fingerprint"] = fingerprint
        meta["sp_cert_rotated_at"] = datetime.now(UTC).isoformat()
        provider.metadata_json = meta
        await self.session.flush()
        return priv_pem, cert_pem

    async def rotate_sp_keypair(
        self,
        *,
        provider_id: UUID,
        tenant_id: UUID | None,
        actor_id: UUID,
    ) -> ExternalIdentityProvider:
        provider = await self._require_saml_provider(provider_id, tenant_id=tenant_id)
        await self.ensure_sp_signing_keypair(provider, force_rotate=True)
        await record_security_event(
            self.session,
            event_type="sso.saml.sp_keypair_rotated",
            severity="warning",
            result="success",
            actor_id=actor_id,
            tenant_id=provider.tenant_id,
            details={"provider_id": str(provider.id)},
        )
        return provider

    async def generate_sp_metadata(
        self, provider: ExternalIdentityProvider, *, base_url: str = ""
    ) -> str:
        """Generate SAML 2.0 Service Provider EntityDescriptor XML."""
        entity_id = self._default_sp_entity_id(provider, base_url=base_url)
        acs_url = self._default_acs_url(provider, base_url=base_url)
        slo_url = self._default_slo_url(provider, base_url=base_url)

        root = etree.Element(
            f"{{{NS_MD}}}EntityDescriptor",
            nsmap={"md": NS_MD, "ds": NS_DS},
            entityID=entity_id,
        )
        sp_sso = etree.SubElement(
            root,
            f"{{{NS_MD}}}SPSSODescriptor",
            AuthnRequestsSigned="true" if provider.sp_certificate_pem else "false",
            WantAssertionsSigned="true" if provider.require_signed_assertions else "false",
            protocolSupportEnumeration=NS_SAML2P,
        )
        if provider.sp_certificate_pem:
            for use in ("signing", "encryption"):
                kd = etree.SubElement(sp_sso, f"{{{NS_MD}}}KeyDescriptor", use=use)
                ki = etree.SubElement(kd, f"{{{NS_DS}}}KeyInfo")
                xd = etree.SubElement(ki, f"{{{NS_DS}}}X509Data")
                xc = etree.SubElement(xd, f"{{{NS_DS}}}X509Certificate")
                xc.text = _strip_pem_headers(provider.sp_certificate_pem)

        nid = etree.SubElement(sp_sso, f"{{{NS_MD}}}NameIDFormat")
        nid.text = "urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress"

        etree.SubElement(
            sp_sso,
            f"{{{NS_MD}}}SingleLogoutService",
            Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST",
            Location=slo_url,
        )
        etree.SubElement(
            sp_sso,
            f"{{{NS_MD}}}AssertionConsumerService",
            Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST",
            Location=acs_url,
            index="0",
            isDefault="true",
        )
        return str(
            etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True).decode(
                "utf-8"
            )
        )

    async def import_idp_metadata(
        self,
        *,
        provider_id: UUID,
        tenant_id: UUID | None,
        actor_id: UUID,
        metadata_xml: str | None = None,
        metadata_url: str | None = None,
    ) -> ExternalIdentityProvider:
        """Parse IdP SAML 2.0 metadata XML or URL (SSRF/XXE protected) and configure SSO/certs."""
        provider = await self._require_saml_provider(provider_id, tenant_id=tenant_id)

        raw_xml = metadata_xml
        if not raw_xml and metadata_url:
            clean_url = validate_external_url(
                metadata_url, settings=self.settings, purpose="SAML IdP metadata URL"
            )
            try:
                async with self._client() as client:
                    resp = await client.get(clean_url)
                    resp.raise_for_status()
                    raw_xml = resp.text
                    provider.metadata_url = clean_url
            except Exception as exc:
                provider.health_status = "unhealthy"
                provider.last_checked_at = datetime.now(UTC)
                provider.last_error = f"SAML metadata fetch failed: {type(exc).__name__}"[:500]
                await self.session.flush()
                raise AppError(
                    "SAML_METADATA_UNAVAILABLE",
                    "Unable to fetch SAML IdP metadata.",
                    status_code=502,
                ) from exc

        if not raw_xml:
            raise AppError("INVALID_REQUEST", "Provide metadata_xml or metadata_url.")

        doc = parse_safe_xml(raw_xml)
        entity_el = doc
        if doc.tag == f"{{{NS_MD}}}EntitiesDescriptor":
            found = doc.find(f"{{{NS_MD}}}EntityDescriptor")
            if found is None:
                raise AppError("INVALID_SAML_METADATA", "No EntityDescriptor found in metadata.")
            entity_el = found
        elif doc.tag != f"{{{NS_MD}}}EntityDescriptor":
            raise AppError("INVALID_SAML_METADATA", "Root element must be EntityDescriptor.")

        entity_id = (entity_el.get("entityID") or "").strip()
        if entity_id:
            provider.issuer_url = entity_id

        idp_desc = entity_el.find(f"{{{NS_MD}}}IDPSSODescriptor")
        if idp_desc is None:
            raise AppError("INVALID_SAML_METADATA", "Metadata missing IDPSSODescriptor.")

        # Extract SSO & SLO endpoints (prefer HTTP-Redirect then HTTP-POST)
        sso_loc: str | None = None
        for sso_el in idp_desc.findall(f"{{{NS_MD}}}SingleSignOnService"):
            binding = sso_el.get("Binding", "")
            loc = sso_el.get("Location", "")
            if loc and ("HTTP-Redirect" in binding or sso_loc is None):
                sso_loc = validate_external_url(loc, settings=self.settings, purpose="SAML SSO URL")
                if "HTTP-Redirect" in binding:
                    break
        if sso_loc:
            provider.sso_url = sso_loc

        slo_loc: str | None = None
        for slo_el in idp_desc.findall(f"{{{NS_MD}}}SingleLogoutService"):
            loc = slo_el.get("Location", "")
            if loc:
                slo_loc = validate_external_url(loc, settings=self.settings, purpose="SAML SLO URL")
                break
        if slo_loc:
            provider.slo_url = slo_loc

        # Extract valid X.509 signing certs
        certs: list[dict[str, Any]] = []
        seen_fp: set[str] = set()
        for kd in idp_desc.findall(f"{{{NS_MD}}}KeyDescriptor"):
            use = kd.get("use", "signing")
            if use not in ("signing", ""):
                continue
            for x509_el in kd.findall(f".//{{{NS_DS}}}X509Certificate"):
                if not x509_el.text:
                    continue
                pem = _wrap_cert_b64_as_pem(x509_el.text)
                norm_pem, fp, not_after = validate_x509_certificate(pem)
                if fp not in seen_fp:
                    seen_fp.add(fp)
                    certs.append(
                        {
                            "fingerprint": fp,
                            "pem": norm_pem,
                            "is_primary": len(certs) == 0,
                            "not_after": not_after.isoformat(),
                            "added_at": datetime.now(UTC).isoformat(),
                        }
                    )
        if not certs:
            raise AppError(
                "INVALID_SAML_METADATA",
                "SAML IdP metadata contained no valid signing certificates.",
            )

        provider.idp_certificates = certs
        provider.health_status = "healthy"
        provider.last_checked_at = datetime.now(UTC)
        provider.last_error = None
        await self.session.flush()
        await record_security_event(
            self.session,
            event_type="sso.saml.metadata_imported",
            severity="warning",
            result="success",
            actor_id=actor_id,
            tenant_id=provider.tenant_id,
            details={"provider_id": str(provider.id), "cert_count": len(certs)},
        )
        return provider

    async def add_idp_certificate(
        self,
        *,
        provider_id: UUID,
        tenant_id: UUID | None,
        actor_id: UUID,
        certificate_pem: str,
        is_primary: bool = False,
    ) -> ExternalIdentityProvider:
        """Add an IdP signing certificate for zero-downtime rollover."""
        provider = await self._require_saml_provider(provider_id, tenant_id=tenant_id)
        norm_pem, fp, not_after = validate_x509_certificate(certificate_pem)
        certs = list(provider.idp_certificates or [])
        if any(c.get("fingerprint") == fp for c in certs):
            raise ConflictError("Certificate fingerprint already configured on this provider.")
        if is_primary:
            for c in certs:
                c["is_primary"] = False
        certs.append(
            {
                "fingerprint": fp,
                "pem": norm_pem,
                "is_primary": is_primary or len(certs) == 0,
                "not_after": not_after.isoformat(),
                "added_at": datetime.now(UTC).isoformat(),
            }
        )
        provider.idp_certificates = certs
        await self.session.flush()
        await record_security_event(
            self.session,
            event_type="sso.saml.certificate_added",
            severity="warning",
            result="success",
            actor_id=actor_id,
            tenant_id=provider.tenant_id,
            details={"provider_id": str(provider.id), "fingerprint": fp[:16]},
        )
        return provider

    async def initiate_sso(
        self,
        provider_id: UUID,
        *,
        base_url: str = "",
        relay_state: str | None = None,
        tenant_id: UUID | None = None,
        ip_address: str | None = None,
    ) -> dict[str, Any]:
        """Build SAML 2.0 AuthnRequest (signed if SP keypair configured) and store state."""
        await self.session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        provider = await self.session.get(ExternalIdentityProvider, provider_id)
        if provider is None or not provider.is_active or provider.protocol != "saml":
            raise NotFoundError("Active SAML provider not found.")
        if tenant_id is not None and provider.tenant_id != tenant_id:
            raise NotFoundError("Active SAML provider not found.")
        if provider.tenant_id is not None:
            await apply_tenant_rls_context(
                self.session, tenant_id=provider.tenant_id, scope="tenant"
            )

        if not provider.sso_url:
            raise AppError("SAML_NOT_CONFIGURED", "SAML provider is missing sso_url.")
        sso_url = validate_external_url(
            provider.sso_url, settings=self.settings, purpose="SAML SSO URL"
        )

        request_id = f"_id_{uuid_lib.uuid4().hex}"
        issue_instant = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        sp_entity_id = self._default_sp_entity_id(provider, base_url=base_url)
        acs_url = self._default_acs_url(provider, base_url=base_url)

        authn_req = etree.Element(
            f"{{{NS_SAML2P}}}AuthnRequest",
            nsmap={"samlp": NS_SAML2P, "saml": NS_SAML2},
            ID=request_id,
            Version="2.0",
            IssueInstant=issue_instant,
            Destination=sso_url,
            AssertionConsumerServiceURL=acs_url,
            ProtocolBinding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST",
        )
        issuer_el = etree.SubElement(authn_req, f"{{{NS_SAML2}}}Issuer")
        issuer_el.text = sp_entity_id
        etree.SubElement(
            authn_req,
            f"{{{NS_SAML2P}}}NameIDPolicy",
            Format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress",
            AllowCreate="true",
        )

        if provider.sp_private_key_encrypted and provider.sp_certificate_pem:
            priv_pem = decrypt_secret(provider.sp_private_key_encrypted, self.settings)
            authn_req = XMLSigner(
                method=SignatureConstructionMethod.enveloped,
                signature_algorithm=SignatureMethod.RSA_SHA256,
                digest_algorithm=DigestAlgorithm.SHA256,
                c14n_algorithm=CanonicalizationMethod.EXCLUSIVE_XML_CANONICALIZATION_1_0,
            ).sign(
                authn_req,
                key=priv_pem,
                cert=provider.sp_certificate_pem,
                reference_uri=f"#{request_id}",
                id_attribute="ID",
            )

        xml_bytes = etree.tostring(authn_req, encoding="UTF-8")
        saml_request_b64 = base64.b64encode(xml_bytes).decode("ascii")
        state = generate_opaque_token(24)
        expires_at = datetime.now(UTC) + timedelta(minutes=10)

        self.session.add(
            SSOAuthTransaction(
                provider_id=provider.id,
                tenant_id=provider.tenant_id,
                protocol="saml",
                flow_type="sp_initiated",
                state_hash=hash_opaque_token(state),
                request_id=request_id,
                redirect_uri=acs_url,
                relay_state=relay_state or state,
                expires_at=expires_at,
            )
        )
        await self.session.flush()

        query: dict[str, str] = {"SAMLRequest": saml_request_b64}
        if relay_state or state:
            query["RelayState"] = relay_state or state
        redirect_url = f"{sso_url}?{urlencode(query)}"

        await record_security_event(
            self.session,
            event_type="sso.saml.initiated",
            severity="info",
            result="success",
            tenant_id=provider.tenant_id,
            ip_address=ip_address,
            details={"provider_id": str(provider.id)},
        )
        return {
            "provider_id": provider.id,
            "protocol": "saml",
            "authorization_url": redirect_url,
            "saml_request": saml_request_b64,
            "request_id": request_id,
            "state": state,
            "expires_at": expires_at,
        }

    async def process_acs_response(
        self,
        *,
        provider_id: UUID,
        saml_response_b64: str,
        expected_acs_url: str,
        relay_state: str | None = None,
        base_url: str = "",
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> AuthTokenResponse:
        """Verify SAML 2.0 Response (XXE/XSW-safe, replay-protected, rollover-ready)."""
        await self.session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        provider = await self.session.get(ExternalIdentityProvider, provider_id)
        if provider is None or not provider.is_active or provider.protocol != "saml":
            raise NotFoundError("Active SAML provider not found.")
        if provider.tenant_id is not None:
            await apply_tenant_rls_context(
                self.session, tenant_id=provider.tenant_id, scope="tenant"
            )

        try:
            xml_bytes = base64.b64decode(saml_response_b64.strip(), validate=True)
        except Exception as exc:
            raise UnauthorizedError("Invalid Base64 SAMLResponse payload.") from exc

        root = parse_safe_xml(xml_bytes)
        if root.tag != f"{{{NS_SAML2P}}}Response":
            raise UnauthorizedError("Invalid SAMLResponse root element.")

        self._assert_unique_xml_ids(root)
        # Reject XSW structural tricks where multiple Assertion elements exist anywhere in payload
        all_assertions = root.findall(f".//{{{NS_SAML2}}}Assertion")
        if len(all_assertions) != 1:
            raise UnauthorizedError("SAMLResponse must contain exactly one Assertion.")

        verified_response, verified_assertion = self._verify_saml_signatures(
            root, provider=provider
        )
        response_el = verified_response if verified_response is not None else root
        assertion_el = verified_assertion if verified_assertion is not None else all_assertions[0]

        if (
            provider.require_signed_assertions
            and verified_response is None
            and verified_assertion is None
        ):
            raise UnauthorizedError("Signed SAML Response or Assertion is required.")

        # Ensure the verified assertion is a direct child of the verified response
        if verified_response is not None and assertion_el.getparent() is not verified_response:
            raise UnauthorizedError(
                "Assertion structural placement mismatch inside verified Response."
            )

        # Validate Response StatusCode
        status_code_el = response_el.find(f"{{{NS_SAML2P}}}Status/{{{NS_SAML2P}}}StatusCode")
        if status_code_el is None or status_code_el.get("Value") != STATUS_SUCCESS:
            raise UnauthorizedError("SAML IdP returned a non-success authentication status.")

        # Validate Destination
        destination = response_el.get("Destination")
        if destination and destination.rstrip("/") != expected_acs_url.rstrip("/"):
            raise UnauthorizedError("SAMLResponse Destination does not match ACS URL.")

        # Validate Issuer (Response & Assertion)
        expected_issuer = provider.issuer_url.strip()
        resp_issuer = response_el.findtext(f"{{{NS_SAML2}}}Issuer")
        if resp_issuer and resp_issuer.strip() != expected_issuer:
            raise UnauthorizedError("SAMLResponse Issuer mismatch.")
        assertion_issuer = assertion_el.findtext(f"{{{NS_SAML2}}}Issuer")
        if not assertion_issuer or assertion_issuer.strip() != expected_issuer:
            raise UnauthorizedError("SAML Assertion Issuer mismatch.")

        # Validate InResponseTo (SP-initiated vs IdP-initiated gate)
        in_response_to = response_el.get("InResponseTo")
        now = datetime.now(UTC)
        skew = timedelta(seconds=self.settings.sso_clock_skew_seconds)

        if in_response_to:
            txn = (
                await self.session.execute(
                    select(SSOAuthTransaction)
                    .where(
                        SSOAuthTransaction.provider_id == provider.id,
                        SSOAuthTransaction.protocol == "saml",
                        SSOAuthTransaction.request_id == in_response_to,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if txn is None or txn.used_at is not None or txn.expires_at <= now:
                raise UnauthorizedError(
                    "Invalid, expired, or already-used SAML InResponseTo request."
                )
            txn.used_at = now
            await self.session.flush()
        else:
            if not provider.allow_idp_initiated:
                raise ForbiddenError("IdP-initiated SAML login is disabled for this provider.")
            if verified_assertion is None and verified_response is None:
                raise UnauthorizedError(
                    "IdP-initiated SAML assertions must be cryptographically signed."
                )

        # Validate Assertion Conditions (NotBefore, NotOnOrAfter, AudienceRestriction)
        conditions = assertion_el.find(f"{{{NS_SAML2}}}Conditions")
        if conditions is None:
            raise UnauthorizedError("SAML Assertion missing Conditions element.")
        not_before = _parse_saml_datetime(conditions.get("NotBefore"))
        not_on_or_after = _parse_saml_datetime(conditions.get("NotOnOrAfter"))
        if not_on_or_after is None:
            raise UnauthorizedError("SAML Assertion missing Conditions NotOnOrAfter.")
        if not_before is not None and now + skew < not_before:
            raise UnauthorizedError("SAML Assertion is not yet valid (NotBefore).")
        if now - skew >= not_on_or_after:
            raise UnauthorizedError("SAML Assertion has expired.")

        sp_entity_id = self._default_sp_entity_id(provider, base_url=base_url)
        audiences = [
            (aud.text or "").strip()
            for aud in conditions.findall(
                f"{{{NS_SAML2}}}AudienceRestriction/{{{NS_SAML2}}}Audience"
            )
        ]
        if sp_entity_id not in audiences:
            raise UnauthorizedError("SAML Assertion AudienceRestriction mismatch.")

        # Validate Subject + SubjectConfirmationData
        subject_el = assertion_el.find(f"{{{NS_SAML2}}}Subject")
        if subject_el is None:
            raise UnauthorizedError("SAML Assertion missing Subject.")
        name_id = (subject_el.findtext(f"{{{NS_SAML2}}}NameID") or "").strip()
        if not name_id:
            raise UnauthorizedError("SAML Assertion missing NameID.")

        subj_conf_data = subject_el.find(
            f"{{{NS_SAML2}}}SubjectConfirmation/{{{NS_SAML2}}}SubjectConfirmationData"
        )
        if subj_conf_data is not None:
            recipient = subj_conf_data.get("Recipient")
            if recipient and recipient.rstrip("/") != expected_acs_url.rstrip("/"):
                raise UnauthorizedError("SAML SubjectConfirmationData Recipient mismatch.")
            sc_not_on_or_after = _parse_saml_datetime(subj_conf_data.get("NotOnOrAfter"))
            if sc_not_on_or_after is not None and now - skew >= sc_not_on_or_after:
                raise UnauthorizedError("SAML SubjectConfirmationData expired.")
            sc_irt = subj_conf_data.get("InResponseTo")
            if in_response_to and sc_irt and sc_irt != in_response_to:
                raise UnauthorizedError("SAML SubjectConfirmationData InResponseTo mismatch.")

        # Replay protection via Assertion ID
        assertion_id = (assertion_el.get("ID") or "").strip()
        if not assertion_id:
            raise UnauthorizedError("SAML Assertion missing ID attribute.")
        try:
            async with self.session.begin_nested():
                self.session.add(
                    SSOReplayCache(
                        provider_id=provider.id,
                        assertion_id=assertion_id,
                        expires_at=not_on_or_after + skew,
                    )
                )
                await self.session.flush()
        except IntegrityError as exc:
            await record_security_event(
                self.session,
                event_type="sso.saml.replay_detected",
                severity="critical",
                result="failure",
                tenant_id=provider.tenant_id,
                ip_address=ip_address,
                details={"provider_id": str(provider.id), "assertion_id": assertion_id[:80]},
            )
            raise UnauthorizedError("SAML Assertion replay detected.") from exc

        # Extract attributes strictly from the verified assertion
        raw_claims: dict[str, Any] = {"name_id": name_id}
        for attr in assertion_el.findall(
            f"{{{NS_SAML2}}}AttributeStatement/{{{NS_SAML2}}}Attribute"
        ):
            attr_name = attr.get("Name")
            if not attr_name:
                continue
            vals = [v.text.strip() for v in attr.findall(f"{{{NS_SAML2}}}AttributeValue") if v.text]
            if vals:
                raw_claims[attr_name] = vals if len(vals) > 1 else vals[0]

        email, email_verified, full_name, normalized_attrs = extract_mapped_attributes(
            raw_claims, provider.attribute_mapping
        )
        if not email and "@" in name_id:
            email = name_id
        # Signed SAML assertion from trusted corporate IdP asserts domain ownership
        if email and "email_verified" not in raw_claims:
            email_verified = True

        return await self.unified.complete_sso_authentication(
            provider=provider,
            external_subject=name_id,
            email=email,
            email_verified=email_verified,
            full_name=full_name,
            attributes=normalized_attrs,
            ip_address=ip_address,
            user_agent=user_agent,
        )

    async def process_slo(
        self,
        *,
        provider_id: UUID,
        user_id: UUID | None = None,
        saml_logout_request_b64: str | None = None,
        ip_address: str | None = None,
    ) -> int:
        """Process SAML Single Logout: verify signed LogoutRequest and revoke sessions."""
        await self.session.execute(text("SELECT set_config('app.current_scope', 'internal', true)"))
        provider = await self.session.get(ExternalIdentityProvider, provider_id)
        if provider is None or provider.protocol != "saml":
            raise NotFoundError("SAML provider not found.")
        if provider.tenant_id is not None:
            await apply_tenant_rls_context(
                self.session, tenant_id=provider.tenant_id, scope="tenant"
            )

        target_name_id: str | None = None
        if saml_logout_request_b64:
            xml_bytes = base64.b64decode(saml_logout_request_b64.strip(), validate=True)
            req_root = parse_safe_xml(xml_bytes)
            if req_root.tag != f"{{{NS_SAML2P}}}LogoutRequest":
                raise UnauthorizedError("Invalid SAML LogoutRequest element.")
            verified_req = self._verify_element_with_provider_certs(req_root, provider=provider)
            if verified_req is None:
                raise UnauthorizedError("SAML LogoutRequest must be validly signed.")
            target_name_id = (verified_req.findtext(f"{{{NS_SAML2}}}NameID") or "").strip() or None

        revoked_count = 0
        now = datetime.now(UTC)
        target_user_ids: list[UUID] = []
        if user_id is not None:
            target_user_ids.append(user_id)
        elif target_name_id is not None:
            from app.modules.identity.models import ExternalIdentity

            links = (
                (
                    await self.session.execute(
                        select(ExternalIdentity.user_id).where(
                            ExternalIdentity.provider_id == provider.id,
                            ExternalIdentity.external_subject == target_name_id,
                            ExternalIdentity.unlinked_at.is_(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
            target_user_ids.extend(links)

        if target_user_ids:
            stmt = (
                update(UserSession)
                .where(
                    UserSession.user_id.in_(target_user_ids),
                    UserSession.revoked_at.is_(None),
                )
                .values(revoked_at=now, revocation_reason="saml_slo")
            )
            if provider.tenant_id is not None:
                stmt = stmt.where(UserSession.tenant_id == provider.tenant_id)
            res = await self.session.execute(stmt)
            revoked_count = int(res.rowcount or 0)  # type: ignore[attr-defined]
            await self.session.flush()

        await record_security_event(
            self.session,
            event_type="sso.saml.slo",
            severity="info",
            result="success",
            actor_id=user_id,
            tenant_id=provider.tenant_id,
            ip_address=ip_address,
            details={"provider_id": str(provider.id), "revoked_sessions": revoked_count},
        )
        return revoked_count

    async def check_health(self, provider: ExternalIdentityProvider) -> tuple[str, str | None]:
        """Validate SAML certificates expiration and metadata/SSO URL health."""
        certs = list(provider.idp_certificates or [])
        if not certs:
            provider.health_status = "unhealthy"
            provider.last_error = "No IdP signing certificates configured."
        else:
            valid = 0
            for item in certs:
                pem = item.get("pem")
                if isinstance(pem, str):
                    try:
                        validate_x509_certificate(pem)
                        valid += 1
                    except AppError:
                        continue
            if valid == 0:
                provider.health_status = "unhealthy"
                provider.last_error = "All configured IdP certificates are expired or invalid."
            else:
                provider.health_status = "healthy"
                provider.last_error = None
        provider.last_checked_at = datetime.now(UTC)
        await self.session.flush()
        return provider.health_status, provider.last_error

    @staticmethod
    def _assert_unique_xml_ids(root: etree._Element) -> None:
        seen_ids: set[str] = set()
        for el in root.iter():
            el_id = el.get("ID")
            if el_id is not None:
                if el_id in seen_ids:
                    raise UnauthorizedError("Duplicate XML ID detected (potential XSW attack).")
                seen_ids.add(el_id)

    def _verify_saml_signatures(
        self, root: etree._Element, *, provider: ExternalIdentityProvider
    ) -> tuple[etree._Element | None, etree._Element | None]:
        resp_sig = root.find(f"{{{NS_DS}}}Signature")
        verified_resp: etree._Element | None = None
        if resp_sig is not None:
            verified_resp = self._verify_element_with_provider_certs(root, provider=provider)
            if verified_resp is None:
                raise UnauthorizedError("Invalid SAML Response XML signature.")

        assertions = (
            verified_resp.findall(f"{{{NS_SAML2}}}Assertion")
            if verified_resp is not None
            else root.findall(f"{{{NS_SAML2}}}Assertion")
        )
        if len(assertions) != 1:
            raise UnauthorizedError("Expected single Assertion child inside SAML Response.")
        assertion = assertions[0]
        verified_assertion: etree._Element | None = None
        if assertion.find(f"{{{NS_DS}}}Signature") is not None:
            verified_assertion = self._verify_element_with_provider_certs(
                assertion, provider=provider
            )
            if verified_assertion is None:
                raise UnauthorizedError("Invalid SAML Assertion XML signature.")

        return verified_resp, verified_assertion

    def _verify_element_with_provider_certs(
        self, element: etree._Element, *, provider: ExternalIdentityProvider
    ) -> etree._Element | None:
        certs = [c.get("pem") for c in (provider.idp_certificates or []) if isinstance(c, dict)]
        valid_pems: list[str] = []
        for pem in certs:
            if not isinstance(pem, str):
                continue
            try:
                norm_pem, _, _ = validate_x509_certificate(pem)
                valid_pems.append(norm_pem)
            except AppError:
                continue

        if not valid_pems:
            raise UnauthorizedError("No active trusted IdP signing certificates configured.")

        for pem in valid_pems:
            try:
                result = XMLVerifier().verify(
                    element,
                    x509_cert=pem,
                    id_attribute="ID",
                    expect_config=_STRICT_SAML_SIG_CONFIG,
                )
                verify_result = result[0] if isinstance(result, list) else result
                if verify_result.signed_xml is not None:
                    return verify_result.signed_xml
            except Exception as exc:
                structlog.get_logger(__name__).debug(
                    "saml_cert_verification_mismatch", error=type(exc).__name__
                )
                continue
        return None

    async def _require_saml_provider(
        self, provider_id: UUID, *, tenant_id: UUID | None
    ) -> ExternalIdentityProvider:
        provider = await self.session.get(ExternalIdentityProvider, provider_id)
        if provider is None or provider.tenant_id != tenant_id or provider.protocol != "saml":
            raise NotFoundError("SAML identity provider not found.")
        return provider
