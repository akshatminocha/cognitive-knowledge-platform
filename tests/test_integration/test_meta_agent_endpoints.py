"""
Integration & service tests for Phase 8: UKA Meta Agent:
- POST /api/v2/meta-agent/assist (route awareness, telemetry snapshot, action extraction)
- POST /api/v2/meta-agent/guardrails/toggle (admin-protected runtime guardrails toggling)
"""

from __future__ import annotations

import httpx
import pytest

from backend.auth.service import ADMIN_KEY, DEMO_CODE, AuthService
from backend.main import app
from backend.meta_agent import MetaAgentRequest, MetaAgentService
from guardrails.engine import GuardrailEngine


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def setup_app_state():
    """Ensure clean auth_service and guardrails on app.state."""
    app.state.auth_service = AuthService()
    app.state.guardrails = GuardrailEngine()
    yield
    app.state.auth_service = AuthService()


@pytest.mark.asyncio
async def test_meta_agent_route_awareness_and_pills():
    """Verify MetaAgentService tailors context, replies, and pills per route."""
    svc = MetaAgentService()

    for route, expected_keyword in [
        ("/", "Knowledge Agent Chat"),
        ("/ingest", "Ingestion"),
        ("/alerts", "Alerts"),
        ("/monitoring", "Economics"),
        ("/admin", "Governance"),
        ("/diagnostics", "Diagnostics"),
        ("/library", "Library"),
    ]:
        res = await svc.assist(
            MetaAgentRequest(
                message="What can I do on this page?",
                route=route,
                active_schema="healthtech",
                client_state={"offline_mode": True},
            ),
            user_role="admin",
        )
        assert res.route == route
        assert expected_keyword in res.route_title
        assert len(res.suggestion_pills) >= 3


@pytest.mark.asyncio
async def test_meta_agent_action_extraction_and_rbac():
    """Verify MetaAgentService detects actionable commands and marks admin permissions."""
    svc = MetaAgentService()

    # Schema switch
    res_schema = await svc.assist(
        MetaAgentRequest(message="Switch schema to fintech", route="/", client_state={"offline_mode": True}),
        user_role="demo",
    )
    assert any(a.action_type == "switch_schema" and a.params.get("schema") == "fintech" for a in res_schema.suggested_actions)

    # New chat
    res_chat = await svc.assist(
        MetaAgentRequest(message="Start a new chat session", route="/ingest", client_state={"offline_mode": True}),
        user_role="demo",
    )
    assert any(a.action_type == "new_chat" for a in res_chat.suggested_actions)

    # Export UKA
    res_export = await svc.assist(
        MetaAgentRequest(message="Export current session as .uka", route="/", client_state={"offline_mode": True}),
        user_role="demo",
    )
    assert any(a.action_type == "export_uka" for a in res_export.suggested_actions)

    # Admin-only scan crawler requested by demo role marks label clearly
    res_scan = await svc.assist(
        MetaAgentRequest(message="Scan crawler directory now", route="/ingest", client_state={"offline_mode": True}),
        user_role="demo",
    )
    scan_actions = [a for a in res_scan.suggested_actions if a.action_type == "scan_crawler"]
    assert len(scan_actions) == 1
    assert scan_actions[0].requires_admin is True
    assert "Admin Required" in scan_actions[0].label

    # Filter fields, sub-tabs, PII inspect, reconcile scan, and walkthroughs
    res_alerts_filter = await svc.assist(
        MetaAgentRequest(message="Show critical unread alerts", route="/alerts", client_state={"offline_mode": True}),
        user_role="demo",
    )
    assert any(
        a.action_type == "set_filters"
        and a.params.get("severity") == "CRITICAL"
        and a.params.get("status") == "unread"
        for a in res_alerts_filter.suggested_actions
    )

    res_mon_filter = await svc.assist(
        MetaAgentRequest(message="Filter telemetry for gemini-2.5-flash", route="/monitoring", client_state={"offline_mode": True}),
        user_role="demo",
    )
    assert any(
        a.action_type == "set_filters" and a.params.get("model") == "gemini-2.5-flash"
        for a in res_mon_filter.suggested_actions
    )

    res_subtab = await svc.assist(
        MetaAgentRequest(message="Open Ontology Evolution tab", route="/", client_state={"offline_mode": True}),
        user_role="admin",
    )
    assert any(
        a.action_type == "navigate" and a.params.get("route") == "/admin" and a.params.get("tab") == "evolution"
        for a in res_subtab.suggested_actions
    )

    res_walk = await svc.assist(
        MetaAgentRequest(message="Walk me through this page", route="/admin", client_state={"offline_mode": True}),
        user_role="admin",
    )
    assert len(res_walk.walkthrough_steps) >= 3
    assert any(a.action_type == "start_walkthrough" for a in res_walk.suggested_actions)

    res_pii = await svc.assist(
        MetaAgentRequest(message="Inspect PII for: Patient NPI 1234567893", route="/", client_state={"offline_mode": True}),
        user_role="demo",
    )
    assert any(a.action_type == "inspect_pii" and "1234567893" in a.params.get("text", "") for a in res_pii.suggested_actions)

    res_rec = await svc.assist(
        MetaAgentRequest(message="Scan duplicate graph nodes", route="/admin", client_state={"offline_mode": True}),
        user_role="admin",
    )
    assert any(a.action_type == "run_reconcile_scan" for a in res_rec.suggested_actions)


