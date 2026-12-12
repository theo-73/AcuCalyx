"""
AcuCalyx API: Multimodal Ultrasound Simulation & Positioning Uncertainty Routes
Governed by Milestone M14 of ACU-M14-EXEC-PLAN-2026-V2.

Provides:
- GET /api/cases/{case_id}/us/{candidate_id}/simulated-bmode: Streams synthetic B-mode ultrasound PNG
- GET /api/cases/{case_id}/us/{candidate_id}/acoustic-window: Multi-factor flank acoustic window report
- GET /api/cases/{case_id}/us/{candidate_id}/position-uncertainty: Stratified covariance & Monte Carlo hazard clearance
- GET /api/cases/{case_id}/us/probes: Available transducer profiles
- GET /api/cases/{case_id}/us/reference-registry: Certified phantom specs & reference dataset
"""

import io
import json
import math
import threading
from typing import Any, Dict, Tuple

from fastapi import APIRouter, HTTPException, Query, Response
import numpy as np
from PIL import Image

from acucalyx.ultrasound.probe_profile import (
    CURVILINEAR_C5_2,
    STANDARD_PROBES,
    UltrasoundProbePose,
    get_ultrasound_probe,
)
from acucalyx.ultrasound.needle_ultrasound import calculate_needle_acoustic_visibility
from acucalyx.ultrasound.acoustic_window import evaluate_flank_acoustic_window
from acucalyx.ultrasound.position_uncertainty import (
    OperativePosition,
    PatientHabitus,
    VentilationMode,
    StratifiedPositioningCovarianceEngine,
    evaluate_monte_carlo_hazard_clearance,
)
from acucalyx.ultrasound.bmode_simulator import BModeUltrasoundSimulator
from acucalyx.ultrasound.reference_registry import (
    PCNLUltrasoundReferenceRegistry,
    STANDARD_DUAL_MODAL_PHANTOM_SPEC,
)
from app.api.case_store import get_case_dir, validate_case_id
from app.api.volume_cache import load_or_get_case_volume

_US_SEMAPHORE = threading.Semaphore(3)  # Throttle concurrent simulated ultrasound tasks

router = APIRouter(prefix="/api/cases", tags=["Ultrasound Simulation & Positioning Uncertainty"])


def _load_case_meta_optional(case_id: str) -> Dict[str, Any]:
    """Loads case_meta.json if present on disk, else returns empty dict."""
    case_dir = get_case_dir(case_id)
    meta_path = case_dir / "case_meta.json"
    if meta_path.is_file():
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def _normalize_candidate_dict(matched: Dict[str, Any], candidate_id: str) -> Dict[str, Any]:
    entry = matched.get("entry_point_lps") or matched.get("entry_point") or matched.get("skin_entry_lps") or [120.0, -180.0, -45.0]
    target = matched.get("target_point_lps") or matched.get("target_point") or matched.get("target_papilla_lps") or [85.0, -120.0, -60.0]
    calyx = matched.get("target_calyx") or matched.get("calyx_name") or "Posterior Lower Pole Calyx"
    length = matched.get("tract_length_mm") or matched.get("length_mm") or float(np.linalg.norm(np.array(target) - np.array(entry)))
    return {
        "candidate_id": matched.get("candidate_id") or candidate_id,
        "entry_point": list(entry),
        "target_point": list(target),
        "calyx_name": str(calyx),
        "length_mm": float(length),
        **matched,
    }


