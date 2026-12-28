"""FastAPI V2 Router for Plotline — Best Societal AI Agent endpoints."""
from __future__ import annotations

import contextvars
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import pymupdf
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from .agent import run_investigation
from .ai_provider import draft_clarification_message, get_provider_info, interpret_authority_response_text
from .approval_dna import evaluate_conditions_for_revision
from .change_detector import compare_site_geometries, render_pdf_change_overlay
from .community_impact import evaluate_community_impact
from .memory_graph import EngineeringMemoryGraph
from .regulatory import list_regulatory_references
from .resolution_eligibility import (
    compute_condition_definition_fingerprint,
    evaluate_resolution_eligibility,
    get_condition_state_and_fingerprint,
    validate_finding_transition,
)
from .reverse_design import DEFAULT_WEIGHTS, evaluate_candidate, generate_alternatives, parse_nl_request
from .synthetic_project import (
    FICTIONAL_BANNER,
    PROJECT_ID,
    make_driveway_geometry,
    reset_demo_project,
    seed_al_safa_project,
)

_CURRENT_DATA_DIR: contextvars.ContextVar[Path | None] = contextvars.ContextVar("_CURRENT_DATA_DIR", default=None)


async def _bind_request_data_dir(request: Request) -> None:
    st = request.app.state
    explicit = getattr(st, "explicit_data_dir", None)
    runtime = getattr(st, "runtime_data_dir", None)
    if explicit is not None:
        _CURRENT_DATA_DIR.set(Path(explicit).resolve())
    elif runtime is not None:
        _CURRENT_DATA_DIR.set(Path(runtime).resolve())
    else:
        from . import app as app_module
        _CURRENT_DATA_DIR.set(Path(app_module.DATA).resolve())


router = APIRouter(prefix="/api/v2", tags=["plotline-v2"], dependencies=[Depends(_bind_request_data_dir)])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _data_dir() -> Path:
    bound = _CURRENT_DATA_DIR.get()
    if bound is not None:
        return bound
    from . import app as app_module
    return Path(app_module.DATA).resolve()


