"""
Extended API contract & CRUD integration tests covering all Milestone M11-M15 fixes:
- MPR slice zero/negative window_width validation (422)
- Endoscopy manifest_path confinement and calyx alias normalization
- Ultrasound non-cubic CT volume (Y, X, Z) -> (Z, Y, X) transpose & spacing propagation
- Federated learning routes with real planned cases & non-Chief /audit redaction
- Full PATCH -> GET audit-trail (with field_changes) -> DELETE case CRUD lifecycle
"""

import json
import shutil
import numpy as np
from fastapi.testclient import TestClient

from acucalyx.synthetic.phantom_generator import generate_synthetic_pcnl_phantom, save_phantom_to_nifti
from app.api.case_store import CASES_DIR, get_case_dir, save_case_meta
from app.api.main import _ACTIVE_VOLUMES, _ACTIVE_VOLUMES_LOCK, app, get_cached_volume, set_cached_volume


client = TestClient(app)


def _auth_headers(username: str, password: str = "password123") -> dict[str, str]:
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_mpr_zero_and_negative_window_width_rejected():
    for invalid_width in (0, 0.0, -50.0):
        res = client.get(
            "/api/cases/demo_case/mpr/slice",
            params={"orientation": "AXIAL", "slice_index": 0, "window_width": invalid_width},
        )
        assert res.status_code == 422


def test_endoscopy_manifest_confinement_and_calyx_aliases():
    import app.api.routes_endoscopy as endo_mod

    case_id = "CONTRACT_EXT_ENDO_01"
    case_dir = get_case_dir(case_id)
    temp_manifest = endo_mod.DATA_DIR / "ext_contract_manifest_tmp.json"
    try:
        temp_manifest.write_text(json.dumps({}), encoding="utf-8")
        assert client.get(
            "/api/cases/test_case/endoscopy/validation-gate",
            params={"manifest_path": "ext_contract_manifest_tmp.json"},
        ).status_code == 200
        assert client.get(
            "/api/cases/test_case/endoscopy/validation-gate",
            params={"manifest_path": "../app/api/main.py"},
        ).status_code == 400
        assert client.get(
            "/api/cases/test_case/endoscopy/validation-gate",
            params={"manifest_path": str(endo_mod.BASE_DIR / "pyproject.toml")},
        ).status_code == 403

        (case_dir / "artifacts").mkdir(parents=True, exist_ok=True)
        save_case_meta(case_id, {
            "case_id": case_id,
            "is_demo": True,
            "state": "PLAN_GENERATED",
            "owner_doctor_id": "DOC_ELENA_CHEN",
            "target_side": "right",
        })
        (case_dir / "artifacts" / "candidates.json").write_text(
            json.dumps([
                {
                    "candidate_id": "CAND_UP",
                    "entry_point_lps": [110.0, -160.0, -10.0],
                    "target_point_lps": [40.0, -8.0, 36.0],
                    "target_calyx": "POSTERIOR_UPPER",
                    "tract_length_mm": 168.0,
                },
                {
                    "candidate_id": "CAND_MP",
                    "entry_point_lps": [110.0, -165.0, -25.0],
                    "target_point_lps": [52.0, -5.0, 5.0],
                    "target_calyx": "POSTERIOR_MIDDLE",
                    "tract_length_mm": 169.0,
                },
            ]),
            encoding="utf-8",
        )

        res_up = client.get(
            f"/api/cases/{case_id}/endoscopy/CAND_UP/reachability",
            params={"demo_mode": True},
        )
        assert res_up.status_code == 200
        assert res_up.json()["entered_calyx_id"] == "UP"

        res_mp = client.get(
            f"/api/cases/{case_id}/endoscopy/CAND_MP/reachability",
            params={"demo_mode": True},
        )
        assert res_mp.status_code == 200
        assert res_mp.json()["entered_calyx_id"] == "MP"
    finally:
        temp_manifest.unlink(missing_ok=True)
        if case_dir.exists():
            shutil.rmtree(case_dir, ignore_errors=True)


