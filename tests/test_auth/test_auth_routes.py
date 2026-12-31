"""
Integration tests for CKP Enterprise Access Gate REST endpoints and FastAPI dependencies.
Tests:
- POST /api/v2/auth/verify
- GET /api/v2/auth/quota
- POST /api/v2/auth/logout
- Role-based authorization (require_admin, get_current_user)
- Evaluator quota enforcement (enforce_quota)
"""

from __future__ import annotations

import httpx
import pytest
from unittest.mock import AsyncMock, patch

from backend.main import app
from backend.auth.service import AuthService, DEMO_QUERY_LIMIT, ADMIN_KEY, DEMO_CODE


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def ensure_auth_service():
    """Ensure app.state.auth_service is fresh for test isolation."""
    app.state.auth_service = AuthService()
    yield
    app.state.auth_service = AuthService()


@pytest.mark.asyncio
async def test_auth_verify_success():
    """Verify endpoint successfully authenticates valid admin and demo passcodes."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        # Admin verify
        res_admin = await client.post("/api/v2/auth/verify", json={"passcode": ADMIN_KEY})
        assert res_admin.status_code == 200
        data_admin = res_admin.json()
        assert data_admin["role"] == "admin"
        assert "token" in data_admin
        assert data_admin["queries_remaining"] == -1

        # Demo verify
        res_demo = await client.post("/api/v2/auth/verify", json={"passcode": DEMO_CODE})
        assert res_demo.status_code == 200
        data_demo = res_demo.json()
        assert data_demo["role"] == "demo"
        assert "token" in data_demo
        assert data_demo["queries_remaining"] == DEMO_QUERY_LIMIT


@pytest.mark.asyncio
async def test_auth_verify_failure():
    """Verify endpoint rejects invalid passcodes with 401."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        res = await client.post("/api/v2/auth/verify", json={"passcode": "wrong-code"})
        assert res.status_code == 401
        assert "Invalid, used, or expired passcode" in res.json()["detail"]


