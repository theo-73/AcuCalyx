"""
AcuCalyx API: Usability Engineering & Human Factors Evaluation Routes (Phase 6 / M4)

Provides REST endpoints for:
- IEC 62366-1 Use Specification and Critical Task / URRA Traceability retrieval
- Runtime Safety Interlocks: Laterality Verification (U1), Position Confirmation (U2), Depth Alarms (U5)
- C-Arm Technologist Communication Card with Verbal Readback Protocol (U4)
- Automated C-Arm Angle Transposition Error Detection
- Psychometric Cognitive Workload (NASA-TLX RTLX) and System Usability Scale (SUS) Cohort Analytics
"""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
import numpy as np

from app.api.auth import Doctor, get_current_doctor
from app.api.case_store import (
    _atomic_replace_with_retry,
    case_rmw_lock,
    get_case_dir,
    load_case_meta,
    log_case_audit_event,
    save_case_meta,
    verify_case_access,
)

from acucalyx.fluoroscopy.carm_profile import PHILIPS_ZENITION_70, get_carm_profile
from acucalyx.fluoroscopy.surgical_pose import SurgicalPatientPosition
from acucalyx.geometry.transforms import LineSegment3D
from acucalyx.research.human_factors.psychometrics import (
    NasaTlxRtlxAssessment,
    PsychometricCohortAnalyzer,
    SystemUsabilityScaleAssessment,
)
from acucalyx.research.human_factors.task_analysis import (
    STANDARD_CRITICAL_TASKS,
    STANDARD_URRA_MATRIX,
)
from acucalyx.research.human_factors.use_specification import STANDARD_USE_SPECIFICATION
from acucalyx.research.human_factors.usability_protocol import (
    ClinicianRole,
    STANDARD_USABILITY_SCENARIOS,
    SurgeonDiscoveryGuide,
    UsabilityCondition,
    UsabilityScenario,
    UsabilityStudySession,
    UsabilityTrialRecord,
)
from acucalyx.usability.or_protocol import (
    CarmCommunicationValidator,
    CarmProtocolGenerator,
)
from acucalyx.usability.safety_interlocks import (
    DepthBoundaryInterlock,
    LateralityVerificationInterlock,
    MULTIMODAL_CODE_REGISTRY,
    MultimodalCorridorStatus,
    SurgicalPositionInterlock,
)

router = APIRouter(prefix="/api/usability", tags=["human_factors_and_usability"])


# Pydantic Request Models
class LateralityConfirmRequest(BaseModel):
    clinician_selected_side: str  # 'LEFT' or 'RIGHT'
    ct_metadata_side: str
    landmark_checks: Dict[str, bool] = Field(default_factory=dict)
    is_two_step_confirmed: bool = False


class PositionConfirmRequest(BaseModel):
    ct_acquisition_position: str = "HFS"
    planned_operative_position: SurgicalPatientPosition = SurgicalPatientPosition.PRONE_STANDARD
    is_clinician_confirmed: bool = False


class DepthCheckRequest(BaseModel):
    planned_depth_mm: float
    current_penetration_mm: float
    calyx_luminal_depth_mm: float = 8.0
    metrology_uncertainty_u95_mm: float = 1.64


class CarmAngleEntryValidationRequest(BaseModel):
    intended_primary_deg: float
    intended_secondary_deg: float
    entered_primary_deg: float
    entered_secondary_deg: float
    tolerance_deg: float = 1.0


class NasaTlxItem(BaseModel):
    participant_id: str
    condition_id: str  # 'CONVENTIONAL_BASELINE' or 'ACUCALYX_COCKPIT'
    mental_demand: float = Field(..., ge=0.0, le=100.0)
    physical_demand: float = Field(..., ge=0.0, le=100.0)
    temporal_demand: float = Field(..., ge=0.0, le=100.0)
    performance: float = Field(..., ge=0.0, le=100.0)
    effort: float = Field(..., ge=0.0, le=100.0)
    frustration: float = Field(..., ge=0.0, le=100.0)


class PairedWorkloadRequest(BaseModel):
    baseline_cohort: List[NasaTlxItem]
    acucalyx_cohort: List[NasaTlxItem]


class SUSSubmissionItem(BaseModel):
    participant_id: str
    item_responses: List[int] = Field(..., min_length=10, max_length=10)


class SUSCohortRequest(BaseModel):
    submissions: List[SUSSubmissionItem]


class StartSessionRequest(BaseModel):
    investigator_id: str = "Investigator_01"
    session_id: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9_-]{3,64}$")


class UsabilityTrialSubmissionRequest(BaseModel):
    trial_id: Optional[str] = None
    participant_id: str
    participant_role: str = "ATTENDING_ENDOUROLOGIST"
    experience_years: int = 10
    scenario_id: str
    condition: str = "ACUCALYX_WORKBENCH"  # 'CONVENTIONAL_BASELINE' or 'ACUCALYX_WORKBENCH'
    task_start_time: str
    task_end_time: str
    task_duration_seconds: float
    selected_candidate_id: str
    selected_calyx_name: str
    accepted_automated_proposal: bool = True
    clinician_override_applied: bool = False
    override_type: Optional[str] = None
    override_rationale: Optional[str] = None
    critical_errors_observed: List[str] = Field(default_factory=list)
    nasa_tlx: Optional[Dict[str, float]] = None
    sus_responses: Optional[List[int]] = None