@contextmanager
def _db(data_dir: Path | None = None):
    d_dir = Path(data_dir).resolve() if data_dir is not None else _data_dir()
    d_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(d_dir / "plotline.sqlite3", timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


@contextmanager
def _db_write(data_dir: Path | None = None):
    """Acquire an explicit SQLite BEGIN IMMEDIATE write transaction before any mutable state is read."""
    d_dir = Path(data_dir).resolve() if data_dir is not None else _data_dir()
    d_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(d_dir / "plotline.sqlite3", timeout=10.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except sqlite3.OperationalError as exc:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        if "locked" in str(exc).lower() or "busy" in str(exc).lower():
            raise HTTPException(409, f"Concurrent write conflict — retry after refreshing state: {exc}")
        raise
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _require_project(db: sqlite3.Connection, project_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM v2_projects WHERE id=?", (project_id,)).fetchone()
    if not row:
        raise HTTPException(404, f"V2 project '{project_id}' not found.")
    return row


def _get_revision(db: sqlite3.Connection, project_id: str, rev_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM v2_revisions WHERE project_id=? AND id=?", (project_id, rev_id)).fetchone()
    if not row:
        raise HTTPException(404, f"Revision '{rev_id}' not found.")
    return row


def _get_baseline_id(db: sqlite3.Connection, project_id: str) -> str | None:
    row = db.execute(
        """SELECT id FROM v2_revisions
           WHERE project_id=? AND is_baseline=1
             AND lifecycle_state NOT IN ('draft', 'validation_failed', 'validated', 'archived')
           ORDER BY created_at ASC LIMIT 1""",
        (project_id,),
    ).fetchone()
    return row[0] if row else None


def _validate_site_geometry_payload(site_geom: dict[str, Any]) -> dict[str, Any]:
    from .evidence_geometry import (
        ENGINEERING_LAYER_SCHEMA,
        extract_permitted_frontages,
        validate_blocked_zones,
        validate_calibration,
        validate_layer_geometry,
        validate_pedestrian_network,
    )

    if not isinstance(site_geom, dict) or not site_geom:
        return {
            "valid": False,
            "calibration_valid": False,
            "plot_boundary_status": "missing",
            "invalid_layers": [],
            "missing_layers": ["plot_boundary"],
            "layer_checks": {},
            "frontage_status": "missing",
            "frontages": [],
            "errors": ["Site geometry must be a non-empty JSON object."],
        }

    cal = validate_calibration(site_geom)
    errors: list[str] = []
    if not cal["valid"]:
        errors.append(cal["reason"])

    geom_layer_keys = (
        "plot_boundary", "building_footprint", "public_road_frontage", "public_pavement",
        "pedestrian_route_main", "accessible_route_branch", "pedestrian_entrance",
        "pedestrian_crossing", "water_corridor", "electrical_corridor",
        "emergency_corridor", "driveway", "parking_ramp",
    )
    vp = validate_layer_geometry("plot_boundary", site_geom.get("plot_boundary"))
    if not vp["valid"]:
        errors.append(f"plot_boundary is {vp['status']} ({vp['error']}). {vp['remediation']}")

    invalid_layers: list[str] = []
    missing_layers: list[str] = []
    layer_checks: dict[str, dict[str, Any]] = {}
    keys_to_check = list(geom_layer_keys)
    for extra_k in site_geom.keys():
        if extra_k in ENGINEERING_LAYER_SCHEMA and extra_k not in keys_to_check and extra_k not in ("internal_exclusions", "blocked_zones", "permitted_frontages"):
            keys_to_check.append(extra_k)

    for k in keys_to_check:
        if k not in site_geom or site_geom.get(k) is None:
            missing_layers.append(k)
            continue
        vk = validate_layer_geometry(k, site_geom.get(k))
        layer_checks[k] = {
            "valid": vk["valid"],
            "status": vk["status"],
            "expected_geometry_types": vk["expected_geometry_types"],
            "received_geometry_type": vk["received_geometry_type"],
            "error": vk["error"],
            "remediation": vk["remediation"],
        }
        if not vk["valid"]:
            invalid_layers.append(f"{k}:{vk['status']}")
            if k != "plot_boundary":
                errors.append(f"Layer '{k}' is invalid ({vk['status']}: {vk['error']}). {vk['remediation']}")

    if "pedestrian_network" in site_geom and site_geom.get("pedestrian_network") is not None:
        vn = validate_pedestrian_network(site_geom.get("pedestrian_network"))
        layer_checks["pedestrian_network"] = {"valid": vn["valid"], "status": vn["status"], "errors": vn["errors"]}
        if not vn["valid"]:
            invalid_layers.append(f"pedestrian_network:{vn['status']}")
            errors.extend(vn["errors"])

    if "blocked_zones" in site_geom and site_geom.get("blocked_zones") is not None:
        vbz = validate_blocked_zones(site_geom.get("blocked_zones"))
        layer_checks["blocked_zones"] = {"valid": vbz["valid"], "status": vbz["status"], "errors": vbz["errors"]}
        if not vbz["valid"]:
            invalid_layers.append(f"blocked_zones:{vbz['status']}")
            errors.extend(vbz["errors"])

    try:
        frt_res = extract_permitted_frontages(site_geom) if vp["valid"] else {"status": vp["status"], "frontages": []}
    except Exception as exc:
        frt_res = {"status": "invalid_geometry", "frontages": [], "reason": str(exc)}
    return {
        "valid": len(errors) == 0,
        "calibration_valid": cal["valid"],
        "units": cal.get("units"),
        "coordinate_reference": cal.get("coordinate_reference"),
        "plot_boundary_status": vp["status"],
        "invalid_layers": invalid_layers,
        "missing_layers": missing_layers,
        "layer_checks": layer_checks,
        "frontage_status": frt_res["status"],
        "frontages": frt_res.get("frontages", []),
        "errors": errors,
    }


# --- Demo Lifecycle ---

@router.post("/demo/ensure")
def demo_ensure():
    with _db() as db:
        pid = seed_al_safa_project(db, _data_dir())
        return {"project_id": pid, "status": "ready"}


@router.post("/demo/reset")
def demo_reset():
    with _db() as db:
        pid = reset_demo_project(db, _data_dir())
        return {"project_id": pid, "status": "reset_complete"}


# --- Projects & Revisions ---

@router.get("/projects")
def list_v2_projects():
    with _db() as db:
        rows = db.execute("SELECT id, name, location, description, active_revision_id, is_demo, is_synthetic, plot_width_m, plot_depth_m, updated_at FROM v2_projects ORDER BY created_at").fetchall()
        return [dict(r) for r in rows]


@router.get("/projects/{project_id}")
def get_v2_project(project_id: str):
    with _db() as db:
        proj = dict(_require_project(db, project_id))
        proj["metadata"] = json.loads(proj["metadata"] or "{}")
        all_revs = []
        for r in db.execute("SELECT * FROM v2_revisions WHERE project_id=? ORDER BY created_at, id", (project_id,)).fetchall():
            rd = dict(r)
            rd["site_geometry"] = json.loads(rd["site_geometry"] or "{}")
            if "validation_summary" in rd and isinstance(rd["validation_summary"], str):
                rd["validation_summary"] = json.loads(rd["validation_summary"] or "{}")
            rd.setdefault("lifecycle_state", "active" if rd.get("is_active") else "superseded")
            all_revs.append(rd)
        committed_revs = [r for r in all_revs if r["lifecycle_state"] not in ("draft", "validation_failed", "validated", "archived")]
        from .revision_service import check_draft_staleness

        draft_revs = []
        for r in all_revs:
            if r["lifecycle_state"] in ("draft", "validation_failed", "validated"):
                st = check_draft_staleness(db, project_id, r)
                r["is_stale"] = st["is_stale"]
                r["stale_reason"] = st["stale_reason"]
                r["draft_base_revision_id"] = st["draft_base_revision_id"]
                draft_revs.append(r)
        docs = [
            {k: d[k] for k in d.keys() if k != "extracted_text"}
            for d in db.execute("SELECT * FROM v2_documents WHERE project_id=? ORDER BY revision_id, drawing_id, id", (project_id,)).fetchall()
        ]
        findings = [
            {**json.loads(r["payload"]), "id": r["id"], "verification_status": r["verification_status"], "linked_response_id": r["linked_response_id"], "engineer_note": r["engineer_note"], "updated_at": r["updated_at"]}
            for r in db.execute("SELECT * FROM v2_findings WHERE project_id=? ORDER BY updated_at DESC", (project_id,)).fetchall()
        ]
        tasks = [
            {**dict(r), "linked_document_ids": json.loads(r["linked_document_ids"] or "[]")}
            for r in db.execute("SELECT * FROM v2_tasks WHERE project_id=? ORDER BY created_at DESC", (project_id,)).fetchall()
        ]
        events = [
            {**dict(r), "metadata": json.loads(r["metadata"] or "{}")}
            for r in db.execute("SELECT * FROM v2_audit_events WHERE project_id=? ORDER BY created_at DESC LIMIT 80", (project_id,)).fetchall()
        ]
        active_rev = next((r for r in committed_revs if r["id"] == proj["active_revision_id"]), None)
        return {
            "project": proj,
            "active_revision": active_rev,
            "revisions": committed_revs,
            "draft_revisions": draft_revs,
            "all_revisions": all_revs,
            "documents": docs,
            "findings": findings,
            "tasks": tasks,
            "events": events,
            "ai_provider": get_provider_info(),
        }


@router.get("/projects/{project_id}/revisions")
def get_revisions(project_id: str):
    with _db() as db:
        _require_project(db, project_id)
        rows = db.execute("SELECT id, revision_code, label, stated_description, parent_revision_id, is_baseline, is_active, lifecycle_state, created_at FROM v2_revisions WHERE project_id=? ORDER BY id", (project_id,)).fetchall()
        return [dict(r) for r in rows]


class ActivateRevisionBody(BaseModel):
    revision_id: str
    run_agent: bool = True


@router.post("/projects/{project_id}/revisions/activate")
def activate_revision(project_id: str, body: ActivateRevisionBody):
    with _db_write() as db:
        _require_project(db, project_id)
        rev = _get_revision(db, project_id, body.revision_id)
        lstate = rev["lifecycle_state"] if "lifecycle_state" in rev.keys() else "active"
        if lstate in ("draft", "validation_failed", "validated", "archived"):
            raise HTTPException(
                422,
                f"Revision '{body.revision_id}' has lifecycle_state='{lstate}' and cannot be activated directly. Validate and promote the draft first.",
            )
        site_geom = json.loads(rev["site_geometry"] or "{}")
        val = _validate_site_geometry_payload(site_geom)
        if not val["calibration_valid"] or val["plot_boundary_status"] != "valid" or val["invalid_layers"]:
            raise HTTPException(422, f"Revision '{body.revision_id}' contains invalid geometry: {'; '.join(val['errors'])}")
        from .revision_service import activate_committed_revision

        activate_committed_revision(db, project_id, body.revision_id)
        ts = _now()
        db.execute(
            """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
               VALUES (?, ?, 'revision_activated', 'engineer', ?, ?, ?)""",
            (uuid.uuid4().hex, project_id, f"Activated {body.revision_id}: {rev['label']}", json.dumps({"revision_id": body.revision_id}), ts),
        )
        dna = evaluate_conditions_for_revision(db, project_id, body.revision_id, site_geom, persist=True)
        agent_run = run_investigation(db, project_id, body.revision_id) if body.run_agent else None
        return {"active_revision_id": body.revision_id, "approval_dna": dna, "agent_run": agent_run}


# --- Change Detection ---

@router.get("/projects/{project_id}/changes")
def get_changes(project_id: str, from_rev: str | None = None, to_rev: str | None = None):
    with _db() as db:
        proj = _require_project(db, project_id)
        src_id = from_rev or _get_baseline_id(db, project_id)
        dst_id = to_rev or (proj["active_revision_id"] or None)
        if not src_id or not dst_id:
            return {
                "project_id": project_id,
                "setup_status": "setup_required",
                "comparison_status": "setup_required",
                "reason": "This project has no established baseline. Upload and validate a baseline before comparing revisions.",
                "from_revision": src_id,
                "to_revision": dst_id,
                "stated_revision_note": "",
                "total_changes": 0,
                "undeclared_count": 0,
                "has_undeclared_changes": False,
                "changes": [],
                "message": "This project has no established baseline. Upload and validate a baseline before comparing revisions.",
            }
        src_row = _get_revision(db, project_id, src_id)
        dst_row = _get_revision(db, project_id, dst_id)
        return compare_site_geometries(
            project_id,
            src_id,
            dst_id,
            json.loads(src_row["site_geometry"] or "{}"),
            json.loads(dst_row["site_geometry"] or "{}"),
            dst_row["stated_description"],
        )


@router.get("/projects/{project_id}/changes/overlay")
def get_change_overlay(project_id: str, from_rev: str | None = None, to_rev: str | None = None, page: int = 1):
    with _db() as db:
        proj = _require_project(db, project_id)
        src_id = from_rev or _get_baseline_id(db, project_id)
        dst_id = to_rev or proj["active_revision_id"]
        src_doc = db.execute("SELECT file_path FROM v2_documents WHERE project_id=? AND revision_id=? AND drawing_id='A-101' LIMIT 1", (project_id, src_id)).fetchone()
        dst_doc = db.execute("SELECT file_path FROM v2_documents WHERE project_id=? AND revision_id=? AND drawing_id='A-101' LIMIT 1", (project_id, dst_id)).fetchone()
    if not src_doc or not dst_doc or not Path(src_doc[0]).exists() or not Path(dst_doc[0]).exists():
        raise HTTPException(404, "Site plan PDFs for the selected revisions are unavailable.")
    try:
        png_bytes, meta = render_pdf_change_overlay(Path(src_doc[0]), Path(dst_doc[0]), page)
    except ValueError as err:
        raise HTTPException(422, str(err)) from err
    return Response(
        png_bytes,
        media_type="image/png",
        headers={
            "X-Plotline-Alignment": meta["alignment_status"],
            "X-Plotline-Regions": str(meta["changed_regions_boxed"]),
            "X-Plotline-Warning": meta["warning"] or "",
        },
    )


# --- Approval DNA ---

@router.get("/projects/{project_id}/approval-dna")
def get_approval_dna(project_id: str, revision_id: str | None = None):
    with _db() as db:
        proj = _require_project(db, project_id)
        rev_id = revision_id or (proj["active_revision_id"] or None)
        if not rev_id:
            return {
                "project_id": project_id,
                "setup_status": "setup_required",
                "revision_id": None,
                "conditions": [],
                "reassessment_required_count": 0,
                "insufficient_evidence_count": 0,
                "supported_count": 0,
                "stale_supporting_documents": [],
                "message": "Project has no active revision yet. Upload valid baseline geometry first.",
            }
        rev = _get_revision(db, project_id, rev_id)
        return evaluate_conditions_for_revision(db, project_id, rev_id, json.loads(rev["site_geometry"] or "{}"), persist=False)


# --- Community Impact ---

@router.get("/projects/{project_id}/community-impact")
def get_community_impact(project_id: str, revision_id: str | None = None, min_accessible_width_m: float = 2.0):
    with _db() as db:
        proj = _require_project(db, project_id)
        rev_id = revision_id or (proj["active_revision_id"] or None)
        base_id = _get_baseline_id(db, project_id)
        if not rev_id or not base_id:
            return {
                "project_id": project_id,
                "setup_status": "setup_required",
                "revision_id": rev_id,
                "domains": [],
                "missing_evidence": ["No baseline site geometry uploaded yet."],
                "transparent_comparison_index": {"value": None, "assumptions": []},
                "message": "Project has no baseline revision yet. Upload valid site geometry to evaluate community impact.",
            }
        rev = _get_revision(db, project_id, rev_id)
        base_rev = _get_revision(db, project_id, base_id)
        open_count = db.execute(
            "SELECT COUNT(*) FROM v2_findings WHERE project_id=? AND verification_status NOT IN ('resolved_by_engineer', 'superseded')",
            (project_id,),
        ).fetchone()[0]
        return {
            "project_id": project_id,
            "revision_id": rev_id,
            **evaluate_community_impact(
                json.loads(rev["site_geometry"] or "{}"),
                json.loads(base_rev["site_geometry"] or "{}"),
                affected_review_count=open_count,
                min_accessible_width_m=min_accessible_width_m,
            ),
        }


# --- Reverse Design & Isolated Scenarios ---

class SimulateBody(BaseModel):
    requested_center_x_m: float | None = None
    requested_width_m: float = Field(default=6.0, ge=4.0, le=10.0)
    weights: dict[str, float] | None = None
    max_candidates: int = Field(default=3, ge=1, le=6)
    name: str = "Preliminary access scenario"
    save: bool = True


@router.post("/projects/{project_id}/scenarios/simulate")
def simulate_scenario(project_id: str, body: SimulateBody):
    with _db() as db:
        proj = _require_project(db, project_id)
        rev = _get_revision(db, project_id, proj["active_revision_id"])
        base_rev = _get_revision(db, project_id, _get_baseline_id(db, project_id))
        curr_geom = json.loads(rev["site_geometry"] or "{}")
        base_geom = json.loads(base_rev["site_geometry"] or "{}")
        req_x = body.requested_center_x_m if body.requested_center_x_m is not None else float(curr_geom.get("driveway", {}).get("center_x_m", 17.0))
        res = generate_alternatives(
            curr_geom,
            requested_center_x=req_x,
            width_m=body.requested_width_m,
            baseline_geom=base_geom,
            weights=body.weights or DEFAULT_WEIGHTS,
            max_candidates=body.max_candidates,
        )
        from .evidence_geometry import compute_evidence_fingerprint
        ev_fp = compute_evidence_fingerprint({"rev": proj["active_revision_id"], "geom": curr_geom})
        sid = f"SCN-{uuid.uuid4().hex[:8]}"
        payload = {
            "id": sid,
            "project_id": project_id,
            "base_revision_id": proj["active_revision_id"],
            "evidence_fingerprint": ev_fp,
            "name": body.name,
            "natural_language_request": None,
            "applied": False,
            "inference_mode": "deterministic_fallback",
            "created_at": _now(),
            **res,
        }
        if body.save:
            db.execute(
                "INSERT INTO v2_scenarios (id, project_id, base_revision_id, name, payload, applied, created_at) VALUES (?, ?, ?, ?, ?, 0, ?)",
                (sid, project_id, proj["active_revision_id"], body.name, json.dumps(payload), payload["created_at"]),
            )
        return payload


class NLSimulateBody(BaseModel):
    request_text: str = Field(min_length=3, max_length=500)


@router.post("/projects/{project_id}/scenarios/nl")
def simulate_nl_scenario(project_id: str, body: NLSimulateBody):
    with _db() as db:
        proj = _require_project(db, project_id)
        if not proj["active_revision_id"]:
            raise HTTPException(422, "Project has no active baseline revision yet. Upload valid geometry first.")
        rev = _get_revision(db, project_id, proj["active_revision_id"])
        base_id = _get_baseline_id(db, project_id) or proj["active_revision_id"]
        base_rev = _get_revision(db, project_id, base_id)
        curr_geom = json.loads(rev["site_geometry"] or "{}")
        base_geom = json.loads(base_rev["site_geometry"] or "{}")
        dv = curr_geom.get("driveway") or {}
        parsed = parse_nl_request(
            body.request_text,
            float(dv.get("center_x_m", 9.0)) if isinstance(dv, dict) else 9.0,
            float(dv.get("width_m", 6.0)) if isinstance(dv, dict) else 6.0,
        )
        if parsed.get("validation_status") != "valid":
            raise HTTPException(422, f"Invalid natural language parameters: {'; '.join(parsed.get('validation_errors') or [])}")
        res = generate_alternatives(
            curr_geom,
            requested_center_x=parsed["requested_center_x_m"],
            width_m=parsed["requested_width_m"],
            baseline_geom=base_geom,
            max_candidates=parsed["num_candidates"],
        )
        from .evidence_geometry import compute_evidence_fingerprint
        ev_fp = compute_evidence_fingerprint({"rev": proj["active_revision_id"], "geom": curr_geom})
        sid = f"SCN-{uuid.uuid4().hex[:8]}"
        payload = {
            "id": sid,
            "project_id": project_id,
            "base_revision_id": proj["active_revision_id"],
            "evidence_fingerprint": ev_fp,
            "name": f"NL: {body.request_text[:48]}",
            "natural_language_request": body.request_text,
            "parsed_parameters": parsed,
            "applied": False,
            "inference_mode": "deterministic_fallback",
            "created_at": _now(),
            **res,
        }
        db.execute(
            "INSERT INTO v2_scenarios (id, project_id, base_revision_id, name, payload, applied, created_at) VALUES (?, ?, ?, ?, ?, 0, ?)",
            (sid, project_id, proj["active_revision_id"], payload["name"], json.dumps(payload), payload["created_at"]),
        )
        return payload


@router.get("/projects/{project_id}/scenarios")
def list_scenarios(project_id: str):
    with _db() as db:
        _require_project(db, project_id)
        rows = db.execute("SELECT payload, applied FROM v2_scenarios WHERE project_id=? ORDER BY created_at DESC LIMIT 20", (project_id,)).fetchall()
        return [{**json.loads(r[0]), "applied": bool(r[1])} for r in rows]


class ApplyScenarioBody(BaseModel):
    alternative_id: str


@router.post("/projects/{project_id}/scenarios/{scenario_id}/apply")
def apply_scenario(project_id: str, scenario_id: str, body: ApplyScenarioBody):
    """Explicitly apply a selected candidate to a new revision without overwriting baseline."""
    with _db_write() as db:
        proj = _require_project(db, project_id)
        srow = db.execute("SELECT payload FROM v2_scenarios WHERE project_id=? AND id=?", (project_id, scenario_id)).fetchone()
        if not srow:
            raise HTTPException(404, "Scenario not found.")
        scenario = json.loads(srow[0])
        alt = next((a for a in scenario.get("alternatives", []) if a["id"] == body.alternative_id), None)
        if not alt:
            raise HTTPException(404, "Alternative candidate not found in scenario.")
        if not alt.get("feasible"):
            raise HTTPException(422, "Cannot apply an infeasible candidate that violates hard constraints.")

        base_rev = _get_revision(db, project_id, proj["active_revision_id"])
        curr_geom = json.loads(base_rev["site_geometry"] or "{}")
        from .evidence_geometry import compute_evidence_fingerprint, extract_plot_bounds, make_frontage_driveway
        curr_fp = compute_evidence_fingerprint({"rev": proj["active_revision_id"], "geom": curr_geom})
        # CRITICAL 7: Reject stale scenarios with HTTP 409!
        if scenario.get("base_revision_id") != proj["active_revision_id"]:
            raise HTTPException(
                409,
                f"Stale scenario: generated for revision '{scenario.get('base_revision_id')}', but active revision is '{proj['active_revision_id']}'. Regenerate alternatives.",
            )
        if scenario.get("evidence_fingerprint") and scenario["evidence_fingerprint"] != curr_fp:
            raise HTTPException(409, "Stale scenario: underlying project evidence changed since simulation. Regenerate alternatives.")

        # Re-evaluate candidate independently against CURRENT constraints before applying
        from .independent_verifier import verify_candidate_geometry_independently
        ind_check = verify_candidate_geometry_independently(curr_geom, alt)
        if not ind_check["verified_feasible"]:
            raise HTTPException(409, f"Candidate is no longer feasible under current constraints: {'; '.join(ind_check['violations'])}")

        new_geom = json.loads(base_rev["site_geometry"] or "{}")
        if isinstance(alt.get("geometry"), dict) and alt["geometry"].get("coordinates"):
            new_geom["driveway"] = alt["geometry"]
        else:
            bounds = extract_plot_bounds(curr_geom)
            min_y = bounds[1] if bounds else 0.0
            new_geom["driveway"] = make_frontage_driveway(alt["driveway_center_x_m"], alt["driveway_width_m"], min_y=min_y)
        new_rev_id = f"REV-SCN-{uuid.uuid4().hex[:4].upper()}"
        ts = _now()
        from .revision_service import activate_committed_revision, demote_current_active_revisions

        demote_current_active_revisions(db, project_id)
        db.execute(
            """INSERT INTO v2_revisions
               (id, project_id, revision_code, label, stated_description, parent_revision_id,
                is_baseline, is_active, lifecycle_state, site_geometry, created_at)
               VALUES (?, ?, ?, ?, ?, ?, 0, 1, 'active', ?, ?)""",
            (
                new_rev_id, project_id, new_rev_id,
                f"Applied Scenario — Driveway x={alt['driveway_center_x_m']:.1f}m",
                f"Engineer-selected preliminary alternative from scenario {scenario_id}. Subject to professional review.",
                proj["active_revision_id"], json.dumps(new_geom), ts,
            ),
        )
        activate_committed_revision(db, project_id, new_rev_id)
        db.execute("UPDATE v2_scenarios SET applied=1 WHERE project_id=? AND id=?", (project_id, scenario_id))
        db.execute(
            """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
               VALUES (?, ?, 'scenario_applied', 'engineer', ?, ?, ?)""",
            (uuid.uuid4().hex, project_id, f"Applied candidate {alt['label']} as revision {new_rev_id}.", json.dumps({"scenario_id": scenario_id, "alternative_id": body.alternative_id, "new_revision_id": new_rev_id}), ts),
        )
        dna = evaluate_conditions_for_revision(db, project_id, new_rev_id, new_geom, persist=True)
        return {"new_revision_id": new_rev_id, "applied_alternative": alt, "approval_dna": dna}


# --- Autonomous Agent ---

class InvestigateBody(BaseModel):
    goal: str = "Investigate design changes, reassess Approval DNA conditions, evaluate societal impacts, and prepare coordination tasks."
    execution_mode: Literal["offline_deterministic", "model_assisted_multiturn", "legacy_single_plan"] | None = None
    use_multiturn_loop: bool | None = None
    provider: str | None = None
    max_model_calls: int | None = None


class ResumeInvestigationBody(BaseModel):
    execution_mode: Literal["offline_deterministic", "model_assisted_multiturn", "legacy_single_plan"] | None = None
    provider: str | None = None
    max_model_calls: int | None = None


def _validate_requested_provider(provider: str | None) -> str | None:
    """Validate requested provider against implemented set (422) and server allowlist (403)."""
    from .ai_provider import SUPPORTED_PROVIDERS, get_authorized_providers

    if provider is None:
        return None
    prov_norm = provider.strip().lower()
    if prov_norm not in SUPPORTED_PROVIDERS:
        raise HTTPException(422, f"Unsupported provider '{provider}'. Must be one of {SUPPORTED_PROVIDERS}.")
    authorized = get_authorized_providers()
    if prov_norm not in authorized:
        raise HTTPException(403, f"Provider '{prov_norm}' is not authorised by server policy. Allowed: {authorized}.")
    return prov_norm


@router.post("/projects/{project_id}/agent/investigate")
def agent_investigate(project_id: str, body: InvestigateBody):
    prov_norm = _validate_requested_provider(body.provider)

    with _db() as db:
        proj = _require_project(db, project_id)
        return run_investigation(
            db,
            project_id,
            proj["active_revision_id"],
            body.goal,
            use_multiturn_loop=bool(body.use_multiturn_loop),
            execution_mode=body.execution_mode,
            provider_override=prov_norm,
            max_model_calls=body.max_model_calls,
        )


@router.get("/agent/tools")
def list_agent_tools():
    from .agent import TOOL_REGISTRY

    return {"tools": TOOL_REGISTRY, "count": len(TOOL_REGISTRY)}


@router.post("/projects/{project_id}/agent/runs/{run_id}/resume")
def agent_resume_run(project_id: str, run_id: str, body: ResumeInvestigationBody | None = None):
    from .agent import resume_investigation

    prov_norm = _validate_requested_provider(body.provider if body else None)

    with _db_write() as db:
        _require_project(db, project_id)
        try:
            return resume_investigation(
                db,
                project_id,
                run_id,
                execution_mode=body.execution_mode if body else None,
                provider_override=prov_norm,
                max_model_calls=body.max_model_calls if body else None,
            )
        except ValueError as exc:
            raise HTTPException(404, str(exc))


@router.get("/projects/{project_id}/agent/runs")
def list_agent_runs(project_id: str):
    with _db() as db:
        _require_project(db, project_id)
        rows = db.execute("SELECT payload FROM v2_agent_runs WHERE project_id=? ORDER BY started_at DESC LIMIT 20", (project_id,)).fetchall()
        return [json.loads(r[0]) for r in rows]


# --- Coordination Centre: Tasks, Responses (Scenarios A–D), Engineer Confirmation ---

@router.get("/projects/{project_id}/tasks")
def list_tasks(project_id: str):
    with _db() as db:
        _require_project(db, project_id)
        rows = db.execute("SELECT * FROM v2_tasks WHERE project_id=? ORDER BY created_at DESC", (project_id,)).fetchall()
        return [{**dict(r), "linked_document_ids": json.loads(r["linked_document_ids"] or "[]")} for r in rows]


class AuthorityResponseBody(BaseModel):
    title: str
    issuing_discipline: str
    response_text: str
    target_finding_id: str | None = None
    scenario_preset: Literal["custom", "A", "B", "C", "D"] = "custom"


@router.post("/projects/{project_id}/responses")
def submit_authority_response(project_id: str, body: AuthorityResponseBody):
    with _db() as db:
        proj = _require_project(db, project_id)
        active_rev = proj["active_revision_id"]

        title = body.title
        discipline = body.issuing_discipline
        text = body.response_text

        target_discipline = None
        expected_drawings: list[str] = []
        if body.target_finding_id:
            frow = db.execute("SELECT payload FROM v2_findings WHERE project_id=? AND id=?", (project_id, body.target_finding_id)).fetchone()
            if frow:
                fp_target = json.loads(frow[0])
                target_discipline = fp_target.get("discipline")
                for k in ("referenced_drawing", "drawing_id", "source_drawing_id"):
                    if fp_target.get(k):
                        expected_drawings.append(str(fp_target[k]).upper())
                import re as _re
                for m_d in _re.findall(r"\b([A-Z]+-\d{2,4})\b", str(fp_target.get("source_document_name") or "").upper()):
                    if m_d not in expected_drawings:
                        expected_drawings.append(m_d)
                cond_id_val = fp_target.get("condition_id")
                if cond_id_val:
                    crow = db.execute("SELECT referenced_drawing FROM v2_conditions WHERE project_id=? AND id=?", (project_id, cond_id_val)).fetchone()
                    if crow and crow[0] and str(crow[0]).upper() not in expected_drawings:
                        expected_drawings.append(str(crow[0]).upper())

        if body.scenario_preset == "A":
            title = "Simulated Complete Response (Scenario A)"
            disc_label = target_discipline or discipline
            drw_lbl = expected_drawings[0] if expected_drawings else "A-101"
            text = f"{FICTIONAL_BANNER}\nReferences Drawing {drw_lbl} revision {active_rev}. The {disc_label.replace('_', ' ')} item has been reviewed and confirmed coordinated. Recommended for engineer confirmation."
        elif body.scenario_preset == "B":
            title = "Simulated Conditional Response (Scenario B)"
            text = f"{FICTIONAL_BANNER}\nReferences Drawing A-101 revision {active_rev}. The revised access arrangement is acceptable subject to submission of the updated utility crossing drawing."
        elif body.scenario_preset == "C":
            title = "Simulated Irrelevant Roads Reply (Scenario C)"
            discipline = "roads"
            text = f"{FICTIONAL_BANNER}\nKerb paint and lane arrow spacing reviewed only. Utility review is not addressed in this correspondence."
        elif body.scenario_preset == "D":
            title = "Simulated Superseded Response (Scenario D)"
            text = f"{FICTIONAL_BANNER}\nReferences Drawing A-101 revision REV-06 only. Western driveway accepted under earlier baseline REV-06."

        enable_llm = os.environ.get("PLOTLINE_ENABLE_MODEL_ASSIST") == "1"
        rev_rows = db.execute("SELECT id, revision_code FROM v2_revisions WHERE project_id=?", (project_id,)).fetchall()
        known_revs = {str(r[0]).upper() for r in rev_rows if r[0]} | {str(r[1]).upper() for r in rev_rows if r[1]}
        parsed = interpret_authority_response_text(
            text, discipline, active_rev, target_discipline,
            expected_drawings=expected_drawings or None,
            known_revisions=known_revs,
            use_llm=enable_llm,
        )
        resp_id = f"RESP-{uuid.uuid4().hex[:8]}"
        ts = _now()
        target_cond_fp: str | None = None
        target_f_status: str | None = None
        if body.target_finding_id:
            frow_meta = db.execute("SELECT payload, verification_status FROM v2_findings WHERE project_id=? AND id=?", (project_id, body.target_finding_id)).fetchone()
            if frow_meta:
                fp_meta = json.loads(frow_meta[0] or "{}")
                target_f_status = frow_meta[1]
                _, target_cond_fp, _ = get_condition_state_and_fingerprint(db, project_id, fp_meta.get("condition_id"))

        resp_cols = {r[1] for r in db.execute("PRAGMA table_info(v2_responses)").fetchall()}
        if "condition_fingerprint_at_submission" in resp_cols:
            db.execute(
                """INSERT INTO v2_responses
                   (id, project_id, document_id, title, issuing_discipline, referenced_drawing, referenced_revision,
                    response_text, classification, extracted_conditions, target_finding_id, recommended_state,
                    explanation, is_fictional_demo, inference_mode, created_at, condition_fingerprint_at_submission)
                   VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)""",
                (
                    resp_id, project_id, title, discipline, parsed["referenced_drawing"], parsed["referenced_revision"],
                    text, parsed["classification"], json.dumps(parsed["extracted_conditions"]), body.target_finding_id,
                    parsed["recommended_state"], parsed["explanation"], parsed["inference_mode"], ts, target_cond_fp,
                ),
            )
        else:
            db.execute(
                """INSERT INTO v2_responses
                   (id, project_id, document_id, title, issuing_discipline, referenced_drawing, referenced_revision,
                    response_text, classification, extracted_conditions, target_finding_id, recommended_state,
                    explanation, is_fictional_demo, inference_mode, created_at)
                   VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                (
                    resp_id, project_id, title, discipline, parsed["referenced_drawing"], parsed["referenced_revision"],
                    text, parsed["classification"], json.dumps(parsed["extracted_conditions"]), body.target_finding_id,
                    parsed["recommended_state"], parsed["explanation"], parsed["inference_mode"], ts,
                ),
            )

        # Update finding state (NEVER auto-close to resolved_by_engineer and NEVER resurrect terminal superseded/archived findings!)
        created_task = None
        if body.target_finding_id and target_f_status not in ("superseded", "archived"):
            frow = db.execute("SELECT payload, verification_status FROM v2_findings WHERE project_id=? AND id=?", (project_id, body.target_finding_id)).fetchone()
            if frow:
                fp = json.loads(frow[0])
                fp["verification_status"] = parsed["recommended_state"]
                fp["linked_response_id"] = resp_id
                db.execute(
                    "UPDATE v2_findings SET payload=?, verification_status=?, linked_response_id=?, updated_at=? WHERE project_id=? AND id=?",
                    (json.dumps(fp), parsed["recommended_state"], resp_id, ts, project_id, body.target_finding_id),
                )
                if parsed["classification"] == "conditional_response":
                    req_ev = "; ".join(parsed["extracted_conditions"]) or "Updated supporting drawing required"
                    draft_res = draft_clarification_message(fp, req_ev)
                    tid = f"TSK-{uuid.uuid4().hex[:8]}"
                    db.execute(
                        """INSERT INTO v2_tasks
                           (id, project_id, finding_id, title, discipline, description, status,
                            required_evidence, draft_request, assigned_role, linked_document_ids, created_at, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?, 'awaiting_corrected_document', ?, ?, ?, '[]', ?, ?)""",
                        (tid, project_id, body.target_finding_id, f"Outstanding condition: {req_ev[:60]}", fp.get("discipline", discipline), parsed["explanation"], req_ev, draft_res["draft"], f"{fp.get('discipline', discipline)} lead", ts, ts),
                    )
                    created_task = tid

        db.execute(
            """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
               VALUES (?, ?, 'response_interpreted', 'plotline_agent', ?, ?, ?)""",
            (uuid.uuid4().hex, project_id, f"{title} classified as {parsed['classification']} → {parsed['recommended_state']}.", json.dumps({"response_id": resp_id, "finding_id": body.target_finding_id}), ts),
        )
        return {
            "id": resp_id,
            "title": title,
            "classification": parsed["classification"],
            "recommended_state": parsed["recommended_state"],
            "extracted_conditions": parsed["extracted_conditions"],
            "explanation": parsed["explanation"],
            "prompt_injection_flagged": parsed["prompt_injection_flagged"],
            "created_task_id": created_task,
            "inference_mode": parsed["inference_mode"],
        }


@router.get("/projects/{project_id}/responses")
def list_responses(project_id: str):
    with _db() as db:
        _require_project(db, project_id)
        rows = db.execute("SELECT * FROM v2_responses WHERE project_id=? ORDER BY created_at DESC", (project_id,)).fetchall()
        return [{**dict(r), "extracted_conditions": json.loads(r["extracted_conditions"] or "[]")} for r in rows]


class ConfirmFindingBody(BaseModel):
    status: Literal["resolved_by_engineer", "reopened"]
    resolution_type: Literal["evidence_backed", "engineer_override"] = "evidence_backed"
    engineer_note: str = Field(min_length=1, max_length=2000)
    override_reason: str | None = Field(default=None, max_length=1000)
    confirmed: bool = False
    linked_response_id: str | None = None


@router.patch("/projects/{project_id}/findings/{finding_id}/confirm")
def confirm_finding(project_id: str, finding_id: str, body: ConfirmFindingBody):
    note = (body.engineer_note or "").strip()
    if len(note) < 8:
        raise HTTPException(422, "Provide a non-whitespace review note (at least 8 characters).")
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        proj = _require_project(db, project_id)
        row = db.execute("SELECT payload, verification_status, linked_response_id FROM v2_findings WHERE project_id=? AND id=?", (project_id, finding_id)).fetchone()
        if not row:
            raise HTTPException(404, "Finding not found.")
        current_status = row[1]
        payload = json.loads(row[0])
        existing_resp_id = row[2] or payload.get("linked_response_id")
        target_resp_id = body.linked_response_id or existing_resp_id

        # Enforce strict state-transition policy (blocks terminal superseded/archived & repeated confirms!)
        trans_ok, trans_err = validate_finding_transition(current_status, body.status)
        if not trans_ok:
            raise HTTPException(409, trans_err)

        # Enforce underlying condition lifecycle for BOTH evidence_backed AND engineer_override
        cond_id = payload.get("condition_id")
        if cond_id and body.status == "resolved_by_engineer":
            c_vstate, _, _ = get_condition_state_and_fingerprint(db, project_id, cond_id)
            if c_vstate in ("rejected", "superseded", "invalidated", "missing"):
                raise HTTPException(
                    409,
                    f"Underlying condition '{cond_id}' is '{c_vstate}'. Findings tied to inactive conditions cannot be resolved or overridden; reinstate the condition first.",
                )
            if c_vstate != "verified":
                raise HTTPException(
                    422,
                    f"Underlying condition '{cond_id}' has state '{c_vstate}'. Verify the condition before resolving its finding.",
                )

        if body.status == "resolved_by_engineer":
            if not body.confirmed:
                raise HTTPException(422, "Explicit engineer confirmation is required to resolve a finding.")
            if body.resolution_type == "engineer_override":
                ov_reason = (body.override_reason or "").strip()
                if len(ov_reason) < 12:
                    raise HTTPException(422, "Engineer override requires an explicit override_reason (at least 12 characters).")
                payload["resolution_type"] = "engineer_override"
                payload["override_reason"] = ov_reason
            else:
                elig = evaluate_resolution_eligibility(
                    db, project_id, finding_id, response_id=target_resp_id, note=note, require_note=True
                )
                if not elig["eligible_for_evidence_backed_resolution"]:
                    raise HTTPException(
                        422,
                        f"Evidence-backed resolution ineligible: {'; '.join(elig['blocking_reasons'])}. Use engineer_override with explicit reason if overriding.",
                    )
                payload["resolution_type"] = "evidence_backed"
                payload["resolved_fingerprint"] = payload.get("evidence_fingerprint")

        ts = _now()
        prior_res = list(payload.get("prior_resolutions", []))
        if body.status == "reopened" and row[1] == "resolved_by_engineer":
            prior_res.append({"reopened_at": ts, "previous_note": payload.get("engineer_note"), "reason": note})
        payload["prior_resolutions"] = prior_res
        payload["verification_status"] = body.status
        payload["engineer_note"] = note
        if target_resp_id:
            payload["linked_response_id"] = target_resp_id
        payload["updated_at"] = ts
        db.execute(
            "UPDATE v2_findings SET payload=?, verification_status=?, engineer_note=?, linked_response_id=?, updated_at=? WHERE project_id=? AND id=?",
            (json.dumps(payload), body.status, note, target_resp_id, ts, project_id, finding_id),
        )
        if body.status == "resolved_by_engineer":
            db.execute("UPDATE v2_tasks SET status='resolved_by_engineer', updated_at=? WHERE project_id=? AND finding_id=?", (ts, project_id, finding_id))
        event_detail = (
            f"{finding_id} ({body.resolution_type}): {note}"
            if body.status == "resolved_by_engineer"
            else f"{finding_id} reopened: {note}"
        )
        db.execute(
            """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
               VALUES (?, ?, ?, 'engineer', ?, ?, ?)""",
            (uuid.uuid4().hex, project_id, "finding_confirmed" if body.status == "resolved_by_engineer" else "finding_reopened", event_detail, json.dumps({"finding_id": finding_id, "status": body.status, "resolution_type": body.resolution_type}), ts),
        )
        return {"ok": True, "finding_id": finding_id, "status": body.status, "resolution_type": body.resolution_type}


# --- AI Provider Health ---

@router.get("/ai/health")
def ai_provider_health():
    from .ai_provider import check_provider_health
    return check_provider_health()


# --- Custom V2 Project & Upload Workflow (Phase 10) ---

class CustomProjectBody(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    location: str = Field(default="Dubai, UAE", max_length=120)
    description: str = Field(default="", max_length=500)
    plot_width_m: float = Field(default=60.0, gt=5.0, le=500.0)
    plot_depth_m: float = Field(default=45.0, gt=5.0, le=500.0)


@router.post("/projects/custom", status_code=201)
def create_custom_project(body: CustomProjectBody):
    pid = f"CUSTOM-{uuid.uuid4().hex[:8].upper()}"
    ts = _now()
    with _db() as db:
        db.execute(
            """INSERT INTO v2_projects
               (id, name, location, description, active_revision_id, is_demo, is_synthetic,
                coordinate_reference, units, plot_width_m, plot_depth_m, metadata, setup_status, created_at, updated_at)
               VALUES (?, ?, ?, ?, '', 0, 0, 'LOCAL_PLOT_METRES', 'metres', ?, ?, ?, 'setup_required', ?, ?)""",
            (pid, body.name.strip(), body.location.strip(), body.description.strip(), body.plot_width_m, body.plot_depth_m, json.dumps({"input_mode": "unsupported_manual_review"}), ts, ts),
        )
        db.execute(
            """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
               VALUES (?, ?, 'custom_project_created', 'engineer', ?, ?, ?)""",
            (uuid.uuid4().hex, pid, f"Created custom V2 project '{body.name.strip()}' (isolated from fictional Al Safa demo).", json.dumps({"project_id": pid}), ts),
        )
    return {"id": pid, "name": body.name.strip(), "setup_status": "setup_required", "input_mode": "unsupported_manual_review"}


class ValidateGeometryBody(BaseModel):
    site_geometry: dict[str, Any]


@router.post("/projects/{project_id}/validate-geometry")
def validate_project_geometry(project_id: str, body: ValidateGeometryBody):
    with _db() as db:
        _require_project(db, project_id)
    return _validate_site_geometry_payload(body.site_geometry)


class UploadGeometryBody(BaseModel):
    revision_code: str = Field(min_length=1, max_length=24)
    stated_description: str = Field(default="", max_length=500)
    input_mode: Literal["imported_structured_geometry", "extracted_vector_geometry", "engineer_confirmed_geometry", "unsupported_manual_review"] = "imported_structured_geometry"
    save_as_draft: bool = False
    site_geometry: dict[str, Any]


@router.post("/projects/{project_id}/upload-revision", status_code=201)
def upload_custom_revision(project_id: str, body: UploadGeometryBody):
    validation = _validate_site_geometry_payload(body.site_geometry)
    if not body.save_as_draft and (not validation["calibration_valid"] or validation["plot_boundary_status"] != "valid" or validation["invalid_layers"]):
        raise HTTPException(
            422,
            f"Invalid site geometry — cannot establish engineering revision: {'; '.join(validation['errors'])}",
        )
    with _db_write() as db:
        proj = _require_project(db, project_id)
        parent_id = proj["active_revision_id"] or None
        ts = _now()
        rev_id = body.revision_code.strip().upper()
        existing = db.execute("SELECT id, is_baseline FROM v2_revisions WHERE project_id=? AND id=?", (project_id, rev_id)).fetchone()
        if existing:
            raise HTTPException(409, f"Revision '{rev_id}' already exists and is immutable. Use a unique revision identifier.")
        if parent_id and parent_id == rev_id:
            raise HTTPException(422, "A revision cannot be its own parent.")

        # DRAFT ISOLATION: never replace active_revision_id, baseline, or persist production findings!
        from .revision_service import (
            assert_project_revision_invariants,
            demote_current_active_revisions,
            get_active_revision_fingerprint,
        )

        if body.save_as_draft:
            base_act_id, base_fp = get_active_revision_fingerprint(db, project_id)
            d_state = "draft" if validation["valid"] else "validation_failed"
            db.execute(
                """INSERT INTO v2_revisions
                   (id, project_id, revision_code, label, stated_description, parent_revision_id,
                    is_baseline, is_active, lifecycle_state, validation_summary, base_active_revision_id, base_evidence_fingerprint, site_geometry, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?, ?, ?)""",
                (rev_id, project_id, rev_id, f"Draft {rev_id} ({d_state})", body.stated_description, parent_id, d_state, json.dumps(validation), base_act_id, base_fp, json.dumps(body.site_geometry), ts),
            )
            db.execute(
                """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
                   VALUES (?, ?, 'draft_saved', 'engineer', ?, ?, ?)""",
                (uuid.uuid4().hex, project_id, f"Saved isolated draft '{rev_id}' ({d_state}); active revision unchanged.", json.dumps({"revision_id": rev_id, "lifecycle_state": d_state, "base_active_revision_id": base_act_id}), ts),
            )
            imp = evaluate_community_impact(body.site_geometry)
            dna = evaluate_conditions_for_revision(db, project_id, rev_id, body.site_geometry, persist=False)
            return {
                "revision_id": rev_id,
                "is_baseline": False,
                "is_draft": True,
                "lifecycle_state": d_state,
                "active_revision_id": proj["active_revision_id"] or None,
                "base_active_revision_id": base_act_id or None,
                "provisional_preview": True,
                "validation": validation,
                "input_mode": body.input_mode,
                "community_impact": imp,
                "approval_dna": dna,
            }

        has_baseline = db.execute("SELECT 1 FROM v2_revisions WHERE project_id=? AND is_baseline=1 AND lifecycle_state NOT IN ('draft', 'validation_failed', 'validated', 'archived') LIMIT 1", (project_id,)).fetchone() is not None
        is_first_baseline = 0 if (has_baseline or not validation["valid"]) else 1
        demote_current_active_revisions(db, project_id)
        db.execute(
            """INSERT INTO v2_revisions
               (id, project_id, revision_code, label, stated_description, parent_revision_id,
                is_baseline, is_active, lifecycle_state, validation_summary, site_geometry, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'active', ?, ?, ?)""",
            (rev_id, project_id, rev_id, f"Revision {rev_id} ({body.input_mode})", body.stated_description, parent_id, is_first_baseline, json.dumps(validation), json.dumps(body.site_geometry), ts),
        )
        if is_first_baseline:
            db.execute("UPDATE v2_projects SET active_revision_id=?, setup_status='ready', updated_at=? WHERE id=?", (rev_id, ts, project_id))
        else:
            db.execute("UPDATE v2_projects SET active_revision_id=?, updated_at=? WHERE id=?", (rev_id, ts, project_id))
        assert_project_revision_invariants(db, project_id)
        imp = evaluate_community_impact(body.site_geometry)
        dna = evaluate_conditions_for_revision(db, project_id, rev_id, body.site_geometry, persist=True)
        return {"revision_id": rev_id, "is_baseline": bool(is_first_baseline), "is_draft": False, "lifecycle_state": "active", "validation": validation, "input_mode": body.input_mode, "community_impact": imp, "approval_dna": dna}


# --- Draft Preview, Edit, Promote & Discard ---

@router.get("/projects/{project_id}/revisions/{rev_id}/preview")
def preview_revision(project_id: str, rev_id: str):
    """Non-mutating provisional preview of any draft or committed revision."""
    with _db() as db:
        _require_project(db, project_id)
        rev = _get_revision(db, project_id, rev_id)
        geom = json.loads(rev["site_geometry"] or "{}")
        val = _validate_site_geometry_payload(geom)
        return {
            "revision_id": rev_id,
            "lifecycle_state": rev["lifecycle_state"],
            "provisional_preview": True,
            "validation": val,
            "community_impact": evaluate_community_impact(geom),
            "approval_dna": evaluate_conditions_for_revision(db, project_id, rev_id, geom, persist=False),
        }


class PatchDraftBody(BaseModel):
    stated_description: str | None = None
    site_geometry: dict[str, Any] | None = None


@router.patch("/projects/{project_id}/revisions/{rev_id}")
def patch_draft_revision(project_id: str, rev_id: str, body: PatchDraftBody):
    with _db_write() as db:
        _require_project(db, project_id)
        rev = _get_revision(db, project_id, rev_id)
        lstate = rev["lifecycle_state"]
        if lstate not in ("draft", "validation_failed", "validated"):
            raise HTTPException(409, f"Cannot modify committed revision '{rev_id}' (lifecycle_state='{lstate}').")
        geom = body.site_geometry if body.site_geometry is not None else json.loads(rev["site_geometry"] or "{}")
        desc = body.stated_description if body.stated_description is not None else rev["stated_description"]
        val = _validate_site_geometry_payload(geom)
        new_lstate = "draft" if val["valid"] else "validation_failed"
        cur = db.execute(
            """UPDATE v2_revisions
               SET stated_description=?, site_geometry=?, lifecycle_state=?, validation_summary=?, label=?
               WHERE project_id=? AND id=? AND lifecycle_state IN ('draft', 'validation_failed', 'validated')""",
            (desc, json.dumps(geom), new_lstate, json.dumps(val), f"Draft {rev_id} ({new_lstate})", project_id, rev_id),
        )
        if cur.rowcount != 1:
            raise HTTPException(409, f"Draft revision '{rev_id}' changed concurrently and is no longer editable.")
        return {"revision_id": rev_id, "lifecycle_state": new_lstate, "validation": val}


class PromoteDraftBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed: bool = False
    force_reconcile: bool = False
    expected_active_revision_id: str | None = None
    expected_active_fingerprint: str | None = None
    expected_draft_revision_id: str | None = None
    expected_draft_fingerprint: str | None = None
    expected_reconciliation_fingerprint: str | None = None
    conflict_resolutions: dict[str, str] | None = None
    replace_all_from_draft: bool = False


class ReconcilePreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conflict_resolutions: dict[str, str] | None = None
    replace_all_from_draft: bool = False


def _run_reconcile_preview(
    project_id: str,
    rev_id: str,
    conflict_resolutions: dict[str, str] | None = None,
    replace_all_from_draft: bool = False,
):
    from .revision_service import build_reconciliation_preview

    with _db() as db:
        _require_project(db, project_id)
        rev = _get_revision(db, project_id, rev_id)
        if rev["lifecycle_state"] not in ("draft", "validation_failed", "validated"):
            raise HTTPException(409, f"Revision '{rev_id}' is not a draft (lifecycle_state='{rev['lifecycle_state']}').")
        prev = build_reconciliation_preview(
            db,
            project_id,
            rev,
            conflict_resolutions=conflict_resolutions,
            replace_all_from_draft=replace_all_from_draft,
        )
        merged = prev.get("merged_geometry")
        val = _validate_site_geometry_payload(merged) if isinstance(merged, dict) else {"valid": False, "errors": [prev.get("reason") or "Merge unavailable"]}
        imp = evaluate_community_impact(merged) if isinstance(merged, dict) and val.get("valid") else None
        return {**prev, "validation": val, "community_impact": imp}


@router.get("/projects/{project_id}/revisions/{rev_id}/reconcile-preview")
def reconcile_draft_preview(project_id: str, rev_id: str):
    """Return a non-mutating 3-way reconciliation preview for a draft revision."""
    return _run_reconcile_preview(project_id, rev_id)


@router.post("/projects/{project_id}/revisions/{rev_id}/reconcile-preview")
def reconcile_draft_preview_with_choices(project_id: str, rev_id: str, body: ReconcilePreviewBody):
    """Return a non-mutating reconciliation preview bound to exact conflict choices and mode."""
    return _run_reconcile_preview(
        project_id,
        rev_id,
        conflict_resolutions=body.conflict_resolutions,
        replace_all_from_draft=body.replace_all_from_draft,
    )


@router.post("/projects/{project_id}/revisions/{rev_id}/promote")
def promote_draft_revision(project_id: str, rev_id: str, body: PromoteDraftBody):
    from .revision_service import RevisionLifecycleError, StaleDraftConflictError, promote_draft_revision_tx

    if not body.confirmed:
        raise HTTPException(422, "Explicit confirmation is required to promote a draft revision.")
    with _db_write() as db:
        _require_project(db, project_id)
        rev = _get_revision(db, project_id, rev_id)
        lstate = rev["lifecycle_state"]
        if lstate not in ("draft", "validation_failed", "validated"):
            raise HTTPException(409, f"Revision '{rev_id}' is not a promotable draft (lifecycle_state='{lstate}').")
        geom = json.loads(rev["site_geometry"] or "{}")
        val = _validate_site_geometry_payload(geom)
        if not val["calibration_valid"] or val["plot_boundary_status"] != "valid" or val["invalid_layers"]:
            raise HTTPException(422, f"Cannot promote invalid draft '{rev_id}': {'; '.join(val['errors'])}")
        has_baseline = db.execute("SELECT 1 FROM v2_revisions WHERE project_id=? AND is_baseline=1 AND lifecycle_state NOT IN ('draft', 'validation_failed', 'validated', 'archived') LIMIT 1", (project_id,)).fetchone() is not None
        is_first_baseline = not has_baseline
        try:
            prom_res = promote_draft_revision_tx(
                db,
                project_id,
                rev,
                val,
                is_first_baseline=is_first_baseline,
                force_reconcile=body.force_reconcile,
                expected_active_revision_id=body.expected_active_revision_id,
                expected_active_fingerprint=body.expected_active_fingerprint,
                expected_draft_revision_id=body.expected_draft_revision_id,
                expected_draft_fingerprint=body.expected_draft_fingerprint,
                expected_reconciliation_fingerprint=body.expected_reconciliation_fingerprint,
                conflict_resolutions=body.conflict_resolutions,
                replace_all_from_draft=body.replace_all_from_draft,
                validate_fn=_validate_site_geometry_payload,
            )
        except StaleDraftConflictError as exc:
            raise HTTPException(409, str(exc))
        except RevisionLifecycleError as exc:
            raise HTTPException(422, str(exc))
        ts = _now()
        merged_geom = prom_res.get("merged_geometry", geom)
        db.execute("UPDATE v2_revisions SET label=? WHERE project_id=? AND id=?", (f"Revision {rev_id} (promoted)", project_id, rev_id))
        if prom_res["reconciled"]:
            db.execute(
                """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
                   VALUES (?, ?, 'draft_reconciled_and_promoted', 'engineer', ?, ?, ?)""",
                (uuid.uuid4().hex, project_id, f"Reconciled and promoted stale draft '{rev_id}' onto '{prom_res['staleness']['current_active_revision_id']}'.", json.dumps(prom_res["reconciliation_summary"]), ts),
            )
        dna = evaluate_conditions_for_revision(db, project_id, rev_id, merged_geom, persist=True)
        imp = evaluate_community_impact(merged_geom)
        return {
            "revision_id": rev_id,
            "lifecycle_state": "active",
            "is_baseline": bool(is_first_baseline),
            "reconciled": prom_res["reconciled"],
            "reconciliation_summary": prom_res.get("reconciliation_summary", {}),
            "validation": prom_res.get("validation", val),
            "community_impact": imp,
            "approval_dna": dna,
        }


@router.delete("/projects/{project_id}/revisions/{rev_id}")
def discard_draft_revision(project_id: str, rev_id: str):
    with _db_write() as db:
        _require_project(db, project_id)
        rev = _get_revision(db, project_id, rev_id)
        if rev["lifecycle_state"] not in ("draft", "validation_failed", "validated"):
            raise HTTPException(409, f"Cannot discard committed revision '{rev_id}' (lifecycle_state='{rev['lifecycle_state']}').")
        cur = db.execute(
            """UPDATE v2_revisions SET lifecycle_state='archived', is_active=0
               WHERE project_id=? AND id=? AND lifecycle_state IN ('draft', 'validation_failed', 'validated')""",
            (project_id, rev_id),
        )
        if cur.rowcount != 1:
            raise HTTPException(409, f"Draft revision '{rev_id}' changed concurrently and could not be discarded.")
        return {"revision_id": rev_id, "lifecycle_state": "archived"}


# --- Project Memory Graph ---

@router.get("/projects/{project_id}/memory")
def get_memory_graph(project_id: str):
    with _db() as db:
        _require_project(db, project_id)
        mg = EngineeringMemoryGraph(db, project_id)
        decisions = [
            {**dict(r), "related_element_ids": json.loads(r["related_element_ids"] or "[]"), "supporting_evidence": json.loads(r["supporting_evidence"] or "[]")}
            for r in db.execute("SELECT * FROM v2_decisions WHERE project_id=? ORDER BY id", (project_id,)).fetchall()
        ]
        return {**mg.export_graph(), "decisions": decisions}


@router.get("/projects/{project_id}/memory/query")
def query_memory(
    project_id: str,
    query_type: Literal["documents_referencing", "decisions_depending_on", "affected_infrastructure", "decision_rationale", "superseded_documents", "previously_resolved_tasks"],
    target_id: str = Query(default="EL-DRIVEWAY"),
):
    with _db() as db:
        _require_project(db, project_id)
        mg = EngineeringMemoryGraph(db, project_id)
        if query_type == "documents_referencing":
            return {"query_type": query_type, "target_id": target_id, "results": mg.documents_referencing(target_id)}
        if query_type == "decisions_depending_on":
            return {"query_type": query_type, "target_id": target_id, "results": mg.decisions_depending_on(target_id)}
        if query_type == "affected_infrastructure":
            return {"query_type": query_type, "target_id": target_id, "results": mg.affected_infrastructure(target_id)}
        if query_type == "decision_rationale":
            return {"query_type": query_type, "target_id": target_id, "results": mg.decision_rationale(target_id)}
        if query_type == "superseded_documents":
            return {"query_type": query_type, "results": mg.superseded_documents()}
        return {"query_type": query_type, "results": mg.previously_resolved_tasks()}


# --- Regulatory References ---

@router.get("/regulatory")
def get_regulatory():
    return list_regulatory_references()


# --- V2 Document File & Page Rendering ---

@router.get("/documents/{doc_id}/file")
def v2_document_file(doc_id: str):
    with _db() as db:
        row = db.execute("SELECT file_path, filename FROM v2_documents WHERE id=?", (doc_id,)).fetchone()
    if not row or not row[0] or not Path(row[0]).exists():
        raise HTTPException(404, "Document file not found.")
    return FileResponse(row[0], media_type="application/pdf", filename=row[1], content_disposition_type="inline")


@router.get("/documents/{doc_id}/pages/{page}")
def v2_render_page(doc_id: str, page: int):
    with _db() as db:
        row = db.execute("SELECT file_path, page_count FROM v2_documents WHERE id=?", (doc_id,)).fetchone()
    if not row or not row[0] or not Path(row[0]).exists():
        raise HTTPException(404, "Document not found.")
    if page < 1 or page > row[1]:
        raise HTTPException(404, "Page not found.")
    with pymupdf.open(row[0]) as pdf:
        src = pdf[page - 1]
        scale = min(2.0, 1400 / max(src.rect.width, src.rect.height, 1))
        pix = src.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        return Response(pix.tobytes("png"), media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


# --- PlotBench Endpoints ---

@router.post("/benchmark/run")
def run_benchmark():
    from .plotbench import run_plotbench
    result = run_plotbench(write_files=True)
    with _db() as db:
        db.execute(
            "INSERT INTO v2_benchmark_runs (id, payload, created_at) VALUES (?, ?, ?)",
            (result["run_id"], json.dumps(result), _now()),
        )
    return result


@router.get("/benchmark/latest")
def get_latest_benchmark():
    with _db() as db:
        row = db.execute("SELECT payload FROM v2_benchmark_runs ORDER BY created_at DESC LIMIT 1").fetchone()
    if row:
        return json.loads(row[0])
    # Check file output fallback
    rpath = Path(__file__).resolve().parents[1] / "docs" / "plotbench_results" / "results.json"
    if rpath.exists():
        return json.loads(rpath.read_text(encoding="utf-8"))
    return {"status": "not_run_yet", "message": "Run PlotBench to generate measured evaluation metrics."}


# --- V4: Resolution Eligibility, Editable Conditions & Custom Project Template ---

@router.get("/projects/{project_id}/findings/{finding_id}/eligibility")
def get_finding_eligibility(project_id: str, finding_id: str, response_id: str | None = Query(default=None)):
    with _db() as db:
        _require_project(db, project_id)
        if response_id is None:
            frow = db.execute("SELECT linked_response_id FROM v2_findings WHERE project_id=? AND id=?", (project_id, finding_id)).fetchone()
            response_id = frow[0] if frow else None
        return evaluate_resolution_eligibility(db, project_id, finding_id, response_id=response_id, require_note=False)


class ConditionCreateBody(BaseModel):
    source_document_id: str = "MANUAL"
    source_document_name: str = "Manual Engineering Condition"
    source_page: int = 1
    supporting_text: str = Field(min_length=4, max_length=2000)
    referenced_drawing: str | None = None
    referenced_revision: str | None = None
    condition_type: str = "numeric_min"
    operator: str = ">="
    expected_value: Any = None
    expected_unit: str | None = "metres"
    subject_element_type: str | None = None
    property_key: str | None = None
    verification_state: Literal["unverified_extracted", "verified"] = "unverified_extracted"


@router.post("/projects/{project_id}/conditions", status_code=201)
def create_condition(project_id: str, body: ConditionCreateBody):
    with _db() as db:
        proj = _require_project(db, project_id)
        cid = f"COND-{uuid.uuid4().hex[:8].upper()}"
        ts = _now()
        db.execute(
            """INSERT INTO v2_conditions
               (id, project_id, source_document_id, source_document_name, source_page,
                supporting_text, referenced_drawing, referenced_revision, related_element_ids,
                condition_type, operator, expected_value, observed_value, evidence_status,
                recorded_revision, recorded_at, dependencies, reassessment_history, info_category,
                subject_element_type, property_key, expected_unit, verification_state)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, ?, NULL, 'insufficient_evidence', ?, ?, '[]', '[]', ?, ?, ?, ?, ?)""",
            (
                cid, project_id, body.source_document_id, body.source_document_name, body.source_page,
                body.supporting_text, body.referenced_drawing, body.referenced_revision or proj["active_revision_id"],
                body.condition_type, body.operator, json.dumps(body.expected_value),
                proj["active_revision_id"], ts,
                "explicit_condition" if body.verification_state == "verified" else "ai_inferred",
                body.subject_element_type, body.property_key, body.expected_unit, body.verification_state,
            ),
        )
        return {"id": cid, "project_id": project_id, "verification_state": body.verification_state, "property_key": body.property_key}


class ConditionPatchBody(BaseModel):
    subject_element_type: str | None = None
    property_key: str | None = None
    operator: str | None = None
    expected_value: Any = None
    expected_unit: str | None = None
    referenced_drawing: str | None = None
    verification_state: Literal["unverified_extracted", "pending_review", "verified", "rejected", "superseded", "invalidated"] | None = None


@router.patch("/projects/{project_id}/conditions/{condition_id}")
def patch_condition(project_id: str, condition_id: str, body: ConditionPatchBody):
    with _db() as db:
        _require_project(db, project_id)
        row = db.execute(
            "SELECT id, verification_state FROM v2_conditions WHERE project_id=? AND id=?",
            (project_id, condition_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Condition not found.")
        old_vstate = row[1]
        ts = _now()
        updates: list[str] = []
        params: list[Any] = []
        material_edit = False
        if body.subject_element_type is not None:
            updates.append("subject_element_type=?")
            params.append(body.subject_element_type)
            material_edit = True
        if body.property_key is not None:
            updates.append("property_key=?")
            params.append(body.property_key)
            material_edit = True
        if body.operator is not None:
            updates.append("operator=?")
            params.append(body.operator)
            material_edit = True
        if body.expected_value is not None:
            updates.append("expected_value=?")
            params.append(json.dumps(body.expected_value))
            material_edit = True
        if body.expected_unit is not None:
            updates.append("expected_unit=?")
            params.append(body.expected_unit)
            material_edit = True
        if body.referenced_drawing is not None:
            updates.append("referenced_drawing=?")
            params.append(body.referenced_drawing)
            material_edit = True

        target_vstate = body.verification_state
        if target_vstate is None and material_edit and old_vstate == "verified":
            target_vstate = "pending_review"

        if target_vstate is not None:
            updates.append("verification_state=?")
            params.append(target_vstate)
            if target_vstate == "verified":
                updates.append("info_category=?")
                params.append("explicit_condition")
        if updates:
            params.extend([project_id, condition_id])
            db.execute(f"UPDATE v2_conditions SET {', '.join(updates)} WHERE project_id=? AND id=?", params)

        # Recompute & persist condition_fingerprint + updated_at on every edit
        _, new_fp, _ = get_condition_state_and_fingerprint(db, project_id, condition_id)
        cond_cols = {r[1] for r in db.execute("PRAGMA table_info(v2_conditions)").fetchall()}
        if "condition_fingerprint" in cond_cols:
            db.execute("UPDATE v2_conditions SET condition_fingerprint=?, updated_at=? WHERE project_id=? AND id=?", (new_fp, ts, project_id, condition_id))

        # On material edit, invalidate stale pending confirmations / reopen resolved findings
        if material_edit and target_vstate not in ("rejected", "superseded", "invalidated"):
            ex_f = db.execute(
                "SELECT id, payload, verification_status, engineer_note FROM v2_findings WHERE project_id=? AND finding_key=?",
                (project_id, f"cond:{condition_id}"),
            ).fetchone()
            if ex_f and ex_f[2] not in ("superseded", "archived"):
                ef_id, ef_raw, ef_st, ef_note = ex_f
                ef_p = json.loads(ef_raw or "{}")
                if ef_st == "resolved_by_engineer":
                    pr = list(ef_p.get("prior_resolutions", []))
                    pr.append({"reopened_at": ts, "previous_status": ef_st, "previous_note": ef_note, "reason": f"Material edit to condition {condition_id}."})
                    ef_p["prior_resolutions"] = pr
                    new_fst = "reopened"
                elif ef_st == "awaiting_engineer_confirmation":
                    new_fst = "reassessment_required"
                else:
                    new_fst = ef_st
                ef_p["verification_status"] = new_fst
                db.execute(
                    "UPDATE v2_findings SET payload=?, verification_status=?, linked_response_id=NULL, updated_at=? WHERE project_id=? AND id=?",
                    (json.dumps(ef_p), new_fst, ts, project_id, ef_id),
                )

        if target_vstate in ("rejected", "superseded", "invalidated"):
            ex_f = db.execute(
                "SELECT id, payload, verification_status, engineer_note FROM v2_findings WHERE project_id=? AND finding_key=?",
                (project_id, f"cond:{condition_id}"),
            ).fetchone()
            if ex_f and ex_f[2] != "superseded":
                ef_id, ef_raw, ef_st, ef_note = ex_f
                ef_p = json.loads(ef_raw or "{}")
                pr = list(ef_p.get("prior_resolutions", []))
                if ef_st == "resolved_by_engineer":
                    pr.append({"superseded_at": ts, "previous_status": ef_st, "previous_note": ef_note, "reason": f"Condition {condition_id} marked {target_vstate}."})
                ef_p["prior_resolutions"] = pr
                ef_p["verification_status"] = "superseded"
                ef_p["reason_for_reassessment"] = f"Condition {condition_id} is '{target_vstate}' and no longer active."
                db.execute(
                    "UPDATE v2_findings SET payload=?, verification_status='superseded', updated_at=? WHERE project_id=? AND id=?",
                    (json.dumps(ef_p), ts, project_id, ef_id),
                )
            db.execute(
                """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
                   VALUES (?, ?, 'condition_status_changed', 'engineer', ?, ?, ?)""",
                (uuid.uuid4().hex, project_id, f"Condition {condition_id} changed from {old_vstate} to {target_vstate}.", json.dumps({"condition_id": condition_id, "new_state": target_vstate}), ts),
            )
        return {"id": condition_id, "updated": True, "verification_state": target_vstate or old_vstate}


@router.get("/templates/custom-project")
def get_custom_project_template():
    """Return a genuinely angled non-Al-Safa synthetic starter geometry template + sample R02 revision."""
    from .evidence_geometry import construct_frontage_driveway, extract_permitted_frontages

    base_geom: dict[str, Any] = {
        "units": "metres",
        "coordinate_reference": "LOCAL_PLOT_METRES",
        "plot_boundary": {"type": "Polygon", "coordinates": [[[100, 50], [180, 66], [180, 115], [100, 105], [100, 50]]]},
        "public_pavement": {"type": "Polygon", "coordinates": [[[100, 45], [180, 61], [180, 66], [100, 50], [100, 45]]]},
        "permitted_frontages": [
            {"id": "FRT-AQ-ANGLED", "associated_road": "Al Quoz Clinic Street (Angled)", "geometry": {"type": "LineString", "coordinates": [[100, 50], [180, 66]]}, "setback_m": 2.0}
        ],
        "water_corridor": {"type": "Polygon", "coordinates": [[[132, 48], [136, 48], [136, 74], [132, 74], [132, 48]]]},
        "electrical_corridor": {"type": "Polygon", "coordinates": [[[162, 54], [166, 54], [166, 80], [162, 80], [162, 54]]]},
        "emergency_corridor": {"type": "Polygon", "coordinates": [[[146, 58], [154, 58], [154, 96], [146, 96], [146, 58]]]},
        "accessible_route_branch": {"type": "Polygon", "coordinates": [[[122, 50], [125, 50], [125, 70], [122, 70], [122, 50]]], "width_m": 3.0},
        "pedestrian_entrance": {"type": "Point", "coordinates": [123.5, 70.0]},
        "pedestrian_route_main": {"type": "LineString", "coordinates": [[100, 50], [180, 66]], "width_m": 2.4},
        "pedestrian_crossing": {"type": "Polygon", "coordinates": [[[121, 46], [126, 46], [126, 51], [121, 51], [121, 46]]]},
    }
    frts = extract_permitted_frontages(base_geom)["frontages"]
    dv_r01 = construct_frontage_driveway(frts[0], distance_along_m=14.0, width_m=6.0, depth_in=14.0, depth_out=2.0)
    dv_r02 = construct_frontage_driveway(frts[0], distance_along_m=36.0, width_m=6.0, depth_in=14.0, depth_out=2.0)
    r01_geom = {**base_geom, "driveway": dv_r01}
    r02_geom = {**base_geom, "driveway": dv_r02}
    return {
        "name": "Al Quoz Mobility & Clinic Hub (Fictional Template)",
        "location": "Al Quoz, Dubai (Synthetic)",
        "description": "Community clinic and mobility hub with genuinely angled southern frontage and separate accessible drop-off.",
        "revision_code": "R01",
        "site_geometry": r01_geom,
        "sample_revision": {
            "revision_code": "R02",
            "stated_description": "Minor clinic reception signage update.",
            "site_geometry": r02_geom,
        },
    }