def test_ultrasound_non_cubic_ct_transpose_and_spacing(monkeypatch):
    import app.api.routes_ultrasound as us_mod

    case_id = "CONTRACT_EXT_US_01"
    case_dir = get_case_dir(case_id)
    try:
        (case_dir / "raw").mkdir(parents=True, exist_ok=True)
        (case_dir / "artifacts").mkdir(parents=True, exist_ok=True)
        vol, spatial, _ = generate_synthetic_pcnl_phantom(
            grid_shape=(60, 48, 36),
            spacing_mm=(0.8, 1.1, 1.4),
            stone_radius_mm=4.5,
            noise_sigma_hu=2.0,
        )
        save_phantom_to_nifti(vol, spatial, case_dir / "raw" / "phantom.nii.gz")
        save_case_meta(case_id, {
            "case_id": case_id,
            "is_demo": True,
            "state": "PLAN_GENERATED",
            "owner_doctor_id": "DOC_ELENA_CHEN",
            "target_side": "left",
            "input_path": "raw/phantom.nii.gz",
        })
        (case_dir / "artifacts" / "candidates.json").write_text(
            json.dumps([{
                "candidate_id": "CAND_US_01",
                "entry_point_lps": [10.0, -30.0, 15.0],
                "target_point_lps": [25.0, 5.0, 15.0],
                "target_calyx": "POSTERIOR_LOWER",
                "tract_length_mm": 38.0,
            }]),
            encoding="utf-8",
        )
        with _ACTIVE_VOLUMES_LOCK:
            _ACTIVE_VOLUMES.pop(case_id, None)

        captured: list[tuple[tuple[int, ...], tuple[float, ...]]] = []
        orig_sim = us_mod.BModeUltrasoundSimulator.simulate_from_ct_volume

        def spy_sim(self, ct_volume, *args, **kwargs):
            sp = kwargs["voxel_spacing_mm"] if "voxel_spacing_mm" in kwargs else args[0]
            captured.append((tuple(ct_volume.shape), tuple(round(float(x), 3) for x in sp)))
            return orig_sim(self, ct_volume, *args, **kwargs)

        monkeypatch.setattr(us_mod.BModeUltrasoundSimulator, "simulate_from_ct_volume", spy_sim)
        res = client.get(f"/api/cases/{case_id}/us/CAND_US_01/simulated-bmode")
        assert res.status_code == 200
        assert res.headers["content-type"] == "image/png"
        assert captured == [((36, 60, 48), (1.4, 1.1, 0.8))]
    finally:
        with _ACTIVE_VOLUMES_LOCK:
            _ACTIVE_VOLUMES.pop(case_id, None)
        if case_dir.exists():
            shutil.rmtree(case_dir, ignore_errors=True)


def test_learning_routes_with_real_case_and_crud_lifecycle(monkeypatch):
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

    case_id = "PATIENT_EXT_CONTRACT_01"
    case_dir = get_case_dir(case_id)
    try:
        headers_elena = _auth_headers("elena.chen")      # CHIEF_SURGEON
        headers_marcus = _auth_headers("marcus.ramirez")  # ATTENDING_SURGEON

        monkeypatch.setattr(coord, "num_steps", 0)
        monkeypatch.setattr(coord, "cumulative_epsilon_spent", 0.0)

        (case_dir / "artifacts").mkdir(parents=True, exist_ok=True)
        save_case_meta(case_id, {
            "case_id": case_id,
            "is_demo": False,
            "state": "PLAN_GENERATED",
            "target_side": "left",
            "owner_doctor_id": "DOC_MARCUS_RAMIREZ",
            "owner_doctor_name": "Dr. Marcus Ramirez, MD",
            "clinical_indication": "Initial lower pole calculus",
            "scheduled_procedure_date": "2026-08-01",
            "candidate_count": 1,
        })
        (case_dir / "artifacts" / "candidates.json").write_text(
            json.dumps([{
                "candidate_id": "CAND_LEARN_01",
                "target_calyx": "LP",
                "tract_length_mm": 74.0,
                "min_effective_clearance_mm": 12.0,
                "reachable_stone_fraction": 0.92,
                "required_scope_deflection_deg": 20.0,
                "is_pareto_optimal": True,
                "safety_badge": "PREFERRED",
            }]),
            encoding="utf-8",
        )

        # 1. Train local FL update using real planned case & inspect /audit redaction
        headers_sarah = _auth_headers("sarah.jenkins")
        train_res = client.post(
            "/api/learning/train-local",
            headers=headers_marcus,
            json={"epochs": 2, "learning_rate": 0.04},
        )
        assert train_res.status_code == 200, train_res.text

        audit_sarah = client.get("/api/learning/audit", headers=headers_sarah).json()
        assert audit_sarah["status"] == "success"
        assert audit_sarah["audit_trail"][0]["doctor_id"] == "REDACTED"
        assert audit_sarah["audit_trail"][0]["doctor_name"] == "Redacted Clinician"

        audit_elena = client.get("/api/learning/audit", headers=headers_elena).json()
        assert audit_elena["audit_trail"][0]["doctor_id"] == "DOC_MARCUS_RAMIREZ"

        # 2. PATCH -> GET /audit-trail -> DELETE lifecycle
        patch_res = client.patch(
            f"/api/cases/{case_id}",
            headers=headers_marcus,
            json={
                "clinical_indication": "Updated multi-calyceal stone",
                "scheduled_procedure_date": "2026-09-10",
                "patient_age": 59,
                "patient_sex": "M",
            },
        )
        assert patch_res.status_code == 200, patch_res.text
        assert patch_res.json()["patient_age"] == 59

        trail_res = client.get(f"/api/cases/{case_id}/audit-trail", headers=headers_marcus)
        assert trail_res.status_code == 200
        trail_body = trail_res.json()
        assert trail_body["case_id"] == case_id
        assert trail_body["events"][-1]["action"] == "CASE_METADATA_UPDATED"
        assert trail_body["events"][-1]["details"]["field_changes"]["scheduled_procedure_date"] == {
            "from": "2026-08-01",
            "to": "2026-09-10",
        }

        set_cached_volume(case_id, np.zeros((2, 2, 2), dtype=np.float32), None)
        assert get_cached_volume(case_id) is not None

        del_res = client.delete(f"/api/cases/{case_id}", headers=headers_marcus)
        assert del_res.status_code == 200
        assert del_res.json() == {"status": "deleted", "case_id": case_id}
        assert not case_dir.exists()
        assert get_cached_volume(case_id) is None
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
        if case_dir.exists():
            shutil.rmtree(case_dir, ignore_errors=True)