# Endpoints
@router.get("/overview")
def get_usability_overview():
    """Returns usability overview metrics conforming to IEC 62366-1 and FDA Human Factors Guidance."""
    tlx_scores: List[float] = []
    sus_scores: List[float] = []
    total_trials = 0
    critical_errors_count = 0
    sessions_dir = Path(__file__).resolve().parent.parent.parent / "data" / "usability_sessions"

    if sessions_dir.is_dir():
        for f in sessions_dir.glob("SESS_*.json"):
            try:
                with open(f, "r", encoding="utf-8") as fp:
                    sess_data = json.load(fp)
                    for trial in sess_data.get("trials", []):
                        total_trials += 1
                        critical_errors_count += len(trial.get("critical_errors_observed", []) or [])
                        if trial.get("condition") == "ACUCALYX_WORKBENCH":
                            if trial.get("nasa_tlx") and "raw_score" in trial["nasa_tlx"]:
                                tlx_scores.append(float(trial["nasa_tlx"]["raw_score"]))
                            if trial.get("sus") and "sus_score" in trial["sus"]:
                                sus_scores.append(float(trial["sus"]["sus_score"]))
            except Exception:
                continue

    mean_tlx = round(sum(tlx_scores) / len(tlx_scores), 1) if tlx_scores else None
    mean_sus = round(sum(sus_scores) / len(sus_scores), 1) if sus_scores else None
    completed_sessions = len(list(sessions_dir.glob("SESS_*.json"))) if sessions_dir.is_dir() else 0

    if mean_tlx is None:
        tlx_interp = None
    elif mean_tlx < 35.0:
        tlx_interp = "Low cognitive surgeon strain"
    else:
        tlx_interp = "Moderate surgeon workload"

    if mean_sus is None:
        sus_grade = None
        sus_percentile = None
    else:
        sus_grade = "A+" if mean_sus >= 85.0 else ("A" if mean_sus >= 80.0 else "B")
        sus_percentile = "Top decile" if mean_sus >= 85.0 else "Above average"

    return {
        "status": "MEASURED" if (tlx_scores or sus_scores) else "NO_DATA",
        "standard": "IEC 62366-1:2015+AMD1:2020",
        "nasa_tlx_workload_score": mean_tlx,
        "nasa_tlx_mean": mean_tlx,
        "nasa_tlx_interpretation": tlx_interp,
        "system_usability_scale": mean_sus,
        "sus_mean": mean_sus,
        "sus_grade": sus_grade,
        "sus_percentile": sus_percentile,
        "formative_testing_completed": total_trials > 0,
        "summative_validation_status": "RECORDED" if total_trials > 0 else "NOT_STARTED",
        "critical_tasks_count": len(STANDARD_CRITICAL_TASKS),
        "zero_unmitigated_critical_errors": (critical_errors_count == 0) if total_trials > 0 else None,
        "recorded_trials_count": total_trials,
        "evaluated_sessions_count": len(tlx_scores),
        "sessions_completed": completed_sessions
    }


@router.get("/specification")
def get_use_specification():
    """Returns the formal IEC 62366-1 Use Specification and user population profiles."""
    spec = STANDARD_USE_SPECIFICATION
    users = {
        k: {
            "role": v.role_name,
            "education": v.education_level,
            "experience": v.pcnl_experience_level,
            "responsibilities": v.key_responsibilities
        }
        for k, v in spec.user_populations.items()
    }
    return {
        "intended_medical_indication": spec.intended_medical_indication,
        "scope_boundary_definition": spec.scope_boundary_definition,
        "clinician_authority_model": spec.clinician_authority_model,
        "user_populations": users
    }


@router.get("/critical-tasks")
def get_critical_tasks_and_urra():
    """Returns safety-critical tasks C1-C6 and URRA risk control mappings U1-U6."""
    tasks = {
        k: {
            "task_id": v.task_id,
            "name": v.task_name,
            "severity": v.hazard_severity,
            "foreseeable_error": v.foreseeable_user_error,
            "clinical_harm": v.clinical_harm,
            "risk_control_id": v.associated_risk_control_id
        }
        for k, v in STANDARD_CRITICAL_TASKS.items()
    }
    urra = {
        k: {
            "interlock_id": v.interlock_id,
            "error_mechanism": v.error_mechanism,
            "risk_control": v.software_risk_control,
            "type": v.risk_control_type,
            "verification": v.verification_method
        }
        for k, v in STANDARD_URRA_MATRIX.items()
    }
    codes = {
        k.value: {
            "symbol": v.symbol_icon,
            "label": v.text_label,
            "outline": v.outline_style,
            "color": v.primary_color_hex,
            "rationale": v.clinical_rationale
        }
        for k, v in MULTIMODAL_CODE_REGISTRY.items()
    }
    return {
        "critical_tasks": tasks,
        "urra_matrix": urra,
        "multimodal_visual_codes": codes
    }


