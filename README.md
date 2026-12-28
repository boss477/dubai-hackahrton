# Plotline

> **Every building has a memory. Every design decision has a public consequence.**

**Competition Category:** Best Societal AI Agent — Dubai Chamber of Digital Economy Create AI Agents Championship

Plotline is an evidence-backed engineering memory and design-change coordination agent. It preserves project decision history, detects declared and undeclared drawing modifications, reassesses Approval DNA conditions, evaluates downstream impacts on shared public infrastructure and step-free accessibility, and recommends lower-disruption design alternatives — while keeping human engineers firmly in control of every resolution and promotion.

## Key Capabilities

- **Invisible Change Detection:** Detects declared and undeclared geometric shifts across drawing revisions with vertex-sensitive canonical fingerprints and OpenCV visual diff overlays.
- **Societal Community Impact Engine:** Evaluates five domains (pedestrian connectivity, step-free accessibility, public utilities, emergency access, sustainability rework) with barrier-subtracted, component-split, clearance-aware NetworkX/Shapely graphs.
- **Approval DNA & Project Memory:** Extracts and tracks documented conditions with explicit provenance, unit-aware comparisons, verification lifecycles, and persistent reopening when subsequent revisions violate previously resolved findings.
- **Reverse Design & Independent Verification:** Generates frontage-local driveway alternatives filtered by hard constraints and accessibility verification, keeping provisional non-worsening options separate from verified feasible alternatives.
- **Human-in-the-Loop Coordination & Transactional Drafts:** Supports isolated draft revisions, 3-way reconciliation previews bound by `reconciliation_fingerprint`, `BEGIN IMMEDIATE` write transactions, and audited engineer confirmations.
- **Offline-First Provider Isolation:** Defaults to deterministic local analysis with zero outbound network requests. Optional Gemini/Ollama/OpenAI-compatible adapters are disabled unless explicitly enabled.

## Prerequisites

- Python 3.11+ (tested with Python 3.13)
- Node.js 20+ (Netlify build configured for Node 22)

## Local Setup & Execution (Windows PowerShell)

```powershell
# 1. Create virtual environment and install backend dependencies
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Install frontend dependencies and build production bundle
npm ci
npm run build

# 3. Start Plotline (serves FastAPI backend + built React frontend on loopback)
.\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

- **App URL:** `http://127.0.0.1:8000`
- **API Docs:** `http://127.0.0.1:8000/docs`

On first start with an empty data directory, Plotline initializes a fresh SQLite database, runs additive migrations, and seeds the synthetic **Al Safa Residences (`PLT-DXB-ASR-001`)** demonstration project.

## Offline Deterministic Mode & Optional Gemini Configuration

Plotline runs **offline by default** (`PLOTLINE_ENABLE_MODEL_ASSIST=0`, `PLOTLINE_AI_PROVIDER=deterministic_fallback`). No external API calls are made unless explicitly configured and enabled.

Copy `.env.example` to `.env` only if you want to opt into optional model-assisted drafting:

- `PLOTLINE_AI_PROVIDER`: `deterministic_fallback` (default) | `gemini` | `ollama` | `openai_compatible`
- `PLOTLINE_ENABLE_MODEL_ASSIST`: `0` (default, offline) | `1` (explicitly enable outbound inference)
- `PLOTLINE_MODEL`: model identifier
- `PLOTLINE_API_KEY`: provider API key (never logged or returned to the frontend)

Live external Gemini inference is implemented via structured adapters and verified offline with mocked transports; **live external API execution has not been verified in this release candidate**.

## Verification & Testing

```powershell
# Complete backend test suite (isolated temp databases, offline provider isolation)
$env:PLOTLINE_IGNORE_DOTENV="1"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# PlotBench evaluation suite (offline, isolated)
$env:PLOTLINE_IGNORE_DOTENV="1"
.\.venv\Scripts\python.exe -m backend.plotbench

# Playwright browser end-to-end verification
$env:PLOTLINE_IGNORE_DOTENV="1"
.\.venv\Scripts\python.exe tests\browser_e2e.py

# Safe Gemini smoke script (refuses network calls without --authorize-live)
.\.venv\Scripts\python.exe scripts\gemini_live_smoke.py
```

PlotBench writes fresh outputs to `docs/plotbench_results/` (`results.json`, `summary.csv`, `report.md`, `per_case_logs.json`). PlotBench runs cleanly from a fresh checkout with no prior artefacts.

## Disclaimers & Known Limitations

- All demonstration drawings, NOC notes, and authority replies are synthetic and marked **`FICTIONAL DEMONSTRATION DOCUMENT — NOT AN OFFICIAL APPROVAL.`**
- Plotline never declares a government approval legally invalid or issues an official approval.
- Synthetic thresholds (e.g., `2.0 m` accessible clear width) are configurable demonstration values, not official Dubai regulatory requirements.
- 2D utility corridor intersections explicitly note when subsurface invert depth/clearance surveys are missing.
- General-purpose multimodal LLM benchmark metrics remain intentionally `null` when no live external inference is executed.
- All outputs are preliminary engineering analyses subject to qualified professional review.
