"""
Cross-Feature End-to-End Integration Suite for Milestone v4.

Tests cohesive interactions across Phases 1–8 without requiring live Docker
containers (Neo4j/Qdrant/LLM APIs are cleanly mocked per uka-test-validator):
1. Flow 1 (Phases 1, 2, 4, 7): Auth Gate + PEP-PDP Guardrails Inspection +
   Crawler Webhook Intake -> Standing Alert Rule Evaluation -> Unread Feed & Resolution.
2. Flow 2 (Phases 2, 3, 5): Dynamic Ontology Evolution (Candidate -> Palantir YAML
   Proposal -> Rejection) + Self-Healing Graph Reconciliation (Merge -> Audit -> Rollback).
3. Flow 3 (Phases 6, 8): Web-Extension-style `.uka` Bundle Synthesis -> FastAPI
   `/api/v2/uka/import` Rehydration -> UKA Meta Agent Route/Telemetry Awareness & Toggle.
"""

from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from agent_harness.context_engine import ContextEngine
from agent_harness.reconciler import KnowledgeReconciler, ReconciliationAuditStore
from backend.alerts.engine import AlertEngine
from backend.alerts.rules import AlertStore
from backend.auth.service import ADMIN_KEY, DEMO_CODE, AuthService
from backend.crawler.service import CrawlerService
from backend.main import app
from guardrails.engine import GuardrailEngine
from ontology_engine.evolution import EvolutionService, EvolutionStore
from ontology_engine.manager import OntologyManager


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def isolated_v4_app(tmp_path):
    """Configure isolated app.state across all v4 subsystems with mocked graph/vector backends."""
    import os
    from pathlib import Path

    admin_cfg_path = Path("data/admin_config.json")
    admin_cfg_backup = admin_cfg_path.read_text() if admin_cfg_path.exists() else None

    app.state.auth_service = AuthService()
    app.state.guardrails = GuardrailEngine()
    app.state.context_engine = ContextEngine()
    app.state.ontology_manager = OntologyManager()

    # Crawler with isolated temp directory
    watch_dir = tmp_path / "incoming"
    watch_dir.mkdir(parents=True, exist_ok=True)
    app.state.crawler = CrawlerService(watch_dir=watch_dir)

    # Alert engine backed by temp SQLite
    alert_store = AlertStore(db_path=str(tmp_path / "v4_e2e_alerts.db"))
    app.state.alert_engine = AlertEngine(store=alert_store)

    # Evolution service backed by temp SQLite
    evo_store = EvolutionStore(db_path=tmp_path / "v4_e2e_evolution.db")
    app.state.evolution_service = EvolutionService(
        store=evo_store,
        ontology_manager=app.state.ontology_manager,
    )

    # Reconciler with mocked Neo4j AsyncMock driver + temp audit SQLite
    mock_driver = MagicMock()
    mock_session = AsyncMock()
    mock_session.run = AsyncMock()
    mock_driver.session.return_value.__aenter__.return_value = mock_session

    audit_store = ReconciliationAuditStore(db_path=str(tmp_path / "v4_e2e_audit.db"))
    app.state.reconciler = KnowledgeReconciler(
        neo4j_driver=mock_driver,
        qdrant_client=None,
        audit_store=audit_store,
    )

    yield {
        "watch_dir": watch_dir,
        "mock_neo4j_session": mock_session,
    }

    if admin_cfg_backup is not None:
        admin_cfg_path.write_text(admin_cfg_backup)
    elif admin_cfg_path.exists():
        os.remove(admin_cfg_path)


def _build_extension_style_uka_bytes(session_id: str) -> bytes:
    """Synthesize a compliant .uka ZIP archive mimicking the Chrome Extension UKAPackager."""
    context_md = (
        "# Clinical Telemetry Summary\n\n"
        "Evaluated patient record with Lisinopril 20mg and elevated serum potassium.\n"
    )
    manifest_schema = "name: healthtech\nversion: '2.0'\nentities: [Patient, Medication, Observation]\n"
    transcript = [
        {
            "role": "user",
            "content": "Review Lisinopril dosage and potassium trend.",
            "timestamp": "2026-12-29T00:00:00Z",
        },
        {
            "role": "assistant",
            "content": "Serum potassium exceeds threshold; alert triggered under clinical rule.",
            "timestamp": "2026-12-29T00:00:01Z",
        },
    ]
    subgraph = {
        "nodes": [{"id": "med-lisinopril", "label": "Medication", "properties": {"name": "Lisinopril"}}],
        "edges": [],
    }

    payload_files = {
        "context.md": context_md.encode("utf-8"),
        "ontology/schema.yaml": manifest_schema.encode("utf-8"),
        "conversations/transcript.json": json.dumps(transcript).encode("utf-8"),
        "graph/subgraph.json": json.dumps(subgraph).encode("utf-8"),
    }
    checksums = {
        path: hashlib.sha256(raw).hexdigest() for path, raw in payload_files.items()
    }
    manifest = {
        "spec_version": "0.1.0",
        "artifact_id": f"uka_web_{uuid.uuid4().hex[:8]}",
        "created_at": "2026-12-29T00:00:00Z",
        "source": "uka-web-extension",
        "domain": "healthtech",
        "stats": {
            "messages_count": len(transcript),
            "nodes_count": len(subgraph["nodes"]),
            "edges_count": 0,
            "vectors_count": 0,
        },
        "checksums": checksums,
    }

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))
        for path, raw in payload_files.items():
            zf.writestr(path, raw)
    return buf.getvalue()


