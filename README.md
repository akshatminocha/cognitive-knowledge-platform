# Cognitive Knowledge Platform

An enterprise-grade cognitive knowledge intelligence platform that transforms unstructured multimodal data into an interactive, grounded knowledge fabric. Autonomous multi-agent routing navigates dual graph (Neo4j) and vector (Qdrant) architectures powered by a dynamic Ontology Engine, while an AI Gateway enforces governance guardrails, manages AI economics, and ensures zero LLM lock-in.

---

## What's New in v4

- **Autonomous Data Crawler Agent (`platform-app/backend/crawler/`):** 24/7 filesystem watchdog (`DirectoryWatcher`) monitoring `data/incoming/`, domain & integrity filtering (`DomainFilter`, `FileIntegrityGate`), multi-cloud/webhook connectors (`POST /api/v2/crawler/webhook`), async ingestion queue, and live UI crawler feed in `IngestPage.jsx`.
- **Enterprise Access Gate & Ephemeral Evaluator Invites (`platform-app/backend/auth/`):** Role-based passcode gate (`UKA_ADMIN_KEY` defaulting to `uka-admin-2026`, `UKA_DEMO_CODE` fallback, and single-use 10-minute auto-expiring interviewer invite passcodes via `/api/v2/auth/invites`), signed HS256 JWT tokens with brute-force throttling, strict server-side `is_session_active` revocation across all protected routes (`get_current_user`, `require_admin`, `enforce_quota`), 10-query evaluator rate limit, and glassmorphic `AccessModal` + sidebar quota & `MM:SS` countdown badge.
- **Self-Healing Knowledge Agent (`packages/agent-harness/agent_harness/reconciler.py`):** Multi-metric duplicate entity detector (Levenshtein, Jaro-Winkler, vector cosine), atomic Cypher node merge & edge redirection, Qdrant payload sync, SQLite audit log with 1-click rollback, and Admin Hub review panel.
- **Proactive Alerting Agent & Standing Goals (`platform-app/backend/alerts/`):** Persistent SQLite `standing_rules` & `alert_history` registry evaluating property thresholds and Cypher graph patterns during ingestion/crawler intake, async webhooks, and dedicated `AlertsPage.jsx` with unread count badge.
- **Dynamic Ontology Evolution Agent (`packages/ontology-engine/ontology_engine/evolution.py`):** Captures unrecognized entity/relation candidates, clusters concepts semantically, synthesizes Palantir-compliant YAML proposals with graph impact scores, and provides visual YAML diffs with 1-click hot-reload approval in `AdminPage.jsx`.
- **UKA Browser Web Extension (Manifest V3) (`extensions/uka-web-extension/`):** Zero-dependency Chrome/Chromium extension built on native `CompressionStream`/`DecompressionStream` (`deflate-raw`) and CRC32 to clip standard web pages, selection text (for canvas apps like Google Docs), and ChatGPT/Claude.ai conversation turns into SHA-256 verified `.uka` bundles, sync via `/api/v2/uka/import`, and bridge context back into Claude.ai, ChatGPT, Gemini, Claude Code, Codex, or Cursor (via 1-click prompt injection, clipboard context packets, `.zip` alias exports, and agent read instructions).
- **Robust PII Masking & PEP-PDP Governance (`packages/guardrails/`):** CMS NPI Luhn & DEA checksum validators, HealthTech & FinTech domain recognizers with full offline regex parity, async Zero-Shot LLM auditor (800ms circuit breaker), `COMMON_MEDICATIONS` & `phonenumbers` false-positive suppression, salted encrypted `TokenMap` with RBAC unmasking/TTL, `PolicyDecisionPoint` (+ optional OPA webhook bridge), and Live PII Inspector in `AdminPage.jsx`.
- **UKA Meta Agent Widget (`platform-app/frontend-react/src/components/MetaAgentWidget.jsx`, `platform-app/backend/meta_agent.py`):** Floating dark-glassmorphic assistant with structured LLM/deterministic natural-language-to-action planning—delivering guided interactive page walkthroughs, sub-tab switching (`Admin`/`Alerts`), live filter updates (`Monitoring`/`Alerts`/`Chat`), inline PII/reconciliation actions, schema switching, `.uka` export, and crawler triggers.
- **Release & Test Coverage:** **224 / 224 passing automated tests** across unit, integration, guardrails, auth, UKA core/extension, and cross-feature v4 E2E workflows (`100%` pass rate) alongside clean Vite production bundling.

---

## What was in v3

