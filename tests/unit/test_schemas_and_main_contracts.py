"""
Regression tests for app/api/schemas.py and app/api/main.py contract fixes:
- CaseSummaryResponse has no fabricated patient defaults; get_case_status returns real metadata
- PlanGenerationRequest bounds & ConfigDict(extra="forbid") on strict input models
- create_demo_case appends random hex suffix to prevent 1-second ID collisions
- get_candidate_comparison_matrix hazard key aliases, provenance fallback, no fake vascular clearance, no arctan2 bias
- window_width=0 returns 422 in /mpr/slice
- /report and /pdf-report return 409 when is_stale=True
- get_case_nephrolithometry aggregates all stones and uses real mean_hu
"""

import json
import math
import shutil
from fastapi.testclient import TestClient

from app.api.main import app
from app.api.case_store import CASES_DIR, save_case_meta
from app.api.schemas import CaseSummaryResponse, CaseState


client = TestClient(app)


def test_schemas_no_fake_defaults_bounds_and_extra_forbid():
    # CaseSummaryResponse must not fabricate patient_id / age / sex / indication / owner
    summary = CaseSummaryResponse(
        case_id="TEST_MIN_01",
        state=CaseState.UPLOADED,
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
        target_side="left",
    )
    assert summary.owner_doctor_id is None
    assert summary.owner_doctor_name is None
    assert summary.patient_id is None
    assert summary.patient_age is None
    assert summary.patient_sex is None
    assert summary.clinical_indication is None

    # Out-of-bounds PlanGenerationRequest and extra unknown fields must fail with 422
    assert client.post(
        "/api/cases/demo_case/plan",
        json={"target_side": "left", "coarse_step_mm": 0.5},
    ).status_code == 422
    assert client.post(
        "/api/cases/demo_case/plan",
        json={"target_side": "left", "monte_carlo_samples": 99999},
    ).status_code == 422
    assert client.post(
        "/api/cases/demo_case/plan",
        json={"target_side": "left", "unexpected_extra": True},
    ).status_code == 422
    assert client.post(
        "/api/cases/demo_case/select",
        json={"candidate_id": "CAND_01", "unexpected_extra": "x"},
    ).status_code == 422
    assert client.post(
        "/api/cases/demo_case/override",
        json={"override_type": "CALYX_TARGET", "reason": "r", "unexpected_extra": 1},
    ).status_code == 422


