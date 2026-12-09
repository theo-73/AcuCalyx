"""
Regression tests for lifespan cache cleanup, CaseUpdateRequest ISO/null guards,
PATCH field_changes audit diffs, and evict_cached_volume on DELETE.
"""

import shutil
import numpy as np
from fastapi.testclient import TestClient

from app.api.case_store import CASES_DIR, get_case_dir, save_case_meta
from app.api.main import app, get_cached_volume, set_cached_volume


def _login_headers(client: TestClient, username: str, password: str = "password123") -> dict[str, str]:
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_lifespan_initializes_dirs_and_clears_volume_cache():
    dummy_vol = np.zeros((4, 4, 4), dtype=np.float32)
    with TestClient(app) as life_client:
        health = life_client.get("/api/health")
        assert health.status_code == 200
        set_cached_volume("LIFESPAN_CACHE_PROBE", dummy_vol, None)
        assert get_cached_volume("LIFESPAN_CACHE_PROBE") is not None

    # Lifespan shutdown must flush the in-memory volume cache
    assert get_cached_volume("LIFESPAN_CACHE_PROBE") is None


def test_patch_iso_date_null_target_side_field_changes_and_delete_cache_eviction():
    created_ids: list[str] = []
    client = TestClient(app)
    try:
        headers_elena = _login_headers(client, "elena.chen")      # CHIEF_SURGEON
        headers_marcus = _login_headers(client, "marcus.ramirez")  # ATTENDING_SURGEON

        private_id = "PATIENT_TEST_CRUD_01"
        created_ids.append(private_id)
        case_dir = get_case_dir(private_id)
        (case_dir / "raw").mkdir(parents=True, exist_ok=True)
        save_case_meta(private_id, {
            "case_id": private_id,
            "is_demo": False,
            "state": "READY",
            "target_side": "left",
            "owner_doctor_id": "DOC_ELENA_CHEN",
            "owner_doctor_name": "Dr. Elena Chen, MD, FACS",
            "patient_id": "PT-CRUD-01",
            "clinical_indication": "Initial indication",
            "scheduled_procedure_date": "2026-06-01",
        })

        # Invalid calendar dates and trailing garbage rejected with HTTP 422 (no [:10] slicing)
        for bad_date in ("2026-02-31", "2026-06-15garbage", "2026-06-15T25:00:00", "06/15/2026"):
            assert client.patch(
                f"/api/cases/{private_id}",
                headers=headers_elena,
                json={"scheduled_procedure_date": bad_date},
            ).status_code == 422

        # Explicit target_side: null or "" must return 422 instead of 500 ResponseValidationError
        assert client.patch(
            f"/api/cases/{private_id}",
            headers=headers_elena,
            json={"target_side": None},
        ).status_code == 422
        assert client.patch(
            f"/api/cases/{private_id}",
            headers=headers_elena,
            json={"target_side": ""},
        ).status_code == 422

        # Valid ISO date and metadata PATCH logs updated_fields + field_changes + target_side_changed
        ok_patch = client.patch(
            f"/api/cases/{private_id}",
            headers=headers_elena,
            json={
                "scheduled_procedure_date": "2026-07-20",
                "clinical_indication": "Updated bilateral indication",
                "patient_sex": "O",
            },
        )
        assert ok_patch.status_code == 200, ok_patch.text
        assert ok_patch.json()["scheduled_procedure_date"] == "2026-07-20"
        assert ok_patch.json()["patient_sex"] == "O"

        # Valid ISO datetime with Z suffix is also accepted
        ok_dt_patch = client.patch(
            f"/api/cases/{private_id}",
            headers=headers_elena,
            json={"scheduled_procedure_date": "2026-07-21T08:30:00Z"},
        )
        assert ok_dt_patch.status_code == 200, ok_dt_patch.text

        audit_res = client.get(f"/api/cases/{private_id}/audit-trail", headers=headers_elena)
        assert audit_res.status_code == 200
        payload = audit_res.json()
        assert payload["case_id"] == private_id
        events = payload["events"]
        assert len(events) == 2
        first_details = events[0]["details"]
        assert first_details["updated_fields"] == ["clinical_indication", "patient_sex", "scheduled_procedure_date"]
        assert first_details["target_side_changed"] is False
        assert first_details["field_changes"]["scheduled_procedure_date"] == {
            "from": "2026-06-01",
            "to": "2026-07-20",
        }
        assert first_details["field_changes"]["clinical_indication"] == {
            "from": "Initial indication",
            "to": "Updated bilateral indication",
        }

        # Non-owner cross-doctor BOLA checks
        assert client.get(f"/api/cases/{private_id}/audit-trail", headers=headers_marcus).status_code == 403
        assert client.patch(
            f"/api/cases/{private_id}",
            headers=headers_marcus,
            json={"clinical_indication": "Unauthorized"},
        ).status_code == 403
        assert client.delete(f"/api/cases/{private_id}", headers=headers_marcus).status_code == 403

        # Cached volume evicted via evict_cached_volume on DELETE returning {"status": "deleted", ...}
        set_cached_volume(private_id, np.ones((2, 2, 2), dtype=np.float32), None)
        assert get_cached_volume(private_id) is not None

        del_res = client.delete(f"/api/cases/{private_id}", headers=headers_elena)
        assert del_res.status_code == 200, del_res.text
        assert del_res.json() == {"status": "deleted", "case_id": private_id}
        assert not (CASES_DIR / private_id).exists()
        assert get_cached_volume(private_id) is None
    finally:
        for cid in created_ids:
            cdir = CASES_DIR / cid
            if cdir.exists():
                shutil.rmtree(cdir, ignore_errors=True)
