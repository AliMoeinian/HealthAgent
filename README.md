<div align="center">

<img src="assets/hero-banner.svg" alt="VitalStride AI — Personal Health Knowledge Base & Hybrid RAG Coaching" width="100%" />

<br/>

[![Python](https://img.shields.io/badge/Python-3.11%2B-0f766e?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Flask](https://img.shields.io/badge/API-Flask%20REST-0284c7?style=for-the-badge&logo=flask&logoColor=white)](https://flask.palletsprojects.com/)
[![React](https://img.shields.io/badge/Frontend-React%2019%20%2B%20TS-0369a1?style=for-the-badge&logo=react&logoColor=white)](https://react.dev/)
[![Hybrid RAG](https://img.shields.io/badge/RAG-BM25%20%2B%20Vectors%20%2B%20RRF-15803d?style=for-the-badge)](#hybrid-rag-engine)
[![Memory](https://img.shields.io/badge/Memory-3--Tier%20Persistent-6d28d9?style=for-the-badge)](#3-tier-persistent-memory)
[![Bilingual](https://img.shields.io/badge/Language-EN%20%7C%20فارسی-334155?style=for-the-badge)](README.fa.md)

<p>
  <a href="#features"><strong>Explore Features</strong></a> ·
  <a href="#architecture"><strong>Architecture</strong></a> ·
  <a href="#hybrid-rag-engine"><strong>Hybrid RAG</strong></a> ·
  <a href="#quick-start"><strong>Quick Start</strong></a> ·
  <a href="#api-reference"><strong>API Reference</strong></a> ·
  <a href="README.fa.md"><strong>راهنمای فارسی</strong></a>
</p>

</div>

---

> **VitalStride AI** started as a personal health companion during marathon preparation and evolved into a full **longitudinal health intelligence platform**. Combine onboarding forms, weekly **InBody / BMI scans**, and **medical lab PDFs/images** inside a time-aware **Hybrid RAG Knowledge Base** that powers four specialized AI coaches with persistent **3-tier memory** and transparent inline source citations.

---

<a id="features"></a>
## Interactive Overview

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>Multimodal Extraction &amp; KB</h3>
      <p>Upload <strong>PDF, PNG, JPG, WEBP, or HEIC</strong> scans. <code>PyMuPDF</code>, <code>pdfplumber</code> tables, and a Vision LLM parse metrics &amp; biomarkers into strict <strong>Pydantic</strong> schemas with an inline Verify &amp; Edit modal.</p>
    </td>
    <td width="50%" valign="top">
      <h3>Hybrid RAG (EN &amp; فارسی)</h3>
      <p>Combines <strong>384-dim multilingual vectors</strong> + <strong>BM25Okapi</strong> + <strong>Reciprocal Rank Fusion (RRF)</strong> with bilingual synonym expansion, temporal intent scoring, and inline citations.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>Weekly Longitudinal Tracking</h3>
      <p>Every report and manual check-in builds a continuous timeline with week-over-week deltas, recomposition &amp; plateau signals, biomarker watches, and profile-vs-report reconciliation.</p>
    </td>
    <td width="50%" valign="top">
      <h3>4 Coaches + 3-Tier Memory</h3>
      <p>Health Analyst, Fitness &amp; Marathon Coach, Sports Nutritionist, and Recovery Advisor share durable episodic facts, track versioned plans, and respond in English or Persian.</p>
    </td>
  </tr>
</table>

<p align="center">
  <img src="assets/longitudinal-preview.svg" alt="Weekly Longitudinal Tracking & Body Recomposition Preview" width="100%" />
</p>

---

<a id="architecture"></a>
## System Architecture

<p align="center">
  <img src="assets/architecture.svg" alt="VitalStride AI System Architecture Diagram" width="100%" />
</p>

<details>
<summary><strong>Click to inspect the full Evolution: v1 vs VitalStride AI v2</strong></summary>

<br/>

| Capability | Original Prototype (v1) | VitalStride AI (v2) |
| --- | --- | --- |
| **Profile Uploads** | Form file inputs ignored by backend | Full PDF/image saving, parsing, extraction & KB indexing |
| **Document Types** | Single image field only | Weekly InBody/BMI, Blood Labs & Clinical Notes (PDF/PNG/JPG/WEBP/HEIC) |
| **Historical Data** | Latest snapshot only | Full time-series DB + deltas + lab trends + recomposition signals |
| **Caloric Target** | Hardcoded `2000 kcal` | Dynamic InBody BMR / Katch-McArdle / Mifflin-St Jeor + macros |
| **Knowledge Retrieval** | None (raw prompt stuffing) | Hybrid RAG (`BM25Okapi` + Dense Vectors + `RRF` + Reranking + Citations) |
| **Memory** | Truncated buffer + locking bug | 3-Tier Memory (Window + Rolling Summary + Shared Episodic Facts) |
| **Plan Editing** | Truncated to 500 chars in chat | Generous context + bilingual update detection + version rollback |
| **Security** | Unauthenticated `user_id` params | HMAC-SHA256 Bearer tokens + strict `user_id` ownership isolation |
| **UI Pages** | Login / Profile / Plans | Adds **Knowledge Base & RAG Explorer** + **Progress & Labs** dashboards |

</details>

---

<a id="hybrid-rag-engine"></a>
## Hybrid RAG Engine

<p align="center">
  <img src="assets/rag-pipeline.svg" alt="Hybrid RAG Retrieval & Reranking Pipeline" width="100%" />
</p>

<details>
<summary><strong>Click to expand RAG technical details (chunking, embeddings, scoring &amp; citations)</strong></summary>

<br/>

- **Structure-Aware Chunking**: Independently indexes profile sections (`personal_goals`, `fitness_injuries`, `nutrition_allergies`, `lifestyle_medical`), document summaries, body-composition metrics, segmental breakdowns, categorized lab panels, raw PDF text/tables with overlap, longitudinal trend narratives, active plans, episodic memories, and conversation summaries.
- **Pluggable Embedding Providers** (`EMBEDDING_PROVIDER`):
  - `auto` *(default)* — Uses the built-in zero-download **384-dim multilingual semantic-hash vector engine** (word unigrams, bigrams & char n-grams) unless `EMBEDDING_API_KEY` is explicitly provided.
  - `openai` — Calls any OpenAI-compatible `/embeddings` endpoint (OpenRouter, OpenAI, Ollama, vLLM).
  - `local` — Runs local `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`.
- **Bilingual Normalization & Expansion**: Normalizes Arabic/Persian glyphs (`ي`→`ی`, `ك`→`ک`, ZWNJ, Persian digits) and expands clinical terms across English & Persian (`fat` ↔ `pbf` ↔ `چربی`, `iron` ↔ `ferritin` ↔ `هموگلوبین`, `marathon` ↔ `vo2` ↔ `ماراتن`).
- **Temporal & Safety Reranking**:
  - *History/trend* queries preserve baseline & older reports alongside newer ones.
  - *Latest/current* queries apply exponential recency decay favoring recent scans.
  - Agent-affinity weights tailor retrieval per coach persona while boosting safety-critical profile chunks (allergies, injuries, chronic conditions).
- **Grounded Citations**: Every plan and chat reply returns a structured `citations` array with `title`, `source_type`, `record_date`, `snippet`, and `scores: { vector, bm25, rrf, final }`.

</details>

---

<a id="3-tier-persistent-memory"></a>
## 3-Tier Persistent Memory

<p align="center">
  <img src="assets/memory-tiers.svg" alt="3-Tier Persistent Memory Architecture" width="100%" />
</p>

<details>
<summary><strong>Click to see how the 4 coaches share memory seamlessly</strong></summary>

<br/>

1. **Buffer Window (`conversations`)** — Exact recent turns loaded as alternating `HumanMessage` / `AIMessage` objects in a single SQLite read.
2. **Rolling Summary (`memory_summaries`)** — Incrementally compresses older turns outside the active window while preserving injuries, allergies, race dates, and plan changes; automatically indexed into RAG.
3. **Episodic Facts (`user_memories`)** — Automatically extracts durable facts from EN/FA chat messages (e.g., *"My left knee hurts on downhills"*, *"Training for marathon on May 10"*) or manual additions in the UI. Because they are indexed into RAG, **all four coaches** immediately know and respect them.

</details>

---

<a id="quick-start"></a>
## Quick Start Guide

### Prerequisites
- **Python 3.11+**
- **Node.js 18+** & **npm**
- An **OpenRouter** API key *(recommended for Vision + Text models)* or **OpenAI** API key

### Step 1 · Configure `apikey.env`

```bash
cp apikey.env.example apikey.env
```

<details open>
<summary><strong>Option A · OpenRouter Configuration (Recommended)</strong></summary>

```env
OPENROUTER_API_KEY=sk-or-v1-your-key-here
LLM_BASE_URL=https://openrouter.ai/api/v1
LLM_MODEL=google/gemini-2.0-flash-001
VISION_LLM_MODEL=google/gemini-2.0-flash-001
SUMMARY_LLM_MODEL=google/gemini-2.0-flash-001
EMBEDDING_PROVIDER=auto
```

</details>

<details>
<summary><strong>Option B · Direct OpenAI Configuration</strong></summary>

```env
OPENAI_API_KEY=sk-your-openai-key
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-4o-mini
VISION_LLM_MODEL=gpt-4o-mini
SUMMARY_LLM_MODEL=gpt-4o-mini
EMBEDDING_PROVIDER=openai
EMBEDDING_API_KEY=sk-your-openai-key
EMBEDDING_MODEL=text-embedding-3-small
```

</details>

<details>
<summary><strong>Option C · Local Neural Embeddings (Sentence-Transformers)</strong></summary>

```env
pip install sentence-transformers
# In apikey.env:
EMBEDDING_PROVIDER=local
LOCAL_EMBEDDING_MODEL=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
```

</details>

### Step 2 · Launch Backend (Flask API)

```bash
# Optional virtual environment
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate

pip install -r requirements.txt
# Optional for iPhone HEIC photos:
# pip install pillow-heif

python Main.py
```

Server starts at **`http://127.0.0.1:5000`** (SQLite schema auto-initializes & migrates safely).

### Step 3 · Launch Frontend (React + TypeScript)

```bash
cd frontend
npm install
npm start
```

App opens at **`http://localhost:3000`**.

> **Windows Tip:** If a parent folder name contains `&` (e.g. `RAG & BigData Sessions`), run:
> ```powershell
> node node_modules/react-scripts/bin/react-scripts.js start
> ```

---

<a id="api-reference"></a>
## API Reference

<details>
<summary><strong>Click to expand all REST endpoints</strong></summary>

<br/>

| Domain | Method & Endpoint | Purpose |
| --- | --- | --- |
| **System** | `GET /api/health` | Liveness, app version & LLM config flag |
| **System** | `GET /api/system-status` | Database tables, active embedding & RAG engine telemetry |
| **Auth** | `POST /api/signup` | Register account & issue signed HMAC Bearer token |
| **Auth** | `POST /api/login` | Authenticate user & issue signed HMAC Bearer token |
| **Auth** | `GET /api/me` | Verify active session token & profile state |
| **Profile** | `GET /api/profile/:userId` | Fetch saved profile for edit mode |
| **Profile** | `POST /api/profile` | Save profile, extract attached InBody/lab PDFs & index RAG |
| **Documents** | `POST /api/documents/upload` | Upload weekly InBody/BMI/lab PDF or image, extract & index |
| **Documents** | `GET /api/documents/:userId` | List user documents with status, counts & summaries |
| **Documents** | `GET /api/documents/:userId/:docId` | Full extracted metrics, labs, notes & raw text |
| **Documents** | `PUT /api/documents/:userId/:docId` | Verify/edit extracted metrics & re-index RAG |
| **Documents** | `POST /api/documents/:userId/:docId/reprocess` | Re-run extraction pipeline on stored file |
| **Documents** | `DELETE /api/documents/:userId/:docId` | Delete file, records, trends & RAG chunks |
| **Progress** | `GET /api/health-history/:userId` | Time-series metrics, deltas, lab trends, macros & insights |
| **Check-ins** | `POST /api/metrics/:userId` | Log quick manual weekly check-in |
| **Check-ins** | `DELETE /api/metrics/:userId/:id` | Remove manual check-in |
| **RAG** | `POST /api/rag/search` | Hybrid retrieval explorer with Vector/BM25/RRF scores |
| **RAG** | `GET /api/rag/status/:userId` | Chunk counts by source type & active provider |
| **RAG** | `POST /api/rag/reindex` | Rebuild entire personal RAG index from SQLite |
| **Memory** | `GET / POST /api/memories/:userId` | List or manually add shared episodic memories |
| **Memory** | `DELETE /api/memories/:userId/:id` | Remove episodic memory & RAG chunk |
| **Agents** | `POST /api/generate-plan` | Run all 4 RAG-grounded agents in parallel |
| **Agents** | `POST /api/get-current-plans` | Fetch active plans, versions, citations & chat counts |
| **Agents** | `POST /api/plan-updates-history` | Plan version history list |
| **Agents** | `POST /api/reset-to-original` | Reset plan, clear session & re-index original |
| **Chat** | `POST /api/chat` | Multi-turn cited coaching chat + live plan updates |
| **Chat** | `POST /api/chat-history` | Retrieve conversation history & citations |
| **Chat** | `POST /api/clear-chat` | Clear session & restore original plan |

</details>

<details>
<summary><strong>Click to view the Project Structure</strong></summary>

<br/>

```text
HealthAgent/ (VitalStride AI)
├── assets/
│   ├── hero-banner.svg            # Animated hero banner
│   ├── architecture.svg           # System architecture diagram
│   ├── rag-pipeline.svg           # Hybrid RAG funnel visual
│   ├── longitudinal-preview.svg   # Weekly recomposition preview
│   └── memory-tiers.svg           # 3-tier memory diagram
├── Utils/
│   ├── config.py                  # Centralized env settings
│   ├── database.py                # SQLite WAL + idempotent schema migrations
│   ├── llm_service.py             # Lazy LLM/Vision clients & HMAC tokens
│   ├── document_processor.py      # PDF/image parsing, Vision LLM & Pydantic schemas
│   ├── health_analytics.py        # Longitudinal deltas, BMR/TDEE & marathon insights
│   ├── rag_engine.py              # Hybrid RAG (BM25 + Dense + RRF + Rerank)
│   ├── MemoryManager.py           # 3-tier persistent memory
│   ├── Agents.py                  # 4 specialized coaching agents
│   └── ChatAgent.py               # Cited multi-turn chat & versioning
├── frontend/src/
│   ├── App.tsx                    # Routing & token check
│   ├── styles/vitalstride.css     # Self-contained design system
│   ├── services/api.ts            # Typed Axios client + Bearer auth
│   └── components/
│       ├── Login.tsx / Signup.tsx # Auth screens
│       ├── ProfileForm.tsx        # 6-step form + PDF/image upload + edit mode
│       ├── Agents.tsx             # Coach Plans dashboard + RAG citations
│       ├── ChatBot.tsx            # Bilingual RTL-aware cited chat
│       ├── KnowledgeBase.tsx      # Upload, Verify/Edit modal, RAG Explorer & Memories
│       └── HealthHistory.tsx      # SVG trend charts, labs & check-in timeline
├── Main.py                        # Flask REST API entry point
├── requirements.txt               # Python dependencies
├── apikey.env.example             # Config template
├── README.md                      # Interactive English README
└── README.fa.md                   # Persian README
```

</details>

---

## Credits & Disclaimer

<div align="center">

Built by **[Ali Moeinian](https://github.com/AliMoeinian)** · **RAG Branch, University of Isfahan**

*VitalStride AI is a personal health organization and coaching project, not a certified medical device. Always consult a qualified physician regarding abnormal lab biomarkers, injuries, medications, or chronic conditions.*

</div>
