"""
Regression tests for app/api/routes_endoscopy.py and app/api/routes_learning.py fixes:
- BASE_DIR definition and manifest_path confinement to BASE_DIR / "data"
- Safe calyx alias mapping (e.g. POSTERIOR_LOWER -> LP) from candidates.json
- Clean HTTP 404 / 422 error responses for missing/malformed candidates or calyces
- routes_learning: import json, direct case dict reading, epochs/learning_rate forwarding,
  422 on DP budget exhaustion or no eligible cases, and /audit redaction for non-Chief roles
"""

import json
import shutil
from fastapi.testclient import TestClient

from app.api.main import app
from app.api.case_store import CASES_DIR, save_case_meta


client = TestClient(app)


def test_endoscopy_manifest_path_confinement_and_calyx_mapping():
    import app.api.routes_endoscopy as endo_mod

    assert endo_mod.BASE_DIR.is_dir()
    assert endo_mod.DATA_DIR == (endo_mod.BASE_DIR / "data").resolve()

    # 1. Valid manifest path confined inside data/ must succeed (200)
    temp_manifest = endo_mod.DATA_DIR / "m15_test_manifest_temp.json"
    case_id = "ENDO_FIX_TEST_01"
    case_dir = CASES_DIR / case_id
    try:
        temp_manifest.write_text(json.dumps({}), encoding="utf-8")
        res_ok = client.get(
            f"/api/cases/test_case/endoscopy/validation-gate",
            params={"manifest_path": "m15_test_manifest_temp.json"},
        )
        assert res_ok.status_code == 200

        # Non-existent JSON inside data/ -> 404
        res_missing = client.get(
            "/api/cases/test_case/endoscopy/validation-gate",
            params={"manifest_path": "nonexistent_manifest.json"},
        )
        assert res_missing.status_code == 404

        # Path outside data/ (even inside BASE_DIR, e.g. app/api/main.py or absolute) -> 403
        res_outside = client.get(
            "/api/cases/test_case/endoscopy/validation-gate",
            params={"manifest_path": str(endo_mod.BASE_DIR / "pyproject.toml")},
        )
        assert res_outside.status_code == 403

        # 2. Calyx alias mapping POSTERIOR_LOWER -> LP from candidates.json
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
                "candidate_id": "CAND_ALIAS_01",
                "entry_point_lps": [115.0, -170.0, -40.0],
                "target_point_lps": [45.0, -10.0, -32.0],
                "target_calyx": "POSTERIOR_LOWER",
                "tract_length_mm": 175.0,
            }]),
            encoding="utf-8",
        )

        res_reach = client.get(
            f"/api/cases/{case_id}/endoscopy/CAND_ALIAS_01/reachability",
            params={"demo_mode": True},
        )
        assert res_reach.status_code == 200
        assert res_reach.json()["entered_calyx_id"] == "LP"

        res_cov = client.get(
            f"/api/cases/{case_id}/endoscopy/CAND_ALIAS_01/stone-coverage",
            params={"demo_mode": True},
        )
        assert res_cov.status_code == 200

        res_prof = client.get(
            f"/api/cases/{case_id}/endoscopy/CAND_ALIAS_01/access-caliber-profiles",
            params={"demo_mode": True},
        )
        assert res_prof.status_code == 200
        assert res_prof.json()["target_calyx_id"] == "LP"

        res_reh = client.get(
            f"/api/cases/{case_id}/endoscopy/CAND_ALIAS_01/endoluminal-rehearsal",
            params={"target_calyx_id": "POSTERIOR_MIDDLE", "demo_mode": True},
        )
        assert res_reh.status_code == 200
        assert res_reh.json()["entered_calyx_id"] == "LP"
        assert res_reh.json()["target_calyx_id"] == "MP"

        # Unknown candidate_id -> 404
        assert client.get(
            f"/api/cases/{case_id}/endoscopy/UNKNOWN_CAND/reachability",
            params={"demo_mode": True},
        ).status_code == 404

        # Unmapped unknown target_calyx_id -> 422
        assert client.get(
            f"/api/cases/{case_id}/endoscopy/CAND_ALIAS_01/endoluminal-rehearsal",
            params={"target_calyx_id": "NONEXISTENT_CALYX", "demo_mode": True},
        ).status_code == 422
    finally:
        temp_manifest.unlink(missing_ok=True)
        shutil.rmtree(case_dir, ignore_errors=True)