def _get_candidate_trajectory(case_id: str, candidate_id: str) -> Dict[str, Any]:
    """
    Locates candidate trajectory from artifacts/candidates.json or case_meta.json.
    Raises HTTP 404 for unknown candidate_id when candidates exist or on non-demo cases.
    """
    case_dir = get_case_dir(case_id)
    meta = _load_case_meta_optional(case_id)

    # 1. Primary source: artifacts/candidates.json
    cand_path = case_dir / "artifacts" / "candidates.json"
    if cand_path.is_file():
        try:
            with open(cand_path, "r", encoding="utf-8") as f:
                cands = json.load(f)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed to read candidates artifact: {exc}")
        if isinstance(cands, list):
            for cand in cands:
                if cand.get("candidate_id") == candidate_id or cand.get("id") == candidate_id:
                    return _normalize_candidate_dict(cand, candidate_id)
            raise HTTPException(
                status_code=404,
                detail=f"Candidate trajectory '{candidate_id}' not found for case '{case_id}'."
            )

    # 2. Secondary source: case_meta.json plan.candidates
    plan = meta.get("plan") or {}
    candidates = plan.get("candidates") or []
    if isinstance(candidates, list) and candidates:
        for cand in candidates:
            if cand.get("candidate_id") == candidate_id or cand.get("id") == candidate_id:
                return _normalize_candidate_dict(cand, candidate_id)
        raise HTTPException(
            status_code=404,
            detail=f"Candidate trajectory '{candidate_id}' not found for case '{case_id}'."
        )

    # 3. Canonical rehearsal fallback strictly for un-planned demo cases (e.g. test_case)
    if meta.get("is_demo", False):
        return {
            "candidate_id": candidate_id,
            "entry_point": [120.0, -180.0, -45.0],
            "target_point": [85.0, -120.0, -60.0],
            "calyx_name": "Posterior Lower Pole Calyx",
            "length_mm": 72.5,
        }

    raise HTTPException(
        status_code=404,
        detail=f"Candidate trajectory '{candidate_id}' not found for case '{case_id}'."
    )


@router.get("/{case_id}/us/probes")
def list_ultrasound_probes(case_id: str) -> Dict[str, Any]:
    """Returns catalog of standard ultrasound transducer profiles for PCNL access planning."""
    validate_case_id(case_id)
    probes_list = []
    for pid, p in STANDARD_PROBES.items():
        probes_list.append({
            "probe_id": p.probe_id,
            "name": p.name,
            "type": p.transducer_type.value,
            "center_frequency_mhz": p.center_frequency_mhz,
            "frequency_range_mhz": list(p.frequency_range_mhz),
            "sector_angle_deg": p.sector_angle_deg,
            "footprint_width_mm": p.footprint_width_mm,
            "elevation_slice_thickness_mm": p.elevation_slice_thickness_mm,
            "default_focal_depth_mm": p.default_focal_depth_mm,
            "max_imaging_depth_mm": p.max_imaging_depth_mm,
        })
    return {
        "case_id": case_id,
        "probes": probes_list,
        "default_probe_id": CURVILINEAR_C5_2.probe_id,
    }


@router.get("/{case_id}/us/reference-registry")
def get_reference_registry_summary(case_id: str) -> Dict[str, Any]:
    """Returns Milestone M14.0 certified phantom specs and reference dataset catalog."""
    validate_case_id(case_id)
    registry = PCNLUltrasoundReferenceRegistry.create_standard_registry()
    cases_summary = []
    for rc in registry.list_cases():
        cases_summary.append({
            "case_id": rc.case_id,
            "patient_habitus": rc.patient_habitus,
            "operative_side": rc.operative_side,
            "position": rc.patient_position,
            "stone_location": rc.stone_location,
            "calyx_visibility": rc.calyx_visibility_state,
            "has_posterior_shadow": rc.has_posterior_shadow,
            "expert_reviews_count": len(rc.expert_reviews),
        })

    phantom_layers = []
    for name, layer in STANDARD_DUAL_MODAL_PHANTOM_SPEC.layers.items():
        phantom_layers.append({
            "name": layer.name,
            "target_hu": layer.target_hu,
            "speed_of_sound_m_s": layer.target_speed_of_sound_m_s,
            "density_g_cm3": layer.density_g_cm3,
            "attenuation_db_cm_mhz": layer.attenuation_db_cm_mhz,
            "impedance_mrayl": round(layer.acoustic_impedance_mrayl, 3),
        })

    return {
        "phantom_spec": {
            "phantom_id": STANDARD_DUAL_MODAL_PHANTOM_SPEC.phantom_id,
            "version": STANDARD_DUAL_MODAL_PHANTOM_SPEC.version,
            "layers": phantom_layers,
        },
        "reference_cases_count": len(cases_summary),
        "reference_cases": cases_summary,
    }


