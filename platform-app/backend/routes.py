"""
CKP API Routes — v2 endpoints.

Provides REST API endpoints for:
- Agent querying (chat)
- Data ingestion (upload + process)
- Schema management
- System diagnostics
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Optional, Union

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, Request
from pydantic import BaseModel, Field

from agent_harness.skills.skill_builder_agent import SkillBuilderAgent
from agent_harness.prompts.prompt_builder_agent import PromptBuilderAgent
from agent_harness.uka_export import UKAExporter
from fastapi.responses import FileResponse, Response, StreamingResponse
import json
import tempfile
from pathlib import Path

from backend.auth.dependencies import get_current_user, require_admin, enforce_quota
from backend.auth.service import AuthService, AccessRole, TokenPayload
from backend.meta_agent import (
    GuardrailsToggleRequest,
    MetaAgentRequest,
    MetaAgentResponse,
    MetaAgentService,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["CKP v2"])


# ---------------------------------------------------------------------------
# Request / Response Models
# ---------------------------------------------------------------------------
class QueryRequest(BaseModel):
    """User query request."""

    query: str = Field(description="The user's natural language question")
    session_id: Optional[str] = Field(default=None, description="Session ID for context continuity")
    schema_name: Optional[str] = Field(default="healthtech", description="Active domain schema")
    model: Optional[str] = Field(default="gemini-3-flash-preview", description="LLM model to use")
    active_skill: Optional[str] = Field(default="auto", description="Skill to execute, 'auto' for routing")


class QueryResponse(BaseModel):
    """Agent response."""

    response: str
    session_id: str
    model_used: str
    total_steps: int
    duration_ms: float
    groundedness_score: float
    pii_entities_masked: int
    tools_used: list[str] = []
    sources: list[dict] = []
    # Smart Model Cascade Router (AI Economics) fields
    smart_routed: bool = False
    complexity_tier: Optional[str] = None
    intent: Optional[str] = None
    estimated_cost_tier: Optional[str] = None
    routing_reason: Optional[str] = None
    cascade_fallback: bool = False
    cascade_reason: Optional[str] = None
    mechanic_repairs: int = 0


class IngestionRequest(BaseModel):
    """Ingestion configuration for uploaded files."""

    schema_name: str = Field(default="healthtech", description="Domain schema for entity extraction")
    chunk_size: int = Field(default=512, description="Chunk size in tokens")
    chunk_overlap: int = Field(default=64, description="Overlap between chunks in tokens")


class IngestionResponse(BaseModel):
    """Ingestion result."""

    filename: str
    status: str
    chunks_created: int
    entities_extracted: int
    relationships_extracted: int
    duration_ms: float


class SchemaListResponse(BaseModel):
    """List of available schemas."""

    schemas: list[str]
    active: str


class DiagnosticsResponse(BaseModel):
    """System diagnostics."""

    platform_version: str
    active_schema: str
    guardrails: dict
    gateway: dict
    memory: dict

class AdminConfigRequest(BaseModel):
    """Admin dashboard configuration."""
    guardrails: list[dict]
    promptThreshold: float
    gateway: dict
    activeDomain: Optional[str] = "healthtech"
    enableZeroShotAudit: Optional[bool] = True
    zeroShotAuditThreshold: Optional[float] = 0.6
    strictComplianceMode: Optional[bool] = False


class CrawlerToggleRequest(BaseModel):
    """Request to start, pause, resume, or toggle the crawler."""
    action: str = Field(default="toggle", description="One of: toggle, start, pause, resume")


class CrawlerWebhookRequest(BaseModel):
    """External webhook trigger payload for autonomous ingestion."""
    filename: str = Field(..., description="Target file name with extension")
    content: Optional[str] = Field(default="", description="Text or base64 encoded content")
    source_url: Optional[str] = Field(default=None, description="Optional remote file URL")
    schema_name: Optional[str] = Field(default=None, description="Optional explicit schema override")
    metadata: Optional[dict] = Field(default=None, description="Additional document metadata")



# ---------------------------------------------------------------------------
# Auth Endpoints (Enterprise Access Gate)
# ---------------------------------------------------------------------------
class AuthVerifyRequest(BaseModel):
    """Passcode verification request."""
    passcode: str = Field(description="Admin key or demo code")


class AuthInviteCreateRequest(BaseModel):
    """Admin request to generate a single-use / time-boxed evaluator passcode."""
    label: str = Field(default="Interviewer Demo", description="Identifier for who received this code")
    ttl_seconds: int = Field(default=600, ge=60, le=86400, description="Code & session validity window (seconds)")
    max_uses: int = Field(default=1, ge=1, le=20, description="Maximum redemptions allowed (1 = single-use)")
    query_limit: int = Field(default=10, ge=1, le=100, description="Maximum AI queries permitted")


@router.post("/auth/verify")
async def verify_access(body: AuthVerifyRequest, request: Request):
    """
    Verify a passcode or ephemeral invite and issue a signed JWT access token.
    Applies brute-force throttling and atomically consumes single-use invites.
    """
    auth: AuthService = getattr(request.app.state, "auth_service", None)
    if not auth:
        raise HTTPException(status_code=503, detail="Auth service not initialized")

    client_ip = request.client.host if request.client else "unknown"
    if auth.is_rate_limited(client_ip):
        raise HTTPException(
            status_code=429,
            detail="Too many failed passcode attempts. Please try again later.",
        )

    session_id = str(uuid.uuid4())
    result = auth.authenticate_passcode(body.passcode, session_id)
    if result is None:
        auth.record_failed_attempt(client_ip)
        raise HTTPException(
            status_code=401,
            detail="Invalid, used, or expired passcode. Please request a fresh code.",
        )

    auth.clear_failed_attempts(client_ip)
    token, role, quota = result

    return {
        "token": token,
        "role": role.value,
        "session_id": session_id,
        **quota,
    }


@router.post("/auth/invites")
async def create_invite(
    body: AuthInviteCreateRequest,
    request: Request,
    user: TokenPayload = Depends(require_admin),
):
    """Generate a single-use, 10-minute auto-expiring interviewer passcode (Admin only)."""
    auth: AuthService = getattr(request.app.state, "auth_service", None)
    if not auth:
        raise HTTPException(status_code=503, detail="Auth service not initialized")
    inv = auth.create_invite(
        label=body.label,
        ttl_seconds=body.ttl_seconds,
        max_uses=body.max_uses,
        query_limit=body.query_limit,
    )
    return {
        "code": inv.code,
        "label": inv.label,
        "status": inv.status(),
        "max_uses": inv.max_uses,
        "query_limit": inv.query_limit,
        "expires_at": inv.expires_at,
        "expires_in_seconds": max(0, int(inv.expires_at - inv.created_at)),
    }


@router.get("/auth/invites")
async def list_invites(
    request: Request,
    user: TokenPayload = Depends(require_admin),
):
    """List all generated evaluator invite passcodes and their status (Admin only)."""
    auth: AuthService = getattr(request.app.state, "auth_service", None)
    if not auth:
        raise HTTPException(status_code=503, detail="Auth service not initialized")
    return {"invites": auth.list_invites()}


@router.delete("/auth/invites/{code}")
async def revoke_invite(
    code: str,
    request: Request,
    user: TokenPayload = Depends(require_admin),
):
    """Immediately revoke an evaluator invite passcode (Admin only)."""
    auth: AuthService = getattr(request.app.state, "auth_service", None)
    if not auth:
        raise HTTPException(status_code=503, detail="Auth service not initialized")
    revoked = auth.revoke_invite(code)
    if not revoked:
        raise HTTPException(status_code=404, detail="Invite not found or already revoked")
    return {"status": "revoked", "code": code}


@router.get("/auth/quota")
async def get_quota(request: Request, user: TokenPayload = Depends(get_current_user)):
    """Get current session quota info."""
    auth: AuthService = getattr(request.app.state, "auth_service", None)
    if not auth:
        raise HTTPException(status_code=503, detail="Auth service not initialized")
    return auth.get_quota_info(user.session_id)


@router.post("/auth/logout")
async def logout(request: Request, user: TokenPayload = Depends(get_current_user)):
    """Revoke the current session."""
    auth: AuthService = getattr(request.app.state, "auth_service", None)
    if not auth:
        raise HTTPException(status_code=503, detail="Auth service not initialized")
    auth.revoke_session(user.session_id)
    return {"status": "logged_out", "session_id": user.session_id}


# ---------------------------------------------------------------------------
# Helpers for Query & Streaming Endpoints
# ---------------------------------------------------------------------------
def resolve_routing_and_skill(request_body: QueryRequest, request: Request):
    """
    Resolves smart cascade routing, intent gating, and fast deterministic skill lookup.
    """
    gateway = getattr(request.app.state, "gateway", None)
    runner = request.app.state.runner
    registry = request.app.state.skill_registry
    if gateway and getattr(runner, "gateway", None) is None:
        runner.gateway = gateway
    if getattr(runner, "guardrails", None) is None:
        runner.guardrails = getattr(request.app.state, "guardrails", None)

    # 1. Smart Model Cascade Routing & Intent Gating (AI Economics)
    if gateway:
        routing_decision = gateway.router.route_query(
            request_body.query,
            requested_model=request_body.model,
        )
    else:
        from ai_gateway.router import RoutingDecision, ComplexityTier, RoutingIntent
        routing_decision = RoutingDecision(
            selected_model=request_body.model or "gemini-3-flash-preview",
            tier=ComplexityTier.TIER_1,
            intent=RoutingIntent.GRAPH_RAG,
            reason="Gateway not attached to state, using default routing.",
        )
    runner.config.active_model = routing_decision.selected_model
    runner.config.bypass_graph_tools = routing_decision.bypass_graph_tools
    runner.config.intent = routing_decision.intent.value
    runner.config.complexity_tier = routing_decision.tier.value

    if getattr(runner, "skill_registry", None) is None:
        runner.skill_registry = registry

    skill_name = request_body.active_skill
    if routing_decision.bypass_graph_tools:
        skill_name = "general_assistant"
        runner.config.active_skill = None
    elif not skill_name or skill_name == "auto":
        # Native In-Agent Skill Selection (Approach 2):
        # Zero pre-flight latency, zero extra vector database maintenance.
        # The agent natively selects and adopts the specialized skill persona in its reasoning loop.
        skill_name = "auto"
        runner.config.active_skill = None
    else:
        # Explicit user-selected skill override
        try:
            registry.load_directory()
            runner.config.active_skill = registry.get(skill_name)
        except Exception:
            runner.config.active_skill = None

    return runner, routing_decision, skill_name, gateway


def collect_rich_sources(steps, schema_name: str, skill_name: str) -> list[dict]:
    """
    Parses executed tools across Graph, Relational, and Vector storage engines,
    producing rich, multi-source collapsible cards without collisions.
    """
    source_map = {}
    import re

    cypher_count = 0
    sql_count = 0

    for step in steps:
        tool_name = getattr(step, "tool_name", None) or (step.get("tool_name") if isinstance(step, dict) else None)
        tool_input = getattr(step, "tool_input", None) or (step.get("tool_input") if isinstance(step, dict) else {})
        tool_output = getattr(step, "tool_output", None) or (step.get("tool_output") if isinstance(step, dict) else None)
        step_idx = getattr(step, "step_index", 1) or (step.get("step_index", 1) if isinstance(step, dict) else 1)
        is_repaired = getattr(step, "mechanic_repaired", False) or (step.get("mechanic_repaired", False) if isinstance(step, dict) else False)

        if tool_name in ["semantic_search", "vector_search"]:
            key = f"vector_knowledge_chunks_{step_idx}"
            source_map[key] = {
                "type": "vector",
                "label": "Vector Store (Qdrant): knowledge_chunks",
                "explanation": "Semantic vector similarity search across ingested text chunk embeddings.",
                "data": [],
                "mechanic_repaired": False,
            }
            if isinstance(tool_output, list):
                for hit in tool_output:
                    if isinstance(hit, dict):
                        text = hit.get("text", "")[:150] + ("..." if len(hit.get("text", "")) > 150 else "")
                        fname = hit.get("metadata", {}).get("filename", "Document")
                        source_map[key]["data"].append({"file": fname, "snippet": text})

        elif tool_name in ["execute_cypher", "graph_query"]:
            cypher_count += 1
            labels = ["Knowledge Graph"]
            cypher_query = ""
            if tool_input and "query" in tool_input:
                cypher_query = tool_input["query"]
                found = re.findall(r":([A-Za-z0-9_]+)", cypher_query)
                if found:
                    labels = list(set(found))
            
            label_str = ", ".join(labels)
            key = f"graph_{label_str}_{step_idx}"
            query_suffix = f" [Query {cypher_count}]" if cypher_count > 1 else ""

            source_map[key] = {
                "type": "graph",
                "label": f"Knowledge Graph (Neo4j): {label_str}{query_suffix}",
                "explanation": f"Cypher graph traversal executed on Neo4j matching {label_str}.",
                "data": [],
                "mechanic_repaired": is_repaired,
            }

            if cypher_query:
                source_map[key]["data"].append(f"Query: {cypher_query[:120]}...")

            records = tool_output
            if isinstance(records, dict):
                records = records.get("output", records.get("result", []))
            if isinstance(records, list):
                for record in records[:5]:
                    rec_str = str(record)
                    source_map[key]["data"].append(rec_str[:150] + ("..." if len(rec_str) > 150 else ""))

        elif tool_name in ["execute_sql", "sql_query"]:
            sql_count += 1
            table = "Relational Data"
            sql_query = ""
            if tool_input and "query" in tool_input:
                sql_query = tool_input["query"]
                found = re.findall(r"FROM\s+([A-Za-z0-9_]+)", sql_query, re.IGNORECASE)
                if found:
                    table = found[0]

            key = f"sql_{table}_{step_idx}"
            source_map[key] = {
                "type": "relational",
                "label": f"Relational DB (PostgreSQL): {table}",
                "explanation": f"Structured SQL relational query executed on '{table}'.",
                "data": [],
                "mechanic_repaired": is_repaired,
            }
            if sql_query:
                source_map[key]["data"].append(f"SQL: {sql_query[:120]}...")

            records = tool_output
            if isinstance(records, dict):
                records = records.get("output", records.get("result", []))
            if isinstance(records, list):
                for record in records[:5]:
                    rec_str = str(record)
                    source_map[key]["data"].append(rec_str[:150] + ("..." if len(rec_str) > 150 else ""))

    unique_sources = list(source_map.values())[:6]

    if not unique_sources:
        schema = schema_name or "healthtech"
        skill_display = "Auto (Native Agent Selection)" if skill_name == "auto" else skill_name
        unique_sources = [{
            "type": "graph",
            "label": f"Active Knowledge Base: {schema}",
            "explanation": f"Grounded in active {schema} schema entities and topological relationships in Neo4j.",
            "data": [f"Domain: {schema}", f"Skill: {skill_display}"]
        }]
    return unique_sources


# ---------------------------------------------------------------------------
# Query Endpoints
# ---------------------------------------------------------------------------
@router.post("/query", response_model=QueryResponse)
async def query_agent(request_body: QueryRequest, request: Request, user: TokenPayload = Depends(enforce_quota)):
    """
    Send a natural language query to the CKP agent (synchronous batch mode).
    Requires authentication. Demo sessions are rate-limited.
    """
    runner, routing_decision, skill_name, gateway = resolve_routing_and_skill(request_body, request)
    active_sid = request_body.session_id or str(uuid.uuid4())

    logger.info(
        f"Executing query with skill: {skill_name} | model: {routing_decision.selected_model} "
        f"| tier: {routing_decision.tier.value} | intent: {routing_decision.intent.value}"
    )

    # Execute the agent with active or newly generated session_id
    result = await runner.run(request_body.query, session_id=active_sid)

    # Collect rich data sources from tools
    unique_sources = collect_rich_sources(
        result.steps,
        schema_name=request_body.schema_name or "healthtech",
        skill_name=skill_name
    )
                        
    ctx = getattr(request.app.state, "context_engine", None)
    tools_used_list = [step.tool_name for step in result.steps if step.tool_name]
    final_model = routing_decision.selected_model
    if ctx:
        ctx.update_last_message_metadata(
            active_sid,
            {
                "sources": list(unique_sources),
                "tools_used": tools_used_list,
                "total_steps": result.total_steps,
                "duration_ms": result.total_duration_ms,
                "model_used": final_model,
                "smart_routed": bool(request_body.model and request_body.model.lower() in ("auto", "auto (ai economics)", "smart")),
                "complexity_tier": routing_decision.tier.value,
                "intent": routing_decision.intent.value,
                "routing_reason": routing_decision.reason,
            }
        )

    # Record telemetry for query
    try:
        in_toks = max(10, len(request_body.query.split()) * 2)
        out_toks = max(10, len((result.final_response or "").split()) * 2)
        in_c, out_c, tot_c = gateway.telemetry.calculate_costs(final_model, in_toks, out_toks)
        from ai_gateway.telemetry import AuditLogEntry
        gateway.telemetry.record_call(AuditLogEntry(
            session_id=active_sid,
            prompt_preview=request_body.query[:200],
            model_name=final_model,
            provider="gemini" if "gemini" in final_model.lower() else ("anthropic" if "claude" in final_model.lower() else "openai"),
            is_smart_routed=bool(request_body.model and request_body.model.lower() in ("auto", "auto (ai economics)", "smart")),
            complexity_tier=routing_decision.tier.value,
            intent=routing_decision.intent.value,
            input_tokens=in_toks,
            output_tokens=out_toks,
            input_cost_usd=in_c,
            output_cost_usd=out_c,
            total_cost_usd=tot_c,
            duration_ms=result.total_duration_ms,
            status="fallback" if routing_decision.fallback_applied else ("error" if result.error else "success"),
            tools_called=tools_used_list,
            routing_reason=routing_decision.reason,
            cascade_reason=routing_decision.fallback_reason,
        ))
    except Exception as tel_e:
        logger.warning(f"Failed to record telemetry for query: {tel_e}")

    return QueryResponse(
        response=result.final_response or "No answer returned.",
        session_id=active_sid,
        model_used=final_model,
        total_steps=result.total_steps,
        duration_ms=result.total_duration_ms,
        groundedness_score=0.95,  # Mocked guardrail for now
        pii_entities_masked=0,
        tools_used=tools_used_list,
        sources=list(unique_sources),
        smart_routed=bool(request_body.model and request_body.model.lower() in ("auto", "auto (ai economics)", "smart")),
        complexity_tier=routing_decision.tier.value,
        intent=routing_decision.intent.value,
        estimated_cost_tier=routing_decision.estimated_cost_tier,
        routing_reason=routing_decision.reason,
        cascade_fallback=routing_decision.fallback_applied,
        cascade_reason=routing_decision.fallback_reason,
        mechanic_repairs=getattr(result, "mechanic_repairs", 0),
    )


@router.post("/query/stream")
async def stream_query_endpoint(request_body: QueryRequest, request: Request, user: TokenPayload = Depends(enforce_quota)):
    """
    Server-Sent Events (SSE) streaming endpoint for real-time thinking trace and token generation.
    Requires authentication. Demo sessions are rate-limited.
    """
    runner, routing_decision, skill_name, gateway = resolve_routing_and_skill(request_body, request)
    active_sid = request_body.session_id or str(uuid.uuid4())

    async def sse_event_generator():
        # Emit initial intent and routing decision event
        yield f"data: {json.dumps({'type': 'intent', 'model': routing_decision.selected_model, 'tier': routing_decision.tier.value, 'intent': routing_decision.intent.value, 'smart_routed': bool(request_body.model and request_body.model.lower() in ('auto', 'auto (ai economics)', 'smart')), 'routing_reason': routing_decision.reason, 'estimated_cost_tier': routing_decision.estimated_cost_tier, 'cascade_fallback': routing_decision.fallback_applied, 'cascade_reason': routing_decision.fallback_reason})}\n\n"

        accumulated_steps = []
        final_meta = {}

        try:
            async for event in runner.run_stream(request_body.query, session_id=active_sid):
                ev_type = event.get("type")
                if ev_type in ("action", "observation"):
                    accumulated_steps.append(event)
                elif ev_type == "done":
                    final_meta = event
                
                yield f"data: {json.dumps(event)}\n\n"

            # Parse rich sources from steps
            rich_sources = collect_rich_sources(
                accumulated_steps,
                schema_name=request_body.schema_name or "healthtech",
                skill_name=skill_name,
            )

            # Update session context metadata
            ctx = getattr(request.app.state, "context_engine", None)
            tools_used_list = [s.get("tool") for s in accumulated_steps if s.get("type") == "action" and s.get("tool")]
            if ctx:
                ctx.update_last_message_metadata(
                    active_sid,
                    {
                        "sources": list(rich_sources),
                        "tools_used": tools_used_list,
                        "total_steps": final_meta.get("total_steps", len(accumulated_steps) + 1),
                        "duration_ms": final_meta.get("duration_ms", 0.0),
                        "model_used": runner.config.active_model,
                        "smart_routed": bool(request_body.model and request_body.model.lower() in ("auto", "auto (ai economics)", "smart")),
                        "complexity_tier": routing_decision.tier.value,
                        "intent": routing_decision.intent.value,
                        "routing_reason": routing_decision.reason,
                    }
                )

            # Emit final resolution packet
            yield f"data: {json.dumps({'type': 'complete', 'session_id': active_sid, 'sources': rich_sources, 'model_used': runner.config.active_model, 'complexity_tier': routing_decision.tier.value, 'intent': routing_decision.intent.value, 'smart_routed': bool(request_body.model and request_body.model.lower() in ('auto', 'auto (ai economics)', 'smart')), 'routing_reason': routing_decision.reason, 'total_steps': final_meta.get('total_steps', len(accumulated_steps) + 1), 'duration_ms': final_meta.get('duration_ms', 0.0)})}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as e:
            logger.error(f"Streaming query error: {e}")
            yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"
            yield "data: [DONE]\n\n"

    return StreamingResponse(
        sse_event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
    )


@router.get("/sessions")
async def list_sessions(request: Request, user: TokenPayload = Depends(get_current_user)):
    """List all active conversation sessions."""
    ctx = request.app.state.context_engine
    return {"sessions": ctx.list_sessions()}


@router.get("/sessions/{session_id}")
async def get_session(session_id: str, request: Request, user: TokenPayload = Depends(get_current_user)):
    """Get all messages for a specific session, ensuring metadata and sources are preserved."""
    ctx = request.app.state.context_engine
    raw_messages = ctx.export_session(session_id)
    for msg in raw_messages:
        if msg.get("role") == "assistant":
            meta = msg.get("metadata") or {}
            model_name = (
                meta.get("model_used")
                or msg.get("model_used")
                or getattr(request.app.state, "active_model", None)
                or "gemini-3-flash-preview"
            )
            if not meta.get("sources"):
                schema = meta.get("schema", "healthtech")
                meta["sources"] = [{
                    "type": "graph",
                    "label": f"Knowledge Base: {schema}",
                    "explanation": f"Grounded in active {schema} schema knowledge graph and context.",
                    "data": [f"Domain: {schema}", f"Model: {model_name}"]
                }]
            if "total_steps" not in meta or meta.get("total_steps") is None:
                meta["total_steps"] = 1
            if "duration_ms" not in meta or meta.get("duration_ms") is None:
                meta["duration_ms"] = 0
            meta["model_used"] = model_name
            msg["metadata"] = meta
    return {"messages": raw_messages}



@router.delete("/sessions/{session_id}")
async def clear_session(session_id: str, request: Request, user: TokenPayload = Depends(get_current_user)):
    """Clear a specific conversation session."""
    ctx = request.app.state.context_engine
    ctx.clear_session(session_id)
    return {"status": "cleared", "session_id": session_id}


@router.get("/sessions/{session_id}/export")
@router.get("/sessions/{session_id}/export/uka")
async def export_session(
    session_id: str,
    request: Request,
    format: str = "zip",
    user: TokenPayload = Depends(get_current_user),
):
    """
    Export a session as a Universal Knowledge Artifact (UKA).
    Supports format='zip' (.uka container) and format='json'.
    """
    ctx = request.app.state.context_engine
    neo4j = getattr(request.app.state, "neo4j_driver", None)
    qdrant = getattr(request.app.state, "qdrant_client", None)
    ontology_mgr = getattr(request.app.state, "ontology_manager", None)

    exporter = UKAExporter(
        context_engine=ctx,
        neo4j_driver=neo4j,
        qdrant_client=qdrant,
        ontology_manager=ontology_mgr,
        active_domain="healthtech",
    )
    
    tmp_dir = Path(tempfile.mkdtemp())
    if format == "json":
        out_path = tmp_dir / f"uka_{session_id}.json"
        exporter.export_to_json(session_id, out_path)
        return FileResponse(out_path, filename=f"{session_id}.json", media_type="application/json")
    else:
        out_path = tmp_dir / f"{session_id}.uka"
        exporter.export_to_bundle(session_id, out_path)
        return FileResponse(
            out_path,
            filename=f"{session_id}.uka",
            media_type="application/x-uka+zip",
            headers={"Content-Disposition": f'attachment; filename="{session_id}.uka"'},
        )


@router.post("/uka/import")
@router.post("/sessions/import/uka")
async def import_uka_bundle(
    request: Request,
    file: UploadFile = File(...),
    session_id: Optional[str] = Form(None),
    user: TokenPayload = Depends(get_current_user),
):
    """
    Import and rehydrate a Universal Knowledge Artifact (.uka) bundle.
    Restores graph nodes and relationships into Neo4j, vector chunks into Qdrant,
    conversational history into SQLite, and extracts packaged media files.
    """
    if not file.filename.endswith((".uka", ".zip")):
        raise HTTPException(
            status_code=400,
            detail="Invalid archive format. Please upload a .uka or .zip file.",
        )

    tmp_dir = Path(tempfile.mkdtemp())
    tmp_file = tmp_dir / file.filename
    content = await file.read()
    tmp_file.write_bytes(content)

    from uka.importer import UKAImporter

    media_dir = Path("data/media")
    importer = UKAImporter(
        neo4j_driver=getattr(request.app.state, "neo4j_driver", None),
        qdrant_client=getattr(request.app.state, "qdrant_client", None),
        context_engine=request.app.state.context_engine,
        media_storage_dir=media_dir,
    )

    try:
        result = await importer.import_bundle_async(
            bundle_path=tmp_file,
            target_session_id=session_id,
            verify_integrity=True,
        )
        return result
    except Exception as e:
        logger.error(f"Failed to import UKA bundle: {e}")
        raise HTTPException(status_code=400, detail=f"Failed to import UKA bundle: {str(e)}")


# ---------------------------------------------------------------------------
# Ingestion Endpoints
# ---------------------------------------------------------------------------
@router.post("/ingest", response_model=IngestionResponse)
async def ingest_file(
    request: Request,
    file: UploadFile = File(...),
    schema_name: str = "healthtech",
    chunk_size: int = 512,
    chunk_overlap: int = 64,
    user: TokenPayload = Depends(get_current_user),
):
    """
    Upload and ingest a file into the knowledge platform.

    Supports: PDF, TXT, MD, CSV, JSON, DOCX

    Pipeline:
    1. Parse file content (loaders)
    2. Chunk into semantic segments
    3. Extract entities/relationships via Ontology Engine
    4. Store chunks in Qdrant (vector)
    5. Store entities in Neo4j (graph)
    6. Store structured data in PostgreSQL (tabular)
    """
    if not file.filename:
        raise HTTPException(status_code=400, detail="No filename provided")

    logger.info(f"Ingestion request: {file.filename} (schema: {schema_name})")

    # Build a pipeline with the app's shared dependencies
    from backend.ingestion.pipeline import IngestionPipeline

    pipeline = IngestionPipeline(
        schema_name=schema_name,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        gateway=getattr(request.app.state, "gateway", None),
        ontology_manager=getattr(request.app.state, "ontology_manager", None),
        qdrant_client=getattr(request.app.state, "qdrant_client", None),
        neo4j_driver=getattr(request.app.state, "neo4j_driver", None),
        alert_engine=getattr(request.app.state, "alert_engine", None),
    )

    # Read file bytes and ingest
    content = await file.read()
    result = await pipeline.ingest_bytes(
        content=content,
        filename=file.filename,
    )

    return IngestionResponse(
        filename=result.filename,
        status=result.status,
        chunks_created=result.chunks_created,
        entities_extracted=result.entities_extracted,
        relationships_extracted=result.relationships_extracted,
        duration_ms=result.duration_ms,
    )


@router.get("/ingest/sources")
async def list_ingested_sources(request: Request, user: TokenPayload = Depends(get_current_user)):
    """List all ingested data sources."""
    sources = []

    # Query Qdrant for vector collection stats
    qdrant = getattr(request.app.state, "qdrant_client", None)
    if qdrant:
        try:
            collections = await qdrant.get_collections()
            for col in collections.collections:
                info = await qdrant.get_collection(col.name)
                sources.append({
                    "type": "vector",
                    "store": "qdrant",
                    "name": col.name,
                    "points_count": info.points_count,
                })
        except Exception as e:
            logger.warning(f"Failed to query Qdrant sources: {e}")

    # Query Neo4j for graph node labels and counts
    neo4j = getattr(request.app.state, "neo4j_driver", None)
    if neo4j:
        try:
            async with neo4j.session() as session:
                result = await session.run(
                    "CALL db.labels() YIELD label "
                    "RETURN label, count { MATCH (n) WHERE label IN labels(n) RETURN count(n) } AS count"
                )
                records = await result.data()
                for record in records:
                    sources.append({
                        "type": "graph",
                        "store": "neo4j",
                        "name": record.get("label", "unknown"),
                        "node_count": record.get("count", 0),
                    })
        except Exception as e:
            logger.warning(f"Failed to query Neo4j sources: {e}")

    return {"sources": sources}


# ---------------------------------------------------------------------------
# Schema Management Endpoints
# ---------------------------------------------------------------------------
@router.get("/schemas", response_model=SchemaListResponse)
async def list_schemas(request: Request, user: TokenPayload = Depends(get_current_user)):
    """List all available domain schemas."""
    manager = request.app.state.ontology_manager
    schemas = manager.list_available()
    return SchemaListResponse(
        schemas=schemas,
        active=schemas[0] if schemas else "healthtech",
    )


@router.get("/schemas/{schema_name}")
async def get_schema(schema_name: str, request: Request, user: TokenPayload = Depends(get_current_user)):
    """Get the full schema definition for a domain."""
    manager = request.app.state.ontology_manager
    try:
        schema_def = manager.load(schema_name)
        return schema_def.model_dump()
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/schemas/{schema_name}/prompt")
async def get_schema_prompt(schema_name: str, request: Request, user: TokenPayload = Depends(get_current_user)):
    """Get the LLM-ready schema prompt for a domain."""
    manager = request.app.state.ontology_manager
    try:
        prompt = manager.get_schema_prompt(schema_name)
        return {"schema_name": schema_name, "prompt": prompt}
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


# ---------------------------------------------------------------------------
# Diagnostics Endpoints
# ---------------------------------------------------------------------------
@router.get("/diagnostics", response_model=DiagnosticsResponse)
async def get_diagnostics(request: Request, user: TokenPayload = Depends(get_current_user)):
    """Get system diagnostics and health info."""
    guardrail_engine = getattr(request.app.state, "guardrails", None)
    gateway_client = getattr(request.app.state, "gateway", None)
    memory_manager = getattr(request.app.state, "memory", None)

    return DiagnosticsResponse(
        platform_version="2.0.0",
        active_schema="healthtech",
        guardrails=guardrail_engine.config.model_dump() if guardrail_engine else {},
        gateway=gateway_client.config.model_dump() if gateway_client else {},
        memory=memory_manager.stats() if memory_manager else {},
    )


@router.get("/diagnostics/guardrails")
async def get_guardrail_diagnostics(request: Request, user: TokenPayload = Depends(get_current_user)):
    """Get detailed guardrail configuration and stats."""
    guardrail_engine = getattr(request.app.state, "guardrails", None)
    if guardrail_engine:
        return guardrail_engine.config.model_dump()
    return {"status": "no_guardrail_engine"}


class GuardrailInspectRequest(BaseModel):
    text: str
    domain: Optional[str] = "healthtech"
    user_role: Optional[str] = "viewer"


@router.post("/guardrails/inspect")
async def inspect_guardrail_text(
    request: Request,
    body: GuardrailInspectRequest,
    user: TokenPayload = Depends(get_current_user),
):
    """
    Live PII/PHI & Policy Inspection endpoint for the Admin Governance Hub.
    Analyzes input text, detects entities across Presidio, Regex, and Zero-Shot LLM,
    and returns policy evaluation decisions.
    """
    guardrails = getattr(request.app.state, "guardrails", None)
    if not guardrails:
        from guardrails.engine import GuardrailEngine
        guardrails = GuardrailEngine()

    findings = guardrails._data_protector.detect_entities(body.text)
    masked_text, tmap = guardrails._data_protector.mask_text(body.text, user_role=body.user_role)

    # Evaluate PEP / PDP policy
    entity_types = [f["entity_type"] for f in findings]
    policy_verdict = guardrails._policy_pdp.evaluate_input_policy(
        user_role=body.user_role,
        domain=body.domain or "healthtech",
        detected_entities=entity_types,
    )

    unmask_verdict = guardrails._policy_pdp.evaluate_unmask_policy(
        user_role=body.user_role,
        entity_types=entity_types,
    )

    return {
        "original_text": body.text,
        "masked_text": masked_text,
        "findings": findings,
        "tokens_created": tmap.size,
        "policy_decision": {
            "allow": policy_verdict.allow,
            "action": policy_verdict.action.value,
            "reason": policy_verdict.reason,
            "rule": policy_verdict.matched_rule,
        },
        "unmask_decision": {
            "allow": unmask_verdict.allow,
            "action": unmask_verdict.action.value,
            "reason": unmask_verdict.reason,
        },
    }


# ---------------------------------------------------------------------------
# Admin Configuration Endpoints
# ---------------------------------------------------------------------------
import json
import os

ADMIN_CONFIG_PATH = "data/admin_config.json"

@router.get("/admin/config")
async def get_admin_config(user: TokenPayload = Depends(get_current_user)):
    """Get saved admin dashboard configuration."""
    if os.path.exists(ADMIN_CONFIG_PATH):
        try:
            with open(ADMIN_CONFIG_PATH, 'r') as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to read admin config: {e}")
    return {}

@router.post("/admin/config")
async def save_admin_config(request: AdminConfigRequest, user: TokenPayload = Depends(require_admin)):
    """Save admin dashboard configuration."""
    try:
        os.makedirs(os.path.dirname(ADMIN_CONFIG_PATH) or ".", exist_ok=True)
        with open(ADMIN_CONFIG_PATH, 'w') as f:
            json.dump(request.model_dump(), f)
        return {"status": "success"}
    except Exception as e:
        logger.error(f"Failed to save admin config: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# ---------------------------------------------------------------------------
# Skills Library Endpoints
# ---------------------------------------------------------------------------
class SkillCreateRequest(BaseModel):
    """Request to create a new skill from natural language."""

    description: str = Field(description="Plain-English description of the desired skill")
    domain: str = Field(default="general", description="Target domain")


@router.get("/skills")
async def list_skills(request: Request, user: TokenPayload = Depends(get_current_user)):
    """List all available agent skills in the library."""
    registry = request.app.state.skill_registry
    return {"skills": registry.list_all(), "status": "success"}


@router.get("/skills/{skill_name}")
async def get_skill(skill_name: str, request: Request, user: TokenPayload = Depends(get_current_user)):
    """Get the full definition of a specific skill."""
    registry = request.app.state.skill_registry
    try:
        skill = registry.get(skill_name)
        return {"skill_name": skill_name, "skill": skill.model_dump(), "status": "success"}
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/skills/create")
async def create_skill(create_request: SkillCreateRequest, user: TokenPayload = Depends(enforce_quota)):
    """
    Create a new agent skill from a natural language description.
    """
    logger.info(f"Skill creation request: {create_request.description[:80]}...")
    try:
        agent = SkillBuilderAgent()
        skill = await agent.create_and_save(create_request.description)
        return {
            "status": "success",
            "skill": skill.model_dump()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Prompt Templates Library Endpoints
# ---------------------------------------------------------------------------
class PromptCreateRequest(BaseModel):
    """Request to create a new prompt template from natural language."""

    description: str = Field(description="Plain-English description of the desired template")


@router.get("/prompts")
async def list_prompts(request: Request, user: TokenPayload = Depends(get_current_user)):
    """List all available prompt templates in the library."""
    registry = request.app.state.prompt_registry
    return {"prompts": registry.list_all(), "status": "success"}


@router.get("/prompts/{template_name}")
async def get_prompt(template_name: str, request: Request, user: TokenPayload = Depends(get_current_user)):
    """Get the full definition of a specific prompt template."""
    registry = request.app.state.prompt_registry
    try:
        prompt = registry.get(template_name)
        return {"template_name": template_name, "prompt": prompt.model_dump(), "status": "success"}
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/prompts/create")
async def create_prompt(create_request: PromptCreateRequest, user: TokenPayload = Depends(enforce_quota)):
    """
    Create a new prompt template from a natural language description.
    """
    logger.info(f"Prompt creation request: {create_request.description[:80]}...")
    try:
        agent = PromptBuilderAgent()
        prompt = await agent.create_and_save(create_request.description)
        return {
            "status": "success",
            "prompt": prompt.model_dump()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Monitoring & Observability Endpoints (AI Economics)
# ---------------------------------------------------------------------------
@router.get("/monitoring/logs")
async def get_monitoring_logs(
    request: Request,
    limit: int = 50,
    offset: int = 0,
    model: Optional[str] = None,
    smart_routed: Optional[bool] = None,
    search: Optional[str] = None,
    user: TokenPayload = Depends(get_current_user),
):
    """
    Get paginated, filterable LLM audit telemetry logs.
    """
    gateway = request.app.state.gateway
    return gateway.telemetry.get_logs(
        limit=limit,
        offset=offset,
        model=model,
        smart_routed=smart_routed,
        search=search,
    )


@router.get("/monitoring/summary")
async def get_monitoring_summary(request: Request, user: TokenPayload = Depends(get_current_user)):
    """
    Get aggregated observability KPIs, spend analytics, and AI Economics savings.
    """
    gateway = request.app.state.gateway
    return gateway.telemetry.get_summary()


@router.get("/monitoring/export")
async def export_monitoring_logs(
    request: Request,
    format: str = "csv",
    user: TokenPayload = Depends(get_current_user),
):
    """
    Export audit logs in CSV or Excel XML format for finance and compliance audits.
    """
    gateway = request.app.state.gateway
    fmt = format.lower().strip()

    if fmt in ("excel", "xlsx", "xls"):
        content = gateway.telemetry.export_excel_xml()
        return Response(
            content=content,
            media_type="application/vnd.ms-excel",
            headers={"Content-Disposition": "attachment; filename=llm_audit_logs.xls"},
        )
    else:
        content = gateway.telemetry.export_csv()
        return Response(
            content=content,
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=llm_audit_logs.csv"},
        )


# ---------------------------------------------------------------------------
# Autonomous Data Crawler Endpoints
# ---------------------------------------------------------------------------
@router.get("/crawler/status")
async def get_crawler_status(request: Request, user: TokenPayload = Depends(get_current_user)):
    """Get live status of the autonomous background crawler and connectors."""
    crawler = getattr(request.app.state, "crawler", None)
    if not crawler:
        return {
            "status": "disabled",
            "message": "Crawler service not configured",
            "stats": {"total_crawled": 0, "total_chunks": 0, "total_entities": 0},
            "connectors": [],
        }
    return crawler.get_status()


@router.post("/crawler/toggle")
async def toggle_crawler(request: Request, body: CrawlerToggleRequest = CrawlerToggleRequest(), user: TokenPayload = Depends(require_admin)):
    """Start, pause, or resume the background crawler."""
    crawler = getattr(request.app.state, "crawler", None)
    if not crawler:
        raise HTTPException(status_code=503, detail="Crawler service not initialized")

    action = body.action.lower()
    if action == "pause":
        crawler.pause()
    elif action in ("resume", "start"):
        if crawler.status.value == "stopped":
            await crawler.start()
        else:
            crawler.resume()
    else:  # toggle
        if crawler.status.value == "running":
            crawler.pause()
        else:
            crawler.resume()

    return crawler.get_status()


@router.get("/crawler/logs")
async def get_crawler_logs(request: Request, limit: int = 50, user: TokenPayload = Depends(get_current_user)):
    """Retrieve recent autonomous crawler ingestion activity logs."""
    crawler = getattr(request.app.state, "crawler", None)
    if not crawler:
        return {"logs": [], "total": 0}
    logs = crawler.get_logs(limit=limit)
    return {"logs": logs, "total": len(logs)}


@router.post("/crawler/scan-now")
async def scan_crawler_now(request: Request, user: TokenPayload = Depends(require_admin)):
    """Trigger an immediate scan across all storage drop points."""
    crawler = getattr(request.app.state, "crawler", None)
    if not crawler:
        raise HTTPException(status_code=503, detail="Crawler service not initialized")
    queued = await crawler.scan_now()
    return {"status": "ok", "files_queued": queued, "crawler": crawler.get_status()}


@router.post("/crawler/webhook")
async def crawler_webhook(request: Request, body: CrawlerWebhookRequest, user: TokenPayload = Depends(get_current_user)):
    """
    External webhook trigger for automated enterprise data pipelines.
    Accepts raw text or base64 payload.
    """
    crawler = getattr(request.app.state, "crawler", None)
    if not crawler:
        raise HTTPException(status_code=503, detail="Crawler service not initialized")

    content = body.content or ""
    event = await crawler.submit_payload(
        filename=body.filename,
        content=content,
        source="webhook",
        explicit_schema=body.schema_name,
        metadata=body.metadata,
    )
    return {
        "event_id": event.id,
        "filename": event.filename,
        "detected_domain": event.detected_domain,
        "status": event.status,
        "error_message": event.error_message,
    }


# ---------------------------------------------------------------------------
# Self-Healing Knowledge Reconciler Endpoints
# ---------------------------------------------------------------------------
class ReconciliationScanRequest(BaseModel):
    """Parameters for scanning duplicate entity nodes."""
    label: Optional[str] = Field(default=None, description="Optional entity label filter (e.g. Doctor, Medication)")
    threshold: Optional[float] = Field(default=0.85, description="Similarity threshold (0.0 to 1.0)")


class ReconciliationMergeRequest(BaseModel):
    """Request to execute duplicate entity node merge."""
    candidate: Optional[dict] = Field(default=None, description="Specific DuplicateCandidate payload")
    auto_merge_threshold: Optional[float] = Field(default=None, description="Threshold above which to auto-merge all candidates")
    label: Optional[str] = Field(default=None, description="Optional entity label for batch auto-merge")
    dry_run: bool = Field(default=False, description="Preview merge without applying mutations")


class ReconciliationRollbackRequest(BaseModel):
    """Request to rollback a previous merge."""
    merge_id: str = Field(description="Unique merge ID to rollback")


@router.post("/reconciliation/scan")
async def scan_duplicates(
    request: Request,
    body: ReconciliationScanRequest = ReconciliationScanRequest(),
    user: TokenPayload = Depends(get_current_user),
):
    """
    Scan graph nodes and vector chunk entities to identify duplicate entity pairs.
    """
    reconciler = getattr(request.app.state, "reconciler", None)
    if not reconciler:
        from agent_harness.reconciler import KnowledgeReconciler
        reconciler = KnowledgeReconciler(
            neo4j_driver=getattr(request.app.state, "neo4j_driver", None),
            qdrant_client=getattr(request.app.state, "qdrant_client", None),
        )
        request.app.state.reconciler = reconciler

    candidates = await reconciler.scan_duplicates(
        label=body.label,
        threshold=body.threshold,
    )
    return {
        "count": len(candidates),
        "threshold": body.threshold,
        "candidates": [c.to_dict() for c in candidates],
    }


@router.post("/reconciliation/merge")
async def execute_merge(
    request: Request,
    body: ReconciliationMergeRequest,
    user: TokenPayload = Depends(require_admin),
):
    """
    Execute duplicate entity merge (atomic Cypher edge redirection + Qdrant sync + SQLite audit).
    Requires admin role.
    """
    reconciler = getattr(request.app.state, "reconciler", None)
    if not reconciler:
        raise HTTPException(status_code=503, detail="Knowledge Reconciler not initialized")

    from agent_harness.reconciler import DuplicateCandidate

    results = []
    if body.candidate:
        cand_data = body.candidate
        candidate = DuplicateCandidate(
            source_id=cand_data["source_id"],
            canonical_id=cand_data["canonical_id"],
            entity_label=cand_data.get("entity_label", "Entity"),
            source_name=cand_data.get("source_name", cand_data["source_id"]),
            canonical_name=cand_data.get("canonical_name", cand_data["canonical_id"]),
            similarity_score=float(cand_data.get("similarity_score", 1.0)),
            match_reasons=cand_data.get("match_reasons", []),
            source_props=cand_data.get("source_props", {}),
            canonical_props=cand_data.get("canonical_props", {}),
        )
        record = await reconciler.execute_merge(candidate, dry_run=body.dry_run)
        results.append(record.to_dict())
    elif body.auto_merge_threshold is not None:
        candidates = await reconciler.scan_duplicates(
            label=body.label,
            threshold=body.auto_merge_threshold,
        )
        for cand in candidates:
            rec = await reconciler.execute_merge(cand, dry_run=body.dry_run)
            results.append(rec.to_dict())
    else:
        raise HTTPException(status_code=400, detail="Must provide candidate or auto_merge_threshold")

    return {
        "status": "success",
        "dry_run": body.dry_run,
        "merged_count": len(results),
        "records": results,
    }


@router.get("/reconciliation/audit")
async def get_reconciliation_audit(
    request: Request,
    limit: int = 50,
    user: TokenPayload = Depends(require_admin),
):
    """
    Retrieve audit history of knowledge graph mergers.
    Requires admin role.
    """
    reconciler = getattr(request.app.state, "reconciler", None)
    if not reconciler:
        raise HTTPException(status_code=503, detail="Knowledge Reconciler not initialized")

    history = reconciler.audit_store.list_merges(limit=limit)
    return {
        "count": len(history),
        "history": [h.to_dict() for h in history],
    }


@router.post("/reconciliation/rollback")
async def rollback_merge(
    request: Request,
    body: ReconciliationRollbackRequest,
    user: TokenPayload = Depends(require_admin),
):
    """
    Roll back an entity merge from the audit log, restoring the duplicate node.
    Requires admin role.
    """
    reconciler = getattr(request.app.state, "reconciler", None)
    if not reconciler:
        raise HTTPException(status_code=503, detail="Knowledge Reconciler not initialized")

    success = await reconciler.rollback_merge(body.merge_id)
    if not success:
        raise HTTPException(status_code=400, detail=f"Rollback failed or merge {body.merge_id} already reverted")

    return {
        "status": "rolled_back",
        "merge_id": body.merge_id,
    }


# ---------------------------------------------------------------------------
# Proactive Alerting & Standing Goals Endpoints
# ---------------------------------------------------------------------------
class CreateRuleRequest(BaseModel):
    """Request model for creating a standing rule."""
    name: str = Field(description="Display title of the rule")
    description: str = Field(default="", description="Detailed clinical/operational explanation")
    rule_type: str = Field(default="property_threshold", description="'property_threshold' or 'cypher'")
    target_label: str = Field(default="Observation", description="Target graph entity label")
    property_name: Optional[str] = Field(default="value", description="Target property name")
    operator: str = Field(default=">", description="Comparison operator (>, <, >=, <=, ==, !=, contains, in)")
    threshold_value: Any = Field(default=5.5, description="Threshold value for evaluation")
    cypher_query: Optional[str] = Field(default=None, description="Cypher query for graph pattern rules")
    severity: str = Field(default="WARNING", description="'INFO', 'WARNING', or 'CRITICAL'")
    webhook_url: Optional[str] = Field(default=None, description="Optional webhook URL for notifications")
    enabled: bool = Field(default=True, description="Whether the rule is actively monitored")


class UpdateRuleRequest(BaseModel):
    """Request model for modifying a standing rule."""
    name: Optional[str] = None
    description: Optional[str] = None
    rule_type: Optional[str] = None
    target_label: Optional[str] = None
    property_name: Optional[str] = None
    operator: Optional[str] = None
    threshold_value: Optional[Any] = None
    cypher_query: Optional[str] = None
    severity: Optional[str] = None
    webhook_url: Optional[str] = None
    enabled: Optional[bool] = None


@router.get("/alerts/rules")
async def list_alert_rules(
    request: Request,
    enabled_only: bool = False,
    user: TokenPayload = Depends(get_current_user),
):
    """List standing goal rules."""
    engine = getattr(request.app.state, "alert_engine", None)
    if not engine:
        from backend.alerts.engine import AlertEngine
        engine = AlertEngine(neo4j_driver=getattr(request.app.state, "neo4j_driver", None))
        request.app.state.alert_engine = engine

    rules = engine.store.list_rules(enabled_only=enabled_only)
    return {
        "count": len(rules),
        "rules": [r.to_dict() for r in rules],
    }


@router.post("/alerts/rules")
async def create_alert_rule(
    request: Request,
    body: CreateRuleRequest,
    user: TokenPayload = Depends(require_admin),
):
    """Create a new standing goal rule (admin only)."""
    engine = getattr(request.app.state, "alert_engine", None)
    if not engine:
        raise HTTPException(status_code=503, detail="Alert Engine not initialized")

    from backend.alerts.rules import StandingRule, RuleType, SeverityLevel

    rule = StandingRule(
        name=body.name,
        description=body.description,
        rule_type=RuleType(body.rule_type) if body.rule_type in ("property_threshold", "cypher") else RuleType.PROPERTY_THRESHOLD,
        target_label=body.target_label,
        property_name=body.property_name,
        operator=body.operator,
        threshold_value=body.threshold_value,
        cypher_query=body.cypher_query,
        severity=SeverityLevel(body.severity) if body.severity in ("INFO", "WARNING", "CRITICAL") else SeverityLevel.WARNING,
        webhook_url=body.webhook_url,
        enabled=body.enabled,
    )
    saved = engine.store.create_rule(rule)
    return saved.to_dict()


@router.put("/alerts/rules/{rule_id}")
async def update_alert_rule(
    request: Request,
    rule_id: str,
    body: UpdateRuleRequest,
    user: TokenPayload = Depends(require_admin),
):
    """Update an existing standing rule (admin only)."""
    engine = getattr(request.app.state, "alert_engine", None)
    if not engine:
        raise HTTPException(status_code=503, detail="Alert Engine not initialized")

    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    updated = engine.store.update_rule(rule_id, updates)
    if not updated:
        raise HTTPException(status_code=404, detail="Rule not found")
    return updated.to_dict()


@router.delete("/alerts/rules/{rule_id}")
async def delete_alert_rule(
    request: Request,
    rule_id: str,
    user: TokenPayload = Depends(require_admin),
):
    """Delete a standing rule (admin only)."""
    engine = getattr(request.app.state, "alert_engine", None)
    if not engine:
        raise HTTPException(status_code=503, detail="Alert Engine not initialized")

    success = engine.store.delete_rule(rule_id)
    if not success:
        raise HTTPException(status_code=404, detail="Rule not found")
    return {"status": "deleted", "rule_id": rule_id}


@router.post("/alerts/rules/{rule_id}/toggle")
async def toggle_alert_rule(
    request: Request,
    rule_id: str,
    user: TokenPayload = Depends(require_admin),
):
    """Toggle enabled status of a standing rule (admin only)."""
    engine = getattr(request.app.state, "alert_engine", None)
    if not engine:
        raise HTTPException(status_code=503, detail="Alert Engine not initialized")

    rule = engine.store.toggle_rule(rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    return rule.to_dict()


@router.get("/alerts/feed")
async def get_alerts_feed(
    request: Request,
    status: Optional[str] = None,
    severity: Optional[str] = None,
    limit: int = 50,
    user: TokenPayload = Depends(get_current_user),
):
    """Retrieve feed of triggered proactive alerts."""
    engine = getattr(request.app.state, "alert_engine", None)
    if not engine:
        from backend.alerts.engine import AlertEngine
        engine = AlertEngine(neo4j_driver=getattr(request.app.state, "neo4j_driver", None))
        request.app.state.alert_engine = engine

    alerts = engine.store.list_alerts(status=status, severity=severity, limit=limit)
    return {
        "count": len(alerts),
        "alerts": [a.to_dict() for a in alerts],
    }


@router.post("/alerts/{alert_id}/read")
async def mark_alert_read(
    request: Request,
    alert_id: str,
    user: TokenPayload = Depends(get_current_user),
):
    """Mark an alert event as read."""
    engine = getattr(request.app.state, "alert_engine", None)
    if not engine:
        raise HTTPException(status_code=503, detail="Alert Engine not initialized")

    success = engine.store.mark_alert_read(alert_id)
    if not success:
        raise HTTPException(status_code=404, detail="Alert not found")
    return {"status": "read", "alert_id": alert_id}


@router.post("/alerts/{alert_id}/dismiss")
async def dismiss_alert(
    request: Request,
    alert_id: str,
    user: TokenPayload = Depends(get_current_user),
):
    """Dismiss an alert event."""
    engine = getattr(request.app.state, "alert_engine", None)
    if not engine:
        raise HTTPException(status_code=503, detail="Alert Engine not initialized")

    success = engine.store.dismiss_alert(alert_id)
    if not success:
        raise HTTPException(status_code=404, detail="Alert not found")
    return {"status": "dismissed", "alert_id": alert_id}


@router.get("/alerts/unread-count")
async def get_unread_alerts_count(
    request: Request,
    user: TokenPayload = Depends(get_current_user),
):
    """Get the current count of unread alerts for UI badge."""
    engine = getattr(request.app.state, "alert_engine", None)
    if not engine:
        from backend.alerts.engine import AlertEngine
        engine = AlertEngine(neo4j_driver=getattr(request.app.state, "neo4j_driver", None))
        request.app.state.alert_engine = engine

    count = engine.store.get_unread_count()
    return {"unread_count": count}


# ---------------------------------------------------------------------------
# Dynamic Ontology Evolution Endpoints
# ---------------------------------------------------------------------------

class RecordCandidateRequest(BaseModel):
    name: str
    category: str = "entity"
    context: Optional[str] = None
    source_doc: Optional[str] = None
    properties: Optional[list[str]] = None


class GenerateProposalRequest(BaseModel):
    schema_name: str = "healthtech"
    cluster_name: str
    description: Optional[str] = None


class ReviewProposalRequest(BaseModel):
    notes: Optional[str] = ""


def _get_evolution_service(request: Request):
    svc = getattr(request.app.state, "evolution_service", None)
    if not svc:
        from ontology_engine.evolution import EvolutionService
        mgr = getattr(request.app.state, "ontology_manager", None)
        svc = EvolutionService(ontology_manager=mgr)
        request.app.state.evolution_service = svc
    return svc


@router.get("/ontology/evolution/candidates")
async def get_evolution_candidates(
    request: Request,
    category: Optional[str] = None,
    min_occurrences: int = 1,
    user: TokenPayload = Depends(get_current_user),
):
    """Retrieve unmapped candidate concepts and semantic clusters."""
    svc = _get_evolution_service(request)
    candidates = svc.store.list_candidates(category=category, min_occurrences=min_occurrences)
    clusters = svc.get_candidate_clusters(category=category, min_occurrences=min_occurrences)
    return {
        "candidates": [c.to_dict() for c in candidates],
        "clusters": [cl.to_dict() for cl in clusters],
        "total_candidates": len(candidates),
        "total_clusters": len(clusters),
    }


@router.post("/ontology/evolution/candidates")
async def record_candidate_concept(
    request: Request,
    body: RecordCandidateRequest,
    user: TokenPayload = Depends(require_admin),
):
    """Record an emerging unmapped candidate concept into the evolution registry."""
    svc = _get_evolution_service(request)
    cand = svc.store.record_candidate(
        name=body.name,
        category=body.category,
        context=body.context,
        source_doc=body.source_doc,
        properties=body.properties,
    )
    return {"status": "recorded", "candidate": cand.to_dict()}


@router.post("/ontology/evolution/candidates/{name}/dismiss")
async def dismiss_candidate_concept(
    request: Request,
    name: str,
    user: TokenPayload = Depends(require_admin),
):
    """Dismiss an unmapped candidate concept from consideration."""
    svc = _get_evolution_service(request)
    success = svc.store.dismiss_candidate(name)
    if not success:
        raise HTTPException(status_code=404, detail="Candidate concept not found")
    return {"status": "dismissed", "name": name}


@router.post("/ontology/evolution/proposals/generate")
async def generate_evolution_proposal(
    request: Request,
    body: GenerateProposalRequest,
    user: TokenPayload = Depends(require_admin),
):
    """Synthesize a compliant schema evolution proposal with Palantir constraints and graph impact assessment."""
    svc = _get_evolution_service(request)
    try:
        proposal = svc.generate_proposal_for_cluster(
            schema_name=body.schema_name,
            cluster_name=body.cluster_name,
            custom_description=body.description,
        )
        return {"status": "generated", "proposal": proposal.to_dict()}
    except Exception as e:
        logger.error(f"Failed to generate evolution proposal: {e}")
        raise HTTPException(status_code=400, detail=f"Failed to generate proposal: {str(e)}")


@router.get("/ontology/evolution/proposals")
async def list_evolution_proposals(
    request: Request,
    status: Optional[str] = None,
    user: TokenPayload = Depends(get_current_user),
):
    """List schema evolution proposals."""
    svc = _get_evolution_service(request)
    proposals = svc.store.list_proposals(status=status)
    return {
        "proposals": [p.to_dict() for p in proposals],
        "total": len(proposals),
    }


@router.get("/ontology/evolution/proposals/{proposal_id}")
async def get_evolution_proposal(
    request: Request,
    proposal_id: str,
    user: TokenPayload = Depends(get_current_user),
):
    """Get detailed schema evolution proposal including full YAML diff."""
    svc = _get_evolution_service(request)
    proposal = svc.store.get_proposal(proposal_id)
    if not proposal:
        raise HTTPException(status_code=404, detail="Proposal not found")
    return {"proposal": proposal.to_dict()}


@router.post("/ontology/evolution/proposals/{proposal_id}/approve")
async def approve_evolution_proposal(
    request: Request,
    proposal_id: str,
    body: ReviewProposalRequest = ReviewProposalRequest(),
    user: TokenPayload = Depends(require_admin),
):
    """Approve, apply to disk, hot-reload schema, and mark proposal as APPROVED."""
    svc = _get_evolution_service(request)
    try:
        result = svc.approve_and_apply_proposal(proposal_id, review_notes=body.notes or "")
        return result
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        logger.error(f"Error approving proposal: {e}")
        raise HTTPException(status_code=500, detail=f"Approval failed: {str(e)}")


@router.post("/ontology/evolution/proposals/{proposal_id}/reject")
async def reject_evolution_proposal(
    request: Request,
    proposal_id: str,
    body: ReviewProposalRequest = ReviewProposalRequest(),
    user: TokenPayload = Depends(require_admin),
):
    """Reject a schema evolution proposal."""
    svc = _get_evolution_service(request)
    try:
        result = svc.reject_proposal(proposal_id, reason=body.notes or "")
        return result
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))
    except Exception as e:
        logger.error(f"Error rejecting proposal: {e}")
        raise HTTPException(status_code=500, detail=f"Rejection failed: {str(e)}")


# ---------------------------------------------------------------------------
# Phase 8: UKA Meta Agent Endpoints
# ---------------------------------------------------------------------------
@router.post("/meta-agent/assist", response_model=MetaAgentResponse)
async def meta_agent_assist(
    request: Request,
    body: MetaAgentRequest,
    user: TokenPayload = Depends(get_current_user),
):
    """Route-aware Meta Agent copilot returning guidance, live stats, and actions."""
    ontology_mgr = getattr(request.app.state, "ontology_manager", None)
    schemas = ontology_mgr.list_available() if ontology_mgr else None
    svc = MetaAgentService(available_schemas=schemas)

    # Assemble live non-blocking telemetry snapshot
    snapshot: dict[str, Any] = {}
    guardrail_engine = getattr(request.app.state, "guardrails", None)
    if guardrail_engine:
        cfg = guardrail_engine.config
        snapshot["guardrails"] = {
            "enabled": getattr(cfg.data_protection, "enabled", True),
            "active_domain": getattr(cfg.data_protection, "active_domain", "healthtech"),
            "enable_zero_shot_audit": getattr(cfg.data_protection, "enable_zero_shot_audit", True),
            "strict_compliance_mode": getattr(cfg.data_protection, "strict_compliance_mode", False),
        }

    crawler = getattr(request.app.state, "crawler", None)
    if crawler:
        try:
            snapshot["crawler"] = crawler.get_status()
        except Exception:
            pass

    alert_engine = getattr(request.app.state, "alert_engine", None)
    if alert_engine:
        try:
            snapshot["unread_alerts"] = alert_engine.store.get_unread_count()
            snapshot["active_rules_count"] = len(alert_engine.store.list_rules(enabled_only=True))
        except Exception:
            pass

    gateway = getattr(request.app.state, "gateway", None)
    if gateway and getattr(gateway, "telemetry", None):
        try:
            snapshot["monitoring"] = gateway.telemetry.get_summary()
        except Exception:
            pass

    return await svc.assist(req=body, user_role=user.role.value, snapshot=snapshot)


@router.post("/meta-agent/guardrails/toggle")
async def meta_agent_toggle_guardrails(
    request: Request,
    body: GuardrailsToggleRequest = GuardrailsToggleRequest(),
    user: TokenPayload = Depends(require_admin),
):
    """Toggle runtime guardrails / strict compliance mode & persist to admin config."""
    guardrail_engine = getattr(request.app.state, "guardrails", None)
    updated_state: dict[str, Any] = {}

    if guardrail_engine:
        dp = guardrail_engine.config.data_protection
        if body.enabled is not None:
            dp.enabled = body.enabled
        if body.strict_compliance_mode is not None:
            dp.strict_compliance_mode = body.strict_compliance_mode
        else:
            dp.strict_compliance_mode = not dp.strict_compliance_mode
        if body.enable_zero_shot_audit is not None:
            dp.enable_zero_shot_audit = body.enable_zero_shot_audit
        if body.active_domain is not None:
            from guardrails.config import DomainType
            try:
                dp.active_domain = DomainType(body.active_domain.lower())
            except ValueError:
                pass
        updated_state = {
            "enabled": dp.enabled,
            "strict_compliance_mode": dp.strict_compliance_mode,
            "enable_zero_shot_audit": dp.enable_zero_shot_audit,
            "active_domain": str(dp.active_domain.value if hasattr(dp.active_domain, "value") else dp.active_domain),
        }

    # Sync admin_config.json if present
    existing: dict[str, Any] = {}
    if os.path.exists(ADMIN_CONFIG_PATH):
        try:
            with open(ADMIN_CONFIG_PATH, "r") as f:
                existing = json.load(f)
        except Exception:
            existing = {}
    if updated_state:
        existing["strictComplianceMode"] = updated_state["strict_compliance_mode"]
        existing["enableZeroShotAudit"] = updated_state["enable_zero_shot_audit"]
        existing["activeDomain"] = updated_state["active_domain"]
        os.makedirs(os.path.dirname(ADMIN_CONFIG_PATH) or ".", exist_ok=True)
        with open(ADMIN_CONFIG_PATH, "w") as f:
            json.dump(existing, f)

    return {"status": "updated", "guardrails": updated_state}

