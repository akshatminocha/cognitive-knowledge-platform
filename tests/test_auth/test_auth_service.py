"""
Unit tests for CKP Enterprise Access Gate — AuthService.
Validates passcode verification, JWT issuance/validation, and quota enforcement.
"""

import time
import pytest
from backend.auth.service import AuthService, AccessRole, DEMO_QUERY_LIMIT, ADMIN_KEY, DEMO_CODE


@pytest.fixture
def auth_service():
    """Fresh instance of AuthService for each test."""
    return AuthService()


def test_verify_passcode_admin(auth_service):
    """Admin passcode matches ADMIN role."""
    role = auth_service.verify_passcode(ADMIN_KEY)
    assert role == AccessRole.ADMIN


def test_verify_passcode_demo(auth_service):
    """Demo code matches DEMO role."""
    role = auth_service.verify_passcode(DEMO_CODE)
    assert role == AccessRole.DEMO


def test_verify_passcode_invalid(auth_service):
    """Wrong passcode returns None."""
    assert auth_service.verify_passcode("wrong-passcode") is None
    assert auth_service.verify_passcode("") is None


def test_jwt_issuance_and_decoding(auth_service):
    """Tokens issued can be successfully decoded."""
    session_id = "test-session-123"
    token = auth_service.issue_token(AccessRole.ADMIN, session_id)
    assert isinstance(token, str)

    payload = auth_service.decode_token(token)
    assert payload is not None
    assert payload.role == AccessRole.ADMIN
    assert payload.session_id == session_id
    assert payload.expires_at > time.time()


def test_jwt_invalid_token(auth_service):
    """Malformed or tampered tokens return None."""
    assert auth_service.decode_token("not-a-token") is None
    assert auth_service.decode_token("header.payload.signature") is None


def test_demo_quota_consumption(auth_service):
    """Demo sessions are subject to strict per-session query caps."""
    session_id = "demo-session-456"
    auth_service.issue_token(AccessRole.DEMO, session_id)

    # Initial quota check
    info = auth_service.get_quota_info(session_id)
    assert info["role"] == "demo"
    assert info["queries_used"] == 0
    assert info["queries_remaining"] == DEMO_QUERY_LIMIT
    assert info["query_limit"] == DEMO_QUERY_LIMIT

    # Consume all queries
    for i in range(DEMO_QUERY_LIMIT):
        allowed, used, limit = auth_service.consume_query(session_id)
        assert allowed is True
        assert used == i + 1

    # Remaining should now be 0
    info_after = auth_service.get_quota_info(session_id)
    assert info_after["queries_remaining"] == 0

    # Next query must be blocked (429)
    allowed, used, limit = auth_service.consume_query(session_id)
    assert allowed is False
    assert used == DEMO_QUERY_LIMIT


def test_admin_unlimited_quota(auth_service):
    """Admin sessions have unlimited query quota."""
    session_id = "admin-session-789"
    auth_service.issue_token(AccessRole.ADMIN, session_id)

    # Consuming past normal limit is permitted
    for _ in range(DEMO_QUERY_LIMIT + 5):
        allowed, used, limit = auth_service.consume_query(session_id)
        assert allowed is True

    info = auth_service.get_quota_info(session_id)
    assert info["role"] == "admin"
    assert info["queries_remaining"] == -1  # indicates unlimited


def test_session_revocation(auth_service):
    """Revoking a session invalidates its quota and status."""
    session_id = "revoke-me"
    auth_service.issue_token(AccessRole.DEMO, session_id)
    assert auth_service.revoke_session(session_id) is True

    # Quota check on revoked session denies access
    allowed, _, _ = auth_service.check_quota(session_id)
    assert allowed is False
    assert auth_service.is_session_active(session_id) is False

    # Second revoke returns False
    assert auth_service.revoke_session(session_id) is False


def test_default_uka_2026_admin_key_and_10min_demo_expiry():
    """Verify UKA 2026 admin key naming and 10-minute default demo TTL."""
    from backend.auth.service import DEMO_EXPIRY_SECONDS
    assert ADMIN_KEY == "uka-admin-2026"
    assert DEMO_EXPIRY_SECONDS == 600


def test_ephemeral_single_use_invite_lifecycle():
    """Ephemeral interviewer invites are single-use, time-boxed, and non-reusable."""
    strict_auth = AuthService(allow_static_demo=False)
    assert strict_auth.verify_passcode(DEMO_CODE) is None

    inv = strict_auth.create_invite(label="Google Interview", ttl_seconds=600, max_uses=1, query_limit=5)
    assert inv.code.startswith("uka-int-")
    assert inv.status() == "active"

    # First redemption succeeds
    res1 = strict_auth.authenticate_passcode(inv.code, "sess-1")
    assert res1 is not None
    tok1, role1, quota1 = res1
    assert role1 == AccessRole.DEMO
    assert quota1["query_limit"] == 5
    assert 0 < quota1["expires_in_seconds"] <= 600
    assert inv.status() == "used"

    # Second redemption of the SAME passcode fails immediately
    assert strict_auth.authenticate_passcode(inv.code, "sess-2") is None


def test_expired_and_revoked_invite_and_session():
    """Expired invites and expired sessions are cleanly rejected."""
    auth = AuthService(allow_static_demo=False)
    inv = auth.create_invite(label="Short", ttl_seconds=600)
    assert auth.revoke_invite(inv.code) is True
    assert auth.authenticate_passcode(inv.code, "s-rev") is None

    # Session expired server-side
    auth.issue_token(AccessRole.DEMO, "s-exp", ttl_seconds=600)
    auth._sessions["s-exp"].expires_at = time.time() - 1
    assert auth.is_session_active("s-exp") is False
    allowed, _, _ = auth.check_quota("s-exp")
    assert allowed is False