def _build_tilted_probe_pose(
    entry: np.ndarray,
    target: np.ndarray,
    beam_tilt_deg: float,
) -> Tuple[UltrasoundProbePose, np.ndarray]:
    """
    Constructs an in-plane oblique transducer pose slicing through the needle corridor.
    Pivots the probe laterally around the needle midpoint at `beam_tilt_deg` so the
    acoustic beam intersects the needle tract obliquely (enabling realistic NAVI evaluation).
    """
    base_pose = UltrasoundProbePose.create_aligned_with_trajectory(entry_point=entry, target_point=target)
    diff = target - entry
    traj_len = float(np.linalg.norm(diff))
    needle_tangent = (diff / traj_len) if traj_len > 1e-6 else np.array([0.0, 0.0, 1.0], dtype=float)

    if abs(beam_tilt_deg) < 1e-4 or traj_len < 1e-6:
        return base_pose, needle_tangent

    theta = math.radians(beam_tilt_deg)
    beam_dir = math.cos(theta) * base_pose.axial_direction + math.sin(theta) * base_pose.lateral_direction
    beam_dir /= np.linalg.norm(beam_dir)
    lat_dir = -math.sin(theta) * base_pose.axial_direction + math.cos(theta) * base_pose.lateral_direction
    lat_dir /= np.linalg.norm(lat_dir)
    elev_dir = np.cross(beam_dir, lat_dir)
    elev_dir /= np.linalg.norm(elev_dir)

    pivot_dist = 0.65 * traj_len
    pivot_pt = entry + pivot_dist * needle_tangent
    probe_origin = pivot_pt - pivot_dist * beam_dir
    pose = UltrasoundProbePose(
        origin=probe_origin,
        axial_direction=beam_dir,
        lateral_direction=lat_dir,
        elevational_direction=elev_dir,
    )
    return pose, needle_tangent


