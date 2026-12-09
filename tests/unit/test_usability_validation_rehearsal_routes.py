"""
Regression tests for app/api/routes_usability.py, routes_validation.py, and routes_rehearsal.py:
- get_verbal_communication_card loads real case trajectory (404 on missing/unknown candidate, 400 on bad C-arm)
- get_usability_overview returns NO_DATA/None when no session files exist (no fake 28.4 / 88.5 / CERTIFIED)
- load_usability_scenario enforces _PLANNING_SEMAPHORE (429 when busy)
- routes_validation flags is_synthetic_benchmark without hardcoded 0.952 / 96.8 fallbacks
- routes_rehearsal returns 404 on invalid candidate_id and 400 on unknown carm_model
"""

import json
import shutil
from fastapi.testclient import TestClient

from app.api.main import app, _PLANNING_SEMAPHORE
from app.api.case_store import CASES_DIR, save_case_meta


client = TestClient(app)


def test_usability_verbal_card_real_trajectory_and_overview_no_fakes(tmp_path, monkeypatch):
    case_id = "USAB_REAL_TRAJ_01"
    case_dir = CASES_DIR / case_id
    try:
        (case_dir / "artifacts").mkdir(parents=True, exist_ok=True)
        save_case_meta(case_id, {
            "case_id": case_id,
            "is_demo": False,
            "state": "PLAN_GENERATED",
            "owner_doctor_id": "DOC_ELENA_CHEN",
            "target_side": "right",
            "active_candidate_id": "CAND_U_01",
        })
        (case_dir / "artifacts" / "candidates.json").write_text(
            json.dumps([{
                "candidate_id": "CAND_U_01",
                "entry_point_lps": [110.0, -150.0, -10.0],
                "target_point_lps": [40.0, -20.0, -25.0],
                "target_calyx": "UPPER_POSTERIOR",
            }]),
            encoding="utf-8",
        )

        # Verbal card uses real trajectory calyx & angles
        res_card = client.get(f"/api/usability/cases/{case_id}/verbal-card?candidate_id=CAND_U_01")
        assert res_card.status_code == 200
        assert res_card.json()["target_calyx"] == "UPPER_POSTERIOR"

        # Unknown candidate_id -> 404; unknown carm_model -> 400
        assert client.get(f"/api/usability/cases/{case_id}/verbal-card?candidate_id=BAD_CAND").status_code == 404
        assert client.get(f"/api/usability/cases/{case_id}/verbal-card?carm_model=invalid_carm").status_code == 400

        # Non-demo unplanned case -> 404
        (case_dir / "artifacts" / "candidates.json").unlink()
        assert client.get(f"/api/usability/cases/{case_id}/verbal-card").status_code == 404
    finally:
        shutil.rmtree(case_dir, ignore_errors=True)

    # _PLANNING_SEMAPHORE exhausted -> load_usability_scenario returns 429
    acquired = 0
    while _PLANNING_SEMAPHORE.acquire(blocking=False):
        acquired += 1
    try:
        res_busy = client.post("/api/usability/scenarios/SCENARIO_01_LOWER_POLE/load")
        assert res_busy.status_code == 429
    finally:
        for _ in range(acquired):
            _PLANNING_SEMAPHORE.release()

    # get_usability_overview with empty sessions dir must NOT return fake 28.4 / 88.5 / CERTIFIED
    import app.api.routes_usability as usab_mod
    empty_sessions = tmp_path / "empty_usability_sessions"
    empty_sessions.mkdir()
    orig_path_cls = usab_mod.Path

    class _PatchedSessionsDir:
        def __new__(cls, *args, **kwargs):
            p = orig_path_cls(*args, **kwargs)
            return p

    # Verify real session-less response when pointing to an empty directory via monkeypatch
    monkeypatch.setattr(usab_mod, "__file__", str(tmp_path / "app" / "api" / "routes_usability.py"))
    res_ov = client.get("/api/usability/overview")
    assert res_ov.status_code == 200
    ov = res_ov.json()
    assert ov["status"] == "NO_DATA"
    assert ov["nasa_tlx_mean"] is None
    assert ov["sus_mean"] is None
    assert ov["sessions_completed"] == 0
    assert ov["summative_validation_status"] == "NOT_STARTED"


def test_validation_no_hardcoded_metrics_and_rehearsal_404():
    # 1. Validation gate flags synthetic benchmark and avoids hardcoded 0.952 / 96.8
    res_gate = client.get("/api/validation/m15-ctu-validation-gate")
    assert res_gate.status_code == 200
    gate = res_gate.json()
    assert gate["is_synthetic_benchmark"] is True
    assert "SYNTHETIC" in gate["benchmark_notice"]
    assert gate["concordance_pct"] != 96.8
    for c in gate["cases"]:
        assert c["dice_similarity_coefficient"] != 0.952

    res_rep = client.get("/api/validation/ctu/benchmark/report")
    assert res_rep.status_code == 200
    assert res_rep.json()["is_synthetic_benchmark"] is True

    # 2. Rehearsal endpoints return 404 on invalid candidate_id and 400 on unknown carm_model
    case_id = "REH_404_TEST_01"
    case_dir = CASES_DIR / case_id
    try:
        (case_dir / "artifacts").mkdir(parents=True, exist_ok=True)
        save_case_meta(case_id, {
            "case_id": case_id,
            "is_demo": True,
            "state": "PLAN_GENERATED",
            "owner_doctor_id": "DOC_ELENA_CHEN",
            "target_side": "left",
        })
        (case_dir / "artifacts" / "candidates.json").write_text(
            json.dumps([{
                "candidate_id": "CAND_REH_01",
                "entry_point_lps": [100.0, -140.0, -20.0],
                "target_point_lps": [30.0, -10.0, -30.0],
                "target_calyx": "LP",
            }]),
            encoding="utf-8",
        )

        assert client.get(f"/api/cases/{case_id}/rehearsal/transfer-card?candidate_id=CAND_REH_01").status_code == 200
        assert client.get(f"/api/cases/{case_id}/rehearsal/transfer-card?candidate_id=INVALID_CAND").status_code == 404
        assert client.get(f"/api/cases/{case_id}/rehearsal/state?candidate_id=INVALID_CAND").status_code == 404
        assert client.get(f"/api/cases/{case_id}/rehearsal/transfer-card?carm_model=bad_carm").status_code == 400
    finally:
        shutil.rmtree(case_dir, ignore_errors=True)