def test_demo_id_uniqueness_status_metadata_mpr_stale_and_nephrolithometry():
    # 1. Two demo creations in quick succession must produce distinct IDs
    c1 = client.post("/api/cases/demo").json()["case_id"]
    c2 = client.post("/api/cases/demo").json()["case_id"]
    assert c1 != c2

    # 2. get_case_status returns real owner, patient, indication, scheduled_procedure_date, privacy_status
    case_id = "CONTRACT_MAIN_TEST_01"
    case_dir = CASES_DIR / case_id
    try:
        (case_dir / "artifacts").mkdir(parents=True, exist_ok=True)
        save_case_meta(case_id, {
            "case_id": case_id,
            "is_demo": True,
            "is_stale": True,
            "state": "PLAN_GENERATED",
            "target_side": "right",
            "owner_doctor_id": "DOC_MARCUS_RAMIREZ",
            "owner_doctor_name": "Dr. Marcus Ramirez, MD",
            "patient_id": "PT-REAL-999",
            "patient_age": 63,
            "patient_sex": "F",
            "clinical_indication": "Bilateral staghorn assessment",
            "scheduled_procedure_date": "2026-12-20",
            "privacy_status": "STRICT_CONFIDENTIAL",
        })

        st = client.get(f"/api/cases/{case_id}/status").json()
        assert st["owner_doctor_id"] == "DOC_MARCUS_RAMIREZ"
        assert st["owner_doctor_name"] == "Dr. Marcus Ramirez, MD"
        assert st["patient_id"] == "PT-REAL-999"
        assert st["patient_age"] == 63
        assert st["patient_sex"] == "F"
        assert st["clinical_indication"] == "Bilateral staghorn assessment"
        assert st["scheduled_procedure_date"] == "2026-12-20"
        assert st["privacy_status"] == "STRICT_CONFIDENTIAL"

        # 3. Stale plan blocks /report and /pdf-report with 409
        assert client.get(f"/api/cases/{case_id}/report").status_code == 409
        assert client.get(f"/api/cases/{case_id}/pdf-report").status_code == 409

        # 4. MPR window_width=0 returns 422
        assert client.get(f"/api/cases/{case_id}/mpr/slice?window_width=0").status_code == 422

        # 5. Matrix supports pleural_recess/rib_bone, input_data_sha256, no fake vascular, exact arctan2(dz, 0)
        (case_dir / "artifacts" / "provenance.json").write_text(
            json.dumps({"input_data_sha256": "abc123provenance"}),
            encoding="utf-8",
        )
        (case_dir / "artifacts" / "stones.json").write_text(
            json.dumps([
                {"stone_id": 1, "volume_mm3": 300.0, "max_feret_diameter_mm": 10.0, "mean_hu": 1200.0, "peak_hu": 1400.0, "location_description": "lower_pole"},
                {"stone_id": 2, "volume_mm3": 300.0, "max_feret_diameter_mm": 20.0, "mean_hu": 600.0, "peak_hu": 800.0, "location_description": "upper_pole"},
            ]),
            encoding="utf-8",
        )
        (case_dir / "artifacts" / "candidates.json").write_text(
            json.dumps([{
                "candidate_id": "CAND_M_01",
                "target_calyx": "LP",
                "entry_point_lps": [10.0, 20.0, 0.0],
                "target_point_lps": [10.0, 20.0, 50.0],  # dx=0, dy=0 -> exact 90.0 deg
                "tract_length_mm": 50.0,
                "reachable_stone_fraction": 0.5,
                "access_rib_classification": "SUBCOSTAL",
                "hazards": [
                    {"hazard_name": "pleural_recess", "effective_clearance_mm": 18.0},
                    {"hazard_name": "rib_bone", "effective_clearance_mm": 11.5},
                    {"hazard_name": "colon", "effective_clearance_mm": 22.0},
                ],
            }]),
            encoding="utf-8",
        )

        mat_res = client.get(f"/api/cases/{case_id}/candidates/comparison-matrix")
        assert mat_res.status_code == 200
        mat = mat_res.json()
        assert mat["provenance_hash"] == "abc123provenance"
        cand = mat["candidates"][0]
        assert cand["pleural_clearance"]["value"] == 18.0
        assert cand["pleural_clearance"]["status"] == "MEASURED"
        assert cand["intercostal_bundle_clearance"]["value"] == 11.5
        assert cand["vascular_clearance"]["status"] == "NOT_EVALUABLE"
        assert cand["vascular_clearance"]["value"] is None
        assert cand["puncture_angle_coronal_deg"]["value"] == 90.0
        assert cand["puncture_angle_sagittal_deg"]["value"] == 90.0

        # 6. Nephrolithometry aggregates ALL stones and uses real mean_hu (900 -> >950 vs <=950)
        neph_res = client.get(f"/api/cases/{case_id}/nephrolithometry")
        assert neph_res.status_code == 200
        stone_score = neph_res.json()["stone_nephrolithometry"]
        # Aggregated area pi*(5^2 + 10^2) = 125*pi (~392.7 mm2) -> size_points=1, 2 distinct calyces -> number_calyces_points=1
        assert stone_score["number_calyces_points"] >= 1
        assert stone_score["size_points"] == 1
        assert math.isclose(stone_score["essence_points"], 1)  # mean_hu = 900.0 <= 950 -> 1 point
    finally:
        shutil.rmtree(case_dir, ignore_errors=True)
