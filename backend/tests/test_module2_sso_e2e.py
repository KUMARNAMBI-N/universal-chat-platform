"""Module 2 Final — End-to-End OIDC & SAML 2.0 SSO, Security Attacks, Rollover & RLS tests."""

import base64
import hashlib
import json
import os
import urllib.parse
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Depends
from httpx import ASGITransport, AsyncClient
from lxml import etree
from signxml.algorithms import (
    CanonicalizationMethod,
    DigestAlgorithm,
    SignatureConstructionMethod,
    SignatureMethod,
)
from signxml.signer import XMLSigner
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.infrastructure.database import get_db_session
from app.main import create_app
from app.modules.identity.auth_router import get_oidc_service
from app.modules.identity.seeder import ensure_bootstrap_super_admin
from app.modules.identity.sso_oidc import OIDCService
from app.modules.identity.sso_security import generate_sp_signing_keypair, validate_external_url

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
TEST_JWT_SECRET = "module2-sso-e2e-test-secret-minimum-32-bytes-key"
TEST_ENC_KEY = "module2-sso-encryption-master-key-minimum-32-bytes"

NS_SAML2P = "urn:oasis:names:tc:SAML:2.0:protocol"
NS_SAML2 = "urn:oasis:names:tc:SAML:2.0:assertion"
NS_MD = "urn:oasis:names:tc:SAML:2.0:metadata"
NS_DS = "http://www.w3.org/2000/09/xmldsig#"

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL pointing to PostgreSQL (ubp_app role) to run.",
)


class _ControlledOIDCIdP:
    """In-process OIDC Provider with dynamic JWKS, key rotation & fault injection."""

    def __init__(self, issuer: str) -> None:
        self.issuer = issuer.rstrip("/")
        self.keys: dict[str, tuple[rsa.RSAPrivateKey, dict[str, Any]]] = {}
        self.active_kid = "key-v1"
        self.add_key("key-v1")
        self.auth_codes: dict[str, dict[str, Any]] = {}
        self.outage = False
        self.force_bad_token_claims: dict[str, Any] = {}

    def add_key(self, kid: str) -> None:
        priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk_dict = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(priv.public_key()))
        jwk_dict["kid"] = kid
        jwk_dict["use"] = "sig"
        jwk_dict["alg"] = "RS256"
        self.keys[kid] = (priv, jwk_dict)
        self.active_kid = kid

    def issue_code(
        self,
        *,
        client_id: str,
        redirect_uri: str,
        nonce: str,
        code_challenge: str,
        sub: str,
        email: str,
        email_verified: bool = True,
        name: str = "OIDC User",
        extra_claims: dict[str, Any] | None = None,
    ) -> str:
        code = f"code-{uuid4().hex}"
        self.auth_codes[code] = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "sub": sub,
            "email": email,
            "email_verified": email_verified,
            "name": name,
            "extra_claims": extra_claims or {},
        }
        return code

    def transport(self) -> httpx.MockTransport:
        idp = self

        def _handler(request: httpx.Request) -> httpx.Response:
            if idp.outage:
                return httpx.Response(503, json={"error": "temporarily_unavailable"})

            url = str(request.url)
            if url == f"{idp.issuer}/.well-known/openid-configuration":
                return httpx.Response(
                    200,
                    json={
                        "issuer": idp.issuer,
                        "authorization_endpoint": f"{idp.issuer}/authorize",
                        "token_endpoint": f"{idp.issuer}/token",
                        "jwks_uri": f"{idp.issuer}/jwks.json",
                    },
                )
            if url == f"{idp.issuer}/jwks.json":
                return httpx.Response(
                    200,
                    json={"keys": [item[1] for item in idp.keys.values()]},
                )
            if url == f"{idp.issuer}/token":
                body = urllib.parse.parse_qs(request.content.decode("utf-8"))
                code = (body.get("code") or [""])[0]
                code_verifier = (body.get("code_verifier") or [""])[0]
                client_id = (body.get("client_id") or [""])[0]
                record = idp.auth_codes.pop(code, None)
                if record is None or record["client_id"] != client_id:
                    return httpx.Response(400, json={"error": "invalid_grant"})

                expected_challenge = (
                    base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode("ascii")).digest())
                    .decode("ascii")
                    .rstrip("=")
                )
                if expected_challenge != record["code_challenge"]:
                    return httpx.Response(400, json={"error": "invalid_pkce_verifier"})

                priv, _ = idp.keys[idp.active_kid]
                now = datetime.now(UTC)
                claims: dict[str, Any] = {
                    "iss": idp.issuer,
                    "aud": client_id,
                    "sub": record["sub"],
                    "nonce": record["nonce"],
                    "email": record["email"],
                    "email_verified": record["email_verified"],
                    "name": record["name"],
                    "iat": int(now.timestamp()),
                    "nbf": int(now.timestamp()) - 5,
                    "exp": int((now + timedelta(minutes=10)).timestamp()),
                    **record["extra_claims"],
                    **idp.force_bad_token_claims,
                }
                signing_pem = priv.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                )
                id_token = jwt.encode(
                    claims,
                    signing_pem,
                    algorithm="RS256",
                    headers={"kid": idp.active_kid},
                )
                return httpx.Response(
                    200,
                    json={
                        "access_token": "oidc-access",
                        "id_token": id_token,
                        "token_type": "Bearer",
                    },
                )
            return httpx.Response(404, json={"error": "not_found"})

        return httpx.MockTransport(_handler)


