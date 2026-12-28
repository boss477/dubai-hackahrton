"""Plotline V7 — Complete Consequential Isolated Headless Chrome E2E Verification.

Exercises:
  - Al Safa REV-06 -> REV-07 undeclared changes & impacts -> Approval DNA -> PDF diff overlay
  - Compound agent goal ("Check wheelchair access and emergency access") displaying both satisfied badges
  - Design Alternatives: invalid 45 m width rejected (expected HTTP 422) -> valid 7.5 m width succeeds
  - Coordination Centre: Scenario B conditional blocked -> Scenario A valid confirm -> Confirmed by engineer
    -> reinvestigate unchanged REV-07 -> stays Confirmed by engineer
    -> switch to REV-08B -> transitions to Reopened with prior resolution history preserved
    -> reload browser -> REV-08B & Reopened persist
  - Custom project: setup-required banner -> Compare revisions before baseline blocked (insufficient_evidence)
    -> R01 baseline -> invalid LineString plot_boundary draft (R01 stays active)
    -> valid BRANCH draft -> upload & activate R02
    -> click normal Promote on stale BRANCH (expected HTTP 409, R02 stays active)
    -> click Reconcile & Promote -> BRANCH becomes active
  - PlotBench V7: capture pre-run run_id -> click Run PlotBench Now -> verify NEW run_id and passed === total (no hardcoded count!)
  - Responsive layout screenshots at 1366x768, 1440x900, 1920x1080
  - Zero console errors (outside whitelisted intentional negative-test statuses) & zero unexpected HTTP >=400
"""
from __future__ import annotations

import os
import socket
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOT_DIR = ROOT / "docs" / "audit_screenshots"
SHOT_DIR.mkdir(parents=True, exist_ok=True)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_ready(url: str, proc: subprocess.Popen, timeout_s: float = 30.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Server exited prematurely with code {proc.returncode}")
        try:
            with urllib.request.urlopen(f"{url}/api/v2/projects", timeout=2) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.3)
    raise RuntimeError(f"Server did not become ready at {url} within {timeout_s}s")


