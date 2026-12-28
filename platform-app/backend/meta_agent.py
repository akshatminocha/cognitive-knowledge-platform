"""
UKA Meta Agent Service (Phase 8+ Upgraded Controller).

Provides route-aware walkthroughs, live telemetry/diagnostics introspection,
structured LLM/deterministic natural-language-to-action planning (navigation,
sub-tab switching, live filter updates, schema switching, guardrails/PII tools,
reconciliation scans, alert rules, and UKA export), and dynamic suggestion pills.
"""

from __future__ import annotations

import asyncio
import json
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
            "export_uka | scan_crawler | navigate | set_filters | inspect_pii | "
            "run_reconcile_scan | open_alert_rule_modal | start_walkthrough"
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
    walkthrough_steps: list[dict[str, Any]] = Field(default_factory=list)
    telemetry_snapshot: dict[str, Any] = Field(default_factory=dict)


class GuardrailsToggleRequest(BaseModel):
    """Runtime guardrails toggle request from the Meta Agent (Admin only)."""

    enabled: Optional[bool] = None
    strict_compliance_mode: Optional[bool] = None
    enable_zero_shot_audit: Optional[bool] = None
    active_domain: Optional[str] = None


# ---------------------------------------------------------------------------
# Route Knowledge Base & Guided Walkthrough Steps
# ---------------------------------------------------------------------------
ROUTE_PROFILES: dict[str, dict[str, Any]] = {
    "/": {
        "title": "Knowledge Agent Chat",
        "summary": (
            "Conversational Hybrid GraphRAG workspace combining Neo4j property graphs "
            "and Qdrant vector search, plus `.uka` session import/export."
        ),
        "pills": [
            "Walk me through this page",
            "Start a new chat session",
            "Export current session as .uka",
            "Switch active schema to fintech",
        ],
        "walkthrough": [
            {"title": "1. Sessions & UKA Sidebar", "detail": "Manage past conversations, start a fresh session, or drag-and-drop import a portable `.uka` bundle."},
            {"title": "2. Model & Skill Routing", "detail": "Select `Auto` for cost-aware Tier-1/Tier-2 smart routing or pick a domain skill from the toolbar."},
            {"title": "3. Reasoning Trace & Export", "detail": "Expand thought/tool traces under any response or export the full session (graph + vectors + transcript) as `.uka`."},
        ],
    },
    "/ingest": {
        "title": "Data Ingestion & Autonomous Crawler",
        "summary": (
            "Supports manual multimodal ingestion (.pdf, .docx, .md, .pptx, .png/.jpg, "
            ".mp3/.wav, .mp4, .csv/.json) and 24/7 autonomous filesystem/cloud crawling."
        ),
        "pills": [
            "Walk me through ingestion & crawler",
            "Scan crawler directory now",
            "Which multimodal file formats are supported?",
            "What is the current crawler status?",
        ],
        "walkthrough": [
            {"title": "1. Multimodal Upload Dropzone", "detail": "Drop PDFs, Word docs, PPTX decks, images, audio, or video files and configure chunk size & overlap."},
            {"title": "2. Autonomous Watchdog Crawler", "detail": "Monitors `data/incoming/` continuously with debouncing and auto-classifies files by domain."},
            {"title": "3. Live Crawler Feed & Manual Scan", "detail": "Pause/resume background crawling or click Scan Now to enqueue waiting files into Neo4j & Qdrant."},
        ],
    },
    "/library": {
        "title": "Ingested Knowledge Library",
        "summary": (
            "Browse ingested source documents, chunk counts, extracted graph entities, "
            "and domain classifications across Neo4j and Qdrant."
        ),
        "pills": [
            "Walk me through Knowledge Library",
            "Open Knowledge Agent Chat",
            "Go to Data Ingestion",
            "Explain how entities link to .uka bundles",
        ],
        "walkthrough": [
            {"title": "1. Ingested Sources Registry", "detail": "Inspect every document processed by manual upload or autonomous crawler along with chunk metrics."},
            {"title": "2. Graph & Vector Grounding", "detail": "Click into any source to review extracted schema entities and vector index mappings."},
        ],
    },
    "/alerts": {
        "title": "Proactive Standing Alerts",
        "summary": (
            "Evaluates incoming ingested nodes and Cypher graph patterns against standing "
            "rules (e.g., Hyperkalemia, High-Dose Metformin) and dispatches CRITICAL/WARNING alerts."
        ),
        "pills": [
            "Show critical unread alerts",
            "Create a new standing alert rule",
            "How many unread alerts exist right now?",
            "Walk me through standing alerts",
        ],
        "walkthrough": [
            {"title": "1. Live Alerts Feed & Severity Filters", "detail": "Filter incoming alerts by read/unread status or severity (`CRITICAL`, `WARNING`, `INFO`)."},
            {"title": "2. Standing Rules Registry", "detail": "Switch to the Standing Rules tab to toggle property thresholds or Cypher graph pattern rules."},
            {"title": "3. Webhook Dispatching", "detail": "Attach optional webhooks to notify external PagerDuty, Slack, or clinical systems on trigger."},
        ],
    },
    "/monitoring": {
        "title": "AI Economics & Telemetry",
        "summary": (
            "Tracks per-request token cost, smart-routing savings, model latency, "
            "and cache efficiency across Gemini, Flash, and local Ollama models."
        ),
        "pills": [
            "Filter telemetry for gemini-2.5-flash",
            "Show smart routed telemetry only",
            "Show live AI economics summary",
            "Walk me through AI Economics",
        ],
        "walkthrough": [
            {"title": "1. AI Economics KPI Cards", "detail": "Review total USD spend, smart-routing savings vs frontier baseline, and cache/routing efficiency."},
            {"title": "2. Filter & Search Toolbar", "detail": "Slice telemetry by model name, explicit vs smart-routed execution, or prompt keyword."},
            {"title": "3. Compliance Audit Exports", "detail": "Download filtered telemetry logs in CSV or Excel format directly from the header actions."},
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
            "Open Admin Guardrails tab",
        ],
        "walkthrough": [
            {"title": "1. Subsystem Configuration Snapshot", "detail": "Inspect active ontology domain, memory stats, gateway routing rules, and guardrail status."},
            {"title": "2. Quick Governance Jump", "detail": "Ask me to open any Admin Hub tab if you want to adjust live thresholds or presets."},
        ],
    },
    "/admin": {
        "title": "Admin Governance & Evolution Hub",
        "summary": (
            "Configure domain presets (HealthTech HIPAA, FinTech PCI, GDPR), Zero-Shot NER "
            "audit thresholds, PEP-PDP policies, live PII Inspector, Ontology Evolution, and Graph Reconciliation."
        ),
        "pills": [
            "Walk me through Admin Hub tabs",
            "Open Ontology Evolution tab",
            "Open Self-Healing Graph tab and scan duplicates",
            "Toggle guardrails strict compliance mode",
        ],
        "walkthrough": [
            {"title": "1. Guardrails & Live PII Inspector", "detail": "Pick HealthTech/FinTech/GDPR presets, tune Zero-Shot NER thresholds, and simulate viewer vs compliance_officer masking."},
            {"title": "2. Gateway & Active Schema", "detail": "Configure LLM rate limits, fallbacks, and inspect entity definitions in the Gateway & Active Schema tabs."},
            {"title": "3. Ontology Evolution & Self-Healing", "detail": "Review emerging concept YAML diffs for 1-click hot reload or scan/merge duplicate Neo4j graph nodes with rollback."},
        ],
    },
}


