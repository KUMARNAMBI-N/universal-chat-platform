from uuid import uuid4

import pytest

from app.core.config import Settings
from app.core.exceptions import UnauthorizedError
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_argon2_password_hash_and_verify() -> None:
    hashed = hash_password("EnterpriseP@ssw0rd!")
    assert hashed != "EnterpriseP@ssw0rd!"
    assert verify_password("EnterpriseP@ssw0rd!", hashed) is True
    assert verify_password("wrong-password", hashed) is False


def test_jwt_create_and_decode(test_settings: Settings) -> None:
    user_id = uuid4()
    tenant_id = uuid4()
    token = create_access_token(
        subject=user_id,
        scope="tenant",
        tenant_id=tenant_id,
        roles=["tenant_admin"],
        settings=test_settings,
    )
    payload = decode_access_token(token, test_settings)
    assert payload["sub"] == str(user_id)
    assert payload["tid"] == str(tenant_id)
    assert payload["scope"] == "tenant"
    assert payload["roles"] == ["tenant_admin"]


def test_jwt_rejects_tampered_token(test_settings: Settings) -> None:
    with pytest.raises(UnauthorizedError):
        decode_access_token("not.a.valid.jwt", test_settings)
