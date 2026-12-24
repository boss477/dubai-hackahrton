# Plotline

A local foundation for reviewing design changes before a Dubai building submission. Built from the supplied competition brief's driveway relocation scenario. It helps engineers find paperwork that may reference an earlier design and track their decisions.

See [the phased competition plan](PHASES.md) for OCR, visual overlays, local AI setup, and pilot scoring.

## Run

Requires Python 3.12+ and Node.js 20.19+.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm ci
npm run build
.\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. The first launch creates the fictional demonstration project. API documentation: http://127.0.0.1:8000/docs.

For frontend development, run the API in one terminal and `npm run dev` in another. Open http://127.0.0.1:5173. Vite proxies `/api` to the backend.

```powershell
npm run build
npm test
```

## Try the brief's scenario

1. The fictional Al Safa project opens with baseline/revised site plans, a road drawing, and a utility letter. The driveway moves from left to right. Two findings link to exact source pages.
2. Open a finding's source to inspect the cited PDF. The review dialog also links to the baseline and revised evidence.
3. Click **Add sample reply**. This creates a clearly labelled fictional roads reply. No finding closes automatically.
4. Open the road finding, select the reply, read it, write a review note, tick the engineer confirmation, and confirm resolution. The utility finding stays open.
5. Rerun review: the road decision persists. Reopen it if further coordination is needed.
6. Inspect the Activity log or export the complete review as JSON.

Create a **New project** to work with your own documents. Each project accepts one baseline and one revised plan, multiple supporting PDFs, and reply PDFs. Use Documents → Start next revision to carry the revised plan and supporting documents into a new comparison. Uploads are limited to 20 MB, 200 pages, unencrypted PDFs. There is no deletion UI yet.

## Implemented

- React/TypeScript frontend, responsive review interface, actual PDF viewers.
- FastAPI backend with validated uploads and per-page text extraction using PyMuPDF.
- SQLite projects, document metadata, findings, decisions, and events. Files stay in `backend/data/` (excluded from version control). Override the directory with `PLOTLINE_DATA`.
- Deterministic reference checks with source page, exact quote, baseline/revised references, and suggested coordination owner.
- Reply-linked engineer decisions, explicit confirmation, notes, reopening, and idempotent review runs.
- JSON export, fictional demo data, API integration tests, and production frontend build.

## What the engine can establish

`backend/engine.py` is intentionally replaceable. It recognizes explicit text such as `Drawing A-101 revision A` and `Driveway location: left side`. If the revised plan has the same drawing identifier with a different revision, it searches supporting documents for references to the old revision. It can also match an explicit old driveway side against a changed new side. Matching is case insensitive. A flag means the document needs review; it does not mean an approval is invalid.

English OCR, graphical pixel comparison and optional local model question drafting supplement the text rules. Spatial interpretation, clash detection and regulatory validation require engineer review. It does not invent geometry from PDFs. Empty text pages produce a manual-review warning. Other unsupported layouts or wording can be missed. Zero findings does not establish completeness, safety, approval validity, or readiness to submit. Owner labels are suggestions from document roles; they do not determine jurisdiction.

A reply is evidence chosen by the reviewer; the application does not understand its authority, authenticity, completeness, or whether it actually resolves a finding. Confirmation records an action in the local workspace, not an authenticated engineer identity. The simulated roads reply is a demo artifact, not a real approval or a replacement corrected drawing.

## Architecture and next steps

```text
frontend/src/  React review interface
     | /api
backend/app.py  FastAPI, upload lifecycle, decisions and audit
     |-- engine.py  conservative text rules / future analysis provider boundary
     |-- demo.py    fictional PDF generation
     `-- data/      SQLite + uploaded PDFs (runtime only)
tests/          isolated temporary-database integration tests
```

Further development:

1. Define an evaluation set with an engineer: important issues missed, items incorrectly cleared, and review time. Use anonymised projects with permission.
2. Expand OCR and revision extraction coverage. Preserve original source coordinates and extraction provenance.
3. Evaluate model-assisted finding detection beyond question drafting. Treat document contents as untrusted data, not agent instructions.
4. Add revision lineage, corrected-drawing evidence, invalidation of prior decisions when source documents change, and detection of unresolved or superseded documents.
5. Before network deployment: implement authentication, project-level authorization, authenticated reviewer identities, durable/tamper-resistant audit storage, file scanning, retention/deletion, backup, resource limits, and isolated PDF processing. The included API has no login and is intended to bind to localhost only.

Google Fonts is used for optional typography; the UI falls back to system fonts offline. No document contents are sent to a model or cloud service. This project does not integrate with RTA, DEWA, Dubai Municipality, or any government submission service.

PyMuPDF has AGPL/commercial licensing terms; review dependency licensing before distributing a proprietary product.