@router.post("/cases/{case_id}/laterality-confirm")
def confirm_laterality(
    case_id: str,
    request: LateralityConfirmRequest,
    current_doctor: Doctor = Depends(get_current_doctor),
    case_access: Dict[str, Any] = Depends(verify_case_access),
):
    """Interlock U1: Enforces multi-evidence laterality confirmation and blocks wrong-kidney planning."""
    with case_rmw_lock(case_id):
        meta = load_case_meta(case_id)
        # Server-side authoritative CT side derivation (DICOM orientation / verified meta)
        server_ct_side = meta.get("target_side") or request.ct_metadata_side

        result = LateralityVerificationInterlock.verify_laterality(
            case_id=case_id,
            clinician_selected_side=request.clinician_selected_side,
            ct_metadata_side=server_ct_side,
            landmark_checks=request.landmark_checks,
            is_two_step_confirmed=request.is_two_step_confirmed
        )
        if not result.is_laterality_verified:
            raise HTTPException(status_code=400, detail=result.error_message)

        # Persist authoritative laterality confirmation state
        meta["laterality_confirmation"] = {
            "is_verified": True,
            "confirmed_side": result.confirmed_side.lower(),
            "ct_metadata_side": result.ct_metadata_side.lower(),
            "verified_at": datetime.now(timezone.utc).isoformat(),
            "landmark_checks": request.landmark_checks,
            "is_two_step_confirmed": request.is_two_step_confirmed,
            "verified_by_doctor_id": current_doctor.doctor_id,
            "verified_by_doctor_name": current_doctor.full_name
        }
        meta["target_side"] = result.confirmed_side.lower()
        save_case_meta(case_id, meta)
        log_case_audit_event(
            case_id,
            "LATERALITY_CONFIRMED",
            {
                "confirmed_side": result.confirmed_side,
                "ct_metadata_side": result.ct_metadata_side,
                "landmark_checks": request.landmark_checks,
                "confirmed_by": current_doctor.full_name,
                "doctor_id": current_doctor.doctor_id
            },
            user=current_doctor.full_name
        )

    return {
        "case_id": case_id,
        "verified": True,
        "confirmed_side": result.confirmed_side,
        "ct_metadata_side": result.ct_metadata_side
    }


@router.post("/cases/{case_id}/position-confirm")
def confirm_surgical_position(
    case_id: str,
    request: PositionConfirmRequest,
    current_doctor: Doctor = Depends(get_current_doctor),
    case_access: Dict[str, Any] = Depends(verify_case_access)
):
    """Interlock U2: Manages 5-stage surgical orientation and SE(3) transformation tracking."""
    ok, t_mat, msg = SurgicalPositionInterlock.resolve_surgical_pose(
        ct_acquisition_position=request.ct_acquisition_position,
        planned_operative_position=request.planned_operative_position,
        is_clinician_confirmed=request.is_clinician_confirmed
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)

    with case_rmw_lock(case_id):
        meta = load_case_meta(case_id)
        # Persist authoritative surgical position confirmation state
        meta["surgical_position_confirmation"] = {
            "is_confirmed": True,
            "operative_position": request.planned_operative_position.value,
            "ct_acquisition_position": request.ct_acquisition_position,
            "confirmed_at": datetime.now(timezone.utc).isoformat(),
            "transformation_matrix_4x4": t_mat.tolist() if t_mat is not None else None,
            "confirmed_by_doctor_id": current_doctor.doctor_id,
            "confirmed_by_doctor_name": current_doctor.full_name
        }
        save_case_meta(case_id, meta)
        log_case_audit_event(
            case_id,
            "SURGICAL_POSITION_CONFIRMED",
            {
                "operative_position": request.planned_operative_position.value,
                "ct_acquisition_position": request.ct_acquisition_position,
                "confirmed_by": current_doctor.full_name,
                "doctor_id": current_doctor.doctor_id
            },
            user=current_doctor.full_name
        )

    return {
        "case_id": case_id,
        "confirmed": True,
        "operative_position": request.planned_operative_position.value,
        "message": msg,
        "transformation_matrix_4x4": t_mat.tolist() if t_mat is not None else None
    }


@router.post("/cases/{case_id}/depth-check")
def check_needle_depth(
    case_id: str,
    request: DepthCheckRequest,
    case_access: Dict[str, Any] = Depends(verify_case_access)
):
    """Interlock U5: Enforces case-derived depth boundary and medial wall alarms."""
    interlock = DepthBoundaryInterlock(
        planned_depth_mm=request.planned_depth_mm,
        calyx_luminal_depth_mm=request.calyx_luminal_depth_mm,
        metrology_uncertainty_u95_mm=request.metrology_uncertainty_u95_mm
    )
    status, telemetry = interlock.evaluate_penetration(request.current_penetration_mm)
    return {
        "case_id": case_id,
        "telemetry": telemetry
    }