def test_learning_routes_json_import_budget_epochs_and_audit_redaction(monkeypatch):
    import acucalyx.ai.federated_learning as fl_mod

    coord = fl_mod.federated_coordinator
    saved_state = (
        coord.current_round,
        coord.num_steps,
        coord.cumulative_epsilon_spent,
        coord.global_model.weights.copy(),
        coord.global_model.bias,
        list(coord.audit_log),
        list(coord.history),
    )
    monkeypatch.setattr(coord, "num_steps", 0)
    monkeypatch.setattr(coord, "cumulative_epsilon_spent", 0.0)

    # 1. Login as Marcus (ATTENDING_SURGEON) who initially has no planned cases -> 422
    tok_m = client.post("/api/auth/login", json={"username": "marcus.ramirez", "password": "password123"}).json()["access_token"]
    headers_m = {"Authorization": f"Bearer {tok_m}"}

    res_empty = client.post("/api/learning/train-local", headers=headers_m, json={"epochs": 1, "learning_rate": 0.05})
    assert res_empty.status_code == 422

    # 2. Give Marcus a planned case with artifacts/candidates.json (no nested 'meta') -> 200 and honors epochs & lr
    case_id = "FL_MARCUS_TEST_01"
    case_dir = CASES_DIR / case_id
    try:
        (case_dir / "artifacts").mkdir(parents=True, exist_ok=True)
        save_case_meta(case_id, {
            "case_id": case_id,
            "is_demo": False,
            "state": "PLAN_GENERATED",
            "owner_doctor_id": "DOC_MARCUS_RAMIREZ",
            "target_side": "left",
        })
        (case_dir / "artifacts" / "candidates.json").write_text(
            json.dumps([{
                "candidate_id": "CAND_M_01",
                "tract_length_mm": 90.0,
                "min_effective_clearance_mm": 11.0,
                "reachable_stone_fraction": 0.90,
                "required_scope_deflection_deg": 22.0,
                "is_pareto_optimal": True,
            }]),
            encoding="utf-8",
        )

        # Spy on train_local_model_step to verify epochs & learning_rate forwarding
        captured_calls = []
        orig_step = fl_mod.federated_coordinator.train_local_model_step

        def spy_step(*args, **kwargs):
            captured_calls.append(kwargs)
            return orig_step(*args, **kwargs)

        monkeypatch.setattr(fl_mod.federated_coordinator, "train_local_model_step", spy_step)

        res_ok = client.post(
            "/api/learning/train-local",
            headers=headers_m,
            json={"case_ids": [case_id], "epochs": 2, "learning_rate": 0.02},
        )
        assert res_ok.status_code == 200
        assert captured_calls[-1]["epochs"] == 2
        assert captured_calls[-1]["learning_rate"] == 0.02
        assert captured_calls[-1]["allow_synthetic_fallback"] is False

        # 3. Exhausted DP budget (>= 8.0) -> 422
        monkeypatch.setattr(fl_mod.federated_coordinator, "cumulative_epsilon_spent", 8.0)
        res_exhausted = client.post(
            "/api/learning/train-local",
            headers=headers_m,
            json={"case_ids": [case_id], "epochs": 1, "learning_rate": 0.05},
        )
        assert res_exhausted.status_code == 422

        # 4. /audit redacts other doctors' names for ATTENDING_SURGEON, but not for CHIEF_SURGEON
        res_audit_m = client.get("/api/learning/audit", headers=headers_m)
        assert res_audit_m.status_code == 200
        entries_m = res_audit_m.json()["audit_trail"]
        other_entries = [e for e in entries_m if e["doctor_id"] != "DOC_MARCUS_RAMIREZ"]
        assert len(other_entries) > 0
        for e in other_entries:
            assert e["doctor_name"] == "Redacted Clinician"
            assert e["doctor_id"] == "REDACTED"

        tok_e = client.post("/api/auth/login", json={"username": "elena.chen", "password": "password123"}).json()["access_token"]
        res_audit_e = client.get("/api/learning/audit", headers={"Authorization": f"Bearer {tok_e}"})
        assert res_audit_e.status_code == 200
        entries_e = res_audit_e.json()["audit_trail"]
        assert any(e["doctor_id"] == "DOC_MARCUS_RAMIREZ" for e in entries_e)
    finally:
        (
            coord.current_round,
            coord.num_steps,
            coord.cumulative_epsilon_spent,
            coord.global_model.weights,
            coord.global_model.bias,
            coord.audit_log,
            coord.history,
        ) = saved_state
        shutil.rmtree(case_dir, ignore_errors=True)
