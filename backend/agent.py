"""Plotline V3 — Adaptive, Observation-Dependent Multi-Objective Coordination Agent.

Fixes:
  1. Multi-objective goal decomposition: compound goals like
     "Check water and wheelchair access." or "Find alternative driveway positions that avoid water pipes."
     preserve ALL requested objectives instead of collapsing to one mutually exclusive intent.
  2. Genuine observation-dependent branching:
       - If utility overlap is detected -> dynamically enqueue dependency trace + missing evidence check.
       - If no utility overlap is detected -> skip unnecessary utility follow-ups.
       - If accessibility is disrupted -> dynamically enqueue Approval DNA reassessment.
       - If any required evidence is missing -> mark stopping_reason = "insufficient_evidence".
  3. Accurate stopping reasons: never reports `goal_satisfied` when an objective failed or lacked evidence.
  4. Persists extracted conditions into Approval DNA & memory graph via `persist_extracted_conditions`.
  5. Idempotent task creation across repeated runs.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from .ai_provider import draft_clarification_message, get_provider_info, plan_investigation_with_llm
from .approval_dna import (
    evaluate_conditions_for_revision,
    extract_conditions_from_text,
    persist_extracted_conditions,
)
from .change_detector import compare_site_geometries
from .community_impact import evaluate_community_impact
from .independent_verifier import verify_candidate_geometry_independently
from .memory_graph import EngineeringMemoryGraph
from .reverse_design import generate_alternatives, parse_nl_request

MAX_STEPS = 14
MAX_DURATION_S = 30.0
MAX_REPEATED_FAILURES = 2
MAX_TRANSIENT_RETRIES_PER_TOOL = 1

TOOL_OUTPUT_CONTRACTS: dict[str, tuple[str, ...]] = {
    "retrieve_project_documents": ("document_count", "summary"),
    "retrieve_stored_entities": ("element_count", "summary"),
    "extract_conditions_from_documents": ("extracted_count", "persisted_new", "summary"),
    "compare_drawing_revisions": ("comparison_status", "changes", "summary"),
    "detect_undeclared_changes": ("comparison_status", "undeclared_count", "summary"),
    "evaluate_pedestrian_connectivity": ("status", "summary"),
    "evaluate_accessibility": ("status", "summary"),
    "evaluate_utility_impacts": ("status", "summary"),
    "evaluate_emergency_access": ("status", "summary"),
    "trace_engineering_dependencies": ("summary",),
    "inspect_reopening_history": ("summary",),
    "review_latest_correspondence": ("summary",),
    "reassess_previous_decisions": ("findings_created", "findings_reopened", "summary"),
    "identify_missing_evidence": ("summary",),
    "parse_design_request": ("validation_status", "summary"),
    "rank_design_alternatives": ("feasible_count", "alternatives", "summary"),
    "verify_candidate_feasibility": ("total_checked", "verified_feasible_count", "verifications", "summary"),
    "create_coordination_task": ("task_id", "created", "summary"),
    "generate_impact_report": ("domain_statuses", "summary"),
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_rev_geom(db: sqlite3.Connection, project_id: str, revision_id: str) -> tuple[dict[str, Any], str]:
    if not revision_id:
        return {}, ""
    row = db.execute(
        "SELECT site_geometry, stated_description FROM v2_revisions WHERE project_id=? AND id=?",
        (project_id, revision_id),
    ).fetchone()
    if not row:
        return {}, ""
    return json.loads(row[0] or "{}"), row[1] or ""


def _get_baseline_rev_id(db: sqlite3.Connection, project_id: str) -> str:
    """Return ONLY a committed baseline revision ID, or '' if none exists (never falls back to drafts or arbitrary rows)."""
    row = db.execute(
        """SELECT id FROM v2_revisions
           WHERE project_id=? AND is_baseline=1
             AND lifecycle_state NOT IN ('draft', 'validation_failed', 'validated', 'archived')
           ORDER BY created_at ASC LIMIT 1""",
        (project_id,),
    ).fetchone()
    return row[0] if row else ""


def _is_committed_revision(db: sqlite3.Connection, project_id: str, revision_id: str) -> bool:
    if not revision_id:
        return False
    row = db.execute(
        """SELECT lifecycle_state FROM v2_revisions WHERE project_id=? AND id=?""",
        (project_id, revision_id),
    ).fetchone()
    if not row:
        return False
    return (row[0] or "active") not in ("draft", "validation_failed", "validated", "archived")


def _inspect_project_preconditions(db: sqlite3.Connection, project_id: str, revision_id: str) -> dict[str, Any]:
    """Check whether project has valid committed baseline and target revisions for engineering comparisons."""
    proj = db.execute("SELECT id, active_revision_id, setup_status FROM v2_projects WHERE id=?", (project_id,)).fetchone()
    if not proj:
        return {"ok": False, "status": "project_not_found", "baseline_id": "", "target_id": "", "reason": f"Project '{project_id}' not found."}
    base_id = _get_baseline_rev_id(db, project_id)
    target_id = revision_id or (proj[1] or "")
    missing: list[str] = []
    if not base_id:
        missing.append("committed_baseline_revision")
    if not target_id or not _is_committed_revision(db, project_id, target_id):
        missing.append("committed_active_revision")
    if missing:
        return {
            "ok": False,
            "status": "setup_required",
            "baseline_id": base_id,
            "target_id": target_id if _is_committed_revision(db, project_id, target_id) else "",
            "missing": missing,
            "reason": "This project has no established baseline. Upload and validate a baseline before comparing revisions.",
        }
    return {"ok": True, "status": "ready", "baseline_id": base_id, "target_id": target_id, "missing": [], "reason": None}


VALID_IMPACT_STATUSES = {
    "no_identified_issue",
    "potential_impact_review_required",
    "confirmed_geometric_inconsistency",
    "insufficient_evidence",
    "partially_assessed",
    "invalid_geometry",
    "manual_review_required",
}

VALID_COMPARISON_STATUSES = {
    "setup_required",
    "incompatible_calibration",
    "invalid_geometry",
    "baseline_self_comparison",
    "identical_committed_revisions",
    "changes_detected",
}

NON_NEGATIVE_METRICS = {
    "corridor_overlap_sqm",
    "water_corridor_overlap_sqm",
    "electrical_corridor_overlap_sqm",
    "driveway_branch_overlap_sqm",
    "driveway_pavement_overlap_sqm",
    "pedestrian_crossing_overlap_sqm",
    "estimated_detour_m",
    "available_width_m",
    "measured_width_m",
    "modeled_min_width_m",
    "network_gap_m",
}

DOMAIN_EVAL_TOOLS = {
    "evaluate_pedestrian_connectivity",
    "evaluate_accessibility",
    "evaluate_utility_impacts",
    "evaluate_emergency_access",
}

AUTHORITATIVE_DOMAIN_CONTRACTS: dict[str, dict[str, Any]] = {
    "evaluate_emergency_access": {
        "required_layer_sets": ({"emergency_corridor", "driveway"},),
        "required_metrics": ("corridor_overlap_sqm",),
    },
    "evaluate_utility_impacts": {
        "required_layer_sets": ({"water_corridor", "electrical_corridor", "driveway"},),
        "required_metrics": ("water_corridor_overlap_sqm", "electrical_corridor_overlap_sqm"),
    },
    "evaluate_pedestrian_connectivity": {
        "required_layer_sets": (
            {"pedestrian_route_main", "pedestrian_crossing", "driveway"},
            {"pedestrian_network", "driveway"},
        ),
        "required_metrics": ("estimated_detour_m",),
    },
    "evaluate_accessibility": {
        "required_layer_sets": (
            {"accessible_route_branch", "pedestrian_route_main", "pedestrian_crossing", "driveway"},
            {"accessible_route_branch", "pedestrian_network", "driveway"},
        ),
        "required_metrics": ("available_width_m", "end_to_end_verified"),
    },
}


def _all_metrics_finite(obj: Any) -> bool:
    if obj is None or isinstance(obj, (bool, str)):
        return True
    if isinstance(obj, (int, float)):
        return math.isfinite(float(obj))
    if isinstance(obj, dict):
        return all(_all_metrics_finite(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return all(_all_metrics_finite(v) for v in obj)
    return True


def _validate_tool_output(
    tool_name: str,
    out: Any,
    project_id: str | None = None,
    revision_id: str | None = None,
) -> tuple[bool, str | None]:
    """Strict semantic output contract validation (not just key existence)."""
    if not isinstance(out, dict) or not out:
        return False, "empty_or_non_dict_output"
    required_keys = TOOL_OUTPUT_CONTRACTS.get(tool_name, ())
    missing = [k for k in required_keys if k not in out]
    if missing:
        return False, f"missing_output_keys:{','.join(missing)}"

    summary = out.get("summary")
    if "summary" in required_keys and (not isinstance(summary, str) or len(summary.strip()) < 3):
        return False, "empty_or_invalid_summary"

    if "evidence_ids" in out and not isinstance(out.get("evidence_ids"), list):
        return False, "invalid_evidence_ids_type"

    if project_id and out.get("project_id") is not None and out.get("project_id") != project_id:
        return False, f"wrong_project_context:{out.get('project_id')}"
    if revision_id and out.get("revision_id") not in (None, "") and out.get("revision_id") != revision_id:
        return False, f"wrong_revision_context:{out.get('revision_id')}"

    if "metrics" in out and out.get("metrics") is not None:
        if not isinstance(out["metrics"], dict):
            return False, "invalid_metrics_type"
        if not _all_metrics_finite(out["metrics"]):
            return False, "non_finite_metric_value"

    if tool_name in DOMAIN_EVAL_TOOLS:
        st = out.get("status")
        if not isinstance(st, str) or st not in VALID_IMPACT_STATUSES:
            return False, f"invalid_domain_status:{st!r}"
        metrics = out.get("metrics")
        if metrics is not None:
            for mk, mv in metrics.items():
                if mk.endswith(("_m", "_sqm", "_m2", "_deg", "_count")):
                    if mv is not None and (isinstance(mv, bool) or not isinstance(mv, (int, float)) or not math.isfinite(float(mv))):
                        return False, f"invalid_numeric_metric:{mk}={mv!r}"
                if mk in NON_NEGATIVE_METRICS and mv is not None and isinstance(mv, (int, float)) and not isinstance(mv, bool) and float(mv) < 0.0:
                    return False, f"negative_physical_metric:{mk}={mv!r}"

        m_dict = metrics if isinstance(metrics, dict) else {}
        if tool_name == "evaluate_emergency_access":
            ov = m_dict.get("corridor_overlap_sqm")
            unob = m_dict.get("corridor_unobstructed")
            if isinstance(ov, (int, float)) and not isinstance(ov, bool) and float(ov) > 0.1:
                if st == "no_identified_issue":
                    return False, f"contradictory_emergency_status:overlap={ov}>0.1_with_no_identified_issue"
                if unob is True:
                    return False, f"contradictory_emergency_flag:overlap={ov}>0.1_with_unobstructed_true"
            if st == "no_identified_issue" and unob is False:
                return False, "contradictory_emergency_status:unobstructed_false_with_no_identified_issue"

        elif tool_name == "evaluate_utility_impacts":
            if st == "no_identified_issue":
                for uk in ("water_corridor_overlap_sqm", "electrical_corridor_overlap_sqm"):
                    uv = m_dict.get(uk)
                    if isinstance(uv, (int, float)) and not isinstance(uv, bool) and float(uv) > 0.1:
                        return False, f"contradictory_utility_status:{uk}={uv}>0.1"

        elif tool_name == "evaluate_pedestrian_connectivity":
            if st == "no_identified_issue" and m_dict.get("crossing_route_continuous") is False:
                return False, "contradictory_pedestrian_status:crossing_route_continuous_false"

        elif tool_name == "evaluate_accessibility":
            if st == "no_identified_issue":
                aw = m_dict.get("available_width_m")
                if isinstance(aw, (int, float)) and not isinstance(aw, bool) and float(aw) < 2.0:
                    return False, f"contradictory_accessibility_width:{aw}<2.0"
                if m_dict.get("route_continuous") is False:
                    return False, "contradictory_accessibility_status:route_continuous_false"

        if st == "no_identified_issue":
            req_l = out.get("required_layers")
            sup_l = out.get("supplied_layers")
            miss_l = out.get("missing_layers")
            g_valid = out.get("geometry_valid")
            cov = out.get("evaluation_coverage")
            if not isinstance(req_l, list) or not req_l or not isinstance(sup_l, list) or not sup_l:
                return False, "positive_status_missing_assessed_layers"
            if isinstance(miss_l, list) and len(miss_l) > 0:
                return False, f"positive_status_with_missing_layers:{','.join(str(x) for x in miss_l)}"
            if g_valid is not True:
                return False, f"positive_status_with_geometry_valid:{g_valid!r}"
            if isinstance(cov, bool) or not isinstance(cov, (int, float)) or not math.isfinite(float(cov)) or float(cov) < (1.0 - 1e-6) or float(cov) > 1.0 + 1e-6:
                return False, f"positive_status_with_invalid_coverage:{cov!r}"

            contract = AUTHORITATIVE_DOMAIN_CONTRACTS.get(tool_name)
            if contract:
                req_set = {str(x) for x in req_l}
                sup_set = {str(x) for x in sup_l}
                valid_sets = contract["required_layer_sets"]
                if not any(rs.issubset(sup_set) and rs.issubset(req_set) for rs in valid_sets):
                    return False, f"positive_status_irrelevant_or_incomplete_layers:{sorted(sup_set)}"
                missing_m = [mk for mk in contract["required_metrics"] if mk not in m_dict or m_dict[mk] is None]
                if missing_m:
                    return False, f"positive_status_missing_required_metrics:{','.join(missing_m)}"
                if tool_name == "evaluate_accessibility" and m_dict.get("end_to_end_verified") is not True:
                    return False, "positive_accessibility_without_end_to_end_verification"

    elif tool_name in ("compare_drawing_revisions", "detect_undeclared_changes"):
        cst = out.get("comparison_status")
        if not isinstance(cst, str) or cst not in VALID_COMPARISON_STATUSES:
            return False, f"invalid_comparison_status:{cst!r}"
        if tool_name == "compare_drawing_revisions" and not isinstance(out.get("changes"), list):
            return False, "invalid_changes_type"

    elif tool_name == "parse_design_request":
        vst = out.get("validation_status")
        if vst not in ("valid", "invalid_request"):
            return False, f"invalid_validation_status:{vst!r}"

    elif tool_name == "rank_design_alternatives":
        fc = out.get("feasible_count")
        if isinstance(fc, bool) or not isinstance(fc, int) or fc < 0:
            return False, f"invalid_feasible_count:{fc!r}"
        if not isinstance(out.get("alternatives"), list):
            return False, "invalid_alternatives_type"

    elif tool_name == "verify_candidate_feasibility":
        tc = out.get("total_checked")
        vfc = out.get("verified_feasible_count")
        if isinstance(tc, bool) or not isinstance(tc, int) or tc < 0:
            return False, f"invalid_total_checked:{tc!r}"
        if isinstance(vfc, bool) or not isinstance(vfc, int) or vfc < 0:
            return False, f"invalid_verified_feasible_count:{vfc!r}"
        if not isinstance(out.get("verifications"), list):
            return False, "invalid_verifications_type"

    return True, None


def _objectives_for_tool(tool_name: str, active_objectives: list[str]) -> list[str]:
    matched: list[str] = []
    for obj in active_objectives:
        req = OBJECTIVE_REGISTRY.get(obj, {}).get("required_tools", [])
        if tool_name in req or (obj == "alternatives" and tool_name == "verify_candidate_feasibility"):
            matched.append(obj)
    return matched


def _recompute_objective_outcomes(
    accepted_objectives: list[str],
    execution_ledger: list[dict[str, Any]],
    inv_state: dict[str, Any],
) -> dict[str, str]:
    """Central objective completion evaluator — NEVER marks satisfied if any mandatory tool failed or lacked evidence."""
    latest_by_tool: dict[str, dict[str, Any]] = {}
    for entry in execution_ledger:
        latest_by_tool[entry["tool"]] = entry

    outcomes: dict[str, str] = {}
    for obj in accepted_objectives:
        req_tools = list(OBJECTIVE_REGISTRY.get(obj, {}).get("required_tools", []))
        if obj == "alternatives":
            rank_e = latest_by_tool.get("rank_design_alternatives")
            if rank_e and rank_e.get("satisfies_requirement") and (rank_e.get("feasible_count") or 0) > 0:
                req_tools.append("verify_candidate_feasibility")

        entries = [latest_by_tool[t] for t in req_tools if t in latest_by_tool]
        if any(e["observation_status"] == "invalid_request" for e in entries):
            outcomes[obj] = "invalid_request"
        elif any(e["execution_status"] == "failed" or not e["schema_valid"] for e in entries):
            outcomes[obj] = "failed"
        elif any(e["observation_status"] == "blocked_missing_evidence" for e in entries):
            outcomes[obj] = "blocked_missing_evidence"
        elif obj == "alternatives" and (
            (latest_by_tool.get("rank_design_alternatives", {}).get("observation_status") == "infeasible")
            or (latest_by_tool.get("verify_candidate_feasibility", {}).get("observation_status") == "infeasible")
        ):
            outcomes[obj] = "infeasible"
        elif req_tools and all(t in latest_by_tool and latest_by_tool[t]["satisfies_requirement"] for t in req_tools):
            outcomes[obj] = "satisfied"
        else:
            outcomes[obj] = "pending"
    inv_state["objective_outcomes"] = outcomes
    return outcomes


def _primary_driveway_element_id(db: sqlite3.Connection, project_id: str, revision_id: str) -> str:
    row = db.execute("SELECT id FROM v2_elements WHERE project_id=? AND revision_id=? AND element_type='driveway' LIMIT 1", (project_id, revision_id)).fetchone()
    return row[0] if row else "EL-DRIVEWAY"


TOOL_NAMES = [
    "retrieve_project_documents",
    "retrieve_stored_entities",
    "extract_conditions_from_documents",
    "compare_drawing_revisions",
    "detect_undeclared_changes",
    "evaluate_pedestrian_connectivity",
    "evaluate_accessibility",
    "evaluate_utility_impacts",
    "evaluate_emergency_access",
    "trace_engineering_dependencies",
    "inspect_reopening_history",
    "review_latest_correspondence",
    "reassess_previous_decisions",
    "identify_missing_evidence",
    "parse_design_request",
    "rank_design_alternatives",
    "verify_candidate_feasibility",
    "create_coordination_task",
    "generate_impact_report",
]

OBJECTIVE_REGISTRY: dict[str, dict[str, Any]] = {
    "utility": {
        "required_tools": ["evaluate_utility_impacts"],
        "description": "Assess mapped water/electrical utility corridors for 2D overlaps and missing depth records.",
    },
    "accessibility": {
        "required_tools": ["evaluate_pedestrian_connectivity", "evaluate_accessibility"],
        "description": "Assess pedestrian route continuity and step-free accessible branch impacts.",
    },
    "emergency": {
        "required_tools": ["evaluate_emergency_access"],
        "description": "Assess protected emergency access corridor obstruction.",
    },
    "alternatives": {
        "required_tools": ["parse_design_request", "rank_design_alternatives"],
        "description": "Parse target position/width, generate candidates, and independently verify footprints.",
    },
    "reopening": {
        "required_tools": ["inspect_reopening_history", "trace_engineering_dependencies"],
        "description": "Inspect reopened findings, preserved resolutions, and dependency links.",
    },
    "missing_evidence": {
        "required_tools": ["retrieve_project_documents", "identify_missing_evidence", "extract_conditions_from_documents"],
        "description": "Identify missing geometry/document evidence gaps and extract unverified candidate conditions.",
    },
    "correspondence": {
        "required_tools": ["review_latest_correspondence"],
        "description": "Review submitted authority/consultant correspondence and classifications.",
    },
    "comparison": {
        "required_tools": ["compare_drawing_revisions", "detect_undeclared_changes"],
        "description": "Compare baseline and active revision geometry and detect undeclared modifications.",
    },
    "full_investigation": {
        "expands_to": ["comparison", "accessibility", "utility", "emergency", "alternatives"],
        "required_tools": ["retrieve_project_documents", "reassess_previous_decisions", "generate_impact_report"],
        "description": "Full multi-domain change, Approval DNA, societal impact, and alternative evaluation.",
    },
}


def decompose_goal(goal: str) -> list[str]:
    """Decompose a user goal into ALL matching engineering objectives (multi-objective)."""
    g = (goal or "").lower()
    objectives: list[str] = []
    if any(k in g for k in ("utility", "water", "dewa", "electrical", "11kv", "pipe")):
        objectives.append("utility")
    if any(k in g for k in ("accessible", "accessibility", "wheelchair", "pedestrian", "crossing")):
        objectives.append("accessibility")
    if any(k in g for k in ("emergency", "fire", "hydrant", "civil defence")):
        objectives.append("emergency")
    if any(k in g for k in ("alternative", "relocate", "move ", "find position", "candidate", "avoid")):
        objectives.append("alternatives")
    if any(k in g for k in ("reopen", "why was", "earlier review", "prior decision", "history")):
        objectives.append("reopening")
    if any(k in g for k in ("missing", "supporting document", "gap", "insufficient")):
        objectives.append("missing_evidence")
    if any(k in g for k in ("correspondence", "authority", "reply", "response", "letter")):
        objectives.append("correspondence")
    if any(k in g for k in ("compare", "revision 06", "rev-06", "difference", "delta", "undeclared")):
        objectives.append("comparison")
    if not objectives:
        return ["full_investigation"]
    return objectives


def _build_toolbox(db: sqlite3.Connection, project_id: str, revision_id: str) -> dict[str, Callable[..., dict[str, Any]]]:
    base_rev = _get_baseline_rev_id(db, project_id)
    base_geom, _ = _get_rev_geom(db, project_id, base_rev)
    curr_geom, curr_note = _get_rev_geom(db, project_id, revision_id)
    mg = EngineeringMemoryGraph(db, project_id)
    primary_dv_id = _primary_driveway_element_id(db, project_id, revision_id)

    def retrieve_project_documents() -> dict[str, Any]:
        rows = db.execute("SELECT id, revision_id, drawing_id, discipline FROM v2_documents WHERE project_id=?", (project_id,)).fetchall()
        return {"document_count": len(rows), "evidence_ids": [r[0] for r in rows[:5]], "summary": f"Retrieved {len(rows)} stored project document(s)."}

    def retrieve_stored_entities() -> dict[str, Any]:
        rows = db.execute("SELECT id, element_type FROM v2_elements WHERE project_id=? AND revision_id=?", (project_id, revision_id)).fetchall()
        return {"element_count": len(rows), "evidence_ids": [r[0] for r in rows[:5]], "summary": f"Retrieved {len(rows)} stored engineering element(s)."}

    def extract_conditions_from_documents() -> dict[str, Any]:
        rows = db.execute("SELECT id, extracted_text FROM v2_documents WHERE project_id=?", (project_id,)).fetchall()
        extracted = []
        for doc_id, txt_json in rows:
            pages = json.loads(txt_json or "[]")
            for page_no, page_text in enumerate(pages, 1):
                for cond in extract_conditions_from_text(page_text, source_doc_id=doc_id, source_page=page_no):
                    extracted.append(cond)
        persisted = persist_extracted_conditions(db, project_id, revision_id, extracted)
        return {"extracted_count": len(extracted), "persisted_new": persisted, "evidence_ids": [c["source_document_id"] for c in extracted[:5]], "summary": f"Parsed {len(extracted)} condition(s) from documents ({persisted} newly persisted as unverified)."}

    def compare_drawing_revisions() -> dict[str, Any]:
        pre = _inspect_project_preconditions(db, project_id, revision_id)
        if not pre["ok"]:
            return {
                "from_revision_id": pre["baseline_id"],
                "to_revision_id": pre["target_id"],
                "comparison_status": pre["status"],
                "total_changes": None,
                "undeclared_count": None,
                "changes": [],
                "evidence_ids": [],
                "summary": pre["reason"],
            }
        out = compare_site_geometries(project_id, pre["baseline_id"], pre["target_id"], base_geom, curr_geom, curr_note)
        tc = out.get("total_changes")
        uc = out.get("undeclared_count")
        summary = (
            out.get("reason")
            if out.get("comparison_status") in ("setup_required", "incompatible_calibration", "invalid_geometry")
            else f"Compared {pre['baseline_id']} → {pre['target_id']} ({out.get('comparison_status')}): {tc} change(s), {uc} undeclared."
        )
        return {**out, "evidence_ids": [c["element_id"] for c in out["changes"][:5]], "summary": summary}

    def detect_undeclared_changes() -> dict[str, Any]:
        pre = _inspect_project_preconditions(db, project_id, revision_id)
        if not pre["ok"]:
            return {
                "comparison_status": pre["status"],
                "undeclared_count": None,
                "undeclared_elements": [],
                "evidence_ids": [],
                "summary": pre["reason"],
            }
        diff = compare_site_geometries(project_id, pre["baseline_id"], pre["target_id"], base_geom, curr_geom, curr_note)
        if diff.get("comparison_status") in ("setup_required", "incompatible_calibration", "invalid_geometry"):
            return {
                "comparison_status": diff["comparison_status"],
                "undeclared_count": None,
                "undeclared_elements": [],
                "evidence_ids": [],
                "summary": diff.get("reason") or "Unable to detect undeclared changes due to incomplete evidence.",
            }
        names = [c["element_name"] for c in diff["changes"] if not c["declared"]]
        return {
            "comparison_status": diff["comparison_status"],
            "undeclared_count": diff["undeclared_count"],
            "undeclared_elements": names,
            "evidence_ids": [c["element_id"] for c in diff["changes"] if not c["declared"]],
            "summary": f"Undeclared modification(s): {', '.join(names)}." if names else "No undeclared geometric changes detected.",
        }

    def evaluate_pedestrian_connectivity() -> dict[str, Any]:
        dom = evaluate_community_impact(curr_geom, base_geom)["domains"][0]
        return {**dom, "evidence_ids": dom["affected_element_ids"], "summary": f"Pedestrian connectivity: {dom['status']} — {dom['summary']}"}

    def evaluate_accessibility() -> dict[str, Any]:
        dom = evaluate_community_impact(curr_geom, base_geom)["domains"][1]
        return {**dom, "evidence_ids": dom["affected_element_ids"], "summary": f"Accessibility: {dom['status']} — {dom['summary']}"}

    def evaluate_utility_impacts() -> dict[str, Any]:
        dom = evaluate_community_impact(curr_geom, base_geom)["domains"][2]
        return {**dom, "evidence_ids": dom["affected_element_ids"], "summary": f"Public utilities: {dom['status']} — {dom['summary']}"}

    def evaluate_emergency_access() -> dict[str, Any]:
        dom = evaluate_community_impact(curr_geom, base_geom)["domains"][3]
        return {**dom, "evidence_ids": dom["affected_element_ids"], "summary": f"Emergency access: {dom['status']} — {dom['summary']}"}

    def trace_engineering_dependencies(element_id: str | None = None) -> dict[str, Any]:
        el = element_id or primary_dv_id
        refs = mg.documents_referencing(el)
        deps = mg.decisions_depending_on(el)
        sup = mg.superseded_documents()
        return {"element_id": el, "referencing_documents": len(refs), "dependent_decisions_and_conditions": len(deps), "superseded_documents": len(sup), "evidence_ids": [r["id"] for r in refs[:4]], "summary": f"Traced {el}: {len(refs)} doc(s), {len(deps)} dependent decision(s)/condition(s), {len(sup)} superseded doc(s)."}

    def inspect_reopening_history() -> dict[str, Any]:
        rows = db.execute("SELECT id, finding_key, verification_status, payload FROM v2_findings WHERE project_id=?", (project_id,)).fetchall()
        reopened = [{"finding_id": r[0], "finding_key": r[1], "status": r[2], "prior_count": len(json.loads(r[3] or "{}").get("prior_resolutions", []))} for r in rows if r[2] == "reopened" or json.loads(r[3] or "{}").get("prior_resolutions")]
        return {"reopened_findings": reopened, "evidence_ids": [r["finding_id"] for r in reopened], "summary": f"Found {len(reopened)} reopened finding(s) with preserved prior resolution history."}

    def review_latest_correspondence() -> dict[str, Any]:
        rows = db.execute("SELECT id, title, issuing_discipline, response_text, classification FROM v2_responses WHERE project_id=? ORDER BY created_at DESC LIMIT 5", (project_id,)).fetchall()
        return {"response_count": len(rows), "responses": [{"id": r[0], "title": r[1], "classification": r[4]} for r in rows], "evidence_ids": [r[0] for r in rows], "summary": f"Reviewed {len(rows)} latest authority/consultant response(s)."}

    def reassess_previous_decisions() -> dict[str, Any]:
        out = evaluate_conditions_for_revision(db, project_id, revision_id, curr_geom, persist=True)
        return {**out, "evidence_ids": [c["id"] for c in out["conditions"] if c["evidence_status"] != "supported_by_available_evidence"], "summary": f"Approval DNA: {out['reassessment_required_count']} require reassessment, {out['supported_count']} supported, {out['findings_reopened']} reopened."}

    def identify_missing_evidence() -> dict[str, Any]:
        imp = evaluate_community_impact(curr_geom, base_geom)
        missing_layers = sorted({m for d in imp["domains"] for m in d.get("missing_layers", [])})
        return {"missing_evidence": imp["missing_evidence"], "missing_layers": missing_layers, "evidence_ids": missing_layers, "summary": f"Identified {len(imp['missing_evidence'])} evidence gap(s) and {len(missing_layers)} missing geometry layer(s)."}

    def parse_design_request(request_text: str = "") -> dict[str, Any]:
        dv = curr_geom.get("driveway") or {}
        cur_x = float(dv.get("center_x_m", 9.0)) if isinstance(dv, dict) else 9.0
        cur_w = float(dv.get("width_m", 6.0)) if isinstance(dv, dict) else 6.0
        parsed = parse_nl_request(request_text, cur_x, cur_w)
        return {**parsed, "evidence_ids": [], "summary": f"Parsed request: target x={parsed['requested_center_x_m']} m, width={parsed['requested_width_m']} m, mode={parsed['mode']}."}

    def rank_design_alternatives(
        requested_center_x: float | None = None,
        requested_width_m: float | None = None,
        num_candidates: int = 3,
        parameter_sources: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        dv = curr_geom.get("driveway") or {}
        fallback_x = float(dv.get("center_x_m", 17.0)) if isinstance(dv, dict) else 17.0
        fallback_w = float(dv.get("width_m", 6.0)) if isinstance(dv, dict) else 6.0
        req_x = float(requested_center_x) if requested_center_x is not None else fallback_x
        req_w = float(requested_width_m) if requested_width_m is not None else fallback_w
        res = generate_alternatives(curr_geom, requested_center_x=req_x, width_m=req_w, baseline_geom=base_geom, max_candidates=num_candidates)
        return {
            "feasible_count": res["feasible_count"],
            "frontage_status": res.get("frontage_status"),
            "requested_parameters": {"requested_center_x_m": req_x, "requested_width_m": req_w, "num_candidates": num_candidates},
            "parameter_sources": parameter_sources or {"requested_center_x_m": "active_driveway" if requested_center_x is None else "parsed_request", "requested_width_m": "active_driveway" if requested_width_m is None else "parsed_request"},
            "effective_parameters": {"requested_center_x_m": res["requested_center_x_m"], "requested_width_m": res["requested_width_m"]},
            "alternatives": res["alternatives"],
            "top_candidates": [a["label"] for a in res["alternatives"]],
            "explanation": res.get("explanation"),
            "evidence_ids": [a["id"] for a in res["alternatives"]],
            "summary": (
                f"Evaluated alternatives (target x={req_x:.1f} m, width={req_w:.1f} m): "
                f"{res['feasible_count']} feasible (status: {res.get('frontage_status')}). "
                f"Top: {', '.join(a['label'] for a in res['alternatives']) or 'none'}."
            ),
        }

    def verify_candidate_feasibility(candidates: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        items = candidates or []
        results = []
        verified_count = 0
        for c in items:
            vr = verify_candidate_geometry_independently(curr_geom, c)
            if vr["verified_feasible"]:
                verified_count += 1
            results.append({"candidate_id": c.get("id"), "label": c.get("label"), **vr})
        return {
            "total_checked": len(items),
            "verified_feasible_count": verified_count,
            "verifications": results,
            "evidence_ids": [c.get("id") for c in items if c.get("id")],
            "summary": f"Independent verifier checked {len(items)} candidate(s): {verified_count} confirmed feasible.",
        }

    def create_coordination_task(finding_id: str | None, title: str, discipline: str, required_evidence: str, draft_request: str) -> dict[str, Any]:
        existing = db.execute("SELECT id FROM v2_tasks WHERE project_id=? AND finding_id IS ? AND title=?", (project_id, finding_id, title)).fetchone()
        if existing:
            return {"task_id": existing[0], "created": False, "evidence_ids": [existing[0]], "summary": f"Task already exists for {title}."}
        tid = f"TSK-{uuid.uuid4().hex[:8]}"
        ts = _now()
        db.execute(
            """INSERT INTO v2_tasks (id, project_id, finding_id, title, discipline, description, status, required_evidence, draft_request, assigned_role, linked_document_ids, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, 'awaiting_response', ?, ?, ?, '[]', ?, ?)""",
            (tid, project_id, finding_id, title, discipline, required_evidence, required_evidence, draft_request, f"{discipline} lead", ts, ts),
        )
        return {"task_id": tid, "created": True, "evidence_ids": [tid], "summary": f"Created coordination task {tid}."}

    def generate_impact_report() -> dict[str, Any]:
        imp = evaluate_community_impact(curr_geom, base_geom)
        idx = imp["transparent_comparison_index"]["value"]
        return {"revision_id": revision_id, "domain_statuses": {d["domain"]: d["status"] for d in imp["domains"]}, "disruption_index": idx, "evidence_ids": [], "summary": f"Impact report compiled (disruption index: {idx if idx is not None else 'unavailable — incomplete evidence'})."}

    return {
        "retrieve_project_documents": retrieve_project_documents,
        "retrieve_stored_entities": retrieve_stored_entities,
        "extract_conditions_from_documents": extract_conditions_from_documents,
        "compare_drawing_revisions": compare_drawing_revisions,
        "detect_undeclared_changes": detect_undeclared_changes,
        "evaluate_pedestrian_connectivity": evaluate_pedestrian_connectivity,
        "evaluate_accessibility": evaluate_accessibility,
        "evaluate_utility_impacts": evaluate_utility_impacts,
        "evaluate_emergency_access": evaluate_emergency_access,
        "trace_engineering_dependencies": trace_engineering_dependencies,
        "inspect_reopening_history": inspect_reopening_history,
        "review_latest_correspondence": review_latest_correspondence,
        "reassess_previous_decisions": reassess_previous_decisions,
        "identify_missing_evidence": identify_missing_evidence,
        "parse_design_request": parse_design_request,
        "rank_design_alternatives": rank_design_alternatives,
        "verify_candidate_feasibility": verify_candidate_feasibility,
        "create_coordination_task": create_coordination_task,
        "generate_impact_report": generate_impact_report,
    }


def run_investigation(
    db: sqlite3.Connection,
    project_id: str,
    revision_id: str,
    goal: str = "Investigate design changes, reassess Approval DNA conditions, evaluate societal impacts, and prepare coordination tasks.",
    toolbox_factory: Callable[[sqlite3.Connection, str, str], dict[str, Callable[..., dict[str, Any]]]] | None = None,
) -> dict[str, Any]:
    """Run an adaptive, observation-dependent multi-objective investigation."""
    t_start = time.perf_counter()
    started_at = _now()
    provider_info = get_provider_info()
    tools = (toolbox_factory or _build_toolbox)(db, project_id, revision_id)

    # Optional model-assisted planning (strictly allowlisted, user intent preserved, semantic coverage enforced!)
    requested_objectives = decompose_goal(goal)
    model_proposed_objectives: list[str] = []
    accepted_objectives: list[str] = []
    missing_required_capabilities: list[str] = []
    dynamically_added_investigations: list[str] = []
    model_plan_used = False
    inference_mode = "deterministic_fallback"
    provider_status = provider_info["status"]
    fallback_reason: str | None = None
    llm_initial_tools: list[str] = []

    if os.environ.get("PLOTLINE_ENABLE_MODEL_ASSIST") == "1" and provider_info["status"] != "not_configured":
        plan_res = plan_investigation_with_llm(goal, TOOL_NAMES)
        provider_status = plan_res.get("provider_status", provider_status)
        if plan_res.get("ok") and plan_res.get("model_plan_used"):
            model_proposed_objectives = list(plan_res["objectives"])
            llm_initial_tools = list(plan_res["selected_tools"])
            model_plan_used = True
            inference_mode = "live_llm"
        else:
            fallback_reason = plan_res.get("fallback_reason")

    # Preserve ALL user-requested objectives; merge any extra valid model-proposed objectives
    for o in requested_objectives + [m for m in model_proposed_objectives if m not in requested_objectives]:
        if o == "full_investigation":
            for sub in OBJECTIVE_REGISTRY["full_investigation"]["expands_to"]:
                if sub not in accepted_objectives:
                    accepted_objectives.append(sub)
        elif o in OBJECTIVE_REGISTRY and o not in accepted_objectives:
            accepted_objectives.append(o)
    if not accepted_objectives:
        accepted_objectives = list(OBJECTIVE_REGISTRY["full_investigation"]["expands_to"])
    objectives = list(accepted_objectives)

    queue: list[tuple[str, dict[str, Any], str, str]] = []  # (tool, args, req_evidence, reason)
    seen_calls: set[tuple[str, str]] = set()
    executed_tools: set[str] = set()

    def enqueue(tool_name: str, args: dict[str, Any], req_ev: str, reason: str) -> bool:
        sig = (tool_name, json.dumps(args, sort_keys=True, default=str))
        if any((q[0], json.dumps(q[1], sort_keys=True, default=str)) == sig for q in queue) or sig in seen_calls:
            return False
        queue.append((tool_name, args, req_ev, reason))
        return True

    def _enqueue_for_objective(obj: str, reason_prefix: str) -> list[str]:
        added: list[str] = []
        spec = OBJECTIVE_REGISTRY.get(obj, {})
        for req_t in spec.get("required_tools", []):
            if req_t == "parse_design_request":
                if enqueue(req_t, {"request_text": goal}, "Structured position/width", f"{reason_prefix}: {obj}"):
                    added.append(req_t)
            elif req_t == "rank_design_alternatives":
                # Handled dynamically by parse_design_request unless skipped
                continue
            else:
                if enqueue(req_t, {}, f"Evidence for {obj}", f"{reason_prefix}: {obj}"):
                    added.append(req_t)
        return added

    # Seed queue from validated LLM tools (if any), then enforce mandatory objective coverage!
    if llm_initial_tools:
        for tname in llm_initial_tools:
            if tname == "parse_design_request":
                enqueue(tname, {"request_text": goal}, "Structured position/width", "LLM-selected planning step")
            elif tname in ("rank_design_alternatives", "verify_candidate_feasibility"):
                # Will be enqueued with resolved arguments via prerequisite ordering
                continue
            else:
                enqueue(tname, {}, "Validated tool evidence", "LLM-selected planning step")
        proposed_set = set(llm_initial_tools)
        for obj in accepted_objectives:
            for req_t in OBJECTIVE_REGISTRY.get(obj, {}).get("required_tools", []):
                if req_t not in proposed_set and req_t not in missing_required_capabilities:
                    missing_required_capabilities.append(req_t)
            added = _enqueue_for_objective(obj, "Missing mandatory capability added for objective")
            dynamically_added_investigations.extend(added)
    else:
        if "full_investigation" in requested_objectives:
            enqueue("retrieve_project_documents", {}, "Connected document pack", "Baseline project context")
        for obj in accepted_objectives:
            _enqueue_for_objective(obj, "Requested objective")
        if "full_investigation" in requested_objectives:
            enqueue("reassess_previous_decisions", {}, "Approval DNA conditions", "Reassess affected conditions")
            enqueue("generate_impact_report", {}, "Consolidated impact summary", "Summarize societal impact")

    steps: list[dict[str, Any]] = []
    execution_ledger: list[dict[str, Any]] = []
    repeated_failures = 0
    saw_insufficient = False
    saw_no_feasible = False
    saw_invalid_request = False
    saw_mandatory_failure = False
    inv_state: dict[str, Any] = {
        "parsed_design_params": None,
        "candidate_results": [],
        "raw_candidates": [],
        "verification_results": [],
        "objective_outcomes": {obj: "pending" for obj in accepted_objectives},
        "missing_evidence": [],
    }
    stopping_reason = "goal_satisfied"
    findings_created = 0
    findings_reopened = 0
    tasks_created = 0

    while queue:
        if len(steps) >= MAX_STEPS:
            stopping_reason = "step_budget_exhausted"
            break
        if (time.perf_counter() - t_start) > MAX_DURATION_S:
            stopping_reason = "time_budget_exhausted"
            break

        tool_name, args, req_ev, reason_for_action = queue.pop(0)
        if tool_name not in tools:
            continue
        sig = (tool_name, json.dumps(args, sort_keys=True, default=str))
        if sig in seen_calls:
            stopping_reason = "duplicate_action_prevented"
            continue
        seen_calls.add(sig)

        assoc_objs = _objectives_for_tool(tool_name, accepted_objectives)
        is_mandatory = len(assoc_objs) > 0
        retry_history: list[str] = []
        retry_count = 0
        out: dict[str, Any] = {}
        exec_status = "succeeded"
        schema_valid = False
        schema_err: str | None = None
        obs_status = "applicable_observation"
        ev_sufficient = True
        satisfies_req = False
        failure_reason: str | None = None

        max_attempts = 1 + (MAX_TRANSIENT_RETRIES_PER_TOOL if is_mandatory else 0)
        for attempt in range(max_attempts):
            try:
                out = tools[tool_name](**args)
                exec_status = "succeeded"
                repeated_failures = 0
                break
            except Exception as exc:
                exec_status = "failed"
                failure_reason = f"{type(exc).__name__}: {exc}"
                if attempt + 1 < max_attempts and not isinstance(exc, ValueError):
                    retry_count += 1
                    retry_history.append(f"attempt_{attempt + 1}:{failure_reason}")
                    continue
                repeated_failures += 1
                break

        if exec_status == "succeeded":
            schema_valid, schema_err = _validate_tool_output(tool_name, out, project_id=project_id, revision_id=revision_id)
            if not schema_valid:
                obs_status = "malformed_output"
                ev_sufficient = False
                satisfies_req = False
                failure_reason = schema_err
                summary_text = f"Tool '{tool_name}' returned malformed output ({schema_err})."
                ev_ids = []
                if is_mandatory:
                    saw_mandatory_failure = True
            else:
                summary_text = out.get("summary") or f"Executed {tool_name}."
                ev_ids = out.get("evidence_ids", [])
                satisfies_req = True

                # --- INTER-TOOL DATA FLOW & OBSERVATION-DEPENDENT BRANCHING ---
                if tool_name == "parse_design_request":
                    v_status = out.get("validation_status", "valid")
                    inv_state["parsed_design_params"] = {
                        "requested_center_x_m": out.get("requested_center_x_m"),
                        "raw_requested_center_x": out.get("raw_requested_center_x"),
                        "requested_width_m": out.get("requested_width_m"),
                        "effective_width_m": out.get("effective_width_m"),
                        "raw_requested_width": out.get("raw_requested_width"),
                        "raw_requested_unit": out.get("raw_requested_unit"),
                        "normalised_requested_width_m": out.get("normalised_requested_width_m"),
                        "width_status": out.get("width_status"),
                        "center_explicit": out.get("center_explicit", False),
                        "width_explicit": out.get("width_explicit", False),
                        "num_candidates": out.get("num_candidates"),
                        "validation_status": v_status,
                        "validation_errors": out.get("validation_errors") or [],
                    }
                    if v_status != "valid":
                        obs_status = "invalid_request"
                        ev_sufficient = False
                        satisfies_req = False
                        saw_invalid_request = True
                        failure_reason = "; ".join(out.get("validation_errors") or ["Invalid design request parameters."])
                        summary_text = f"Invalid design request parameters: {failure_reason}"
                    else:
                        param_sources = {
                            "requested_center_x_m": "parsed_user_goal" if out.get("center_explicit") else "active_driveway",
                            "requested_width_m": "parsed_user_goal" if out.get("width_explicit") else "active_driveway",
                            "num_candidates": "parsed_user_goal",
                        }
                        enqueue(
                            "rank_design_alternatives",
                            {
                                "requested_center_x": out.get("requested_center_x_m"),
                                "requested_width_m": out.get("requested_width_m"),
                                "num_candidates": out.get("num_candidates") or 3,
                                "parameter_sources": param_sources,
                            },
                            "Frontage geometry & hard constraints",
                            "Pass parsed goal parameters into alternative ranking",
                        )

                elif tool_name == "rank_design_alternatives":
                    alts = out.get("alternatives") or []
                    inv_state["candidate_results"] = [a.get("label") for a in alts]
                    fst = out.get("frontage_status")
                    if fst in ("missing", "invalid_geometry", "provisional_incomplete_evidence", "manual_frontage_selection_required"):
                        obs_status = "blocked_missing_evidence"
                        ev_sufficient = False
                        satisfies_req = False
                        saw_insufficient = True
                        inv_state["missing_evidence"].append(out.get("explanation") or f"Frontage status: {fst}")
                        enqueue("identify_missing_evidence", {}, "Missing site/constraint layers", f"Alternative ranking blocked ({fst})")
                    elif out.get("feasible_count", 0) == 0:
                        obs_status = "infeasible"
                        saw_no_feasible = True
                    else:
                        enqueue("verify_candidate_feasibility", {"candidates": alts}, "Independent polygon containment & corridor checks", "Verify ranked candidate footprints independently")

                elif tool_name == "verify_candidate_feasibility":
                    inv_state["verification_results"] = out.get("verifications") or []
                    if out.get("verified_feasible_count", 0) <= 0:
                        obs_status = "infeasible"
                        saw_no_feasible = True

                elif tool_name in ("compare_drawing_revisions", "detect_undeclared_changes"):
                    cst = out.get("comparison_status")
                    if cst in ("setup_required", "incompatible_calibration", "invalid_geometry"):
                        obs_status = "blocked_missing_evidence"
                        ev_sufficient = False
                        satisfies_req = False
                        saw_insufficient = True
                        inv_state["missing_evidence"].append(out.get("summary") or f"Comparison status: {cst}")
                    elif tool_name == "detect_undeclared_changes" and (out.get("undeclared_count") or 0) > 0:
                        enqueue("reassess_previous_decisions", {}, "Affected Approval DNA conditions", "Undeclared change observed — trigger reassessment")

                elif tool_name == "evaluate_pedestrian_connectivity":
                    st = out.get("status")
                    if st in ("insufficient_evidence", "partially_assessed", "invalid_geometry", "manual_review_required"):
                        obs_status = "blocked_missing_evidence"
                        ev_sufficient = False
                        satisfies_req = False
                        saw_insufficient = True
                        inv_state["missing_evidence"].append(out.get("summary") or f"Pedestrian connectivity status: {st}")
                        enqueue("identify_missing_evidence", {}, "Missing pedestrian network layers", "Pedestrian connectivity evidence incomplete")

                elif tool_name == "evaluate_utility_impacts":
                    st = out.get("status")
                    if st in ("potential_impact_review_required", "confirmed_geometric_inconsistency"):
                        enqueue("trace_engineering_dependencies", {}, "Utility decision & drawing links", "Utility overlap observed — trace dependencies")
                        enqueue("identify_missing_evidence", {}, "Subsurface invert depth records", "Utility overlap observed — check missing depth evidence")
                    elif st in ("insufficient_evidence", "partially_assessed", "invalid_geometry", "manual_review_required"):
                        obs_status = "blocked_missing_evidence"
                        ev_sufficient = False
                        satisfies_req = False
                        saw_insufficient = True
                        enqueue("identify_missing_evidence", {}, "Missing utility layers", "Utility evidence incomplete")

                elif tool_name == "evaluate_accessibility":
                    st = out.get("status")
                    if st in ("confirmed_geometric_inconsistency", "potential_impact_review_required"):
                        enqueue("reassess_previous_decisions", {}, "Accessibility Approval DNA conditions", "Accessibility disruption observed — reassess conditions")
                    elif st in ("insufficient_evidence", "partially_assessed", "invalid_geometry", "manual_review_required"):
                        obs_status = "blocked_missing_evidence"
                        ev_sufficient = False
                        satisfies_req = False
                        saw_insufficient = True
                        inv_state["missing_evidence"].append(out.get("summary") or f"Accessibility status: {st}")

                elif tool_name == "evaluate_emergency_access":
                    st = out.get("status")
                    if st in ("insufficient_evidence", "partially_assessed", "invalid_geometry", "manual_review_required"):
                        obs_status = "blocked_missing_evidence"
                        ev_sufficient = False
                        satisfies_req = False
                        saw_insufficient = True

                elif tool_name == "reassess_previous_decisions":
                    findings_created += int(out.get("findings_created", 0))
                    findings_reopened += int(out.get("findings_reopened", 0))
                    if out.get("insufficient_evidence_count", 0) > 0:
                        saw_insufficient = True

                executed_tools.add(tool_name)
        else:
            obs_status = "tool_error"
            ev_sufficient = False
            satisfies_req = False
            summary_text = f"Tool failed: {failure_reason}"
            ev_ids = []
            if is_mandatory:
                saw_mandatory_failure = True
            if repeated_failures >= MAX_REPEATED_FAILURES:
                stopping_reason = "tool_failure"

        ledger_entry = {
            "tool": tool_name,
            "associated_objectives": assoc_objs,
            "mandatory": is_mandatory,
            "prerequisites_met": True,
            "execution_status": exec_status,
            "schema_valid": schema_valid,
            "observation_status": obs_status,
            "evidence_sufficient": ev_sufficient,
            "failure_reason": failure_reason,
            "retry_count": retry_count,
            "retry_history": retry_history,
            "evidence_ids": ev_ids,
            "satisfies_requirement": satisfies_req,
            "feasible_count": out.get("feasible_count") if isinstance(out, dict) and tool_name == "rank_design_alternatives" else None,
        }
        execution_ledger.append(ledger_entry)

        # Keep serialized validated_arguments compact and JSON-safe
        logged_args = (
            {"candidate_count": len(args.get("candidates") or []), "candidate_ids": [c.get("id") for c in (args.get("candidates") or [])]}
            if tool_name == "verify_candidate_feasibility"
            else args
        )
        logged_obs = out if tool_name == "parse_design_request" and isinstance(out, dict) else {}
        next_action = queue[0][0] if queue else "synthesize_conclusion"
        steps.append({
            "step": len(steps) + 1,
            "goal": goal,
            "parsed_objectives": objectives,
            "required_evidence": req_ev,
            "selected_tool": tool_name,
            "tool": tool_name,
            "validated_arguments": logged_args,
            "observation": logged_obs,
            "observable_action": f"Invoke {tool_name} to inspect {req_ev.lower()}.",
            "reason_for_next_action": reason_for_action,
            "expected_output_type": "structured_engineering_dict",
            "execution_status": exec_status,
            "observation_status": obs_status,
            "evidence_ids": ev_ids,
            "remaining_objectives": [q[0] for q in queue],
            "summary": summary_text,
            "next_action": next_action,
            "timestamp": _now(),
        })
        if stopping_reason == "tool_failure":
            break

    # Central objective completion evaluation (ALL mandatory tools must satisfy contracts!)
    _recompute_objective_outcomes(accepted_objectives, execution_ledger, inv_state)
    completed_objectives = [o for o, st in inv_state["objective_outcomes"].items() if st == "satisfied"]
    unresolved_objectives = {o: st for o, st in inv_state["objective_outcomes"].items() if st != "satisfied"}

    if stopping_reason == "goal_satisfied":
        if saw_invalid_request or any(st == "invalid_request" for st in unresolved_objectives.values()):
            stopping_reason = "invalid_request_parameters"
        elif saw_mandatory_failure or any(st == "failed" for st in unresolved_objectives.values()):
            stopping_reason = "tool_failure"
        elif saw_insufficient or any(st in ("blocked_missing_evidence", "blocked_invalid_geometry") for st in unresolved_objectives.values()):
            stopping_reason = "insufficient_evidence"
        elif saw_no_feasible or any(st == "infeasible" for st in unresolved_objectives.values()):
            stopping_reason = "no_feasible_alternative"
        elif unresolved_objectives:
            stopping_reason = "partially_satisfied"

    if stopping_reason == "invalid_request_parameters":
        run_status = "failed"
    elif stopping_reason == "tool_failure":
        run_status = "partially_completed" if completed_objectives else "failed"
    elif stopping_reason == "insufficient_evidence":
        run_status = "awaiting_evidence"
    elif stopping_reason in ("partially_satisfied", "step_budget_exhausted", "time_budget_exhausted"):
        run_status = "partially_completed"
    else:
        run_status = "completed"

    # Idempotent coordination task creation for relevant open/reopened findings
    if any(o in objectives for o in ("full_investigation", "comparison", "utility", "accessibility")):
        open_rows = db.execute(
            "SELECT id, payload FROM v2_findings WHERE project_id=? AND verification_status IN ('reassessment_required', 'reopened', 'awaiting_corrected_document')",
            (project_id,),
        ).fetchall()
        for fid, payload_raw in open_rows[:3]:
            fdata = json.loads(payload_raw)
            disc = fdata.get("discipline", "")
            if "full_investigation" not in requested_objectives and "comparison" not in objectives:
                allow = ("utility" in objectives and "util" in disc) or ("accessibility" in objectives and disc == "accessibility")
                if not allow:
                    continue
            draft_res = draft_clarification_message(fdata, fdata.get("recommended_action", ""))
            t_out = tools["create_coordination_task"](
                finding_id=fid,
                title=f"Coordinate {fdata.get('condition_id') or fdata.get('element_affected')}",
                discipline=disc or "coordination",
                required_evidence=fdata.get("recommended_action", ""),
                draft_request=draft_res["draft"],
            )
            if t_out.get("created"):
                tasks_created += 1

    run_id = f"RUN-{uuid.uuid4().hex[:8]}"
    completed_at = _now()
    summary = (
        f"Objectives {objectives} ({len(completed_objectives)}/{len(objectives)} satisfied) for {revision_id or 'uninitialized project'}: "
        f"{len(steps)} step(s), {findings_reopened} reopened, {tasks_created} new task(s). Stop: {stopping_reason}."
    )
    payload = {
        "id": run_id,
        "project_id": project_id,
        "goal": goal,
        "intent": "+".join(objectives),
        "parsed_objectives": objectives,
        "requested_objectives": requested_objectives,
        "model_proposed_objectives": model_proposed_objectives,
        "accepted_objectives": accepted_objectives,
        "missing_required_capabilities": missing_required_capabilities,
        "dynamically_added_investigations": dynamically_added_investigations,
        "objective_outcomes": inv_state["objective_outcomes"],
        "completed_objectives": completed_objectives,
        "unresolved_objectives": unresolved_objectives,
        "execution_ledger": execution_ledger,
        "revision_id": revision_id,
        "status": run_status,
        "stopping_reason": stopping_reason,
        "inference_mode": inference_mode,
        "model_plan_used": model_plan_used,
        "fallback_reason": fallback_reason,
        "provider": provider_info["provider"],
        "provider_status": provider_status,
        "steps": steps,
        "summary": summary,
        "findings_created": findings_created,
        "findings_reopened": findings_reopened,
        "tasks_created": tasks_created,
        "investigation_state": inv_state,
        "available_tools": TOOL_NAMES,
        "started_at": started_at,
        "completed_at": completed_at,
    }
    db.execute(
        """INSERT INTO v2_agent_runs (id, project_id, goal, revision_id, status, inference_mode, provider, payload, started_at, completed_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (run_id, project_id, goal, revision_id, run_status, inference_mode, provider_info["provider"], json.dumps(payload), started_at, completed_at),
    )
    db.execute(
        """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
           VALUES (?, ?, 'agent_investigation', 'plotline_agent', ?, ?, ?)""",
        (uuid.uuid4().hex, project_id, summary, json.dumps({"run_id": run_id, "objectives": objectives, "revision_id": revision_id}), completed_at),
    )
    return payload