- **Universal Knowledge Artifact (.uka):** An open, portable, vendor-agnostic container standard (`application/x-uka+zip`) packaging active Neo4j graph subgraphs, Qdrant vector chunks, Palantir-style domain ontologies, conversational memory, and multimodal companion sidecars with cryptographic SHA-256 integrity verification.
- **UKA FastMCP Server & Ecosystem Adapters:** Standalone FastMCP server exposing 7 inspection, search, and graph querying tools to Claude Desktop, Cursor, and external agents, paired with out-of-the-box adapters for Claude.ai exports, Cursor chats, and Markdown notes.
- **React UI UKA Rehydration Modal:** Dark-mode glassmorphic drag-and-drop bundle importer with live progress indicators, post-import metric cards (restored nodes, edges, vectors, and messages), and one-click active session export.
- **The Mechanic (Query Self-Correction Agent):** Autonomous MCP query interceptor that catches Cypher and SQL runtime failures, executing heuristic and LLM-guided AST repair loops without consuming primary agent step budgets.
- **Multimodal Ingestion Pipeline:** Native ingestion support for PPTX presentations, images (PNG/JPEG), audio recordings (WAV/MP3), and video (MP4) with specialized Slide, Table, and MediaMetadata chunking engines.
- **Semantic Distillation & Infinite Memory Engine:** Rolling conversational compression maintaining `DistilledMemoryState` (key entities, confirmed decisions, constraints, open questions) with archival SQLite storage and optimized context windows.
- **Zero-Trust Secret Scanner & 3-Boundary Governance:** Hybrid Shannon entropy ($H \ge 3.6$) combined with typo-tolerant, multi-permutation contextual credential detection (`password is`, `pwd:`, `pass -`) and Non-Maximum Suppression (NMS) entity span resolution.
- **Real-Time SSE Streaming & Thinking Trace UI:** Asynchronous SSE event streaming (`POST /api/v2/query/stream`) paired with a glassmorphic collapsible Reasoning Trace UI for real-time thought and tool feedback.
- **In-Agent Native Skill Selection (Approach 2):** High-speed persona adoption directly inside the agent loop with 0ms pre-flight latency.
- **Architectural Verification & Strategy Guides:** Documented in [Executive Architectural Assessment (v3)](EXECUTIVE_ARCHITECTURAL_ASSESSMENT_v3.md), [v3 Release Report](v3_release_report.md), and [UKA Ecosystem & Cross-Agent Portability Guide](UKA_ECOSYSTEM_AND_PORTABILITY_GUIDE.md).
- **Comprehensive Test Suite:** 115 / 115 passing automated unit, integration, guardrails, and UKA test suites (100% pass rate).

---

## What was in v2

- **Modular v2 Architecture:** Completely rewritten from monolithic scripts into an asynchronous-first, decoupled multi-package architecture powered by the Google Agent Development Kit (ADK) and Model Context Protocol (MCP).
- **Persistent Data Sources & Traceability:** Dynamic parsing of executed Cypher queries and vector similarity hits, rendering interactive traceability cards that persist across session switches.
- **Enterprise Admin Configuration Hub:** Runtime governance dashboard allowing live toggles of Microsoft Presidio PII/PHI scanners (SSN, Phone, Medical License, Credit Card), prompt injection thresholds, and visual inspection of Domain Schemas.
- **Canonical Session Store:** Multi-session conversation management backed by SQLite and an in-memory Canonical Context Engine, ensuring zero context loss across LLM provider switching.
- **Dynamic Skill Registry:** Hot-reloading YAML skills (`clinical_summary`, `knowledge_qa`, `fraud_detection`) with clinical disambiguation and cross-referencing.
- **Universal Knowledge Artifact (.uka):** One-click export of session histories, graph relationships, vector embeddings, and schema metadata into a portable, vendor-neutral `.uka` zip bundle.
- **Comprehensive Test Suite:** 44/44 passing automated unit, integration, and guardrails tests.

---

## Architecture & Packages

```
cognitive-knowledge-platform/
├── extensions/
│   └── uka-web-extension/  # Manifest V3 Chrome extension (.uka web clipper & side panel inspector)
├── packages/
│   ├── ai-gateway/         # Multi-model routing, LiteLLM fallback chains, rate limiting & caching
│   ├── guardrails/         # Hybrid NER & PEP-PDP governance, CMS/DEA validators, RBAC TokenMap, AST validation
│   ├── ontology-engine/    # Multi-domain YAML schemas + Dynamic Ontology Evolution engine
│   ├── mcp-servers/        # Model Context Protocol servers for Neo4j, Qdrant, PostgreSQL + The Mechanic
│   ├── agent-harness/      # ADK cognitive runtime, context engine, reconciler, reflection loops, UKA exporter
│   ├── uka-core/           # Universal Knowledge Artifact (.uka) models, writer, reader, and importer
│   └── uka-mcp-server/     # FastMCP server exposing .uka bundles to Claude Desktop and Cursor
└── platform-app/
    ├── backend/            # FastAPI orchestrator, ingestion, crawler, auth gate, alerts & Meta Agent routes
    ├── frontend-react/     # React + Vite SPA (Chat, Ingest, Library, Alerts, Monitoring, Diagnostics, Admin, MetaAgentWidget)
    └── frontend/           # Streamlit UI (alternative lightweight client)
```

