"""
Regression tests for app/api/routes_ultrasound.py and app/api/routes_drr.py fixes:
- CT volume disk reload on cache miss and (Y, X, Z) -> (Z, Y, X) transpose
- gain_db brightness modulation on simulated B-mode ultrasound
- Real target_side laterality & real candidates.json hazard clearances in /position-uncertainty
- HTTP 404 for unknown candidate_id
- _US_SEMAPHORE and _DRR_SEMAPHORE concurrency guards (HTTP 429)
- DRR missing input_path (404) and unknown carm_model (400)
"""

import io
import json
import shutil
import numpy as np
from PIL import Image
from fastapi.testclient import TestClient

from app.api.main import app, _ACTIVE_VOLUMES, _ACTIVE_VOLUMES_LOCK
from app.api.case_store import CASES_DIR, save_case_meta
from acucalyx.synthetic.phantom_generator import generate_synthetic_pcnl_phantom, save_phantom_to_nifti


client = TestClient(app)


def _create_non_cubic_case(case_id: str, target_side: str = "left") -> None:
    case_dir = CASES_DIR / case_id
    raw_dir = case_dir / "raw"
    artifacts_dir = case_dir / "artifacts"
    raw_dir.mkdir(parents=True, exist_ok=True)
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    # Non-cubic shape (Y=96, X=80, Z=64) and anisotropic spacing (dx=0.75, dy=1.25, dz=1.5)
    vol, spatial, _ = generate_synthetic_pcnl_phantom(
        grid_shape=(96, 80, 64),
        spacing_mm=(0.75, 1.25, 1.5),
        stone_radius_mm=5.0,
        noise_sigma_hu=2.0,
    )
    nii_path = raw_dir / "phantom.nii.gz"
    save_phantom_to_nifti(vol, spatial, nii_path)

    save_case_meta(case_id, {
        "case_id": case_id,
        "is_demo": True,
        "state": "PLAN_GENERATED",
        "owner_doctor_id": "DOC_ELENA_CHEN",
        "target_side": target_side,
        "input_path": "raw/phantom.nii.gz",
    })

    candidates = [
        {
            "candidate_id": "CAND_REAL_01",
            "entry_point_lps": [10.0, -40.0, 20.0],
            "target_point_lps": [30.0, 10.0, 20.0],
            "target_calyx": "POSTERIOR_LOWER",
            "tract_length_mm": 53.8,
            "hazards": [
                {
                    "hazard_name": "Colon",
                    "observed_clearance_mm": 9.5,
                    "effective_clearance_mm": 7.2,
                    "is_intersecting": False,
                    "confidence_level": "HIGH",
                }
            ],
        }
    ]
    (artifacts_dir / "candidates.json").write_text(json.dumps(candidates), encoding="utf-8")