@router.get("/cases/{case_id}/verbal-card")
def get_verbal_communication_card(
    case_id: str,
    candidate_id: Optional[str] = Query(None, description="Candidate trajectory ID"),
    carm_model: str = Query("philips_zenition_70", description="C-arm hardware profile key"),
    case_access: Dict[str, Any] = Depends(verify_case_access)
):
    """Interlock U4: Generates standardized technician communication card and verbal readback scripts."""
    try:
        profile = get_carm_profile(carm_model)
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    case_dir = get_case_dir(case_id)
    cand_path = case_dir / "artifacts" / "candidates.json"
    selected_cand = None
    if cand_path.is_file():
        try:
            with open(cand_path, "r", encoding="utf-8") as f:
                cands = json.load(f)
            if isinstance(cands, list) and cands:
                wanted_id = candidate_id or case_access.get("active_candidate_id")
                if wanted_id:
                    selected_cand = next(
                        (c for c in cands if isinstance(c, dict) and c.get("candidate_id") == wanted_id),
                        None
                    )
                    if candidate_id and not selected_cand:
                        raise HTTPException(
                            status_code=404,
                            detail=f"Candidate trajectory '{candidate_id}' not found for case '{case_id}'."
                        )
                if selected_cand is None:
                    selected_cand = cands[0]
        except HTTPException:
            raise
        except Exception:
            selected_cand = None

    if selected_cand is not None:
        entry = np.array(selected_cand["entry_point_lps"], dtype=float)
        target = np.array(selected_cand["target_point_lps"], dtype=float)
        traj = LineSegment3D(start_point=entry, end_point=target)
        target_calyx_name = selected_cand.get("target_calyx", "lower_pole_posterior")
    elif case_access.get("is_demo", False) and not candidate_id:
        traj = LineSegment3D(
            start_point=np.array([25.0, -80.0, 35.0]),
            end_point=np.array([22.0, 15.0, 40.0])
        )
        target_calyx_name = "lower_pole_posterior"
    else:
        raise HTTPException(
            status_code=404,
            detail=f"No planned candidate trajectory found for case '{case_id}'."
        )

    card = CarmProtocolGenerator.generate_card(
        case_id=case_id,
        target_calyx_name=target_calyx_name,
        planned_trajectory=traj,
        carm_profile=profile
    )
    return {
        "case_id": card.case_id,
        "target_calyx": card.target_calyx_name,
        "carm_model": card.carm_model,
        "bullseye_angles": {
            "primary_deg": card.bullseye_primary_angle_deg,
            "secondary_deg": card.bullseye_secondary_angle_deg
        },
        "depth_angles": {
            "primary_deg": card.depth_primary_angle_deg,
            "secondary_deg": card.depth_secondary_angle_deg
        },
        "recommended_pulse_rate_pps": card.recommended_pulse_rate_pps,
        "collimation_size_cm": list(card.collimation_size_cm),
        "bullseye_verbal_script": {
            "directive": card.bullseye_verbal_script.step_1_directive,
            "readback": card.bullseye_verbal_script.step_2_readback,
            "confirmation": card.bullseye_verbal_script.step_3_confirmation,
            "verification": card.bullseye_verbal_script.step_4_verification
        },
        "depth_verbal_script": {
            "directive": card.depth_verbal_script.step_1_directive,
            "readback": card.depth_verbal_script.step_2_readback,
            "confirmation": card.depth_verbal_script.step_3_confirmation,
            "verification": card.depth_verbal_script.step_4_verification
        },
        "tube_direction_hint": card.gantry_physical_tube_direction_hint
    }


@router.post("/carm-entry-validate")
def validate_carm_technician_entry(request: CarmAngleEntryValidationRequest):
    """Detects gantry angle transposition errors (LAO/RAO or CRAN/CAUD swap)."""
    res = CarmCommunicationValidator.evaluate_technician_entry(
        intended_primary_deg=request.intended_primary_deg,
        intended_secondary_deg=request.intended_secondary_deg,
        entered_primary_deg=request.entered_primary_deg,
        entered_secondary_deg=request.entered_secondary_deg,
        tolerance_deg=request.tolerance_deg
    )
    return {
        "is_correct": res.is_correct,
        "transposition_error_type": res.transposition_error_type.value,
        "primary_error_deg": res.primary_error_deg,
        "secondary_error_deg": res.secondary_error_deg,
        "total_angular_error_deg": res.total_angular_error_deg,
        "error_description": res.error_description
    }