### Core Packages (`packages/`)

- **[AI Gateway](packages/ai-gateway/)**: A cost-aware multi-model router handling AI economics, semantic caching, and rate limiting. Abstracts away provider differences for seamless mid-session model swapping (Gemini, OpenAI, Anthropic, Ollama).
- **[Guardrails Engine](packages/guardrails/)**: Enterprise governance layer. Enforces PII/PHI data masking via Microsoft Presidio, Cypher/SQL AST validation (restricting queries to read-only execution), prompt injection detection, and groundedness verification.
- **[Ontology Engine](packages/ontology-engine/)**: Schema-driven dynamic ontology manager. Governs how unstructured text is mapped into Neo4j graph nodes and edges across domains (`healthtech.yaml`, `fintech.yaml`, `edtech.yaml`, `enterprise_ops.yaml`).
- **[MCP Servers](packages/mcp-servers/)**: Standardized tool servers built with FastMCP over STDIO:
  - `GraphMCP`: Neo4j graph queries and node/edge inspection.
  - `RetrievalMCP`: Qdrant vector collection search and chunk retrieval.
  - `TabularMCP`: PostgreSQL relational query execution.
- **[Agent Harness](packages/agent-harness/)**: The cognitive execution engine. Features step budgets, self-reflection loops, canonical context windowing, and the **Universal Knowledge Artifact (UKA)** exporter.
- **[UKA Core](packages/uka-core/)**: Standalone Python package implementing the `.uka` container specification, Pydantic v2 schemas, cryptographic SHA-256 verification, and database rehydration.
- **[UKA FastMCP Server](packages/uka-mcp-server/)**: FastMCP server connecting `.uka` archives directly to Claude Desktop, Cursor, and Antigravity over STDIO/SSE.

### Platform Apps & Extensions

- **Backend (FastAPI)**: Central REST API orchestrator exposing `/api/v2/query` (batch & SSE), `/api/v2/ingest`, `/api/v2/auth/*`, `/api/v2/crawler/*`, `/api/v2/alerts/*`, `/api/v2/reconciliation/*`, `/api/v2/ontology/evolution/*`, `/api/v2/guardrails/inspect`, `/api/v2/meta-agent/*`, `/api/v2/sessions/{id}/export/uka`, and `/api/v2/uka/import`.
- **Frontend (React + Vite)**: Dark-mode glassmorphic SPA featuring `AccessModal`, Chat workspace with `.uka` export/import, Autonomous Crawler feed (`Ingest`), Standing Alerts manager (`Alerts`), Observability (`Monitoring`), `Admin` Hub (Live PII Inspector, Evolution Diffs, Self-Healing Reconciliation), and the floating `MetaAgentWidget`.
- **Browser Extension (Manifest V3)**: Companion Chrome/Chromium web extension in [`extensions/uka-web-extension/`](extensions/uka-web-extension/README.md) for client-side `.uka` packaging, SHA-256 tamper inspection, and 1-click backend sync.
- **Frontend (Streamlit)**: Streamlit-based interface providing chat, ingestion, and diagnostics.

---

## The Universal Knowledge Artifact (.uka)

The platform introduces the **Universal Knowledge Artifact (UKA)** format. 

- 📜 **[Formal Specification](UKA_SPEC.md)**: Full container layout, schema definitions, and cryptographic integrity rules.
- 🔄 **[UKA Flow & Lifecycle Guide](UKA_README.md)**: End-to-end lifecycle diagrams, usage tutorials, and rehydration guides.
- 📦 **[UKA Core Documentation](packages/uka-core/README.md)**: Standalone Python package internals and code examples.
- 🔌 **[UKA FastMCP Server](packages/uka-mcp-server/README.md)**: Connecting `.uka` bundles to Claude Desktop and Cursor.
- 🌐 **[UKA Browser Web Extension](extensions/uka-web-extension/README.md)**: Clipping web pages directly into verified `.uka` bundles in Chrome/Chromium.

### Why UKA?
In the current AI landscape, conversational memory and semantic context are locked into proprietary vendor ecosystems (e.g., OpenAI Threads, Anthropic context windows, or proprietary enterprise SaaS databases). Moving your AI application to a new model or platform requires starting from scratch.