@pytest.mark.asyncio
async def test_v4_e2e_auth_guardrails_crawler_and_alerts(isolated_v4_app):
    """Flow 1: Auth RBAC -> PEP-PDP PII Inspection -> Crawler Webhook -> Standing Alert Trigger."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        # 1. Authenticate Admin and Demo users
        admin_tok = (await client.post("/api/v2/auth/verify", json={"passcode": ADMIN_KEY})).json()["token"]
        demo_tok = (await client.post("/api/v2/auth/verify", json={"passcode": DEMO_CODE})).json()["token"]
        admin_headers = {"Authorization": f"Bearer {admin_tok}"}
        demo_headers = {"Authorization": f"Bearer {demo_tok}"}

        # 2. Verify Hybrid PII inspection (NPI + DEA masked, medication Lisinopril spared, RBAC enforced)
        inspect_viewer = await client.post(
            "/api/v2/guardrails/inspect",
            json={
                "text": "Prescribed Lisinopril 20mg under NPI 1234567893 and DEA AB1234563.",
                "domain": "healthtech",
                "user_role": "viewer",
            },
            headers=demo_headers,
        )
        assert inspect_viewer.status_code == 200
        v_data = inspect_viewer.json()
        assert "Lisinopril" in v_data["masked_text"]
        assert "1234567893" not in v_data["masked_text"]
        assert "AB1234563" not in v_data["masked_text"]
        assert v_data["unmask_decision"]["allow"] is False

        inspect_officer = await client.post(
            "/api/v2/guardrails/inspect",
            json={
                "text": "Provider NPI 1234567893",
                "domain": "healthtech",
                "user_role": "compliance_officer",
            },
            headers=admin_headers,
        )
        assert inspect_officer.status_code == 200
        assert inspect_officer.json()["unmask_decision"]["allow"] is True

        # 3. Create custom standing alert rule (Demo denied 403, Admin succeeds)
        rule_payload = {
            "name": "Critical Hyperkalemia Spike",
            "description": "Triggers when ingested Observation potassium > 5.5",
            "rule_type": "property_threshold",
            "target_label": "Observation",
            "property_name": "potassium",
            "operator": ">",
            "threshold_value": 5.5,
            "severity": "CRITICAL",
        }
        assert (await client.post("/api/v2/alerts/rules", json=rule_payload, headers=demo_headers)).status_code == 403
        rule_res = await client.post("/api/v2/alerts/rules", json=rule_payload, headers=admin_headers)
        assert rule_res.status_code == 200

        # 4. Simulate crawler webhook intake followed by proactive alert evaluation
        webhook_res = await client.post(
            "/api/v2/crawler/webhook",
            json={
                "filename": "ehr_lab_potassium.json",
                "content": '{"patient_id": "P-909", "potassium": 6.2, "medication": "Lisinopril"}',
                "metadata": {"source": "lab_feed"},
            },
            headers=admin_headers,
        )
        assert webhook_res.status_code == 200
        assert webhook_res.json()["detected_domain"] == "healthtech"

        triggered = await app.state.alert_engine.evaluate_entities(
            entities=[{"_label": "Observation", "id": "obs-909", "potassium": 6.2}],
            source_name="ehr_lab_potassium.json",
        )
        assert len(triggered) >= 1

        # 5. Verify unread badge count & resolve alert
        unread_res = await client.get("/api/v2/alerts/unread-count", headers=demo_headers)
        assert unread_res.status_code == 200
        assert unread_res.json()["unread_count"] >= 1

        alert_id = triggered[0].id
        assert (await client.post(f"/api/v2/alerts/{alert_id}/read", headers=demo_headers)).status_code == 200


@pytest.mark.asyncio
async def test_v4_e2e_ontology_evolution_and_self_healing_reconciliation(isolated_v4_app):
    """Flow 2: Dynamic Ontology Evolution proposal lifecycle + Self-Healing merge & rollback."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        admin_tok = (await client.post("/api/v2/auth/verify", json={"passcode": ADMIN_KEY})).json()["token"]
        admin_headers = {"Authorization": f"Bearer {admin_tok}"}

        # 1. Record unrecognized concept -> synthesize YAML evolution proposal
        cand_res = await client.post(
            "/api/v2/ontology/evolution/candidates",
            json={
                "name": "pharmacogenomic_marker",
                "category": "entity",
                "context": "CYP2C19 allele tested prior to clopidogrel therapy",
                "properties": ["gene_symbol", "phenotype"],
            },
            headers=admin_headers,
        )
        assert cand_res.status_code == 200

        prop_res = await client.post(
            "/api/v2/ontology/evolution/proposals/generate",
            json={"schema_name": "healthtech", "cluster_name": "Genomic Marker"},
            headers=admin_headers,
        )
        assert prop_res.status_code == 200
        prop = prop_res.json()["proposal"]
        assert prop["impact_assessment"]["palantir_governance_score"] == 100
        assert prop["concept_name"] == "GenomicMarker"
        assert "GenomicMarker" in prop["updated_yaml"]
        assert "GenomicMarker" in prop["diff"]

        # Reject cleanly without mutating tracked repository schema YAML files
        rej_res = await client.post(
            f"/api/v2/ontology/evolution/proposals/{prop['proposal_id']}/reject",
            json={"notes": "Verified in E2E test without modifying repo schemas"},
            headers=admin_headers,
        )
        assert rej_res.status_code == 200
        assert rej_res.json()["status"] == "REJECTED"

        # 2. Execute duplicate entity merge via Self-Healing Reconciler + rollback
        candidate = {
            "source_id": "med-alias-1",
            "canonical_id": "med-canon-1",
            "entity_label": "Medication",
            "source_name": "Lisinopril Oral",
            "canonical_name": "Lisinopril",
            "similarity_score": 0.93,
            "match_reasons": ["Jaro-Winkler similarity >= 0.9"],
            "source_props": {"name": "Lisinopril Oral", "class": "ACE Inhibitor"},
            "canonical_props": {"name": "Lisinopril", "dosage_unit": "mg"},
        }
        merge_res = await client.post(
            "/api/v2/reconciliation/merge",
            json={"candidate": candidate, "dry_run": False},
            headers=admin_headers,
        )
        assert merge_res.status_code == 200
        merge_id = merge_res.json()["records"][0]["merge_id"]
        assert isolated_v4_app["mock_neo4j_session"].run.await_count >= 1

        # Rollback merge via audit history
        rb_res = await client.post(
            "/api/v2/reconciliation/rollback",
            json={"merge_id": merge_id},
            headers=admin_headers,
        )
        assert rb_res.status_code == 200
        assert rb_res.json()["status"] == "rolled_back"