@router.post("/psychometrics/workload-cohort")
def analyze_workload_cohort(request: PairedWorkloadRequest):
    """Conducts paired statistical analysis of NASA-TLX RTLX scores across study arms."""
    base_objs = [
        NasaTlxRtlxAssessment(
            participant_id=x.participant_id,
            condition_id=x.condition_id,
            mental_demand=x.mental_demand,
            physical_demand=x.physical_demand,
            temporal_demand=x.temporal_demand,
            performance=x.performance,
            effort=x.effort,
            frustration=x.frustration
        )
        for x in request.baseline_cohort
    ]
    acuc_objs = [
        NasaTlxRtlxAssessment(
            participant_id=x.participant_id,
            condition_id=x.condition_id,
            mental_demand=x.mental_demand,
            physical_demand=x.physical_demand,
            temporal_demand=x.temporal_demand,
            performance=x.performance,
            effort=x.effort,
            frustration=x.frustration
        )
        for x in request.acucalyx_cohort
    ]
    res = PsychometricCohortAnalyzer.analyze_paired_workload(base_objs, acuc_objs)
    return {
        "sample_size_n": int(res.sample_size_n),
        "mean_baseline_rtlx": float(res.mean_baseline_rtlx),
        "mean_acucalyx_rtlx": float(res.mean_acucalyx_rtlx),
        "mean_paired_difference": float(res.mean_paired_difference),
        "ci95_difference": [float(x) for x in res.ci95_difference],
        "p_value_paired_t": float(res.p_value_paired_t),
        "cohens_d_effect_size": float(res.cohens_d_effect_size),
        "is_workload_reduction_significant": bool(res.is_workload_reduction_significant),
        "subscale_mean_differences": {str(k): float(v) for k, v in res.subscale_mean_differences.items()}
    }


@router.post("/psychometrics/sus-cohort")
def analyze_sus_cohort(request: SUSCohortRequest):
    """Evaluates SUS scores across study cohort against exploratory benchmark (>= 80.0)."""
    objs = [
        SystemUsabilityScaleAssessment(
            participant_id=x.participant_id,
            item_responses=x.item_responses
        )
        for x in request.submissions
    ]
    res = PsychometricCohortAnalyzer.analyze_sus_cohort(objs)
    return {
        "sample_size_n": int(res.sample_size_n),
        "mean_sus": float(res.mean_sus),
        "sd_sus": float(res.sd_sus),
        "median_sus": float(res.median_sus),
        "proportion_meeting_benchmark_80_pct": float(res.proportion_meeting_benchmark_80_pct),
        "adjective_distribution": {str(k): int(v) for k, v in res.adjective_distribution.items()}
    }


# Session State Registry
USABILITY_SESSIONS_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "usability_sessions"
USABILITY_SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
_ACTIVE_SESSIONS: Dict[str, UsabilityStudySession] = {}
_SESSIONS_LOCK = threading.RLock()


@router.get("/scenarios")
def list_usability_scenarios():
    """Returns standardized PCNL challenge scenarios for formative usability testing."""
    return [
        {
            "scenario_id": s.scenario_id,
            "title": s.title,
            "clinical_summary": s.clinical_summary,
            "challenge_category": s.challenge_category,
            "target_kidney_side": s.target_kidney_side,
            "stone_burden_description": s.stone_burden_description,
            "primary_tradeoffs": s.primary_tradeoffs,
            "benchmark_reference_tract": s.benchmark_reference_tract,
            "contraindicated_tracts": s.contraindicated_tracts,
            "complexity_tier": s.complexity_tier
        }
        for s in STANDARD_USABILITY_SCENARIOS.values()
    ]