@pytest.mark.asyncio
async def test_meta_agent_endpoints_e2e_and_guardrails_toggle():
    """End-to-end REST tests for /api/v2/meta-agent/assist and /guardrails/toggle."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        # 1. Unauthenticated requests blocked
        unauth = await client.post("/api/v2/meta-agent/assist", json={"message": "hello"})
        assert unauth.status_code == 401

        # 2. Authenticate as Demo & Admin
        demo_tok = (await client.post("/api/v2/auth/verify", json={"passcode": DEMO_CODE})).json()["token"]
        admin_tok = (await client.post("/api/v2/auth/verify", json={"passcode": ADMIN_KEY})).json()["token"]
        demo_headers = {"Authorization": f"Bearer {demo_tok}"}
        admin_headers = {"Authorization": f"Bearer {admin_tok}"}

        # 3. Demo queries Meta Agent on /admin about PII & NER
        res_assist = await client.post(
            "/api/v2/meta-agent/assist",
            json={
                "message": "Explain PII masking and Zero-Shot NER audit",
                "route": "/admin",
                "active_schema": "healthtech",
                "client_state": {"offline_mode": True},
            },
            headers=demo_headers,
        )
        assert res_assist.status_code == 200
        body = res_assist.json()
        assert body["route"] == "/admin"
        assert "Presidio" in body["reply"] or "PEP" in body["reply"]
        assert "guardrails" in body["telemetry_snapshot"]

        # 4. Demo cannot toggle runtime guardrails (403)
        res_demo_toggle = await client.post(
            "/api/v2/meta-agent/guardrails/toggle",
            json={"strict_compliance_mode": True},
            headers=demo_headers,
        )
        assert res_demo_toggle.status_code == 403

        # 5. Admin toggles strict compliance mode ON
        res_admin_toggle = await client.post(
            "/api/v2/meta-agent/guardrails/toggle",
            json={"strict_compliance_mode": True, "active_domain": "fintech"},
            headers=admin_headers,
        )
        assert res_admin_toggle.status_code == 200
        toggled = res_admin_toggle.json()
        assert toggled["status"] == "updated"
        assert toggled["guardrails"]["strict_compliance_mode"] is True
        assert toggled["guardrails"]["active_domain"] == "fintech"
        assert app.state.guardrails.config.data_protection.strict_compliance_mode is True

        # 6. Admin toggles back OFF automatically when omitted
        res_flip = await client.post(
            "/api/v2/meta-agent/guardrails/toggle",
            json={},
            headers=admin_headers,
        )
        assert res_flip.status_code == 200
        assert res_flip.json()["guardrails"]["strict_compliance_mode"] is False
