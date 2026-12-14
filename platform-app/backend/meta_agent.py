"""
UKA Meta Agent Service (Phase 8).

Provides route-aware platform assistance, live telemetry/diagnostics introspection,
context-aware suggestion pills, and structured actionable execution plans for the
frontend MetaAgentWidget.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Any, Optional

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Request / Response Schemas
# ---------------------------------------------------------------------------
class MetaAgentAction(BaseModel):
    """Structured executable action returned to the frontend Meta Agent."""

    action_type: str = Field(
        description=(
            "Action identifier: switch_schema | new_chat | toggle_guardrails | "
            "export_uka | scan_crawler | navigate | inspect_pii | refresh_telemetry"
        )
    )
    label: str = Field(description="Human-readable button/chip label")
    params: dict[str, Any] = Field(default_factory=dict)
    requires_admin: bool = Field(default=False)


class MetaAgentRequest(BaseModel):
    """Incoming query from the frontend Meta Agent Widget."""

    message: str = Field(..., min_length=1, max_length=2000)
    route: str = Field(default="/", description="Active frontend route path")
    active_schema: str = Field(default="healthtech")
    active_session_id: Optional[str] = Field(default=None)
    client_state: dict[str, Any] = Field(default_factory=dict)


class MetaAgentResponse(BaseModel):
    """Structured Meta Agent response with answer, route summary, and actions."""

    reply: str
    route: str
    route_title: str
    suggested_actions: list[MetaAgentAction] = Field(default_factory=list)
    suggestion_pills: list[str] = Field(default_factory=list)
    telemetry_snapshot: dict[str, Any] = Field(default_factory=dict)


class GuardrailsToggleRequest(BaseModel):
    """Runtime guardrails toggle request from the Meta Agent (Admin only)."""

    enabled: Optional[bool] = None
    strict_compliance_mode: Optional[bool] = None
    enable_zero_shot_audit: Optional[bool] = None
    active_domain: Optional[str] = None


# ---------------------------------------------------------------------------
# Route Knowledge Base
# ---------------------------------------------------------------------------
ROUTE_PROFILES: dict[str, dict[str, Any]] = {
    "/": {
        "title": "Knowledge Agent Chat",
        "summary": (
            "Conversational Hybrid GraphRAG workspace combining Neo4j property graphs "
            "and Qdrant vector search, plus `.uka` session import/export."
        ),
        "pills": [
            "Start a new chat session",
            "Export current session as .uka",
            "Switch active schema to fintech",
            "Explain how Hybrid GraphRAG routes queries",
        ],
    },
    "/ingest": {
        "title": "Data Ingestion & Autonomous Crawler",
        "summary": (
            "Supports manual multimodal ingestion (.pdf, .docx, .md, .pptx, .png/.jpg, "
            ".mp3/.wav, .mp4, .csv/.json) and 24/7 autonomous filesystem/cloud crawling."
        ),
        "pills": [
            "Scan crawler directory now",
            "Which multimodal file formats are supported?",
            "What is the current crawler status?",
            "Switch active schema to healthtech",
        ],
    },
    "/library": {
        "title": "Ingested Knowledge Library",
        "summary": (
            "Browse ingested source documents, chunk counts, extracted graph entities, "
            "and domain classifications across Neo4j and Qdrant."
        ),
        "pills": [
            "Open Knowledge Agent Chat",
            "Go to Data Ingestion",
            "Explain how entities link to .uka bundles",
        ],
    },
    "/alerts": {
        "title": "Proactive Standing Alerts",
        "summary": (
            "Evaluates incoming ingested nodes and Cypher graph patterns against standing "
            "rules (e.g., Hyperkalemia, High-Dose Metformin) and dispatches CRITICAL/WARNING alerts."
        ),
        "pills": [
            "How many unread alerts exist right now?",
            "Explain property threshold vs Cypher alert rules",
            "Scan crawler to trigger rule evaluation",
        ],
    },
    "/monitoring": {
        "title": "AI Economics & Telemetry",
        "summary": (
            "Tracks per-request token cost, smart-routing savings, model latency, "
            "and cache efficiency across Gemini, Flash, and local Ollama models."
        ),
        "pills": [
            "Show live AI economics summary",
            "Explain Tier-1 vs Tier-2 smart routing",
            "Open Admin Gateway & Guardrails Hub",
        ],
    },
    "/diagnostics": {
        "title": "System Diagnostics",
        "summary": (
            "Displays live platform health, memory statistics, gateway configuration, "
            "and active guardrail subsystem parameters."
        ),
        "pills": [
            "Summarize current system health",
            "Check active guardrail status",
            "Open Admin Configuration Hub",
        ],
    },
    "/admin": {
        "title": "Admin Governance & Evolution Hub",
        "summary": (
            "Configure domain presets (HealthTech HIPAA, FinTech PCI, GDPR), Zero-Shot NER "
            "audit thresholds, PEP-PDP policies, live PII Inspector, Ontology Evolution, and Graph Reconciliation."
        ),
        "pills": [
            "Explain PII masking and Zero-Shot NER audit",
            "Toggle guardrails strict compliance mode",
            "Explain Ontology Evolution vs Self-Healing Graph",
        ],
    },
}


def _normalize_route(route: str) -> str:
    clean = (route or "/").split("?")[0].rstrip("/") or "/"
    return clean if clean in ROUTE_PROFILES else "/"


class MetaAgentService:
    """Stateless async service synthesizing contextual help and executable actions."""

    def __init__(self, available_schemas: Optional[list[str]] = None) -> None:
        self.available_schemas = available_schemas or [
            "healthtech",
            "fintech",
            "edtech",
            "enterprise_ops",
        ]

    async def assist(
        self,
        req: MetaAgentRequest,
        user_role: str = "demo",
        snapshot: Optional[dict[str, Any]] = None,
    ) -> MetaAgentResponse:
        """
        Process a user prompt with active route, schema, role, and live state.
        Detects actionable intents and optionally enhances answers via Gemini Flash
        when available, with deterministic low-latency fallback.
        """
        norm_route = _normalize_route(req.route)
        profile = ROUTE_PROFILES[norm_route]
        state = snapshot or {}
        is_admin = (user_role or "").lower() == "admin"

        actions = self._extract_actions(
            message=req.message,
            route=norm_route,
            active_schema=req.active_schema,
            is_admin=is_admin,
        )
        reply = self._build_deterministic_reply(
            message=req.message,
            route=norm_route,
            profile=profile,
            active_schema=req.active_schema,
            user_role=user_role,
            state=state,
            actions=actions,
        )

        # Optional lightweight Gemini Flash refinement when query is open-ended
        # and no explicit platform action already answers it directly.
        if not actions and os.getenv("GEMINI_API_KEY") and not req.client_state.get("offline_mode"):
            llm_reply = await self._try_llm_refine(
                message=req.message,
                route=norm_route,
                profile=profile,
                active_schema=req.active_schema,
                state=state,
                fallback=reply,
            )
            if llm_reply:
                reply = llm_reply

        return MetaAgentResponse(
            reply=reply,
            route=norm_route,
            route_title=profile["title"],
            suggested_actions=actions,
            suggestion_pills=profile["pills"],
            telemetry_snapshot=state,
        )

    def _extract_actions(
        self,
        message: str,
        route: str,
        active_schema: str,
        is_admin: bool,
    ) -> list[MetaAgentAction]:
        msg = message.lower().strip()
        actions: list[MetaAgentAction] = []

        # Informational questions ("explain ...", "what is ...", "how does ...") should answer
        # rather than mutate state or trigger toggle actions.
        is_informational = bool(
            re.match(r"^(?:explain|what|how|why|show|summarize|describe|which|check)\b", msg)
        )
        if is_informational and "open " not in msg:
            return actions

        # 1. Switch schema intent
        schema_match = re.search(
            r"\b(?:switch|change|set|use)\b.*?\b(?:schema|domain)\b.*?\b("
            + "|".join(re.escape(s) for s in self.available_schemas)
            + r")\b",
            msg,
        )
        if not schema_match:
            for s in self.available_schemas:
                if f"to {s}" in msg or f"schema {s}" in msg:
                    schema_match = s
                    break
        if schema_match:
            target = schema_match.group(1) if hasattr(schema_match, "group") else schema_match
            actions.append(
                MetaAgentAction(
                    action_type="switch_schema",
                    label=f"Switch Schema → {target}",
                    params={"schema": target},
                )
            )

        # 2. New chat session intent
        if any(k in msg for k in ("new chat", "new session", "start a new", "clear chat", "fresh chat")):
            actions.append(
                MetaAgentAction(
                    action_type="new_chat",
                    label="Start New Chat Session",
                    params={},
                )
            )

        # 3. Export .uka bundle intent
        if re.search(r"\b(?:export|download)\b.*?(?:\.?\buka\b|\bsession\b)", msg):
            actions.append(
                MetaAgentAction(
                    action_type="export_uka",
                    label="Export Active .uka Bundle",
                    params={},
                )
            )

        # 4. Scan crawler directory intent
        if any(k in msg for k in ("scan crawler", "scan directory", "scan folder", "scan incoming", "run crawler")):
            actions.append(
                MetaAgentAction(
                    action_type="scan_crawler",
                    label="Scan Crawler Directory Now",
                    params={},
                    requires_admin=True,
                )
            )

        # 5. Guardrails toggle intent
        if any(k in msg for k in ("toggle guardrail", "strict compliance", "enable guardrail", "disable guardrail", "toggle strict")):
            strict_val = True if "enable" in msg or "on" in msg else (False if "disable" in msg or "off" in msg else None)
            actions.append(
                MetaAgentAction(
                    action_type="toggle_guardrails",
                    label="Toggle Guardrails Policy",
                    params={
                        "strict_compliance_mode": strict_val,
                        "toggle_strict": strict_val is None,
                    },
                    requires_admin=True,
                )
            )

        # 6. Navigation hints
        nav_targets = [
            ("/ingest", ("go to ingest", "open ingest", "data ingestion page")),
            ("/admin", ("go to admin", "open admin", "open guardrails")),
            ("/alerts", ("go to alerts", "open alerts", "view unread alerts", "alerts page")),
            ("/monitoring", ("go to monitoring", "open monitoring", "telemetry page")),
            ("/diagnostics", ("go to diagnostics", "open diagnostics")),
            ("/library", ("go to library", "open library")),
            ("/", ("go to chat", "open chat", "knowledge agent chat")),
        ]
        for path, phrases in nav_targets:
            if path != route and any(p in msg for p in phrases):
                actions.append(
                    MetaAgentAction(
                        action_type="navigate",
                        label=f"Open {ROUTE_PROFILES[path]['title']}",
                        params={"route": path},
                    )
                )
                break

        if not is_admin:
            for a in actions:
                if a.requires_admin:
                    a.label = f"{a.label} (Admin Required)"

        return actions

    def _build_deterministic_reply(
        self,
        message: str,
        route: str,
        profile: dict[str, Any],
        active_schema: str,
        user_role: str,
        state: dict[str, Any],
        actions: list[MetaAgentAction],
    ) -> str:
        msg = message.lower()
        is_admin = (user_role or "").lower() == "admin"

        if actions:
            action_list = ", ".join(a.label for a in actions)
            if not is_admin and any(a.requires_admin for a in actions):
                return (
                    f"Prepared action ({action_list}), though Admin privileges are required to modify "
                    f"platform guardrails or trigger background crawler scans. You are currently signed in as `{user_role}`."
                )
            return f"Ready to execute: **{action_list}**. Click the action button below (or confirm) to apply it cleanly on `{profile['title']}`."

        # Context & Telemetry Q&A
        if any(k in msg for k in ("format", "multimodal", "upload", "file type", "ingest")):
            return (
                "**Supported Multimodal Ingestion Formats:**\n"
                "- **Documents:** `.pdf`, `.docx`, `.md`, `.txt`\n"
                "- **Presentations & Structured Data:** `.pptx`, `.csv`, `.json`\n"
                "- **Vision & Media:** `.png`, `.jpg`/`.jpeg` (diagram OCR/captioning), `.mp3`/`.wav` (diarized audio), `.mp4` (scene chronology)\n\n"
                f"Files dropped into `data/incoming/` are automatically filtered for domain `{active_schema}` and queued into Neo4j + Qdrant."
            )

        if any(k in msg for k in ("pii", "phi", "guardrail", "mask", "zero-shot", "pep", "pdp", "ner")):
            g_cfg = state.get("guardrails", {})
            enabled = g_cfg.get("enabled", True)
            domain = g_cfg.get("active_domain", active_schema)
            strict = g_cfg.get("strict_compliance_mode", False)
            return (
                f"**Guardrails & PEP-PDP Status (`enabled={enabled}`, `domain={domain}`, `strict={strict}`):**\n"
                "- **Input/Unmask Governance:** `GuardrailEngine` acts as the Policy Enforcement Point (PEP), delegating RBAC clearance (`viewer` vs `compliance_officer`/`admin`) to `PolicyDecisionPoint` (and optional OPA webhooks).\n"
                "- **Hybrid NER + Checksums:** Presidio NER is paired with CMS NPI Luhn validation, DEA checksum verification, `COMMON_MEDICATIONS` false-positive suppression, and an async Zero-Shot LLM auditor (800ms circuit breaker) for borderline confidence spans."
            )

        if any(k in msg for k in ("alert", "standing rule", "unread", "hyperkalemia", "cypher")):
            unread = state.get("unread_alerts", 0)
            rules_count = state.get("active_rules_count", 0)
            return (
                f"**Proactive Alerts Snapshot:** Currently **{unread} unread alert(s)** across **{rules_count} active standing rule(s)**.\n"
                "- **Property Threshold Rules:** Trigger immediately during ingestion when node attributes cross limits (e.g., `potassium > 5.5`).\n"
                "- **Cypher Pattern Rules:** Run multi-hop graph checks across newly merged Neo4j subgraphs for drug interactions or compliance violations."
            )

        if any(k in msg for k in ("crawler", "watchdog", "incoming")):
            crawler = state.get("crawler", {})
            c_status = crawler.get("status", "unknown")
            c_stats = crawler.get("stats", {})
            processed = c_stats.get("total_crawled", c_stats.get("processed", 0))
            return (
                f"**Autonomous Crawler Status:** `{c_status}` (processed files: **{processed}**).\n"
                "The watchdog service monitors `data/incoming/` with write-completion debouncing, validates integrity and domain fit, and dispatches documents asynchronously to the ingestion pipeline."
            )

        if any(k in msg for k in ("cost", "economic", "routing", "telemetry", "monitoring", "tier")):
            mon = state.get("monitoring", {})
            total_reqs = mon.get("total_requests", 0)
            total_cost = mon.get("total_spend_usd", mon.get("total_cost_usd", 0.0)) or 0.0
            savings_pct = mon.get("savings_percentage", 0)
            return (
                f"**AI Economics & Routing Snapshot:** **{total_reqs} tracked requests**, total spend **${total_cost:.5f}** (~{savings_pct}% saved).\n"
                "- **Smart Routing:** Simple lookups route to low-cost Tier-1 Flash models, while complex multi-hop Cypher/GraphRAG reasoning escalates cleanly to Tier-2 Pro models with semantic caching."
            )

        if any(k in msg for k in ("uka", ".uka", "artifact", "portable", "export")):
            return (
                "**Universal Knowledge Artifact (`.uka`):** A self-contained, SHA-256 signed container (`application/x-uka+zip`) bundling conversational memory, active Neo4j subgraph triples, Qdrant vector chunks, ontology YAML schemas, and sidecar media.\n"
                "You can export an active chat session directly from Chat or clip live web research with the `.uka` Chrome Extension."
            )

        if any(k in msg for k in ("evolution", "reconcil", "self-heal", "merge")):
            return (
                "**Autonomous Graph Maintenance (Phases 3 & 5):**\n"
                "- **Self-Healing Reconciliation:** Scores duplicate entities (Levenshtein, Jaro-Winkler, vector cosine) and performs atomic Cypher merges + Qdrant payload sync with SQLite rollback.\n"
                "- **Dynamic Ontology Evolution:** Clusters unrecognized entities across documents into Palantir-compliant YAML schema proposals awaiting your 1-click hot-reload approval."
            )

        # Default route-aware response
        return (
            f"You are on **{profile['title']}** (`{route}`) with active schema **`{active_schema}`** (role: `{user_role}`).\n\n"
            f"{profile['summary']}\n\n"
            "Try asking about controls on this page, live telemetry, or ask me to execute an action like switching schemas, scanning the crawler, or exporting `.uka`."
        )

    async def _try_llm_refine(
        self,
        message: str,
        route: str,
        profile: dict[str, Any],
        active_schema: str,
        state: dict[str, Any],
        fallback: str,
    ) -> Optional[str]:
        """Optional async Gemini Flash refinement with strict timeout fallback."""
        try:
            import asyncio
            from google import genai

            api_key = os.getenv("GEMINI_API_KEY")
            if not api_key:
                return None

            prompt = (
                "You are the UKA Meta Agent, an embedded concise technical copilot inside the Cognitive Knowledge Platform.\n"
                f"Active UI Route: {route} ({profile['title']})\n"
                f"Page Purpose: {profile['summary']}\n"
                f"Active Schema: {active_schema}\n"
                f"Live Platform Snapshot: {state}\n"
                f"Baseline Answer: {fallback}\n\n"
                f"User Question: {message}\n"
                "Respond concisely in clean Markdown (max 120 words), grounded strictly in the platform facts above."
            )

            def _call() -> str:
                client = genai.Client(api_key=api_key)
                resp = client.models.generate_content(
                    model=os.getenv("GEMINI_FLASH_MODEL", "gemini-2.5-flash"),
                    contents=prompt,
                )
                return (resp.text or "").strip()

            result = await asyncio.wait_for(asyncio.to_thread(_call), timeout=3.0)
            return result or None
        except Exception as e:
            logger.debug(f"MetaAgent LLM refinement skipped, using deterministic reply: {e}")
            return None