@pytest.mark.asyncio
async def test_v4_e2e_uka_extension_import_and_meta_agent_integration(isolated_v4_app):
    """Flow 3: Web Extension `.uka` bundle import -> Context restoration -> Meta Agent telemetry & controls."""
    test_sid = f"ext-e2e-{uuid.uuid4().hex[:8]}"
    uka_bytes = _build_extension_style_uka_bytes(test_sid)

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            admin_tok = (await client.post("/api/v2/auth/verify", json={"passcode": ADMIN_KEY})).json()["token"]
            admin_headers = {"Authorization": f"Bearer {admin_tok}"}

            # 1. Import `.uka` bundle synthesized in extension format into CKP backend
            import_res = await client.post(
                "/api/v2/uka/import",
                files={"file": (f"{test_sid}.uka", uka_bytes, "application/x-uka+zip")},
                data={"session_id": test_sid},
                headers=admin_headers,
            )
            assert import_res.status_code == 200
            imp_data = import_res.json()
            assert imp_data["status"] == "success"
            assert imp_data["messages_restored"] == 2

            restored = app.state.context_engine.get_session(test_sid)
            assert restored is not None
            assert len(restored.messages) == 2

            # 2. Seed an unread alert via default Hyperkalemia standing rule (value > 5.5) and toggle guardrails
            await app.state.alert_engine.evaluate_entities(
                entities=[{"_label": "Observation", "id": "obs-k", "value": 6.4}],
                source_name=f"{test_sid}.uka",
            )
            toggle_res = await client.post(
                "/api/v2/meta-agent/guardrails/toggle",
                json={"strict_compliance_mode": True, "active_domain": "healthtech"},
                headers=admin_headers,
            )
            assert toggle_res.status_code == 200
            assert toggle_res.json()["guardrails"]["strict_compliance_mode"] is True

            # 3. Query Meta Agent on /alerts verifying live telemetry snapshot fuses all subsystems
            assist_res = await client.post(
                "/api/v2/meta-agent/assist",
                json={
                    "message": "How many unread alerts exist right now?",
                    "route": "/alerts",
                    "active_schema": "healthtech",
                    "active_session_id": test_sid,
                    "client_state": {"offline_mode": True},
                },
                headers=admin_headers,
            )
            assert assist_res.status_code == 200
            assist_body = assist_res.json()
            assert assist_body["route"] == "/alerts"
            assert assist_body["telemetry_snapshot"]["unread_alerts"] >= 1
            assert assist_body["telemetry_snapshot"]["guardrails"]["strict_compliance_mode"] is True
            assert assist_body["telemetry_snapshot"]["crawler"]["status"] is not None
            assert "1 unread" in assist_body["reply"] or "unread alert" in assist_body["reply"].lower()
    finally:
        app.state.context_engine.clear_session(test_sid)
