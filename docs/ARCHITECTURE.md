# Plotline — System Architecture

## Overview

Plotline is a local-first engineering coordination platform combining deterministic computational geometry, persistent version-aware project memory, document/OCR extraction, and a tool-using autonomous AI agent.

```text
Frontend (React 19 + TypeScript + Vite)
  ├── Architectural Workspace (8 views + interactive 2D SVG canvas)
  ├── Legacy V1 Review Workspace (preserved)
  └── /api & /api/v2
Backend (FastAPI + SQLite)
  ├── app.py                V1 endpoints + static frontend + V2 router mount
  ├── v2_router.py          V2 REST API (/api/v2/*)
  ├── schemas.py            Shared Pydantic v2 contracts (23 entities)
  ├── migrations.py         Additive SQLite schema migrations
  ├── synthetic_project.py  Al Safa Residences (60m×45m, 28 vector PDFs)
  ├── memory_graph.py       NetworkX MultiDiGraph + SQLite provenance persistence
  ├── change_detector.py    PyMuPDF + OpenCV alignment + Shapely diff + OCR
  ├── approval_dna.py       Condition evaluation & reassessment engine
  ├── community_impact.py   5-domain societal impact & route continuity engine
  ├── reverse_design.py     Constrained frontage search & isolated scenarios
  ├── ai_provider.py        Provider-independent LLM interface + injection guard
  ├── regulatory.py         Curated Dubai regulatory reference registry
  ├── agent.py              Bounded 22-tool autonomous coordination agent
  ├── plotbench_data.py     Isolated ground-truth benchmark cases (44 cases)
  └── plotbench.py          Reproducible evaluation runner & report generator
```

## Information Governance

1. **Explicitly documented conditions** (`explicit_condition`) — quoted from source documents with page provenance.
2. **Observed engineering properties** (`observed_property`) — deterministically computed from structured geometry or extracted PDF text/OCR.
3. **AI-inferred relationships** (`ai_inferred`) — flagged as requiring engineer verification; never silently promoted to authoritative requirements.

## Security & Safety Boundaries

- Project documents are treated as untrusted input (quoted data only; cannot invoke tools or override instructions).
- External communications remain drafts; no automatic authority submission.
- All authority responses require explicit engineer confirmation before marking a finding `resolved_by_engineer`.
- All simulated authority documents clearly display `FICTIONAL DEMONSTRATION DOCUMENT — NOT AN OFFICIAL APPROVAL.`
- PlotBench ground-truth labels (`plotbench_data.py`) are strictly isolated from inference modules.