### What is UKA?
Just as `.pdf` standardized document sharing across operating systems, **`.uka` standardizes the sharing of AI context.** 

Instead of trapping knowledge in a specific vendor's API, the Agent Harness exports your entire session into a vendor-neutral `.uka` zip bundle containing:
- **Conversation State:** Full canonical transcript with timestamps and tool execution traces.
- **Graph Topology:** Extracted entities and relationships exported in portable JSON and executable Cypher CQL.
- **Vector Chunks:** Dense text segments and embedding metadata.
- **Domain Schemas:** The active ontology definitions governing the session.
- **Multimodal Assets:** Raw media binaries alongside precomputed transcripts, OCR text, and slide notes.

Export a `.uka` bundle and import it into any UKA-compliant system, mobile app, or internal tool—the receiving agent immediately inherits the exact graph context, memory, and grounded knowledge.

---

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Agent Framework** | Python 3.13+, Google ADK (Agent Development Kit), FastMCP |
| **Graph Database** | Neo4j 5.26 (Bolt, Cypher, GDS) |
| **Vector Database** | Qdrant (HNSW index, Cosine distance) |
| **Relational Database** | PostgreSQL 16 (Session metadata, audit logs) |
| **API & Backend** | FastAPI, Uvicorn, LiteLLM, Microsoft Presidio |
| **Frontend** | React 18, Vite, Lucide Icons, Vanilla CSS (Glassmorphism), Streamlit |
| **Package Management** | `uv` (fast Python package installer & resolver) |

---

## Quick Start

### 1. Prerequisites
- Docker & Docker Compose
- [uv](https://github.com/astral-sh/uv) (Python 3.13+)
- Node.js 18+ (for React frontend)

### 2. Start Infrastructure
```bash
docker compose up -d
```
*Starts Neo4j (`:7687`), Qdrant (`:6333`), and PostgreSQL (`:5432`).*

### 3. Configure Environment
```bash
cp .env.example .env
# Set your LLM API keys:
# GOOGLE_API_KEY=your_key_here
# Optional: OPENAI_API_KEY, ANTHROPIC_API_KEY
```

### 4. Install Dependencies
```bash
uv sync
```

### 5. Launch the Platform
```bash
# Launch FastAPI backend + React frontend (Recommended)
./run.sh --react

# Or launch with Streamlit frontend
./run.sh

# Or launch both frontends simultaneously
./run.sh --all
```

- **React UI:** `http://localhost:5173`
- **FastAPI API & Docs:** `http://localhost:8000/docs`
- **Neo4j Browser:** `http://localhost:7474`
- **Qdrant Dashboard:** `http://localhost:6333/dashboard`

### 6. Stop Services
```bash
./scripts/stop.sh
```

---

## Verification & Testing

Run the full automated test suite using `uv`:

```bash
uv run pytest
```

Test coverage (224 tests passing) includes:
- `tests/test_uka/`: UKA models, streaming bundle writer, random-access reader, cryptographic verification, FastMCP tools, ecosystem adapters, and Manifest V3 Web Extension validation.
- `tests/test_agent_harness/`: Canonical message formatting, context windowing, semantic distillation, infinite memory, skill selection, and self-healing graph reconciliation.
- `tests/test_mcp_servers/`: Neo4j graph tool, Qdrant retrieval tool, PostgreSQL tabular tool, and The Mechanic query self-correction loop.
- `tests/test_guardrails/`: Hybrid NER, CMS NPI Luhn & DEA checksum validators, PEP-PDP policy engine, encrypted RBAC `TokenMap`, SecretScanner, AST Cypher/SQL safety, and edge-case/false-positive suites.
- `tests/test_gateway/`: LiteLLM multi-provider routing, budget enforcement, caching, and telemetry recording.
- `tests/test_crawler/`, `tests/test_auth/`, `tests/test_alerts/`: Autonomous watchdog/connectors/filters, dual-tier JWT auth & quotas, and standing rule evaluation.
- `tests/test_integration/`: End-to-end multimodal ingestion, UKA REST endpoints, Alerts, Crawler, Evolution, Reconciliation, Meta Agent, and cross-feature v4 E2E workflows (`test_v4_e2e_cross_feature.py`).
- `tests/test_ontology_engine/`: Domain schema loading, LLM entity extraction, and Palantir-compliant schema evolution.

### Running Regression Benchmarks
```bash
uv run python -m evaluation.run_benchmarks --model gemini-2.5-flash
```

---

## License

Apache 2.0. See [LICENSE](LICENSE) for details.