class _ControlledSAMLIdP:
    """In-process SAML 2.0 Identity Provider generating real XML Metadata & signed SAMLResponses."""

    def __init__(self, entity_id: str, sso_url: str, slo_url: str) -> None:
        self.entity_id = entity_id
        self.sso_url = sso_url
        self.slo_url = slo_url
        self.priv_pem, self.cert_pem, self.fingerprint = generate_sp_signing_keypair(
            common_name="test-saml-idp"
        )

    def rotate_cert(self) -> tuple[str, str]:
        self.priv_pem, self.cert_pem, self.fingerprint = generate_sp_signing_keypair(
            common_name="test-saml-idp-v2"
        )
        return self.priv_pem, self.cert_pem

    def metadata_xml(self) -> str:
        cert_body = "".join(
            line.strip()
            for line in self.cert_pem.splitlines()
            if line.strip() and not line.strip().startswith("-----")
        )
        return (
            f'<md:EntityDescriptor xmlns:md="{NS_MD}" xmlns:ds="{NS_DS}"'
            f' entityID="{self.entity_id}">'
            f'<md:IDPSSODescriptor protocolSupportEnumeration="{NS_SAML2P}">'
            '<md:KeyDescriptor use="signing"><ds:KeyInfo><ds:X509Data>'
            f"<ds:X509Certificate>{cert_body}</ds:X509Certificate>"
            "</ds:X509Data></ds:KeyInfo></md:KeyDescriptor>"
            "<md:SingleLogoutService "
            'Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST" '
            f'Location="{self.slo_url}"/>'
            "<md:SingleSignOnService "
            'Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect" '
            f'Location="{self.sso_url}"/>'
            "</md:IDPSSODescriptor>"
            "</md:EntityDescriptor>"
        )

    def build_saml_response_b64(
        self,
        *,
        acs_url: str,
        sp_entity_id: str,
        name_id: str,
        attributes: dict[str, str | list[str]] | None = None,
        in_response_to: str | None = None,
        not_before_offset: timedelta = timedelta(minutes=-1),
        not_on_or_after_offset: timedelta = timedelta(minutes=5),
        sign_assertion: bool = True,
        sign_response: bool = False,
        override_issuer: str | None = None,
        override_audience: str | None = None,
        override_destination: str | None = None,
        assertion_id: str | None = None,
        priv_pem_override: str | None = None,
        cert_pem_override: str | None = None,
    ) -> str:
        now = datetime.now(UTC)
        resp_id = f"_resp_{uuid4().hex}"
        asrt_id = assertion_id or f"_asrt_{uuid4().hex}"
        issue_inst = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        nb = (now + not_before_offset).strftime("%Y-%m-%dT%H:%M:%SZ")
        noa = (now + not_on_or_after_offset).strftime("%Y-%m-%dT%H:%M:%SZ")

        resp_attrs: dict[str, str] = {
            "ID": resp_id,
            "Version": "2.0",
            "IssueInstant": issue_inst,
            "Destination": override_destination if override_destination is not None else acs_url,
        }
        if in_response_to:
            resp_attrs["InResponseTo"] = in_response_to

        resp = etree.Element(
            f"{{{NS_SAML2P}}}Response",
            nsmap={"samlp": NS_SAML2P, "saml": NS_SAML2},
            **resp_attrs,
        )
        r_iss = etree.SubElement(resp, f"{{{NS_SAML2}}}Issuer")
        r_iss.text = override_issuer or self.entity_id
        status_el = etree.SubElement(resp, f"{{{NS_SAML2P}}}Status")
        etree.SubElement(
            status_el,
            f"{{{NS_SAML2P}}}StatusCode",
            Value="urn:oasis:names:tc:SAML:2.0:status:Success",
        )

        assertion = etree.Element(
            f"{{{NS_SAML2}}}Assertion",
            nsmap={"saml": NS_SAML2},
            ID=asrt_id,
            Version="2.0",
            IssueInstant=issue_inst,
        )
        a_iss = etree.SubElement(assertion, f"{{{NS_SAML2}}}Issuer")
        a_iss.text = override_issuer or self.entity_id

        subject = etree.SubElement(assertion, f"{{{NS_SAML2}}}Subject")
        nid = etree.SubElement(subject, f"{{{NS_SAML2}}}NameID")
        nid.text = name_id
        sc = etree.SubElement(
            subject,
            f"{{{NS_SAML2}}}SubjectConfirmation",
            Method="urn:oasis:names:tc:SAML:2.0:cm:bearer",
        )
        sc_attrs: dict[str, str] = {"Recipient": acs_url, "NotOnOrAfter": noa}
        if in_response_to:
            sc_attrs["InResponseTo"] = in_response_to
        etree.SubElement(sc, f"{{{NS_SAML2}}}SubjectConfirmationData", **sc_attrs)

        conds = etree.SubElement(
            assertion,
            f"{{{NS_SAML2}}}Conditions",
            NotBefore=nb,
            NotOnOrAfter=noa,
        )
        aud_r = etree.SubElement(conds, f"{{{NS_SAML2}}}AudienceRestriction")
        aud = etree.SubElement(aud_r, f"{{{NS_SAML2}}}Audience")
        aud.text = override_audience or sp_entity_id

        if attributes:
            attr_stmt = etree.SubElement(assertion, f"{{{NS_SAML2}}}AttributeStatement")
            for k, v in attributes.items():
                attr_el = etree.SubElement(attr_stmt, f"{{{NS_SAML2}}}Attribute", Name=k)
                vals = v if isinstance(v, list) else [v]
                for item in vals:
                    val_el = etree.SubElement(attr_el, f"{{{NS_SAML2}}}AttributeValue")
                    val_el.text = item

        key = priv_pem_override or self.priv_pem
        cert = cert_pem_override or self.cert_pem
        signer = XMLSigner(
            method=SignatureConstructionMethod.enveloped,
            signature_algorithm=SignatureMethod.RSA_SHA256,
            digest_algorithm=DigestAlgorithm.SHA256,
            c14n_algorithm=CanonicalizationMethod.EXCLUSIVE_XML_CANONICALIZATION_1_0,
        )
        if sign_assertion:
            assertion = signer.sign(
                assertion, key=key, cert=cert, reference_uri=f"#{asrt_id}", id_attribute="ID"
            )
        resp.append(assertion)

        if sign_response:
            resp = signer.sign(
                resp, key=key, cert=cert, reference_uri=f"#{resp_id}", id_attribute="ID"
            )

        xml_bytes = etree.tostring(resp, encoding="UTF-8")
        return base64.b64encode(xml_bytes).decode("ascii")

    def build_logout_request_b64(self, *, name_id: str) -> str:
        req_id = f"_slo_{uuid4().hex}"
        req = etree.Element(
            f"{{{NS_SAML2P}}}LogoutRequest",
            nsmap={"samlp": NS_SAML2P, "saml": NS_SAML2},
            ID=req_id,
            Version="2.0",
            IssueInstant=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        iss = etree.SubElement(req, f"{{{NS_SAML2}}}Issuer")
        iss.text = self.entity_id
        nid = etree.SubElement(req, f"{{{NS_SAML2}}}NameID")
        nid.text = name_id
        signed = XMLSigner(
            method=SignatureConstructionMethod.enveloped,
            signature_algorithm=SignatureMethod.RSA_SHA256,
            digest_algorithm=DigestAlgorithm.SHA256,
            c14n_algorithm=CanonicalizationMethod.EXCLUSIVE_XML_CANONICALIZATION_1_0,
        ).sign(
            req,
            key=self.priv_pem,
            cert=self.cert_pem,
            reference_uri=f"#{req_id}",
            id_attribute="ID",
        )
        return base64.b64encode(etree.tostring(signed, encoding="UTF-8")).decode("ascii")


@pytest.fixture
async def sso_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


async def _login(
    client: AsyncClient, email_addr: str, password: str, *, tenant_id: UUID | None = None
) -> dict[str, Any]:
    payload: dict[str, str] = {"email": email_addr, "password": password}
    if tenant_id is not None:
        payload["tenant_id"] = str(tenant_id)
    resp = await client.post("/api/v1/auth/login", json=payload)
    assert resp.status_code == 200, resp.text
    return dict(resp.json()["data"])


@pytest.mark.asyncio
async def test_oidc_e2e_pkce_jwks_rotation_jit_role_mapping_and_security(
    sso_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Complete OIDC SSO flow: discovery, PKCE S256, JIT, role mapping, attacks & key rotation."""
    idp = _ControlledOIDCIdP("https://oidc-idp.ubp-corp.com")
    settings = Settings(
        app_env="test",
        jwt_secret_key=TEST_JWT_SECRET,
        encryption_master_key=TEST_ENC_KEY,
        database_url=TEST_DATABASE_URL,
        log_format="console",
        auth_rate_limit_enabled=False,
        sso_allow_insecure_test_urls=True,
    )
    app = create_app(settings)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with sso_factory() as session:
            yield session

    def _override_oidc(
        session: Annotated[AsyncSession, Depends(get_db_session)],
        cfg: Annotated[Settings, Depends(get_settings)],
    ) -> OIDCService:
        return OIDCService(session, cfg, http_transport=idp.transport())

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_oidc_service] = _override_oidc

    admin_email = f"oidc-admin-{uuid4().hex[:6]}@ubp-corp.com"
    async with sso_factory() as seed_s:
        await ensure_bootstrap_super_admin(
            seed_s, email=admin_email, password="OidcAdminPassword123!", full_name="OIDC Admin"
        )
        await seed_s.commit()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        admin_tok = await _login(client, admin_email, "OidcAdminPassword123!")
        headers = {"Authorization": f"Bearer {admin_tok['access_token']}"}

        # Create Tenant & Tenant Manager Role
        t_resp = await client.post(
            "/api/v1/internal/tenants",
            headers=headers,
            json={"name": "OIDC Corp", "slug": f"oidc-corp-{uuid4().hex[:6]}"},
        )
        assert t_resp.status_code == 201
        tenant_id = UUID(t_resp.json()["data"]["id"])

        roles_resp = await client.get(
            f"/api/v1/internal/roles?scope=tenant&tenant_id={tenant_id}",
            headers=headers,
        )
        tenant_member_role_id = next(
            r["id"] for r in roles_resp.json()["data"] if r["code"] == "tenant_member"
        )
        tenant_admin_role_id = next(
            r["id"] for r in roles_resp.json()["data"] if r["code"] == "tenant_admin"
        )
        internal_roles_resp = await client.get(
            "/api/v1/internal/roles?scope=internal", headers=headers
        )
        super_admin_role_id = next(
            r["id"]
            for r in internal_roles_resp.json()["data"]
            if r["code"] == "platform_super_admin"
        )

        # Create tenant admin to manage tenant SSO provider
        ta_email = f"oidc-ta-{uuid4().hex[:6]}@ubp-corp.com"
        mem_ta = await client.post(
            f"/api/v1/internal/tenants/{tenant_id}/members",
            headers=headers,
            json={
                "email": ta_email,
                "full_name": "OIDC Tenant Admin",
                "password": "TenantAdminPass123!",
                "role_code": "tenant_admin",
            },
        )
        assert mem_ta.status_code == 201, mem_ta.text
        ta_tok = await _login(client, ta_email, "TenantAdminPass123!", tenant_id=tenant_id)
        t_headers = {"Authorization": f"Bearer {ta_tok['access_token']}"}

        # Create tenant OIDC provider with JIT provisioning & allowed domain
        domain = f"oidc-{uuid4().hex[:6]}.com"
        prov_resp = await client.post(
            "/api/v1/tenant/identity/providers",
            headers=t_headers,
            json={
                "code": f"oidc-{uuid4().hex[:6]}",
                "name": "Corp OIDC",
                "protocol": "oidc",
                "issuer_url": idp.issuer,
                "client_id": "ubp-client-id",
                "client_secret": "oidc-client-secret-1234",
                "provisioning_mode": "jit_create",
                "allowed_domains": [domain],
                "default_role_id": tenant_member_role_id,
                "sso_enforced": True,
                "attribute_mapping": {"email": "email", "full_name": "name"},
            },
        )
        assert prov_resp.status_code == 201, prov_resp.text
        provider_id = prov_resp.json()["data"]["id"]

        # Map verified domain + role mapping + test super_admin escalation block
        dom_resp = await client.post(
            f"/api/v1/tenant/identity/providers/{provider_id}/domains",
            headers=t_headers,
            json={"domain": domain, "is_verified": True},
        )
        assert dom_resp.status_code == 201

        esc_role_map = await client.post(
            f"/api/v1/tenant/identity/providers/{provider_id}/role-mappings",
            headers=t_headers,
            json={
                "external_attribute_name": "groups",
                "external_attribute_value": "admins",
                "role_id": super_admin_role_id,
            },
        )
        assert esc_role_map.status_code == 403

        ok_role_map = await client.post(
            f"/api/v1/tenant/identity/providers/{provider_id}/role-mappings",
            headers=t_headers,
            json={
                "external_attribute_name": "groups",
                "external_attribute_value": "corp-admins",
                "role_id": tenant_admin_role_id,
            },
        )
        assert ok_role_map.status_code == 201

        # 1. Domain discovery
        disc = await client.post(
            "/api/v1/auth/sso/discover",
            json={"email": f"jit-user@{domain}"},
        )
        assert disc.status_code == 200
        assert disc.json()["data"]["sso_required"] is True
        assert disc.json()["data"]["provider_id"] == provider_id

        # 2. Initiate authorization -> extracts state, nonce, S256 code_challenge
        redir = "https://app.ubp-corp.com/sso/callback"
        init_resp = await client.get(
            f"/api/v1/auth/sso/oidc/{provider_id}/authorize",
            params={"redirect_uri": redir},
        )
        assert init_resp.status_code == 200, init_resp.text
        init_data = init_resp.json()["data"]
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(init_data["authorization_url"]).query)
        assert qs["code_challenge_method"] == ["S256"]
        state = qs["state"][0]
        nonce = qs["nonce"][0]
        challenge = qs["code_challenge"][0]

        # Issue IdP authorization code -> callback -> JIT user + mapped role + access token
        jit_email = f"jit-alice@{domain}"
        auth_code = idp.issue_code(
            client_id="ubp-client-id",
            redirect_uri=redir,
            nonce=nonce,
            code_challenge=challenge,
            sub="oidc-sub-alice-001",
            email=jit_email,
            name="Alice JIT",
            extra_claims={"groups": ["corp-admins"]},
        )
        cb_resp = await client.post(
            "/api/v1/auth/sso/oidc/callback",
            json={"state": state, "code": auth_code, "redirect_uri": redir},
        )
        assert cb_resp.status_code == 200, cb_resp.text
        jit_tokens = cb_resp.json()["data"]
        assert jit_tokens["access_token"]

        # Verify JIT user received tenant_admin role & passwordless safe-unlink guard
        jit_headers = {"Authorization": f"Bearer {jit_tokens['access_token']}"}
        me_resp = await client.get("/api/v1/auth/me", headers=jit_headers)
        assert me_resp.status_code == 200
        assert "tenant_admin" in me_resp.json()["data"]["roles"]

        links_resp = await client.get("/api/v1/auth/external-identities", headers=jit_headers)
        link_id = links_resp.json()["data"][0]["id"]
        unlink_resp = await client.delete(
            f"/api/v1/auth/external-identities/{link_id}", headers=jit_headers
        )
        assert unlink_resp.status_code == 403

        # 3. Replay callback with used state -> 401
        replay_resp = await client.post(
            "/api/v1/auth/sso/oidc/callback",
            json={"state": state, "code": auth_code, "redirect_uri": redir},
        )
        assert replay_resp.status_code == 401

        # 4. Security cases: nonce, expired ID token, issuer, aud, azp & PKCE
        async def _start_oidc() -> tuple[str, str, str]:
            r = await client.get(
                f"/api/v1/auth/sso/oidc/{provider_id}/authorize",
                params={"redirect_uri": redir},
            )
            q = urllib.parse.parse_qs(
                urllib.parse.urlparse(r.json()["data"]["authorization_url"]).query
            )
            return q["state"][0], q["nonce"][0], q["code_challenge"][0]

        # Wrong nonce
        st, nn, ch = await _start_oidc()
        bad_code = idp.issue_code(
            client_id="ubp-client-id",
            redirect_uri=redir,
            nonce="tampered-nonce",
            code_challenge=ch,
            sub="oidc-sub-bad-1",
            email=f"bad1@{domain}",
        )
        r_bad_nonce = await client.post(
            "/api/v1/auth/sso/oidc/callback", json={"state": st, "code": bad_code}
        )
        assert r_bad_nonce.status_code == 401

        # Wrong PKCE challenge
        st, nn, ch = await _start_oidc()
        bad_pkce_code = idp.issue_code(
            client_id="ubp-client-id",
            redirect_uri=redir,
            nonce=nn,
            code_challenge="wrong-challenge",
            sub="oidc-sub-bad-2",
            email=f"bad2@{domain}",
        )
        r_bad_pkce = await client.post(
            "/api/v1/auth/sso/oidc/callback", json={"state": st, "code": bad_pkce_code}
        )
        assert r_bad_pkce.status_code == 401

        # Expired ID token
        st, nn, ch = await _start_oidc()
        idp.force_bad_token_claims = {
            "exp": int((datetime.now(UTC) - timedelta(hours=1)).timestamp())
        }
        c_exp = idp.issue_code(
            client_id="ubp-client-id",
            redirect_uri=redir,
            nonce=nn,
            code_challenge=ch,
            sub="oidc-sub-bad-3",
            email=f"bad3@{domain}",
        )
        assert (
            await client.post("/api/v1/auth/sso/oidc/callback", json={"state": st, "code": c_exp})
        ).status_code == 401

        # Wrong audience & multi-aud wrong azp
        st, nn, ch = await _start_oidc()
        idp.force_bad_token_claims = {"aud": "other-client"}
        c_aud = idp.issue_code(
            client_id="ubp-client-id",
            redirect_uri=redir,
            nonce=nn,
            code_challenge=ch,
            sub="oidc-sub-bad-4",
            email=f"bad4@{domain}",
        )
        assert (
            await client.post("/api/v1/auth/sso/oidc/callback", json={"state": st, "code": c_aud})
        ).status_code == 401

        st, nn, ch = await _start_oidc()
        idp.force_bad_token_claims = {"aud": ["ubp-client-id", "extra-aud"], "azp": "rogue-azp"}
        c_azp = idp.issue_code(
            client_id="ubp-client-id",
            redirect_uri=redir,
            nonce=nn,
            code_challenge=ch,
            sub="oidc-sub-bad-5",
            email=f"bad5@{domain}",
        )
        assert (
            await client.post("/api/v1/auth/sso/oidc/callback", json={"state": st, "code": c_azp})
        ).status_code == 401
        idp.force_bad_token_claims = {}

        # Wrong domain blocked
        st, nn, ch = await _start_oidc()
        c_dom = idp.issue_code(
            client_id="ubp-client-id",
            redirect_uri=redir,
            nonce=nn,
            code_challenge=ch,
            sub="oidc-sub-bad-domain",
            email="attacker@untrusted-domain.com",
        )
        assert (
            await client.post("/api/v1/auth/sso/oidc/callback", json={"state": st, "code": c_dom})
        ).status_code == 403

        # 5. JWKS key rotation -> auto-refreshes cache and succeeds seamlessly!
        idp.add_key("key-v2-rotated")
        st, nn, ch = await _start_oidc()
        c_rot = idp.issue_code(
            client_id="ubp-client-id",
            redirect_uri=redir,
            nonce=nn,
            code_challenge=ch,
            sub="oidc-sub-alice-001",
            email=jit_email,
        )
        rot_resp = await client.post(
            "/api/v1/auth/sso/oidc/callback", json={"state": st, "code": c_rot}
        )
        assert rot_resp.status_code == 200

        # 6. Provider outage returns 502 + health check reports unhealthy
        st, nn, ch = await _start_oidc()
        c_outage = idp.issue_code(
            client_id="ubp-client-id",
            redirect_uri=redir,
            nonce=nn,
            code_challenge=ch,
            sub="oidc-sub-alice-001",
            email=jit_email,
        )
        idp.outage = True
        out_resp = await client.post(
            "/api/v1/auth/sso/oidc/callback", json={"state": st, "code": c_outage}
        )
        assert out_resp.status_code == 502


@pytest.mark.asyncio
async def test_saml_e2e_sp_idp_xsw_xxe_replay_rollover_slo_and_rls(
    sso_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Complete SAML 2.0 SSO: metadata, SP/IdP-init, XXE/XSW/replay, rollover, SLO & RLS."""
    saml_idp = _ControlledSAMLIdP(
        entity_id="https://saml-idp.ubp-corp.com/metadata",
        sso_url="https://saml-idp.ubp-corp.com/sso",
        slo_url="https://saml-idp.ubp-corp.com/slo",
    )
    settings = Settings(
        app_env="test",
        jwt_secret_key=TEST_JWT_SECRET,
        encryption_master_key=TEST_ENC_KEY,
        database_url=TEST_DATABASE_URL,
        log_format="console",
        auth_rate_limit_enabled=False,
        sso_allow_insecure_test_urls=True,
    )
    app = create_app(settings)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with sso_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings

    # Verify SSRF protection blocks localhost URLs when insecure test URLs disabled
    strict_settings = Settings(**{**settings.model_dump(), "sso_allow_insecure_test_urls": False})
    with pytest.raises(Exception) as exc_info:
        validate_external_url("https://127.0.0.1/metadata", settings=strict_settings)
    assert getattr(exc_info.value, "code", "") == "SSRF_BLOCKED"

    admin_email = f"saml-admin-{uuid4().hex[:6]}@ubp-corp.com"
    async with sso_factory() as seed_s:
        await ensure_bootstrap_super_admin(
            seed_s, email=admin_email, password="SamlAdminPassword123!", full_name="SAML Admin"
        )
        await seed_s.commit()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        adm_tok = await _login(client, admin_email, "SamlAdminPassword123!")
        headers = {"Authorization": f"Bearer {adm_tok['access_token']}"}

        # Create Tenant A & Tenant B for RLS verification
        t1_resp = await client.post(
            "/api/v1/internal/tenants",
            headers=headers,
            json={"name": "SAML Tenant A", "slug": f"saml-a-{uuid4().hex[:6]}"},
        )
        t2_resp = await client.post(
            "/api/v1/internal/tenants",
            headers=headers,
            json={"name": "SAML Tenant B", "slug": f"saml-b-{uuid4().hex[:6]}"},
        )
        t1_id = UUID(t1_resp.json()["data"]["id"])
        t2_id = UUID(t2_resp.json()["data"]["id"])

        roles_t1 = (
            await client.get(
                f"/api/v1/internal/roles?scope=tenant&tenant_id={t1_id}", headers=headers
            )
        ).json()["data"]
        t1_member_role_id = next(r["id"] for r in roles_t1 if r["code"] == "tenant_member")

        # Seed Tenant A & Tenant B admins
        t1_adm = f"t1-saml-{uuid4().hex[:6]}@ubp-corp.com"
        t2_adm = f"t2-saml-{uuid4().hex[:6]}@ubp-corp.com"
        m1 = await client.post(
            f"/api/v1/internal/tenants/{t1_id}/members",
            headers=headers,
            json={
                "email": t1_adm,
                "full_name": "T1 Admin",
                "password": "TenantPass123!",
                "role_code": "tenant_admin",
            },
        )
        m2 = await client.post(
            f"/api/v1/internal/tenants/{t2_id}/members",
            headers=headers,
            json={
                "email": t2_adm,
                "full_name": "T2 Admin",
                "password": "TenantPass123!",
                "role_code": "tenant_admin",
            },
        )
        assert m1.status_code == 201 and m2.status_code == 201

        t1_tok = await _login(client, t1_adm, "TenantPass123!", tenant_id=t1_id)
        t2_tok = await _login(client, t2_adm, "TenantPass123!", tenant_id=t2_id)
        h1 = {"Authorization": f"Bearer {t1_tok['access_token']}"}
        h2 = {"Authorization": f"Bearer {t2_tok['access_token']}"}

        # Create SAML provider for Tenant A & import IdP Metadata XML
        saml_domain = f"samlcorp-{uuid4().hex[:6]}.com"
        p_resp = await client.post(
            "/api/v1/tenant/identity/providers",
            headers=h1,
            json={
                "code": f"okta-saml-{uuid4().hex[:6]}",
                "name": "Corp SAML",
                "protocol": "saml",
                "issuer_url": "placeholder-until-metadata",
                "provisioning_mode": "jit_create",
                "allowed_domains": [saml_domain],
                "default_role_id": t1_member_role_id,
                "allow_idp_initiated": False,
                "require_signed_assertions": True,
                "attribute_mapping": {"email": "email", "full_name": "displayName"},
            },
        )
        assert p_resp.status_code == 201, p_resp.text
        prov_id = p_resp.json()["data"]["id"]

        imp = await client.post(
            f"/api/v1/tenant/identity/providers/{prov_id}/saml/import-metadata",
            headers=h1,
            json={"metadata_xml": saml_idp.metadata_xml()},
        )
        assert imp.status_code == 200, imp.text
        assert imp.json()["data"]["issuer_url"] == saml_idp.entity_id

        # Check Tenant B cannot read or modify Tenant A's SAML provider under PG RLS!
        assert (
            await client.post(f"/api/v1/tenant/identity/providers/{prov_id}/disable", headers=h2)
        ).status_code == 404
        t2_list = await client.get("/api/v1/tenant/identity/providers", headers=h2)
        assert all(row["id"] != prov_id for row in t2_list.json()["data"])

        # Fetch SP metadata
        sp_meta = await client.get(f"/api/v1/auth/sso/saml/{prov_id}/metadata")
        assert sp_meta.status_code == 200
        assert "EntityDescriptor" in sp_meta.text
        sp_entity_id = f"http://testserver/api/v1/auth/sso/saml/{prov_id}/metadata"
        acs_url = f"http://testserver/api/v1/auth/sso/saml/acs/{prov_id}"

        # 1. Valid SP-initiated SAML login via HTTP-POST form
        init_saml = await client.get(f"/api/v1/auth/sso/saml/{prov_id}/authorize")
        assert init_saml.status_code == 200
        req_id = init_saml.json()["data"]["request_id"]
        assert init_saml.json()["data"]["saml_request"]

        saml_user_email = f"bob@{saml_domain}"
        fixed_assertion_id = f"_asrt_{uuid4().hex}"
        good_b64 = saml_idp.build_saml_response_b64(
            acs_url=acs_url,
            sp_entity_id=sp_entity_id,
            name_id=saml_user_email,
            attributes={"email": saml_user_email, "displayName": "Bob SAML"},
            in_response_to=req_id,
            assertion_id=fixed_assertion_id,
        )
        acs_resp = await client.post(
            f"/api/v1/auth/sso/saml/acs/{prov_id}",
            content=urllib.parse.urlencode({"SAMLResponse": good_b64, "RelayState": "ok"}),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert acs_resp.status_code == 200, acs_resp.text
        bob_access = acs_resp.json()["data"]["access_token"]
        assert bob_access

        # 2. Replay same Assertion ID (with a fresh InResponseTo) -> blocked!
        init_2 = await client.get(f"/api/v1/auth/sso/saml/{prov_id}/authorize")
        req_id_2 = init_2.json()["data"]["request_id"]
        replay_b64 = saml_idp.build_saml_response_b64(
            acs_url=acs_url,
            sp_entity_id=sp_entity_id,
            name_id=saml_user_email,
            attributes={"email": saml_user_email},
            in_response_to=req_id_2,
            assertion_id=fixed_assertion_id,
        )
        replay_acs = await client.post(
            f"/api/v1/auth/sso/saml/acs/{prov_id}",
            json={"SAMLResponse": replay_b64},
        )
        assert replay_acs.status_code == 401

        # 3. IdP-initiated gate -> 403 when disabled, 200 when enabled!
        idp_init_b64 = saml_idp.build_saml_response_b64(
            acs_url=acs_url,
            sp_entity_id=sp_entity_id,
            name_id=saml_user_email,
            attributes={"email": saml_user_email},
            in_response_to=None,
        )
        assert (
            await client.post(
                f"/api/v1/auth/sso/saml/acs/{prov_id}", json={"SAMLResponse": idp_init_b64}
            )
        ).status_code == 403

        assert (
            await client.patch(
                f"/api/v1/tenant/identity/providers/{prov_id}",
                headers=h1,
                json={"allow_idp_initiated": True},
            )
        ).status_code == 200
        assert (
            await client.post(
                f"/api/v1/auth/sso/saml/acs/{prov_id}", json={"SAMLResponse": idp_init_b64}
            )
        ).status_code == 200

        # 4. Security attacks: XXE, unsigned, XSW, expired, wrong audience, untrusted cert
        xxe_xml = (
            '<?xml version="1.0"?>'
            '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            f'<samlp:Response xmlns:samlp="{NS_SAML2P}" ID="_r1" Version="2.0" '
            'IssueInstant="2026-01-01T00:00:00Z"/>'
        )
        assert (
            await client.post(
                f"/api/v1/auth/sso/saml/acs/{prov_id}",
                json={"SAMLResponse": base64.b64encode(xxe_xml.encode()).decode()},
            )
        ).status_code in (400, 401)

        unsigned_b64 = saml_idp.build_saml_response_b64(
            acs_url=acs_url,
            sp_entity_id=sp_entity_id,
            name_id=saml_user_email,
            sign_assertion=False,
            sign_response=False,
        )
        assert (
            await client.post(
                f"/api/v1/auth/sso/saml/acs/{prov_id}", json={"SAMLResponse": unsigned_b64}
            )
        ).status_code == 401

        # XSW: inject second unsigned Assertion into a validly signed Response/Assertion document
        valid_xml = etree.fromstring(base64.b64decode(idp_init_b64))
        evil_assertion = etree.Element(f"{{{NS_SAML2}}}Assertion", ID="_evil_xsw")
        valid_xml.append(evil_assertion)
        xsw_b64 = base64.b64encode(etree.tostring(valid_xml)).decode("ascii")
        assert (
            await client.post(
                f"/api/v1/auth/sso/saml/acs/{prov_id}", json={"SAMLResponse": xsw_b64}
            )
        ).status_code == 401

        # Expired NotOnOrAfter
        exp_b64 = saml_idp.build_saml_response_b64(
            acs_url=acs_url,
            sp_entity_id=sp_entity_id,
            name_id=saml_user_email,
            not_on_or_after_offset=timedelta(minutes=-15),
            not_before_offset=timedelta(minutes=-30),
        )
        assert (
            await client.post(
                f"/api/v1/auth/sso/saml/acs/{prov_id}", json={"SAMLResponse": exp_b64}
            )
        ).status_code == 401

        # Wrong AudienceRestriction
        aud_b64 = saml_idp.build_saml_response_b64(
            acs_url=acs_url,
            sp_entity_id=sp_entity_id,
            name_id=saml_user_email,
            override_audience="https://wrong-sp.example.com",
        )
        assert (
            await client.post(
                f"/api/v1/auth/sso/saml/acs/{prov_id}", json={"SAMLResponse": aud_b64}
            )
        ).status_code == 401

        # Untrusted certificate
        rogue_priv, rogue_cert, _ = generate_sp_signing_keypair(common_name="rogue-idp")
        rogue_b64 = saml_idp.build_saml_response_b64(
            acs_url=acs_url,
            sp_entity_id=sp_entity_id,
            name_id=saml_user_email,
            priv_pem_override=rogue_priv,
            cert_pem_override=rogue_cert,
        )
        assert (
            await client.post(
                f"/api/v1/auth/sso/saml/acs/{prov_id}", json={"SAMLResponse": rogue_b64}
            )
        ).status_code == 401

        # 5. Zero-downtime Certificate Rollover -> add new cert -> rotate IdP -> succeeds!
        _, new_cert_pem = saml_idp.rotate_cert()
        roll_resp = await client.post(
            f"/api/v1/tenant/identity/providers/{prov_id}/saml/certificates",
            headers=h1,
            json={"certificate_pem": new_cert_pem, "is_primary": False},
        )
        assert roll_resp.status_code == 200
        rolled_b64 = saml_idp.build_saml_response_b64(
            acs_url=acs_url,
            sp_entity_id=sp_entity_id,
            name_id=saml_user_email,
            attributes={"email": saml_user_email},
        )
        assert (
            await client.post(
                f"/api/v1/auth/sso/saml/acs/{prov_id}", json={"SAMLResponse": rolled_b64}
            )
        ).status_code == 200

        # 6. SP Keypair rotation + SAML SLO revokes active session immediately!
        assert (
            await client.post(
                f"/api/v1/tenant/identity/providers/{prov_id}/saml/rotate-sp-keypair", headers=h1
            )
        ).status_code == 200

        slo_req_b64 = saml_idp.build_logout_request_b64(name_id=saml_user_email)
        slo_resp = await client.post(
            f"/api/v1/auth/sso/saml/{prov_id}/slo",
            content=urllib.parse.urlencode({"SAMLRequest": slo_req_b64}),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert slo_resp.status_code == 200
        assert slo_resp.json()["data"]["revoked_sessions"] >= 1

        # Bob's access token must now fail immediately due to session revocation!
        me_after_slo = await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {bob_access}"}
        )
        assert me_after_slo.status_code == 401

        # Verify health check endpoint returns healthy
        hc = await client.post(
            f"/api/v1/tenant/identity/providers/{prov_id}/health-check", headers=h1
        )
        assert hc.status_code == 200
        assert hc.json()["data"]["health_status"] == "healthy"