@pytest.mark.asyncio
async def test_auth_quota_and_logout():
    """Test retrieving session quota and revoking session on logout."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        # 1. Unauthenticated quota call fails with 401
        res_unauth = await client.get("/api/v2/auth/quota")
        assert res_unauth.status_code == 401

        # 2. Authenticate as demo
        res_auth = await client.post("/api/v2/auth/verify", json={"passcode": DEMO_CODE})
        token = res_auth.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        # 3. Authenticated quota call succeeds
        res_quota = await client.get("/api/v2/auth/quota", headers=headers)
        assert res_quota.status_code == 200
        assert res_quota.json()["role"] == "demo"
        assert res_quota.json()["queries_remaining"] == DEMO_QUERY_LIMIT

        # 4. Logout revokes the session
        res_logout = await client.post("/api/v2/auth/logout", headers=headers)
        assert res_logout.status_code == 200
        assert res_logout.json()["status"] == "logged_out"

        # 5. Revoked token must now be rejected (401) across all protected routes
        assert (await client.get("/api/v2/auth/quota", headers=headers)).status_code == 401
        assert (await client.get("/api/v2/diagnostics", headers=headers)).status_code == 401
        assert (await client.get("/api/v2/admin/config", headers=headers)).status_code == 401


@pytest.mark.asyncio
async def test_single_use_invite_routes_and_strict_lockdown():
    """Test creating, using, exhausting, and revoking interviewer invites + RBAC + brute force."""
    app.state.auth_service = AuthService(allow_static_demo=False)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        # 1. Static demo rejected when allow_static_demo=False
        assert (await client.post("/api/v2/auth/verify", json={"passcode": DEMO_CODE})).status_code == 401

        # 2. Unauthenticated callers blocked across previously open routes
        for method, path in [
            ("GET", "/api/v2/sessions"),
            ("GET", "/api/v2/diagnostics"),
            ("GET", "/api/v2/admin/config"),
            ("GET", "/api/v2/monitoring/summary"),
            ("GET", "/api/v2/crawler/status"),
            ("POST", "/api/v2/skills/create"),
            ("POST", "/api/v2/prompts/create"),
            ("POST", "/api/v2/guardrails/inspect"),
            ("POST", "/api/v2/auth/invites"),
        ]:
            resp = await client.request(method, path)
            assert resp.status_code == 401, f"{method} {path} should require auth"

        # 3. Admin creates a single-use 10-minute interviewer code
        admin_tok = (await client.post("/api/v2/auth/verify", json={"passcode": ADMIN_KEY})).json()["token"]
        admin_headers = {"Authorization": f"Bearer {admin_tok}"}

        inv_res = await client.post(
            "/api/v2/auth/invites",
            json={"label": "Anthropic Demo", "ttl_seconds": 600, "max_uses": 1, "query_limit": 10},
            headers=admin_headers,
        )
        assert inv_res.status_code == 200
        invite_code = inv_res.json()["code"]
        assert inv_res.json()["expires_in_seconds"] <= 600

        # 4. Interviewer redeems invite once -> 200 OK
        login1 = await client.post("/api/v2/auth/verify", json={"passcode": invite_code})
        assert login1.status_code == 200
        demo_data = login1.json()
        assert demo_data["role"] == "demo"
        assert demo_data["expires_in_seconds"] <= 600
        demo_headers = {"Authorization": f"Bearer {demo_data['token']}"}

        # 5. Same invite code CANNOT be reused by a second tab/person -> 401
        login2 = await client.post("/api/v2/auth/verify", json={"passcode": invite_code})
        assert login2.status_code == 401

        # 6. Demo user cannot create/list/revoke invites -> 403
        assert (
            await client.post("/api/v2/auth/invites", json={"label": "Hacked"}, headers=demo_headers)
        ).status_code == 403
        assert (await client.get("/api/v2/auth/invites", headers=demo_headers)).status_code == 403

        # 7. Admin sees invite status as 'used' and can create+revoke another
        list_res = await client.get("/api/v2/auth/invites", headers=admin_headers)
        assert list_res.status_code == 200
        assert any(i["code"] == invite_code and i["status"] == "used" for i in list_res.json()["invites"])

        inv2 = (await client.post("/api/v2/auth/invites", json={"label": "Revoke Test"}, headers=admin_headers)).json()["code"]
        assert (await client.delete(f"/api/v2/auth/invites/{inv2}", headers=admin_headers)).status_code == 200
        assert (await client.post("/api/v2/auth/verify", json={"passcode": inv2})).status_code == 401


@pytest.mark.asyncio
async def test_auth_bruteforce_rate_limit():
    """Repeated failed passcode attempts trigger 429 rate limiting."""
    from backend.auth.service import AUTH_RATE_LIMIT_MAX_FAILS
    app.state.auth_service = AuthService()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        for _ in range(AUTH_RATE_LIMIT_MAX_FAILS):
            r = await client.post("/api/v2/auth/verify", json={"passcode": "bad-guess"})
            assert r.status_code == 401
        r_blocked = await client.post("/api/v2/auth/verify", json={"passcode": ADMIN_KEY})
        assert r_blocked.status_code == 429


@pytest.mark.asyncio
async def test_admin_route_forbidden_for_demo():
    """Demo sessions cannot access admin-only endpoints (403 Forbidden)."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        # Obtain demo token
        res_auth = await client.post("/api/v2/auth/verify", json={"passcode": DEMO_CODE})
        token = res_auth.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Attempt admin action (e.g., crawler toggle)
        res_admin_action = await client.post(
            "/api/v2/crawler/toggle",
            json={"action": "pause"},
            headers=headers,
        )
        assert res_admin_action.status_code == 403
        assert "Admin access required" in res_admin_action.json()["detail"]


@pytest.mark.asyncio
async def test_quota_exhaustion_on_queries():
    """Demo sessions are capped at DEMO_QUERY_LIMIT, returning 429 when exhausted."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        res_auth = await client.post("/api/v2/auth/verify", json={"passcode": DEMO_CODE})
        token = res_auth.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        session_id = res_auth.json()["session_id"]

        # Mock query execution so we only test quota gate
        from unittest.mock import MagicMock
        from ai_gateway.router import RoutingDecision, ComplexityTier, IntentType
        from agent_harness.runner import RunResult

        mock_runner = MagicMock()
        mock_runner.run = AsyncMock(return_value=RunResult(
            query="Test question",
            final_response="Test response",
            steps=[],
            total_steps=1,
            total_duration_ms=50.0,
        ))
        mock_decision = RoutingDecision(
            tier=ComplexityTier.TIER_1,
            selected_model="gemini-3-flash-preview",
            intent=IntentType.GRAPH_RAG,
            reason="test",
            estimated_cost_tier="free",
        )

        with patch("backend.routes.resolve_routing_and_skill", return_value=(mock_runner, mock_decision, "test_skill", None)):

            # Consume up to DEMO_QUERY_LIMIT
            for i in range(DEMO_QUERY_LIMIT):
                res = await client.post(
                    "/api/v2/query",
                    json={"query": f"Test question {i}"},
                    headers=headers,
                )
                assert res.status_code == 200, f"Query {i} failed: {res.text}"

            # Next query must be blocked with 429 Too Many Requests
            res_blocked = await client.post(
                "/api/v2/query",
                json={"query": "Exhausted question"},
                headers=headers,
            )
            assert res_blocked.status_code == 429
            assert "Demo query limit reached" in res_blocked.json()["detail"]