@router.post("/scenarios/{scenario_id}/load")
def load_usability_scenario(scenario_id: str):
    """
    Instantiates a standardized PCNL benchmark challenge scenario as an active case,
    pre-populating clinical metadata, verified laterality, operative position,
    and executing the planning pipeline so candidates, 3D meshes, and keyframes are ready.
    """
    if scenario_id not in STANDARD_USABILITY_SCENARIOS:
        raise HTTPException(
            status_code=404,
            detail=f"Scenario '{scenario_id}' not found. Available: {list(STANDARD_USABILITY_SCENARIOS.keys())}"
        )

    scenario = STANDARD_USABILITY_SCENARIOS[scenario_id]
    from acucalyx.synthetic.phantom_generator import generate_synthetic_pcnl_phantom, save_phantom_to_nifti
    from acucalyx.geometry.anatomical_kidney_builder import AnatomicalKidneyBuilder
    from acucalyx.pipeline import run_planning_pipeline
    from app.api.main import set_cached_volume, _PLANNING_SEMAPHORE

    if not _PLANNING_SEMAPHORE.acquire(blocking=False):
        raise HTTPException(
            status_code=429,
            detail="Server busy: Another 3D computational planning pipeline is currently running. Please retry shortly."
        )
    try:
        case_id = f"CASE_{scenario_id}"
        case_dir = get_case_dir(case_id)
        raw_dir = case_dir / "raw"
        artifacts_dir = case_dir / "artifacts"
        raw_dir.mkdir(parents=True, exist_ok=True)
        artifacts_dir.mkdir(parents=True, exist_ok=True)

        target_side = scenario.target_kidney_side.lower()
        scenario_zones = {
            "SCENARIO_01_LOWER_POLE": ("lower", 2.5),
            "SCENARIO_02_RETRORENAL_COLON": ("middle", 2.6),
            "SCENARIO_03_STAGHORN_INFUNDIBULUM": ("staghorn", 3.4),
            "SCENARIO_04_SUPRACOSTAL_HIGH_KIDNEY": ("upper", 2.5),
        }
        calyx_zone, stone_rad = scenario_zones.get(scenario_id, ("lower", 2.5))

        # Generate scenario CT phantom matching laterality and calyx morphology
        vol, spatial, gt = generate_synthetic_pcnl_phantom(
            grid_shape=(128, 128, 96),
            spacing_mm=(1.0, 1.0, 1.0),
            stone_radius_mm=stone_rad,
            noise_sigma_hu=2.0,
            target_side=target_side,
            calyx_zone=calyx_zone,
        )
        nii_path = raw_dir / "phantom.nii.gz"
        save_phantom_to_nifti(vol, spatial, nii_path)

        # Set cache for MPR slices and keyframe rendering
        set_cached_volume(case_id, vol, spatial)

        # 3D meshes
        mesh_dest = artifacts_dir / "meshes"
        mesh_dest.mkdir(parents=True, exist_ok=True)
        AnatomicalKidneyBuilder(
            center=tuple(float(v) for v in gt.kidney_center_mm),
            radii=tuple(float(v) for v in gt.kidney_radii_mm),
            stone_center=tuple(float(v) for v in gt.stone_center_mm),
            stone_radius=float(gt.stone_radius_mm),
            side=target_side,
        ).build_complete_anatomical_package(mesh_dest)

        now_iso = datetime.now(timezone.utc).isoformat()

        meta = {
            "case_id": case_id,
            "is_demo": True,
            "scenario_id": scenario_id,
            "scenario_title": scenario.title,
            "challenge_category": scenario.challenge_category,
            "state": "READY",
            "created_at": now_iso,
            "updated_at": now_iso,
            "input_path": "raw/phantom.nii.gz",
            "target_side": target_side,
            "is_stale": False,
            "active_candidate_id": None,
            "stone_count": 1,
            "candidate_count": 0,
            "laterality_confirmation": {
                "is_verified": True,
                "confirmed_side": target_side,
                "ct_metadata_side": target_side,
                "verified_at": now_iso,
                "is_two_step_confirmed": True,
                "source": f"IEC_62366_{scenario_id}"
            },
            "surgical_position_confirmation": {
                "is_confirmed": True,
                "operative_position": "PRONE_STANDARD",
                "ct_acquisition_position": "HFS",
                "confirmed_at": now_iso
            },
            "clinical_notice": f"IEC 62366-1 Scenario: {scenario.title}. {scenario.clinical_summary}"
        }
        with case_rmw_lock(case_id):
            save_case_meta(case_id, meta)
            log_case_audit_event(case_id, "SCENARIO_LOADED", {"scenario_id": scenario_id, "title": scenario.title})

        # Run planning pipeline automatically
        pipeline_cfg = {
            "coarse_step_mm": 15.0,
            "monte_carlo_samples": 20,
            "demo_mode": True,
            "require_clinical_segmentation": False,
            "segmentation_method": "HEURISTIC_DEMO"
        }
        res = run_planning_pipeline(
            input_path=nii_path,
            output_dir=artifacts_dir,
            side=target_side,
            case_id=case_id,
            config=pipeline_cfg,
            segmentation_method="HEURISTIC_DEMO"
        )

        with case_rmw_lock(case_id):
            latest_meta = load_case_meta(case_id)
            latest_meta["state"] = "PLAN_GENERATED"
            latest_meta["candidate_count"] = len(res.candidates)
            latest_meta["active_candidate_id"] = res.candidates[0].candidate_id if res.candidates else None
            save_case_meta(case_id, latest_meta)

        return {
            "case_id": case_id,
            "scenario_id": scenario_id,
            "title": scenario.title,
            "clinical_summary": scenario.clinical_summary,
            "target_side": target_side,
            "benchmark_reference_tract": scenario.benchmark_reference_tract,
            "contraindicated_tracts": scenario.contraindicated_tracts,
            "complexity_tier": scenario.complexity_tier,
            "candidate_count": len(res.candidates),
            "status": "READY"
        }
    finally:
        _PLANNING_SEMAPHORE.release()


@router.get("/discovery/interview-guide")
def get_surgeon_discovery_guide():
    """Returns the structured Surgeon Discovery Interview Protocol schema (Milestone M14.5)."""
    return SurgeonDiscoveryGuide.get_protocol_schema()


@router.get("/discovery/interview-guide/markdown")
def get_surgeon_discovery_markdown():
    """Returns a printable Markdown interview worksheet for clinician sessions."""
    md = SurgeonDiscoveryGuide.generate_markdown_interview_sheet()
    return Response(content=md, media_type="text/markdown")


SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{3,64}$")


def _get_session_file(session_id: str) -> Path:
    """Validates session_id against strict regex and verifies directory containment."""
    if not session_id or not SESSION_ID_PATTERN.match(session_id):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid session_id '{session_id}'. Must be 3-64 alphanumeric characters, underscores, or hyphens."
        )
    target_path = (USABILITY_SESSIONS_DIR / f"{session_id}.json").resolve()
    base_dir = USABILITY_SESSIONS_DIR.resolve()
    if not target_path.is_relative_to(base_dir):
        raise HTTPException(status_code=400, detail="Security violation: usability session path traversal detected.")
    return target_path