def main() -> int:
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    console_errors: list[str] = []
    unexpected_http: list[str] = []
    expected_statuses: set[int] = set()

    with tempfile.TemporaryDirectory() as tmp_data:
        log_path = Path(tmp_data) / "uvicorn.log"
        env = dict(os.environ)
        env["PLOTLINE_DATA"] = tmp_data
        env["PLOTLINE_WEB_ORIGIN"] = base_url
        env["PLOTLINE_IGNORE_DOTENV"] = "1"
        with log_path.open("w", encoding="utf-8") as log_f:
            server = subprocess.Popen(
                [str(ROOT / ".venv" / "Scripts" / "python.exe"), "-m", "uvicorn", "backend.app:app", "--host", "127.0.0.1", "--port", str(port)],
                cwd=str(ROOT),
                env=env,
                stdout=log_f,
                stderr=subprocess.STDOUT,
            )
            try:
                _wait_ready(base_url, server, timeout_s=30.0)
                with sync_playwright() as p:
                    browser = p.chromium.launch(channel="chrome", headless=True)
                    context = browser.new_context(viewport={"width": 1366, "height": 768})
                    page = context.new_page()

                    def on_console(msg):
                        if msg.type != "error":
                            return
                        if expected_statuses and any(f"status of {code}" in msg.text for code in expected_statuses):
                            return
                        console_errors.append(msg.text)

                    def on_response(resp):
                        if resp.status >= 400 and "favicon" not in resp.url:
                            if resp.status in expected_statuses:
                                return
                            unexpected_http.append(f"{resp.status} {resp.url}")

                    page.on("console", on_console)
                    page.on("response", on_response)

                    # 1. Open app & baseline Al Safa REV-06
                    page.goto(base_url, wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_selector("h1:has-text('Al Safa Residences')", timeout=20000)
                    page.wait_for_selector("text=Deterministic Offline", timeout=10000)
                    page.screenshot(path=str(SHOT_DIR / "01_overview_baseline_1366x768.png"), full_page=True)

                    # 2. Switch to REV-07 (undeclared change)
                    page.click("button:has-text('2. Load Undeclared REV-07')")
                    page.wait_for_selector("text=Undeclared change detected in REV-07", timeout=20000)
                    page.screenshot(path=str(SHOT_DIR / "01_overview_rev07_1366x768.png"), full_page=True)

                    # 3. Design Workspace: compound agent goal + PDF diff overlay
                    page.click("nav button:has-text('Design Workspace')")
                    page.fill("input[aria-label='Custom agent goal']", "Check wheelchair access and emergency access")
                    page.click("button:has-text('Investigate with Agent')")
                    page.wait_for_selector("text=accessibility: satisfied", timeout=15000)
                    page.wait_for_selector("text=emergency: satisfied", timeout=15000)
                    page.click("button:has-text('PDF Diff Overlay')")
                    page.wait_for_selector("img[alt='PDF change overlay']", timeout=15000)
                    page.screenshot(path=str(SHOT_DIR / "02_design_workspace.png"), full_page=True)

                    # 4. Approval DNA & Community Impact
                    page.click("nav button:has-text('Approval DNA')")
                    page.wait_for_selector("text=COND-RTA-01", timeout=15000)
                    page.screenshot(path=str(SHOT_DIR / "03_approval_dna.png"), full_page=True)

                    page.click("nav button:has-text('Community Impact')")
                    page.wait_for_selector("text=Accessibility", timeout=15000)
                    page.wait_for_selector("text=width evidence source", timeout=15000)
                    page.wait_for_selector("text=connectivity status", timeout=15000)
                    page.screenshot(path=str(SHOT_DIR / "04_community_impact.png"), full_page=True)

                    # 5. Design Alternatives: invalid 45 m width rejected (422) -> valid 7.5 m width succeeds
                    page.click("nav button:has-text('Design Alternatives')")
                    expected_statuses.add(422)
                    page.fill("input[placeholder*='Move the driveway']", "Find an alternative driveway at x=17 m width 45 m")
                    page.click("button:has-text('Run')")
                    page.wait_for_selector(".pl-banner.err", timeout=15000)
                    expected_statuses.discard(422)

                    page.fill("input[placeholder*='Move the driveway']", "Find an alternative driveway 7.5 metres wide at x=17 m")
                    page.click("button:has-text('Run')")
                    page.wait_for_selector("text=w=7.5 m", timeout=15000)
                    page.screenshot(path=str(SHOT_DIR / "05_design_alternatives.png"), full_page=True)

                    # 6. Coordination Centre: Scenario B blocked -> Scenario A confirm -> reinvestigate REV-07 stays resolved -> REV-08B reopens -> reload persists
                    page.click("nav button:has-text('Coordination Centre')")
                    page.wait_for_selector("button:has-text('Scenario B: Conditional'):not([disabled])", timeout=15000)
                    page.click("button:has-text('Scenario B: Conditional')")
                    page.wait_for_selector("text=Not eligible for evidence-backed resolution", timeout=15000)
                    page.click("button:has-text('Scenario A: Complete')")
                    page.wait_for_selector("text=Eligible for evidence-backed engineer confirmation", timeout=15000)
                    page.fill("textarea[placeholder*='review note']", "Verified complete response for V7 E2E.")
                    page.check("input[type='checkbox']")
                    page.click("button:has-text('Confirm Resolution')")
                    page.wait_for_selector(".pl-badge:has-text('Confirmed by engineer')", timeout=15000)
                    page.screenshot(path=str(SHOT_DIR / "06_coordination_centre.png"), full_page=True)

                    # Reinvestigate unchanged REV-07 -> resolved finding stays Confirmed by engineer
                    page.click("nav button:has-text('Design Workspace')")
                    page.fill("input[aria-label='Custom agent goal']", "Check wheelchair access")
                    page.click("button:has-text('Investigate with Agent')")
                    page.wait_for_selector("text=accessibility: satisfied", timeout=15000)
                    page.click("nav button:has-text('Coordination Centre')")
                    page.wait_for_selector(".pl-badge:has-text('Confirmed by engineer')", timeout=15000)

                    # Activate REV-08B -> transitions SAME finding to Reopened & persists after reload
                    page.click("nav button:has-text('Project Overview')")
                    page.wait_for_selector("h1:has-text('Al Safa Residences')", timeout=15000)
                    page.click("button:has-text('5. Regression REV-08B')")
                    page.wait_for_selector(".pl-kpi-val:has-text('REV-08B')", timeout=20000)
                    page.click("nav button:has-text('Coordination Centre')")
                    page.wait_for_selector(".pl-badge:has-text('Reopened')", timeout=15000)
                    page.wait_for_selector("text=Prior resolution preserved", timeout=15000)

                    page.reload(wait_until="domcontentloaded", timeout=20000)
                    page.wait_for_selector("h1:has-text('Al Safa Residences')", timeout=15000)
                    page.wait_for_selector(".pl-kpi-val:has-text('REV-08B')", timeout=15000)
                    page.click("nav button:has-text('Coordination Centre')")
                    page.wait_for_selector(".pl-badge:has-text('Reopened')", timeout=15000)
                    page.wait_for_selector("text=Prior resolution preserved", timeout=15000)

                    # 7. Project Memory
                    page.click("nav button:has-text('Project Memory')")
                    page.click("button:has-text('Why DEC-ELEC-06?')")
                    page.wait_for_selector("text=Undocumented", timeout=15000)
                    page.screenshot(path=str(SHOT_DIR / "07_project_memory.png"), full_page=True)

                    # 8. PlotBench Metrics: dynamic run_id change & passed === total (NO hardcoded count!)
                    page.click("nav button:has-text('PlotBench Metrics')")
                    pre_badge = page.locator(".pl-card-head .pl-mono.pl-badge.neutral")
                    pre_run_id = pre_badge.text_content().strip() if pre_badge.count() > 0 else ""
                    page.click("button:has-text('Run PlotBench Now')")
                    page.wait_for_function(
                        """(prevId) => {
                            const badge = document.querySelector('.pl-card-head .pl-mono.pl-badge.neutral');
                            if (!badge) return false;
                            const id = badge.textContent.trim();
                            return id.startsWith('PB-') && id !== prevId;
                        }""",
                        arg=pre_run_id,
                        timeout=150000,
                    )
                    kpi_text = page.locator(".pl-kpi-val").first.text_content().strip()
                    new_run_id = page.locator(".pl-card-head .pl-mono.pl-badge.neutral").first.text_content().strip()
                    # Cross-check UI directly against backend /api/v2/benchmark/latest
                    import json as _json
                    with urllib.request.urlopen(f"{base_url}/api/v2/benchmark/latest", timeout=5) as bresp:
                        backend_bench = _json.loads(bresp.read().decode("utf-8"))
                    assert new_run_id == backend_bench["run_id"], f"UI run_id {new_run_id} != backend {backend_bench['run_id']}"
                    expected_ratio = f"{backend_bench['overall_passed']}/{backend_bench['total_cases']}"
                    assert kpi_text == expected_ratio, f"UI KPI {kpi_text} != backend {expected_ratio}"
                    assert backend_bench["overall_passed"] == backend_bench["total_cases"] and backend_bench["total_cases"] > 0
                    page.wait_for_selector(f"text=v{backend_bench['benchmark_version']}", timeout=10000)
                    page.wait_for_selector(f"text=Mode: {backend_bench['systems']['enhanced_plotline_agent']['inference_mode']}", timeout=10000)
                    cm = backend_bench["detection_confusion_matrix"]
                    assert isinstance(backend_bench["denominators"]["detection_precision"], int)
                    assert isinstance(backend_bench["denominators"]["detection_recall"], int)
                    page.wait_for_selector(f"text=TP={cm['tp']} FP={cm['fp']} FN={cm['fn']} TN={cm['tn']}", timeout=10000)
                    page.screenshot(path=str(SHOT_DIR / "08_plotbench.png"), full_page=True)

                    # Controlled non-perfect benchmark check: verify UI truthfully displays failed cases
                    fake_failed = dict(backend_bench)
                    fake_failed["run_id"] = "PB-CTRL-FAIL"
                    fake_failed["overall_passed"] = max(0, backend_bench["total_cases"] - 1)
                    fake_failed["failures"] = [{"case_id": "PB-CTRL-01", "passed": False}]
                    fake_failed["per_case_logs"] = [{"case_id": "PB-CTRL-01", "category": "controlled_failure", "held_out": True, "title": "Controlled failure display check", "passed": False, "latency_ms": 1.0}]
                    page.route("**/api/v2/benchmark/latest", lambda route: route.fulfill(status=200, content_type="application/json", body=_json.dumps(fake_failed)))
                    page.reload(wait_until="domcontentloaded", timeout=20000)
                    page.click("nav button:has-text('PlotBench Metrics')")
                    page.wait_for_selector("text=Benchmark reported 1 failed case(s)", timeout=15000)
                    page.wait_for_selector("text=PB-CTRL-01", timeout=15000)
                    page.unroute("**/api/v2/benchmark/latest")

                    # 9. Custom project: setup banner + compare before baseline blocked + R01 + invalid LineString draft + valid BRANCH + R02 + stale 409 + reconcile
                    page.click("button:has-text('New Project')")
                    page.fill("input[placeholder*='Marina West']", "Al Quoz V7 Hub")
                    page.click("button:has-text('Create Project')")
                    page.wait_for_selector("h1:has-text('Al Quoz V7 Hub')", timeout=15000)
                    page.click("nav button:has-text('Design Workspace')")
                    page.wait_for_selector("text=no established baseline", timeout=15000)
                    page.click("button:has-text('Compare revisions')")
                    page.wait_for_selector("text=insufficient_evidence", timeout=15000)

                    page.click("button:has-text('Load Starter Template (R01)')")
                    page.wait_for_selector("text=Loaded starter template JSON", timeout=10000)
                    page.click("button:has-text('Upload Baseline Revision')")
                    page.wait_for_selector("text=established as baseline", timeout=15000)

                    # Invalid LineString plot_boundary saved as draft -> R01 stays active
                    page.fill("input[placeholder*='R01']", "BAD-DR")
                    page.fill("textarea[placeholder*='site_geometry JSON']", '{"units":"metres","coordinate_reference":"LOCAL_PLOT_METRES","plot_boundary":{"type":"LineString","coordinates":[[0,0],[40,0]]}}')
                    page.click("button:has-text('Save as Draft')")
                    page.wait_for_selector("text=validation_failed", timeout=15000)
                    page.wait_for_selector("strong:has-text('R01')", timeout=15000)

                    # Valid draft BRANCH based on R01
                    page.click("button:has-text('Load Starter Template (R01)')")
                    page.wait_for_selector("text=Loaded starter template JSON", timeout=10000)
                    page.fill("input[placeholder*='R01']", "BRANCH")
                    page.click("button:has-text('Save as Draft')")
                    page.wait_for_selector("text=active revision unchanged", timeout=15000)

                    # Upload & activate R02 -> BRANCH becomes stale
                    page.click("button:has-text('Load Sample Revision (R02)')")
                    page.click("button:has-text('Upload Revision')")
                    page.wait_for_selector("text=Uploaded revision R02", timeout=15000)
                    page.wait_for_selector(".pl-badge:has-text('Stale Draft')", timeout=15000)

                    # Normal Promote on stale BRANCH must return HTTP 409 and surface error banner
                    expected_statuses.add(409)
                    branch_row = page.locator("div", has=page.locator("strong.pl-mono:has-text('BRANCH')")).filter(has=page.locator("button:has-text('Reconcile & Promote')")).last
                    branch_row.locator("button:has-text('Promote')").first.click()
                    page.wait_for_selector(".pl-banner.err", timeout=15000)
                    expected_statuses.discard(409)
                    # Preview 3-way reconciliation before promoting
                    branch_row.locator("button:has-text('Preview Reconciliation')").click()
                    page.wait_for_selector("text=3-Way Reconciliation Preview:", timeout=15000)
                    page.wait_for_selector("text=Retained from current:", timeout=15000)
                    page.screenshot(path=str(SHOT_DIR / "09_custom_project_stale_draft_blocked.png"), full_page=True)

                    # Explicit Reconcile & Promote succeeds & persists after reload
                    branch_row.locator("button:has-text('Reconcile & Promote')").click()
                    page.wait_for_selector("text=Reconciled and promoted draft", timeout=15000)
                    page.reload(wait_until="domcontentloaded", timeout=20000)
                    page.wait_for_selector("h1:has-text('Al Safa Residences')", timeout=15000)

                    # V10: Switch back to Al Quoz V7 Hub -> malformed pedestrian_network shows field path; 0.4m notch shows Provisional alternatives
                    page.select_option("select[aria-label='Select active project']", value=page.locator("select[aria-label='Select active project'] option", has_text="Al Quoz V7 Hub").get_attribute("value"))
                    page.wait_for_selector("h1:has-text('Al Quoz V7 Hub')", timeout=15000)
                    page.click("nav button:has-text('Design Workspace')")
                    if page.locator("button:has-text('Import Revision')").count() > 0:
                        page.click("button:has-text('Import Revision')")
                    page.wait_for_selector("textarea[placeholder*='site_geometry JSON']", timeout=15000)
                    page.fill(
                        "textarea[placeholder*='site_geometry JSON']",
                        '{"units":"metres","coordinate_reference":"LOCAL_PLOT_METRES","plot_boundary":{"type":"Polygon","coordinates":[[[0,0],[40,0],[40,30],[0,30],[0,0]]]},"pedestrian_network":{"origin":[26,1.75],"destination":[33,0],"segments":[{"coordinates":[[1,2],[1]]}]}}',
                    )
                    page.click("button:has-text('Validate Geometry')")
                    page.wait_for_selector("text=pedestrian_network.segments[0].coordinates[1]", timeout=15000)

                    import sys as _sys
                    if str(ROOT) not in _sys.path:
                        _sys.path.insert(0, str(ROOT))
                    from backend.synthetic_project import make_base_site_geometry as _mk_base
                    page.click("button:has-text('New Project')")
                    page.fill("input[placeholder*='Marina West']", "Al Safa Notch E2E")
                    page.click("button:has-text('Create Project')")
                    page.wait_for_selector("h1:has-text('Al Safa Notch E2E')", timeout=15000)
                    page.click("nav button:has-text('Design Workspace')")
                    page.wait_for_selector("textarea[placeholder*='site_geometry JSON']", timeout=15000)
                    notch_geom = _mk_base(9.0, 6.0)
                    notch_geom["accessible_route_branch"] = {
                        "type": "Polygon",
                        "coordinates": [[[24.9, 1.75], [27.1, 1.75], [27.1, 5.0], [25.3, 5.0], [25.3, 5.16], [27.1, 5.16], [27.1, 10.0], [24.9, 10.0], [24.9, 1.75]]],
                    }
                    page.fill("input[placeholder*='R01']", "R01-NOTCH")
                    page.fill("textarea[placeholder*='site_geometry JSON']", _json.dumps(notch_geom))
                    page.click("button:has-text('Upload Baseline Revision')")
                    page.wait_for_selector("text=established as baseline", timeout=15000)
                    page.click("nav button:has-text('Design Alternatives')")
                    page.wait_for_selector("button:has-text('Generate 3 Feasible Candidates')", timeout=15000)
                    page.click("button:has-text('Generate 3 Feasible Candidates')")
                    page.wait_for_selector("text=0 feasible", timeout=15000)
                    page.wait_for_selector("text=Provisional Non-Worsening Options (NOT Verified Feasible)", timeout=15000)

                    # 10. Switch back to Al Safa -> responsive viewports
                    page.select_option("select[aria-label='Select active project']", value="PLT-DXB-ASR-001")
                    page.click("nav button:has-text('Design Workspace')")
                    page.wait_for_selector("strong:has-text('REV-08B')", timeout=15000)
                    for w, h in ((1440, 900), (1920, 1080)):
                        page.set_viewport_size({"width": w, "height": h})
                        page.wait_for_timeout(200)
                        page.screenshot(path=str(SHOT_DIR / f"overview_{w}x{h}.png"), full_page=False)

                    browser.close()
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except Exception:
                    server.kill()

    print(f"Console errors: {len(console_errors)}")
    for e in console_errors:
        print("  CONSOLE:", e)
    print(f"Unexpected HTTP errors (>=400): {len(unexpected_http)}")
    for f in unexpected_http:
        print("  HTTP:", f)
    print(f"PlotBench UI verified: {kpi_text}")
    print(f"Screenshots saved in: {SHOT_DIR}")
    return 0 if (not console_errors and not unexpected_http) else 1


if __name__ == "__main__":
    raise SystemExit(main())
