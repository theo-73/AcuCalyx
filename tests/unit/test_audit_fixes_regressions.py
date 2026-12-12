"""
Targeted regression tests covering critical fixes from the full codebase audit:
1. /mpr/lps_to_slice Coronal/Sagittal vertical Y-flip alignment with np.flipud
2. Ultrasound X-NAVI-Score > 0, CT-derived /acoustic-window (fail-closed 422 on missing non-demo),
   and rotated SpatialOrientation affine handling in BModeUltrasoundSimulator
3. Endoscopy /reachability deflection clearance fields & dict/list contract
4. Preoperative PDF report unverified U1/U2 warnings, wired c_arm_card, & alpha_composite keyframe overlays
5. Pipeline NO_PLAN fail-closed skip of downstream reports/GLB & TotalSegmentator import path + fail-closed backends
6. Cybersecurity & Regulatory: runtime SBOM digests (no empty SHA-256), Ed25519 PatchVerifier,
   eMDR XML escaping, and fail-closed auth default outside pytest
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np
import pytest

from app.api.auth import DEFAULT_DOCTORS
from app.api.case_store import CASES_DIR, save_case_meta
from app.api.main import app
from acucalyx.anatomy.backends import (
    NnUNetBackend,
    PcnlSpecializedModelBackend,
    TotalSegmentatorBackend,
)
from acucalyx.collecting_system.visibility_gate import PCSVisibilityResult, PCSVisibilityState
from acucalyx.cybersecurity.sbom_generator import SBOMGenerator
from acucalyx.geometry.coordinates import SpatialOrientation
from acucalyx.ingestion.quality_gate import QualityGateResult
from acucalyx.pipeline import run_planning_pipeline
from acucalyx.planning.pareto_optimizer import CandidateTrajectory
from acucalyx.regulatory.patch_verifier import PatchVerifier, SoftwarePatchPackage
from acucalyx.reports.keyframe_renderer import render_axial_mpr_keyframe
from acucalyx.reports.planning_report import generate_preoperative_planning_pdf
from acucalyx.stones.attenuation import StoneAttenuationProfile
from acucalyx.stones.volumetry import StoneMorphometry
from acucalyx.ultrasound.bmode_simulator import BModeUltrasoundSimulator
from acucalyx.audit.provenance import create_provenance_record
from ops.regulatory.emdr_icsr_builder import ClinicalEventRecord, EmdrIcsrBuilder


client = TestClient(app)


def _extract_pdf_text_bytes(pdf_bytes: bytes) -> str:
    """Extracts readable ASCII fragments from uncompressed, ASCII85, and Flate-compressed PDF streams."""
    chunks = [pdf_bytes.decode("latin-1", errors="ignore")]
    for match in re.finditer(rb"stream[\r\n]+(.*?)[\r\n]*endstream", pdf_bytes, re.DOTALL):
        raw_stream = match.group(1).strip()
        decoded_stages = [raw_stream]
        if b"~>" in raw_stream:
            try:
                body = raw_stream.split(b"~>")[0] + b"~>"
                if not body.startswith(b"<~"):
                    body = b"<~" + body
                decoded_stages.append(base64.a85decode(body, adobe=True))
            except Exception:
                pass
        for stage in decoded_stages:
            try:
                chunks.append(zlib.decompress(stage).decode("latin-1", errors="ignore"))
            except Exception:
                chunks.append(stage.decode("latin-1", errors="ignore"))
    return "\n".join(chunks)


def _make_spatial(affine: np.ndarray) -> SpatialOrientation:
    """Constructs SpatialOrientation from a 4x4 homogeneous affine matrix."""
    aff = np.asarray(affine, dtype=float)
    inv_aff = np.linalg.inv(aff)
    spacing = np.linalg.norm(aff[:3, :3], axis=0)
    direction = aff[:3, :3] / np.maximum(spacing[None, :], 1e-8)
    return SpatialOrientation(
        affine_matrix=aff,
        inv_affine_matrix=inv_aff,
        origin=aff[:3, 3].copy(),
        spacing=spacing,
        direction=direction,
    )


def test_mpr_lps_to_slice_coronal_and_sagittal_flip_alignment():
    """Coronal and Sagittal pixel_y from /mpr/lps_to_slice must invert k to match np.flipud rendering."""
    import SimpleITK as sitk

    case_id = "REG_MPR_FLIP_001"
    case_dir = CASES_DIR / case_id
    try:
        (case_dir / "artifacts").mkdir(parents=True, exist_ok=True)
        nifti_path = case_dir / "input.nii.gz"
        # SimpleITK array order is (slices=30, rows=20, cols=24) -> vol.shape (20, 24, 30)
        img = sitk.GetImageFromArray(np.full((30, 20, 24), -100.0, dtype=np.float32))
        img.SetSpacing((1.5, 1.5, 2.0))
        img.SetOrigin((0.0, 0.0, 0.0))
        sitk.WriteImage(img, str(nifti_path))

        save_case_meta(
            case_id,
            {
                "case_id": case_id,
                "is_demo": True,
                "state": "PLAN_GENERATED",
                "owner_doctor_id": "DOC_ELENA_CHEN",
                "target_side": "left",
                "input_path": str(nifti_path),
            },
        )

        # Superior point near k=28 (z=56mm) -> pixel_y must invert slice_index: (slices - 1) - slice_k
        res_sup = client.get(f"/api/cases/{case_id}/mpr/lps_to_slice", params={"x": -10.0, "y": -10.0, "z": 56.0})
        assert res_sup.status_code == 200
        sup = res_sup.json()
        sup_k = sup["axial"]["slice_index"]
        sup_expected_y = sup["axial"]["max_slice"] - sup_k
        assert sup["coronal"]["pixel_y"] == sup_expected_y
        assert sup["sagittal"]["pixel_y"] == sup_expected_y
        assert sup["coronal"]["pixel_y"] < 5

        # Inferior point near k=2 (z=4mm) -> flipped pixel_y near bottom (27)
        res_inf = client.get(f"/api/cases/{case_id}/mpr/lps_to_slice", params={"x": -10.0, "y": -10.0, "z": 4.0})
        assert res_inf.status_code == 200
        inf = res_inf.json()
        inf_k = inf["axial"]["slice_index"]
        inf_expected_y = inf["axial"]["max_slice"] - inf_k
        assert inf["coronal"]["pixel_y"] == inf_expected_y
        assert inf["sagittal"]["pixel_y"] == inf_expected_y
        assert inf["coronal"]["pixel_y"] > 20
    finally:
        shutil.rmtree(case_dir, ignore_errors=True)


def test_ultrasound_navi_header_ct_window_and_rotated_bmode():
    """Verifies real X-NAVI-Score > 0, CT-derived /acoustic-window (422 when missing non-demo), and rotated affine."""
    # 1. X-NAVI-Score must reflect tilted probe vs needle alignment rather than hardcoded 0.000
    demo_res = client.post("/api/cases/demo")
    assert demo_res.status_code == 200
    demo_case_id = demo_res.json()["case_id"]
    try:
        plan_res = client.post(
            f"/api/cases/{demo_case_id}/plan",
            json={"target_side": "left", "coarse_step_mm": 20.0, "monte_carlo_samples": 20, "allow_fallback_segmentation": True},
        )
        assert plan_res.status_code == 200
        cands_res = client.get(f"/api/cases/{demo_case_id}/candidates")
        assert cands_res.status_code == 200
        cand_id = cands_res.json()[0]["candidate_id"]

        bmode_res = client.get(
            f"/api/cases/{demo_case_id}/us/{cand_id}/simulated-bmode",
            params={"beam_tilt_deg": 50.0, "insertion_depth_mm": 30.0},
        )
        assert bmode_res.status_code == 200
        assert float(bmode_res.headers["X-NAVI-Score"]) > 0.0

        # Non-demo case without imaging must fail closed on /acoustic-window
        missing_id = "REG_US_MISSING_001"
        missing_dir = CASES_DIR / missing_id
        try:
            (missing_dir / "artifacts").mkdir(parents=True, exist_ok=True)
            save_case_meta(
                missing_id,
                {
                    "case_id": missing_id,
                    "is_demo": False,
                    "state": "UPLOADED",
                    "owner_doctor_id": "DOC_ELENA_CHEN",
                    "target_side": "left",
                },
            )
            (missing_dir / "artifacts" / "candidates.json").write_text(
                json.dumps([{"candidate_id": "CAND_01", "entry_point_lps": [90.0, -40.0, 20.0], "target_point_lps": [30.0, 10.0, 20.0]}]),
                encoding="utf-8",
            )
            fail_res = client.get(f"/api/cases/{missing_id}/us/CAND_01/acoustic-window")
            assert fail_res.status_code == 422

            # Adding NIfTI volume transitions /acoustic-window cleanly to CT_DERIVED
            import SimpleITK as sitk

            ct_vol = np.full((24, 24, 24), 40.0, dtype=np.float32)
            ct_vol[4:8, 10:14, 10:14] = 850.0  # rib-like structure
            nifti_path = missing_dir / "input.nii.gz"
            ct_img = sitk.GetImageFromArray(ct_vol)
            ct_img.SetSpacing((2.0, 2.0, 2.0))
            ct_img.SetOrigin((0.0, 0.0, 0.0))
            sitk.WriteImage(ct_img, str(nifti_path))
            save_case_meta(
                missing_id,
                {
                    "case_id": missing_id,
                    "is_demo": False,
                    "state": "UPLOADED",
                    "owner_doctor_id": "DOC_ELENA_CHEN",
                    "target_side": "left",
                    "input_path": str(nifti_path),
                },
            )
            ok_res = client.get(f"/api/cases/{missing_id}/us/CAND_01/acoustic-window")
            assert ok_res.status_code == 200
            assert ok_res.json()["anatomy_source"] == "CT_DERIVED"
        finally:
            shutil.rmtree(missing_dir, ignore_errors=True)
    finally:
        shutil.rmtree(CASES_DIR / demo_case_id, ignore_errors=True)

    # 2. Rotated SpatialOrientation affine is respected by BModeUltrasoundSimulator
    from acucalyx.ultrasound.probe_profile import UltrasoundProbePose

    vol = np.zeros((24, 24, 24), dtype=np.float32)
    vol[6:12, 14:20, 8:16] = 750.0
    sim = BModeUltrasoundSimulator(random_seed=7)
    probe_pose = UltrasoundProbePose.create_aligned_with_trajectory(
        entry_point=np.array([12.0, 0.0, 12.0]),
        target_point=np.array([12.0, 18.0, 12.0]),
    )
    angle = np.deg2rad(45.0)
    c_a, s_a = float(np.cos(angle)), float(np.sin(angle))
    rot_aff = np.array(
        [[c_a, -s_a, 0.0, 0.0], [s_a, c_a, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]],
        dtype=float,
    )
    id_spatial = _make_spatial(np.eye(4, dtype=float))
    rot_spatial = _make_spatial(rot_aff)
    res_id = sim.simulate_from_ct_volume(
        vol, voxel_spacing_mm=(1.0, 1.0, 1.0), volume_origin_mm=(0.0, 0.0, 0.0), probe_pose=probe_pose, spatial_orientation=id_spatial
    )
    res_rot = sim.simulate_from_ct_volume(
        vol, voxel_spacing_mm=(1.0, 1.0, 1.0), volume_origin_mm=(0.0, 0.0, 0.0), probe_pose=probe_pose, spatial_orientation=rot_spatial
    )
    assert res_id.image_uint8.shape == res_rot.image_uint8.shape
    assert not np.array_equal(res_id.image_uint8, res_rot.image_uint8)


def test_endoscopy_reachability_deflection_margin_fields():
    """Reachability endpoint must preserve calyces dict/list and include top/per-calyx deflection clearance fields."""
    demo_res = client.post("/api/cases/demo")
    assert demo_res.status_code == 200
    cid = demo_res.json()["case_id"]
    try:
        res = client.get(f"/api/cases/{cid}/endoscopy/cand-001/reachability", params={"demo_mode": "true"})
        assert res.status_code == 200
        data = res.json()
        assert isinstance(data["calyces"], dict)
        assert isinstance(data["calyces_reachability"], list)
        assert "min_deflection_margin_deg" in data
        assert "requires_secondary_puncture" in data
        for calyx in data["calyces"].values():
            assert "deflection_clearance_deg" in calyx
            assert isinstance(calyx["deflection_clearance_deg"], (int, float))
    finally:
        shutil.rmtree(CASES_DIR / cid, ignore_errors=True)


def test_planning_report_unverified_flags_c_arm_and_keyframe_overlay(tmp_path: Path):
    """Unverified U1/U2 must render UNVERIFIED/UNCONFIRMED, c_arm_card must wire cleanly, and overlays must paint RGB."""
    vol = np.full((16, 16, 16), -200.0, dtype=np.float32)
    spatial = _make_spatial(np.diag([2.0, 2.0, 2.0, 1.0]))
    img = render_axial_mpr_keyframe(
        volume_hu=vol,
        spatial=spatial,
        entry_lps=np.array([4.0, 4.0, 16.0]),
        target_lps=np.array([26.0, 26.0, 16.0]),
        image_size=(256, 256),
    )
    arr = np.asarray(img)
    assert arr.ndim == 3 and arr.shape[2] == 3
    max_channel_delta = int(np.max(np.abs(arr[:, :, 1].astype(int) - arr[:, :, 0].astype(int))))
    assert max_channel_delta > 20, "Trajectory/HUD RGBA overlay failed to composite onto RGB slice"

    prov = create_provenance_record("CASE_REP_01", "1.2.3", "1.2.4")
    qg = QualityGateResult(
        passed=True,
        rejection_reasons=[],
        warnings=[],
        geometry_score=0.95,
        resolution_score=0.9,
        overall_quality_tier="STANDARD",
        slice_thickness_mm=1.25,
        pixel_spacing_mm=(0.75, 0.75),
        slice_spacing_mm=1.25,
        is_contrast_enhanced=False,
        reconstruction_kernel="STANDARD",
    )
    pcs = PCSVisibilityResult(
        state=PCSVisibilityState.PARTIALLY_VISIBLE,
        confidence_score=0.72,
        fluid_cavity_volume_mm3=4200.0,
        mean_internal_hu=12.0,
        allows_direct_puncture_lock=False,
        clinical_notice="Unenhanced CT",
    )
    stones = [StoneMorphometry("ST_01", 410.0, 200, (12.0, 14.0, 16.0), 11.2, (8.0, 9.0, 10.0), "DIRECT")]
    atten = [StoneAttenuationProfile("ST_01", 920.0, 900.0, 1210.0, 110.0, 450.0, 0.05, 0.55, 0.40, "COM")]
    cands = [
        CandidateTrajectory(
            candidate_id="CAND_01",
            target_calyx_name="Posterior Lower Pole",
            entry_point_lps=np.array([24.0, -40.0, 16.0]),
            target_point_lps=np.array([12.0, 14.0, 16.0]),
            tract_length_mm=56.0,
            min_effective_clearance_mm=11.0,
            hazard_evaluations=[],
            reachable_stone_fraction=0.95,
            required_scope_deflection_deg=18.0,
            access_rib_classification="SUBCOSTAL",
            is_pareto_optimal=True,
        )
    ]
    out_pdf = tmp_path / "planning_report.pdf"
    generate_preoperative_planning_pdf(
        output_path=out_pdf,
        provenance=prov,
        quality_gate=qg,
        pcs_visibility=pcs,
        stones=stones,
        attenuations=atten,
        candidates=cands,
        verified_laterality=None,
        confirmed_operative_position=None,
        c_arm_card={"carm_model_name": "TestZenitionCArm", "verbal_readback_script": "Verify LAO 0 CAU 0"},
    )
    assert out_pdf.is_file()
    pdf_text = _extract_pdf_text_bytes(out_pdf.read_bytes())
    assert "UNVERIFIED" in pdf_text
    assert "UNCONFIRMED" in pdf_text
    assert "TestZenitionCArm" in pdf_text
    assert "LEFT (VERIFIED)" not in pdf_text


def test_pipeline_no_plan_skips_reports_and_backends_fail_closed(tmp_path: Path):
    """Pipeline must skip downstream PDF/GLB/DRR generation on NO_PLAN and non-installed ML backends must fail closed."""
    import SimpleITK as sitk

    ct_path = tmp_path / "empty_stone_study.nii.gz"
    img = sitk.GetImageFromArray(np.full((16, 16, 16), -1000.0, dtype=np.float32))
    img.SetSpacing((2.0, 2.0, 2.0))
    sitk.WriteImage(img, str(ct_path))

    out_dir = tmp_path / "out"
    result = run_planning_pipeline(ct_path, out_dir, side="left", case_id="NO_PLAN_TEST")
    assert result.status.startswith("NO_PLAN")
    assert not (out_dir / "artifacts" / "planning_report.pdf").exists()
    assert not (out_dir / "artifacts" / "fluoroscopy").exists()

    # Backends fail closed rather than returning fabricated empty masks
    dummy_vol = np.zeros((8, 8, 8), dtype=np.float32)
    dummy_sp = _make_spatial(np.eye(4, dtype=float))
    nn_dir = tmp_path / "missing_nnunet"
    nn_dir.mkdir(parents=True, exist_ok=True)
    with pytest.raises((RuntimeError, FileNotFoundError)):
        NnUNetBackend(model_folder=nn_dir).segment_volume(dummy_vol, dummy_sp)
    with pytest.raises(RuntimeError):
        PcnlSpecializedModelBackend(model_path=tmp_path / "missing_pcnl.pt").segment_volume(dummy_vol, dummy_sp)

    # TotalSegmentator backend imports totalsegmentator_output_to_corridor_masks cleanly before runtime check
    try:
        TotalSegmentatorBackend().segment_volume(dummy_vol, dummy_sp)
    except ImportError:
        pass
    except Exception as exc:
        assert not isinstance(exc, NameError)


def test_security_sbom_ed25519_emdr_and_fail_closed_auth(monkeypatch):
    """Verifies real SBOM digests, Ed25519 PatchVerifier, eMDR XML escaping, and fail-closed auth outside pytest."""
    # 1. Runtime SBOM hashes must not use empty-bytes SHA-256 placeholder
    sbom = SBOMGenerator().generate_cyclonedx_json()
    assert sbom["specVersion"] == "1.6"
    assert len(sbom["components"]) > 0
    empty_sha256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    for comp in sbom["components"]:
        digest = comp["hashes"][0]["content"]
        assert len(digest) == 64 and digest != empty_sha256

    # 2. Ed25519 signing/verification & verify-only enforcement
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    priv_key = Ed25519PrivateKey.generate()
    pub_bytes = priv_key.public_key().public_bytes_raw()
    verifier = PatchVerifier(current_installed_version="1.0.0", signing_private_key=priv_key)
    payload = b"acucalyx_patch_binary_v1.1"
    build_id = "ACU-BUILD-001"
    sig = verifier.compute_signature(payload, build_id)
    import hashlib
    digest = hashlib.sha256(payload).hexdigest()
    pkg = SoftwarePatchPackage("PKG-1", "1.1.0", build_id, payload, digest, sig)
    res_ok = verifier.verify_patch(pkg)
    assert res_ok.is_valid and res_ok.signature_verified

    tampered = SoftwarePatchPackage("PKG-1", "1.1.0", build_id, payload + b"!", digest, sig)
    assert verifier.verify_patch(tampered).is_valid is False

    verify_only = PatchVerifier(current_installed_version="1.0.0", trusted_public_key=pub_bytes)
    assert verify_only.verify_patch(pkg).is_valid is True
    with pytest.raises(PermissionError):
        verify_only.compute_signature(payload, build_id)

    # 3. eMDR XML escaping produces well-formed XML against special chars
    builder = EmdrIcsrBuilder()
    rec = ClinicalEventRecord(
        event_id='EVT_<1>&"A"',
        event_date="2026-10-20",
        patient_outcome="Serious injury <test> & check",
        device_malfunction=True,
        malfunction_recurrence_risk=True,
        requires_emergency_remedial_action=False,
        event_description='<script>alert("xss & test")</script>',
        patient_identifier='PT_<99>&"1"',
    )
    triage = builder.triage_event(rec)
    xml_text = builder.build_hl7_icsr_xml(rec, triage, 'Dr. O\'Connor & <Team>', 'Notes "quoted" <tag>')
    parsed = ET.fromstring(xml_text)
    assert parsed is not None

    # 4. Fail-closed API auth default when PYTEST_CURRENT_TEST & dev bypass are absent
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("ACUCALYX_REQUIRE_AUTH", raising=False)
    monkeypatch.delenv("ACUCALYX_DEV_NO_AUTH", raising=False)
    monkeypatch.delenv("ACUCALYX_ENV", raising=False)
    unauth_res = client.get("/api/cases")
    assert unauth_res.status_code == 401
    assert DEFAULT_DOCTORS  # imported symbol stays exercised