def _normalize_route(route: str) -> str:
    clean = (route or "/").split("?")[0].rstrip("/") or "/"
    return clean if clean in ROUTE_PROFILES else "/"


class MetaAgentService:
    """Stateless async service synthesizing contextual help, walkthroughs, and UI actions."""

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
        Translate natural-language user requests into structured UI/API actions,
        guided page walkthroughs, or telemetry-backed answers.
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
        walkthrough_steps = self._extract_walkthrough(req.message, profile)

        # If deterministic extraction found nothing and live LLM is available,
        # invoke structured LLM tool/action planner to catch arbitrary phrasings.
        llm_reply: Optional[str] = None
        if (
            not actions
            and not walkthrough_steps
            and os.getenv("GEMINI_API_KEY")
            and not req.client_state.get("offline_mode")
        ):
            planned = await self._plan_with_llm(
                message=req.message,
                route=norm_route,
                profile=profile,
                active_schema=req.active_schema,
                user_role=user_role,
                state=state,
            )
            if planned:
                llm_reply = planned.get("reply")
                for raw_act in planned.get("actions", []):
                    act = self._validate_planned_action(raw_act, is_admin=is_admin)
                    if act:
                        actions.append(act)

        reply = llm_reply or self._build_deterministic_reply(
            message=req.message,
            route=norm_route,
            profile=profile,
            active_schema=req.active_schema,
            user_role=user_role,
            state=state,
            actions=actions,
            walkthrough_steps=walkthrough_steps,
        )

        return MetaAgentResponse(
            reply=reply,
            route=norm_route,
            route_title=profile["title"],
            suggested_actions=actions,
            suggestion_pills=profile["pills"],
            walkthrough_steps=walkthrough_steps,
            telemetry_snapshot=state,
        )

    def _extract_walkthrough(
        self,
        message: str,
        profile: dict[str, Any],
    ) -> list[dict[str, Any]]:
        msg = message.lower()
        if any(k in msg for k in ("walkthrough", "walk me through", "tour", "guide me", "how to use this page", "what is on this page")):
            return profile.get("walkthrough", [])
        return []

    def _extract_actions(
        self,
        message: str,
        route: str,
        active_schema: str,
        is_admin: bool,
    ) -> list[MetaAgentAction]:
        msg = message.lower().strip()
        actions: list[MetaAgentAction] = []

        # Walkthrough takes precedence over informational guard
        if any(k in msg for k in ("walkthrough", "walk me through", "tour", "guide me")):
            actions.append(
                MetaAgentAction(
                    action_type="start_walkthrough",
                    label=f"Start {ROUTE_PROFILES[route]['title']} Walkthrough",
                    params={"route": route},
                )
            )
            return actions

        # 1. Switch schema intent
        schema_match = re.search(
            r"\b(?:switch|change|set|use|select)\b.*?\b(?:schema|domain)\b.*?\b("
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

        # 2. Inline PII Inspection (e.g. "inspect PII: Patient NPI 1234567893")
        pii_match = re.search(r"(?:inspect|check|scan)\s+(?:pii|phi|text)(?:\s+for)?[:\s]+(.+)", message, re.IGNORECASE)
        if pii_match and len(pii_match.group(1).strip()) > 3 and "explain" not in msg:
            actions.append(
                MetaAgentAction(
                    action_type="inspect_pii",
                    label="Inspect Text via PEP-PDP",
                    params={
                        "text": pii_match.group(1).strip().strip("'\""),
                        "domain": active_schema,
                        "user_role": "viewer",
                    },
                )
            )

        # 3. Alerts Filters & Rule Modal (e.g. "show critical unread alerts", "create standing rule")
        if any(k in msg for k in ("new rule", "create rule", "new standing rule", "add alert rule", "create a new standing alert rule")):
            actions.append(
                MetaAgentAction(
                    action_type="open_alert_rule_modal",
                    label="Open New Standing Rule Modal",
                    params={"route": "/alerts", "tab": "rules", "open_rule_modal": True},
                    requires_admin=True,
                )
            )
        elif ("alert" in msg or route == "/alerts") and any(
            w in msg for w in ("show", "filter", "only", "find", "list", "critical", "warning", "unread", "read", "standing rules tab")
        ) and "how many" not in msg and "explain" not in msg:
            filter_params: dict[str, Any] = {"route": "/alerts"}
            if "critical" in msg:
                filter_params["severity"] = "CRITICAL"
            elif "warning" in msg:
                filter_params["severity"] = "WARNING"
            elif "info" in msg:
                filter_params["severity"] = "INFO"

            if "unread" in msg:
                filter_params["status"] = "unread"
            elif re.search(r"\bread\b", msg):
                filter_params["status"] = "read"

            if "rules" in msg:
                filter_params["tab"] = "rules"
            elif "severity" in filter_params or "status" in filter_params:
                filter_params["tab"] = "feed"

            if len(filter_params) > 1:
                summary = ", ".join(f"{k}={v}" for k, v in filter_params.items() if k != "route")
                actions.append(
                    MetaAgentAction(
                        action_type="set_filters",
                        label=f"Apply Alerts Filter ({summary})",
                        params=filter_params,
                    )
                )

        # 4. Monitoring Filters (e.g. "filter telemetry for gemini-2.5-flash", "smart routed only")
        if any(k in msg for k in ("telemetry", "monitoring", "logs", "smart routed", "smart-routed", "gemini", "gpt", "claude")) and any(
            w in msg for w in ("filter", "show", "only", "search", "find")
        ) and "summary" not in msg and "explain" not in msg:
            mon_params: dict[str, Any] = {"route": "/monitoring"}
            for m in ("gemini-2.5-flash", "gemini-2.5-pro", "claude-3-5-sonnet", "gpt-4o-mini", "gpt-4o"):
                if m in msg:
                    mon_params["model"] = m
                    break
            if "smart routed" in msg or "smart-routed" in msg:
                mon_params["smart_routed"] = "true"
            elif "explicit only" in msg:
                mon_params["smart_routed"] = "false"

            search_match = re.search(r"(?:search|matching|containing)\s+['\"]?([a-z0-9_.-]+)['\"]?", msg)
            if search_match:
                mon_params["search"] = search_match.group(1)

            if len(mon_params) > 1:
                summary = ", ".join(f"{k}={v}" for k, v in mon_params.items() if k != "route")
                actions.append(
                    MetaAgentAction(
                        action_type="set_filters",
                        label=f"Filter Monitoring ({summary})",
                        params=mon_params,
                    )
                )

        # 5. Chat Model / Skill switches
        if ("chat" in msg or route == "/") and any(w in msg for w in ("use ", "switch ", "select ", "set ")) and ("model" in msg or "skill" in msg):
            chat_params: dict[str, Any] = {"route": "/"}
            if "auto" in msg:
                chat_params["model"] = "auto"
            elif "pro" in msg:
                chat_params["model"] = "gemini-2.5-pro"
            elif "flash" in msg:
                chat_params["model"] = "gemini-2.5-flash"
            for sk in ("clinical_summary", "knowledge_qa", "fraud_detection"):
                if sk in msg:
                    chat_params["skill"] = sk
            if len(chat_params) > 1:
                actions.append(
                    MetaAgentAction(
                        action_type="set_filters",
                        label="Update Chat Model/Skill",
                        params=chat_params,
                    )
                )

        # 6. Reconciliation Scan intent
        if any(k in msg for k in ("scan duplicate", "find duplicate", "self-healing scan", "run reconciliation", "reconcile graph")):
            actions.append(
                MetaAgentAction(
                    action_type="run_reconcile_scan",
                    label="Scan Duplicate Graph Nodes",
                    params={"threshold": 0.85},
                )
            )

        # 7. New chat session intent
        if any(k in msg for k in ("new chat", "new session", "start a new", "clear chat", "fresh chat")):
            actions.append(
                MetaAgentAction(
                    action_type="new_chat",
                    label="Start New Chat Session",
                    params={},
                )
            )

        # 8. Export .uka bundle intent
        if re.search(r"\b(?:export|download)\b.*?(?:\.?\buka\b|\bsession\b)", msg):
            actions.append(
                MetaAgentAction(
                    action_type="export_uka",
                    label="Export Active .uka Bundle",
                    params={},
                )
            )

        # 9. Scan crawler directory intent
        if any(k in msg for k in ("scan crawler", "scan directory", "scan folder", "scan incoming", "run crawler")):
            actions.append(
                MetaAgentAction(
                    action_type="scan_crawler",
                    label="Scan Crawler Directory Now",
                    params={},
                    requires_admin=True,
                )
            )

        # 10. Guardrails toggle intent (skip purely informational queries)
        is_informational = bool(re.match(r"^(?:explain|what|how|why|summarize|describe|which|check)\b", msg))
        if not is_informational and any(
            k in msg for k in ("toggle guardrail", "strict compliance", "enable guardrail", "disable guardrail", "toggle strict")
        ):
            strict_val = True if "enable" in msg or " on" in msg else (False if "disable" in msg or " off" in msg else None)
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

        # 11. Deep Sub-Tab & Route Navigation
        subtab_targets = [
            ("/admin", "evolution", ("ontology evolution", "evolution tab", "yaml diff", "schema proposals")),
            ("/admin", "reconciliation", ("self-healing", "reconciliation tab", "duplicate entities")),
            ("/admin", "gateway", ("gateway tab", "rate limits", "gateway policies")),
            ("/admin", "ontology", ("active schema tab", "schema viewer")),
            ("/admin", "guardrails", ("guardrails tab", "pii inspector")),
            ("/alerts", "rules", ("standing rules tab", "rules tab")),
            ("/alerts", "feed", ("alerts feed tab",)),
        ]
        nav_added = False
        for target_route, tab_id, phrases in subtab_targets:
            if any(p in msg for p in phrases) and not is_informational and "scan duplicate" not in msg:
                actions.append(
                    MetaAgentAction(
                        action_type="navigate",
                        label=f"Open {ROUTE_PROFILES[target_route]['title']} ({tab_id})",
                        params={"route": target_route, "tab": tab_id},
                    )
                )
                nav_added = True
                break

        if not nav_added:
            nav_targets = [
                ("/ingest", ("go to ingest", "open ingest", "go to data ingestion", "data ingestion page")),
                ("/admin", ("go to admin", "open admin", "open guardrails")),
                ("/alerts", ("go to alerts", "open alerts", "view unread alerts", "alerts page")),
                ("/monitoring", ("go to monitoring", "open monitoring", "telemetry page")),
                ("/diagnostics", ("go to diagnostics", "open diagnostics")),
                ("/library", ("go to library", "open library")),
                ("/", ("go to chat", "open chat", "open knowledge agent", "knowledge agent chat")),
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

    def _validate_planned_action(
        self,
        raw_act: dict[str, Any],
        is_admin: bool,
    ) -> Optional[MetaAgentAction]:
        """Validate LLM-planned action dict against allowed platform tool catalog."""
        allowed = {
            "switch_schema",
            "navigate",
            "set_filters",
            "new_chat",
            "export_uka",
            "scan_crawler",
            "toggle_guardrails",
            "inspect_pii",
            "run_reconcile_scan",
            "open_alert_rule_modal",
            "start_walkthrough",
        }
        a_type = str(raw_act.get("action_type", "")).strip()
        if a_type not in allowed:
            return None
        requires_admin = a_type in ("scan_crawler", "toggle_guardrails", "open_alert_rule_modal")
        label = str(raw_act.get("label") or a_type.replace("_", " ").title())
        if requires_admin and not is_admin and "Admin" not in label:
            label = f"{label} (Admin Required)"
        return MetaAgentAction(
            action_type=a_type,
            label=label,
            params=raw_act.get("params") if isinstance(raw_act.get("params"), dict) else {},
            requires_admin=requires_admin,
        )

    def _build_deterministic_reply(
        self,
        message: str,
        route: str,
        profile: dict[str, Any],
        active_schema: str,
        user_role: str,
        state: dict[str, Any],
        actions: list[MetaAgentAction],
        walkthrough_steps: list[dict[str, Any]],
    ) -> str:
        msg = message.lower()
        is_admin = (user_role or "").lower() == "admin"

        if walkthrough_steps:
            bullets = "\n".join(f"- **{s['title']}:** {s['detail']}" for s in walkthrough_steps)
            return f"**Guided Walkthrough — {profile['title']} (`{route}`):**\n{bullets}"

        if actions:
            action_list = ", ".join(a.label for a in actions)
            if not is_admin and any(a.requires_admin for a in actions):
                return (
                    f"Prepared action ({action_list}), though Admin privileges are required to modify "
                    f"platform guardrails, create alert rules, or trigger background crawler scans. Currently signed in as `{user_role}`."
                )
            return f"Ready to execute: **{action_list}**. Click the action button below to apply it immediately."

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
                "- **Hybrid NER + Checksums:** Presidio NER is paired with CMS NPI Luhn validation, DEA checksum verification, `COMMON_MEDICATIONS` false-positive suppression, and an async Zero-Shot LLM auditor (800ms circuit breaker)."
            )

        if any(k in msg for k in ("alert", "standing rule", "unread", "hyperkalemia", "cypher")):
            unread = state.get("unread_alerts", 0)
            rules_count = state.get("active_rules_count", 0)
            return (
                f"**Proactive Alerts Snapshot:** Currently **{unread} unread alert(s)** across **{rules_count} active standing rule(s)**.\n"
                "- **Property Threshold Rules:** Trigger immediately during ingestion when node attributes cross limits (e.g., `value > 5.5`).\n"
                "- **Cypher Pattern Rules:** Run multi-hop graph checks across newly merged Neo4j subgraphs."
            )

        if any(k in msg for k in ("crawler", "watchdog", "incoming")):
            crawler = state.get("crawler", {})
            c_status = crawler.get("status", "unknown")
            c_stats = crawler.get("stats", {})
            processed = c_stats.get("total_crawled", c_stats.get("processed", 0))
            return (
                f"**Autonomous Crawler Status:** `{c_status}` (processed files: **{processed}**).\n"
                "The watchdog monitors `data/incoming/` with debouncing, validates integrity and domain fit, and dispatches files asynchronously into the ingestion pipeline."
            )

        if any(k in msg for k in ("cost", "economic", "routing", "telemetry", "monitoring", "tier")):
            mon = state.get("monitoring", {})
            total_reqs = mon.get("total_requests", 0)
            total_cost = mon.get("total_spend_usd", mon.get("total_cost_usd", 0.0)) or 0.0
            savings_pct = mon.get("savings_percentage", 0)
            return (
                f"**AI Economics & Routing Snapshot:** **{total_reqs} tracked requests**, total spend **${total_cost:.5f}** (~{savings_pct}% saved).\n"
                "- **Smart Routing:** Routine lookups route to Tier-1 Flash models; complex multi-hop GraphRAG escalates to Tier-2 Pro models with semantic caching."
            )

        if any(k in msg for k in ("uka", ".uka", "artifact", "portable", "export")):
            return (
                "**Universal Knowledge Artifact (`.uka`):** A self-contained, SHA-256 signed ZIP container (`application/x-uka+zip`) bundling conversational memory, active Neo4j subgraph triples, Qdrant vector chunks, ontology YAML schemas, and sidecar media.\n"
                "Use Chat to export sessions, or use the Chrome Extension to clip web pages or export `.zip`/context packets for Claude.ai, ChatGPT, and Claude Code."
            )

        if any(k in msg for k in ("evolution", "reconcil", "self-heal", "merge")):
            return (
                "**Autonomous Graph Maintenance (Phases 3 & 5):**\n"
                "- **Self-Healing Reconciliation:** Scores duplicate entities (Levenshtein, Jaro-Winkler, vector cosine) and executes atomic Cypher merges + Qdrant payload sync with SQLite rollback.\n"
                "- **Dynamic Ontology Evolution:** Clusters unrecognized entities across documents into Palantir-compliant YAML schema proposals awaiting 1-click hot-reload approval."
            )

        # Default route-aware response
        return (
            f"You are on **{profile['title']}** (`{route}`) with active schema **`{active_schema}`** (role: `{user_role}`).\n\n"
            f"{profile['summary']}\n\n"
            "Try asking for a **walkthrough**, **filtering alerts/telemetry**, **jumping to an Admin tab**, or **executing platform actions**."
        )

    async def _plan_with_llm(
        self,
        message: str,
        route: str,
        profile: dict[str, Any],
        active_schema: str,
        user_role: str,
        state: dict[str, Any],
    ) -> Optional[dict[str, Any]]:
        """Structured JSON action planner & Q&A using Gemini Flash with timeout."""
        try:
            from google import genai

            api_key = os.getenv("GEMINI_API_KEY")
            if not api_key:
                return None

            prompt = (
                "You are the UKA Meta Agent, the embedded UI copilot inside Cognitive Knowledge Platform.\n"
                f"Active Route: {route} ({profile['title']})\n"
                f"Page Summary: {profile['summary']}\n"
                f"Active Schema: {active_schema} | Available: {self.available_schemas}\n"
                f"User Role: {user_role} | Telemetry Snapshot: {state}\n\n"
                "Available frontend/API actions:\n"
                "- switch_schema: {schema}\n"
                "- navigate: {route: '/'|'/ingest'|'/library'|'/alerts'|'/monitoring'|'/diagnostics'|'/admin', tab?: string}\n"
                "  Admin tabs: guardrails, gateway, ontology, evolution, reconciliation. Alerts tabs: feed, rules.\n"
                "- set_filters: {route: '/alerts'|'/monitoring'|'/', status?: 'unread'|'read'|'', severity?: 'CRITICAL'|'WARNING'|'INFO'|'', model?: string, smart_routed?: 'true'|'false'|'', search?: string, skill?: string}\n"
                "- inspect_pii: {text, domain, user_role}\n"
                "- run_reconcile_scan: {threshold: 0.85}\n"
                "- open_alert_rule_modal: {route: '/alerts', tab: 'rules', open_rule_modal: true}\n"
                "- new_chat, export_uka, scan_crawler, toggle_guardrails, start_walkthrough\n\n"
                f"User Message: {message}\n"
                'Respond strictly as valid JSON: {"reply": "concise helpful markdown (<100 words)", "actions": [{"action_type": "...", "label": "...", "params": {}}]}'
            )

            def _call() -> dict[str, Any]:
                client = genai.Client(api_key=api_key)
                resp = client.models.generate_content(
                    model=os.getenv("GEMINI_FLASH_MODEL", "gemini-2.5-flash"),
                    contents=prompt,
                )
                raw = (resp.text or "").strip().removeprefix("```json").removesuffix("```").strip()
                parsed = json.loads(raw)
                return parsed if isinstance(parsed, dict) else {}

            result = await asyncio.wait_for(asyncio.to_thread(_call), timeout=3.5)
            return result if result.get("reply") else None
        except Exception as e:
            logger.debug(f"MetaAgent structured LLM planning skipped cleanly: {e}")
            return None