@router.get("/{case_id}/us/{candidate_id}/simulated-bmode")
def get_simulated_bmode_image(
    case_id: str,
    candidate_id: str,
    insertion_depth_mm: float = Query(0.0, ge=0.0, description="Needle advancement distance in mm"),
    probe_id: str = Query("CURV_C5_2", description="Transducer profile identifier"),
    dynamic_range_db: float = Query(65.0, ge=30.0, le=90.0),
    gain_db: float = Query(0.0, ge=-20.0, le=20.0),
    beam_tilt_deg: float = Query(50.0, ge=0.0, le=80.0, description="Oblique in-plane probe angle relative to needle axis (deg)"),
) -> Response:
    """
    Renders simulated B-mode ultrasound image with stone posterior shadow cone,
    fluid distal enhancement, Rayleigh speckle, and needle trajectory overlay.
    """
    cand = _get_candidate_trajectory(case_id, candidate_id)
    entry = np.array(cand.get("entry_point", [120.0, -180.0, -45.0]), dtype=float)
    target = np.array(cand.get("target_point", [85.0, -120.0, -60.0]), dtype=float)

    probe = get_ultrasound_probe(probe_id)
    probe_pose, needle_tangent = _build_tilted_probe_pose(entry, target, beam_tilt_deg=beam_tilt_deg)

    traj_len = float(np.linalg.norm(target - entry))
    current_depth = min(insertion_depth_mm, traj_len)

    # Check if active CT volume is cached, else load from disk on cache miss
    meta = _load_case_meta_optional(case_id)

    if not _US_SEMAPHORE.acquire(blocking=False):
        raise HTTPException(
            status_code=429,
            detail="Server busy: Maximum concurrent ultrasound simulations active. Please retry shortly."
        )
    try:
        loaded = load_or_get_case_volume(
            case_id,
            meta if meta else None,
            default_filename="phantom.nii.gz",
            raise_on_missing=False,
        )

        sim = BModeUltrasoundSimulator(
            probe=probe,
            dynamic_range_db=dynamic_range_db,
        )

        if loaded is not None:
            vol, spatial = loaded
            # BModeUltrasoundSimulator expects (Z, Y, X) whereas loaded CT volumes are (Y, X, Z)
            vol_zyx = np.transpose(vol, (2, 0, 1))
            dz = float(spatial.spacing[2]) if hasattr(spatial, "spacing") else getattr(spatial, "slice_thickness", 1.0)
            dy = float(spatial.spacing[0]) if hasattr(spatial, "spacing") else getattr(spatial, "pixel_spacing", [1.0, 1.0])[0]
            dx = float(spatial.spacing[1]) if hasattr(spatial, "spacing") else getattr(spatial, "pixel_spacing", [1.0, 1.0])[1]
            spacing = (dz, dy, dx)
            origin = (float(spatial.origin[2]), float(spatial.origin[1]), float(spatial.origin[0]))
            bone_mask_zyx = vol_zyx > 250.0
            calculus_mask_zyx = (vol_zyx > 400.0) & (~bone_mask_zyx)
            # Restrict calculus highlighting near target tract if stones exist, without marking distant spine
            result = sim.simulate_from_ct_volume(
                ct_volume=vol_zyx,
                voxel_spacing_mm=spacing,
                volume_origin_mm=origin,
                probe_pose=probe_pose,
                needle_trajectory=(entry, target, current_depth),
                bone_mask=bone_mask_zyx,
                calculus_mask=calculus_mask_zyx if np.any(calculus_mask_zyx) else None,
                spatial_orientation=spatial,
            )
        elif meta.get("is_demo", False):
            # High-fidelity synthetic renal ultrasound phantom (demo/rehearsal only)
            result = sim.simulate_synthetic_phantom(
                has_stone=True,
                has_needle=(current_depth > 0.0),
                stone_depth_mm=min(65.0, traj_len),
                needle_angle_deg=beam_tilt_deg,
            )
        else:
            raise HTTPException(
                status_code=404,
                detail=f"CT volume not found for case '{case_id}' to simulate B-mode ultrasound."
            )
    finally:
        _US_SEMAPHORE.release()

    if abs(gain_db) > 1e-6:
        gain_scale = 10.0 ** (gain_db / 40.0)
        adjusted = np.clip(result.image_uint8.astype(np.float32) * gain_scale, 0.0, 255.0).astype(np.uint8)
        buf = io.BytesIO()
        Image.fromarray(adjusted, mode="L").save(buf, format="PNG")
        png_bytes = buf.getvalue()
    else:
        png_bytes = result.to_png_bytes()

    # Calculate true NAVI using distinct needle shaft tangent and ultrasound beam propagation vector
    navi_eval = calculate_needle_acoustic_visibility(
        needle_tangent=needle_tangent,
        beam_propagation_direction=probe_pose.axial_direction,
        elevational_offset_mm=0.0,
        elevational_slice_fwhm_mm=probe.elevation_slice_thickness_mm,
    )

    headers = {
        "X-Ultrasound-Mode": "SIMULATED",
        "X-Safety-Notice": "SIMULATED - NOT LIVE ULTRASOUND",
        "X-Probe-ID": probe.probe_id,
        "X-NAVI-Score": f"{navi_eval.navi_score:.3f}",
        "X-NAVI-Category": navi_eval.category.value,
        "X-Stone-Shadow": str(result.stone_shadow_detected),
        "Cache-Control": "no-cache, no-store, must-revalidate",
    }

    return Response(content=png_bytes, media_type="image/png", headers=headers)