def test_ultrasound_cache_miss_transpose_gain_and_404(monkeypatch):
    import app.api.routes_ultrasound as us_mod

    case_id = "US_DRR_FIX_TEST_01"
    try:
        _create_non_cubic_case(case_id, target_side="left")

        # Evict cache to force disk load
        with _ACTIVE_VOLUMES_LOCK:
            _ACTIVE_VOLUMES.pop(case_id, None)

        seen_shapes = []
        seen_spacings = []
        orig_sim = us_mod.BModeUltrasoundSimulator.simulate_from_ct_volume

        def spy_sim(self, ct_volume, *args, **kwargs):
            seen_shapes.append(tuple(ct_volume.shape))
            spacing_arg = kwargs["voxel_spacing_mm"] if "voxel_spacing_mm" in kwargs else args[0]
            seen_spacings.append(tuple(spacing_arg))
            return orig_sim(self, ct_volume, *args, **kwargs)

        monkeypatch.setattr(us_mod.BModeUltrasoundSimulator, "simulate_from_ct_volume", spy_sim)

        res_hi = client.get(f"/api/cases/{case_id}/us/CAND_REAL_01/simulated-bmode?gain_db=15")
        assert res_hi.status_code == 200
        assert seen_shapes == [(64, 96, 80)]  # Transposed (Y, X, Z) -> (Z, Y, X)
        assert seen_spacings == [(1.5, 1.25, 0.75)]  # (dz, dy, dx) order

        res_lo = client.get(f"/api/cases/{case_id}/us/CAND_REAL_01/simulated-bmode?gain_db=-15")
        assert res_lo.status_code == 200

        mean_hi = float(np.array(Image.open(io.BytesIO(res_hi.content))).mean())
        mean_lo = float(np.array(Image.open(io.BytesIO(res_lo.content))).mean())
        assert mean_hi > mean_lo

        # Unknown candidate_id must return 404 (not silently fall back to candidate 0)
        assert client.get(f"/api/cases/{case_id}/us/UNKNOWN_CAND/simulated-bmode").status_code == 404
        assert client.get(f"/api/cases/{case_id}/us/UNKNOWN_CAND/acoustic-window").status_code == 404
        assert client.get(f"/api/cases/{case_id}/us/UNKNOWN_CAND/position-uncertainty").status_code == 404

        # /position-uncertainty must use real target_side and real clearances from candidates.json
        res_unc = client.get(f"/api/cases/{case_id}/us/CAND_REAL_01/position-uncertainty")
        assert res_unc.status_code == 200
        unc_data = res_unc.json()
        assert "LEFT" in unc_data["parameters"]["kidney_laterality"]
        probs = unc_data["monte_carlo_clearance"]["hazard_clearance_probabilities"]
        assert list(probs.keys()) == ["Colon"]

        # Exhaust _US_SEMAPHORE -> 429
        acquired_count = 0
        while us_mod._US_SEMAPHORE.acquire(blocking=False):
            acquired_count += 1
        try:
            assert client.get(f"/api/cases/{case_id}/us/CAND_REAL_01/simulated-bmode").status_code == 429
        finally:
            for _ in range(acquired_count):
                us_mod._US_SEMAPHORE.release()
    finally:
        with _ACTIVE_VOLUMES_LOCK:
            _ACTIVE_VOLUMES.pop(case_id, None)
        shutil.rmtree(CASES_DIR / case_id, ignore_errors=True)


def test_drr_unknown_carm_400_missing_input_404_and_semaphore():
    import app.api.routes_drr as drr_mod

    case_id = "US_DRR_FIX_TEST_02"
    try:
        _create_non_cubic_case(case_id, target_side="right")

        # Unknown C-arm model -> 400
        res_bad_carm = client.get(f"/api/cases/{case_id}/drr/CAND_REAL_01/bullseye?carm_model=nonexistent_carm")
        assert res_bad_carm.status_code == 400

        # Exhaust _DRR_SEMAPHORE -> 429
        acquired_count = 0
        while drr_mod._DRR_SEMAPHORE.acquire(blocking=False):
            acquired_count += 1
        try:
            assert client.get(f"/api/cases/{case_id}/drr/CAND_REAL_01/bullseye?resolution=128").status_code == 429
        finally:
            for _ in range(acquired_count):
                drr_mod._DRR_SEMAPHORE.release()

        # Missing input_path on disk with empty cache -> 404
        with _ACTIVE_VOLUMES_LOCK:
            _ACTIVE_VOLUMES.pop(case_id, None)
        (CASES_DIR / case_id / "raw" / "phantom.nii.gz").unlink(missing_ok=True)
        res_missing = client.get(f"/api/cases/{case_id}/drr/CAND_REAL_01/bullseye?resolution=128")
        assert res_missing.status_code == 404
    finally:
        with _ACTIVE_VOLUMES_LOCK:
            _ACTIVE_VOLUMES.pop(case_id, None)
        shutil.rmtree(CASES_DIR / case_id, ignore_errors=True)