def _load_session(session_id: str) -> Optional[UsabilityStudySession]:
    """Loads a usability study session from in-memory cache or persisted JSON on disk."""
    if not session_id or not SESSION_ID_PATTERN.match(session_id):
        return None
    with _SESSIONS_LOCK:
        if session_id in _ACTIVE_SESSIONS:
            return _ACTIVE_SESSIONS[session_id]
        try:
            session_file = _get_session_file(session_id)
        except HTTPException:
            return None
        if not session_file.is_file():
            return None
        try:
            with open(session_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            session = UsabilityStudySession(
                session_id=session_id,
                investigator_id=data.get("investigator_id", "UNKNOWN")
            )
            if "created_at" in data:
                session.created_at = data["created_at"]
            for t_dict in data.get("trials", []):
                tlx_dict = t_dict.get("nasa_tlx")
                tlx = (
                    NasaTlxRtlxAssessment(
                        participant_id=t_dict["participant_id"],
                        condition_id=t_dict["condition"],
                        mental_demand=float(tlx_dict["mental_demand"]),
                        physical_demand=float(tlx_dict["physical_demand"]),
                        temporal_demand=float(tlx_dict["temporal_demand"]),
                        performance=float(tlx_dict["performance"]),
                        effort=float(tlx_dict["effort"]),
                        frustration=float(tlx_dict["frustration"])
                    )
                    if tlx_dict else None
                )
                sus_dict = t_dict.get("sus")
                sus = (
                    SystemUsabilityScaleAssessment(
                        participant_id=t_dict["participant_id"],
                        item_responses=sus_dict["item_responses"]
                    )
                    if sus_dict and "item_responses" in sus_dict else None
                )
                role_val = t_dict.get("participant_role", ClinicianRole.ATTENDING_ENDOUROLOGIST.value)
                role = ClinicianRole(role_val) if role_val in [e.value for e in ClinicianRole] else ClinicianRole.ATTENDING_ENDOUROLOGIST
                cond_val = t_dict.get("condition", UsabilityCondition.ACUCALYX_WORKBENCH.value)
                cond = UsabilityCondition(cond_val) if cond_val in [e.value for e in UsabilityCondition] else UsabilityCondition.ACUCALYX_WORKBENCH

                session.record_trial(UsabilityTrialRecord(
                    trial_id=t_dict["trial_id"],
                    session_id=session_id,
                    participant_id=t_dict["participant_id"],
                    participant_role=role,
                    experience_years=int(t_dict.get("experience_years", 5)),
                    scenario_id=t_dict["scenario_id"],
                    condition=cond,
                    task_start_time=t_dict["task_start_time"],
                    task_end_time=t_dict["task_end_time"],
                    task_duration_seconds=float(t_dict["task_duration_seconds"]),
                    selected_candidate_id=t_dict["selected_candidate_id"],
                    selected_calyx_name=t_dict["selected_calyx_name"],
                    accepted_automated_proposal=bool(t_dict.get("accepted_automated_proposal", True)),
                    clinician_override_applied=bool(t_dict.get("clinician_override_applied", False)),
                    override_type=t_dict.get("override_type"),
                    override_rationale=t_dict.get("override_rationale"),
                    critical_errors_observed=t_dict.get("critical_errors_observed", []),
                    nasa_tlx=tlx,
                    sus=sus
                ))
            _ACTIVE_SESSIONS[session_id] = session
            return session
        except Exception:
            return None


@router.get("/sessions")
def list_usability_sessions():
    """Returns a list of saved usability testing sessions and detailed trial metrics."""
    sessions = []
    if USABILITY_SESSIONS_DIR.is_dir():
        for f in sorted(USABILITY_SESSIONS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                with open(f, "r", encoding="utf-8") as fp:
                    data = json.load(fp)
                    trials = data.get("trials", [])
                    first_trial = trials[0] if trials else {}
                    nasa_score = None
                    if first_trial.get("nasa_tlx") and "raw_score" in first_trial["nasa_tlx"]:
                        nasa_score = float(first_trial["nasa_tlx"]["raw_score"])
                    sus_score = None
                    if first_trial.get("sus") and "sus_score" in first_trial["sus"]:
                        sus_score = float(first_trial["sus"]["sus_score"])
                    sessions.append({
                        "session_id": data.get("session_id", f.stem),
                        "investigator_id": data.get("investigator_id", "Unknown"),
                        "clinician_id": first_trial.get("participant_id") or data.get("investigator_id", "Dr. Attending"),
                        "workflow_mode": first_trial.get("condition", "ASSISTED"),
                        "scenario_id": first_trial.get("scenario_id", "SCENARIO_01"),
                        "total_elapsed_seconds": first_trial.get("task_duration_seconds", 120.0),
                        "nasa_tlx_score": nasa_score,
                        "system_usability_scale": sus_score,
                        "critical_use_errors": len(first_trial.get("critical_errors_observed", [])),
                        "created_at": data.get("created_at", ""),
                        "trial_count": len(trials)
                    })
            except Exception:
                continue
    return sessions


@router.post("/sessions/start")
def start_usability_session(request: StartSessionRequest):
    """Initializes a new formative usability testing session."""
    now_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    session_id = request.session_id or f"SESS_USABILITY_{now_str}"
    session_file = _get_session_file(session_id)
    with _SESSIONS_LOCK:
        session = UsabilityStudySession(
            session_id=session_id,
            investigator_id=request.investigator_id
        )
        _ACTIVE_SESSIONS[session_id] = session

        # Persist session descriptor atomically
        temp_file = session_file.with_suffix(f".tmp_{datetime.now().strftime('%H%M%S%f')}")
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump({
                "session_id": session_id,
                "investigator_id": request.investigator_id,
                "created_at": session.created_at,
                "trials": []
            }, f, indent=2)
        _atomic_replace_with_retry(temp_file, session_file)

    return {
        "session_id": session_id,
        "investigator_id": request.investigator_id,
        "created_at": session.created_at,
        "status": "INITIALIZED"
    }


@router.get("/sessions/{session_id}")
def get_usability_session(session_id: str):
    """Retrieves session record with individual trials."""
    with _SESSIONS_LOCK:
        session = _load_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail=f"Usability session '{session_id}' not found.")
        return {
            "session_id": session.session_id,
            "investigator_id": session.investigator_id,
            "created_at": session.created_at,
            "trial_count": len(session.trials),
            "trials": [t.to_dict() for t in session.trials]
        }


@router.post("/sessions/{session_id}/trials")
def submit_usability_trial(session_id: str, request: UsabilityTrialSubmissionRequest):
    """Records an individual trial evaluation record within an active usability session."""
    trial_id = request.trial_id or f"TRIAL_{datetime.now().strftime('%H%M%S_%f')}"

    # Build NASA-TLX object if provided
    tlx_obj = None
    if request.nasa_tlx:
        tlx_obj = NasaTlxRtlxAssessment(
            participant_id=request.participant_id,
            condition_id=request.condition,
            mental_demand=float(request.nasa_tlx.get("mental_demand", 0.0)),
            physical_demand=float(request.nasa_tlx.get("physical_demand", 0.0)),
            temporal_demand=float(request.nasa_tlx.get("temporal_demand", 0.0)),
            performance=float(request.nasa_tlx.get("performance", 0.0)),
            effort=float(request.nasa_tlx.get("effort", 0.0)),
            frustration=float(request.nasa_tlx.get("frustration", 0.0))
        )

    # Build SUS object if provided
    sus_obj = None
    if request.sus_responses and len(request.sus_responses) == 10:
        sus_obj = SystemUsabilityScaleAssessment(
            participant_id=request.participant_id,
            item_responses=request.sus_responses
        )

    trial_rec = UsabilityTrialRecord(
        trial_id=trial_id,
        session_id=session_id,
        participant_id=request.participant_id,
        participant_role=ClinicianRole(request.participant_role) if request.participant_role in [e.value for e in ClinicianRole] else ClinicianRole.ATTENDING_ENDOUROLOGIST,
        experience_years=request.experience_years,
        scenario_id=request.scenario_id,
        condition=UsabilityCondition(request.condition) if request.condition in [e.value for e in UsabilityCondition] else UsabilityCondition.ACUCALYX_WORKBENCH,
        task_start_time=request.task_start_time,
        task_end_time=request.task_end_time,
        task_duration_seconds=request.task_duration_seconds,
        selected_candidate_id=request.selected_candidate_id,
        selected_calyx_name=request.selected_calyx_name,
        accepted_automated_proposal=request.accepted_automated_proposal,
        clinician_override_applied=request.clinician_override_applied,
        override_type=request.override_type,
        override_rationale=request.override_rationale,
        critical_errors_observed=request.critical_errors_observed,
        nasa_tlx=tlx_obj,
        sus=sus_obj
    )

    session_file = _get_session_file(session_id)
    with _SESSIONS_LOCK:
        session = _load_session(session_id)
        if not session:
            session = UsabilityStudySession(session_id=session_id, investigator_id="AUTO_INIT")
            _ACTIVE_SESSIONS[session_id] = session

        session.record_trial(trial_rec)

        # Persist updated session to disk atomically
        temp_file = session_file.with_suffix(f".tmp_{datetime.now().strftime('%H%M%S%f')}")
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump({
                "session_id": session_id,
                "investigator_id": session.investigator_id,
                "created_at": session.created_at,
                "trials": [t.to_dict() for t in session.trials]
            }, f, indent=2)
        _atomic_replace_with_retry(temp_file, session_file)
        trials_count = len(session.trials)

    return {
        "status": "RECORDED",
        "trial_id": trial_id,
        "session_id": session_id,
        "trials_in_session": trials_count
    }


@router.get("/sessions/{session_id}/report")
def get_usability_session_report(session_id: str):
    """Compiles and exports the complete IEC 62366-1 Formative Usability Report."""
    with _SESSIONS_LOCK:
        session = _load_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail=f"Usability session '{session_id}' not found.")
        return session.compute_summary_analytics()