@router.get("/{case_id}/us/{candidate_id}/acoustic-window")
def get_acoustic_window_report(
    case_id: str,
    candidate_id: str,
    probe_id: str = Query("CURV_C5_2"),
) -> Dict[str, Any]:
    """
    Evaluates multi-factor flank acoustic window for trajectory:
    intercostal rib corridor occlusion, pleural clearance, skin contact conformance, and NAVI.
    Derives anatomy from the patient CT volume when available.
    """
    cand = _get_candidate_trajectory(case_id, candidate_id)
    meta = _load_case_meta_optional(case_id)
    entry = np.array(cand.get("entry_point", [120.0, -180.0, -45.0]), dtype=float)
    target = np.array(cand.get("target_point", [85.0, -120.0, -60.0]), dtype=float)

    probe = get_ultrasound_probe(probe_id)
    loaded = load_or_get_case_volume(
        case_id,
        meta if meta else None,
        default_filename="phantom.nii.gz",
        raise_on_missing=False,
    )

    if loaded is not None:
        vol, spatial = loaded
        # Extract patient bone voxels (posterolateral near tract) and lung/pleura reflection from CT
        bone_idx = np.argwhere(vol > 250.0)
        if len(bone_idx) > 0:
            if len(bone_idx) > 4000:
                step = max(1, len(bone_idx) // 4000)
                bone_idx = bone_idx[::step]
            bone_pts = spatial.voxel_to_physical(bone_idx)
            near_mask = (np.linalg.norm(bone_pts - entry, axis=1) <= 90.0) & (np.abs(bone_pts[:, 0]) >= 15.0)
            ribs = bone_pts[near_mask] if np.any(near_mask) else np.empty((0, 3), dtype=float)
        else:
            ribs = np.empty((0, 3), dtype=float)

        lung_idx = np.argwhere((vol < -450.0))
        if len(lung_idx) > 0:
            if len(lung_idx) > 4000:
                step = max(1, len(lung_idx) // 4000)
                lung_idx = lung_idx[::step]
            lung_pts = spatial.voxel_to_physical(lung_idx)
            # Inferior thoracic lung border above the kidney target forms pleural ceiling prior
            sup_lung = lung_pts[lung_pts[:, 2] >= target[2]]
            pleural_z = float(np.percentile(sup_lung[:, 2], 5.0)) - 15.0 if len(sup_lung) > 0 else float(target[2] + 60.0)
        else:
            pleural_z = float(max(entry[2], target[2]) + 45.0)

        outward_ref = np.array([entry[0], entry[1] if abs(entry[1]) > 1e-3 else 1.0, 0.0], dtype=float)
        skin_norm = outward_ref / np.linalg.norm(outward_ref)
        anatomy_source = "CT_DERIVED"
    elif meta.get("is_demo", False):
        # Synthetic rib points strictly for un-imaged demo rehearsal cases
        xs = np.linspace(80, 140, 20)
        rib11 = np.column_stack([xs, np.full_like(xs, -160.0), np.full_like(xs, -35.0)])
        rib12 = np.column_stack([xs, np.full_like(xs, -165.0), np.full_like(xs, -48.0)])
        ribs = np.vstack([rib11, rib12])
        pleural_z = -25.0
        skin_norm = np.array([-0.3, 0.9, 0.1], dtype=float)
        anatomy_source = "SYNTHETIC_DEMO_PRIOR"
    else:
        raise HTTPException(
            status_code=422,
            detail=f"CT volume required to evaluate patient-specific acoustic window for case '{case_id}'."
        )

    report = evaluate_flank_acoustic_window(
        entry_point=entry,
        target_point=target,
        rib_surface_points=ribs,
        pleural_reflection_z_mm=pleural_z,
        probe=probe,
        skin_normal=skin_norm,
    )

    return {
        "case_id": case_id,
        "candidate_id": candidate_id,
        "probe_id": probe.probe_id,
        "anatomy_source": anatomy_source,
        "window_category": report.window_category.value,
        "corridor_rib_occlusion_pct": round(report.corridor_rib_occlusion_pct, 1),
        "pleural_clearance_mm": round(report.pleural_clearance_mm, 1),
        "skin_contact_conformance_pct": round(report.skin_contact_conformance_pct, 1),
        "navi_score": round(report.navi_score, 3),
        "target_calyx_visible": report.target_calyx_visible,
        "requires_end_expiratory_apnea": report.requires_end_expiratory_apnea,
        "recommended_probe_tilt_deg": round(report.recommended_probe_tilt_deg, 1),
        "recommendations": report.recommendations,
        "disclaimer": "SIMULATED — Preoperative CT window. Live acoustic coupling and sliding viscera must be verified intraoperatively.",
    }


@router.get("/{case_id}/us/{candidate_id}/position-uncertainty")
def get_position_uncertainty_report(
    case_id: str,
    candidate_id: str,
    position: OperativePosition = Query(OperativePosition.PRONE_STANDARD),
    habitus: PatientHabitus = Query(PatientHabitus.NORMAL_BMI),
    ventilation: VentilationMode = Query(VentilationMode.MECHANICAL_TIDAL),
) -> Dict[str, Any]:
    """
    Computes stratified surgical positioning covariance (habitus, side, pose),
    ventilation excursion, probe contact pressure, and runs Monte Carlo hazard clearance.
    """
    cand = _get_candidate_trajectory(case_id, candidate_id)
    meta = _load_case_meta_optional(case_id)
    target_side = str(meta.get("target_side") or "left").strip().lower()
    is_right_kidney = target_side == "right"

    entry = np.array(cand.get("entry_point", [120.0, -180.0, -45.0]), dtype=float)
    target = np.array(cand.get("target_point", [85.0, -120.0, -60.0]), dtype=float)

    diff = target - entry
    norm_diff = np.linalg.norm(diff)
    probe_norm = diff / norm_diff if norm_diff > 1e-4 else np.array([0.0, 1.0, 0.0])

    # Extract real hazard clearances from candidates.json when available
    baseline_clearances: Dict[str, float] = {}
    for h in (cand.get("hazards") or cand.get("hazard_evaluations") or []):
        if isinstance(h, dict) and "hazard_name" in h:
            val = h.get("effective_clearance_mm")
            if val is None:
                val = h.get("observed_clearance_mm")
            if val is not None:
                baseline_clearances[str(h["hazard_name"])] = float(val)

    if not baseline_clearances:
        if not meta.get("is_demo", False):
            raise HTTPException(
                status_code=422,
                detail=f"No hazard clearance data available for candidate '{candidate_id}'."
            )
        baseline_clearances = {
            "Colon": 14.5,
            "Spleen": 28.0,
            "Pleura_Lung": 18.2,
            "Intercostal_Vessels": 8.5,
        }

    if not _US_SEMAPHORE.acquire(blocking=False):
        raise HTTPException(
            status_code=429,
            detail="Server busy: Maximum concurrent ultrasound simulations active. Please retry shortly."
        )
    try:
        engine = StratifiedPositioningCovarianceEngine(
            position=position,
            habitus=habitus,
            ventilation=ventilation,
            is_right_kidney=is_right_kidney,
        )

        sigma_pos = engine.get_positioning_covariance()
        sigma_resp = engine.get_respiratory_covariance()
        sigma_probe = engine.get_probe_pressure_covariance(probe_norm)
        sigma_total = engine.get_total_covariance(probe_norm)

        mc_eval = evaluate_monte_carlo_hazard_clearance(
            baseline_clearances_mm=baseline_clearances,
            total_covariance=sigma_total,
            n_samples=2000,
        )
    finally:
        _US_SEMAPHORE.release()

    return {
        "case_id": case_id,
        "candidate_id": candidate_id,
        "parameters": {
            "operative_position": position.value,
            "patient_habitus": habitus.value,
            "ventilation_mode": ventilation.value,
            "kidney_laterality": "RIGHT (Liver splinted)" if is_right_kidney else "LEFT (Splenic-adjacent)",
        },
        "covariance_breakdown_mm2": {
            "positioning_trace": round(float(np.trace(sigma_pos)), 2),
            "respiratory_trace": round(float(np.trace(sigma_resp)), 2),
            "probe_pressure_trace": round(float(np.trace(sigma_probe)), 2),
            "total_trace": round(float(np.trace(sigma_total)), 2),
        },
        "monte_carlo_clearance": {
            "samples_drawn": 2000,
            "overall_clearance_probability": round(mc_eval.clearance_probability, 4),
            "fifth_percentile_margin_mm": round(mc_eval.fifth_percentile_margin_mm, 2),
            "hazard_clearance_probabilities": {
                k: round(v, 4) for k, v in mc_eval.hazard_clearance_probs.items()
            },
            "hazard_fifth_percentile_margins_mm": {
                k: round(v, 2) for k, v in mc_eval.hazard_fifth_percentiles.items()
            },
        },
        "safety_tier": mc_eval.safety_tier,
        "passed": mc_eval.passed,
        "clinical_advisory": mc_eval.clinical_advisory,
        "mandatory_interlock": (mc_eval.safety_tier == "NO_PLAN — POSITION UNCERTAINTY EXCEEDS VALIDATED ENVELOPE"),
    }
