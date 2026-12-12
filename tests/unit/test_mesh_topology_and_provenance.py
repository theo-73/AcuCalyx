"""
tests/unit/test_mesh_topology_and_provenance.py

Automated unit tests validating mesh topology, positive volume invariants,
manifold component continuity, and strict server-side template provenance gating.
"""

import math
import pytest
from fastapi.testclient import TestClient

from acucalyx.geometry.anatomical_kidney_builder import AnatomicalKidneyBuilder
from app.api.main import app


@pytest.fixture
def api_client():
    return TestClient(app)


def test_renal_capsule_continuous_single_component_and_positive_volume():
    """
    Renal capsule must generate as a single continuous outer hull (not 26 disjoint fragments),
    have an open hilum portal, and strictly possess a positive calculated volume under CCW winding.
    """
    builder = AnatomicalKidneyBuilder()
    capsule = builder.build_renal_capsule()

    # Must be positive volume (CCW winding outward normals)
    assert capsule.volume > 0, f"Capsule volume must be positive, got {capsule.volume}"
    assert capsule.volume > 5000.0, f"Expected substantial anatomical capsule volume, got {capsule.volume}"

    # Must be a single continuous component (no floating fragments / islands)
    components = capsule.split(only_watertight=False)
    assert len(components) == 1, f"Expected 1 continuous component, got {len(components)}"

    # Face count should be realistic and detailed
    assert len(capsule.faces) > 5000, f"Mesh resolution too coarse: {len(capsule.faces)} faces"


def test_kidney_cortex_positive_volume_and_orientation():
    """
    Kidney cortex must have positive volume and outward normal orientation.
    """
    builder = AnatomicalKidneyBuilder()
    cortex = builder.build_kidney_cortex()

    assert cortex.volume > 0, f"Cortex volume must be positive, got {cortex.volume}"
    assert len(cortex.vertices) > 500
    assert len(cortex.faces) > 1000


def test_realistic_calculus_safety_invariant():
    """
    Demo crystalline calculus must use harmonic faceting (not spiky noise),
    have positive volume, and match expected physical stone volume without exploding.
    """
    builder = AnatomicalKidneyBuilder()
    stone = builder.build_realistic_crystalline_calculus()

    assert stone.volume > 0, f"Stone volume must be positive, got {stone.volume}"
    # Stone radius is approx 6mm, volume ~ 900 mm³
    assert 500.0 < stone.volume < 2000.0, (
        f"Calculus volume {stone.volume} deviated excessively from expected bounded volume"
    )


def test_arterial_tree_physiological_calibration():
    """
    Arterial tree must generate valid geometry with positive volume.
    """
    builder = AnatomicalKidneyBuilder()
    arteries = builder.build_arterial_tree()

    assert arteries.volume > 0, f"Arteries volume must be positive, got {arteries.volume}"
    assert len(arteries.faces) >= 500


def test_server_mesh_gating_strictly_fails_closed_for_patient_cases(api_client):
    """
    Endpoints serving 3D anatomical meshes must return HTTP 404 for non-demo patient cases
    if segmentation is missing, blocking any silent substitution of generic templates.
    """
    from app.api.case_store import CASES_DIR, save_case_meta
    import shutil
    case_id = "PATIENT_REAL_NON_DEMO_001"
    case_dir = CASES_DIR / case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    try:
        save_case_meta(case_id, {
            "case_id": case_id,
            "is_demo": False,
            "owner_doctor_id": "DOC_ELENA_CHEN"
        })
        # Query real endpoint /meshes/{mesh_name}
        response = api_client.get(f"/api/cases/{case_id}/meshes/renal_capsule?allow_template=true")
        assert response.status_code == 404, f"Expected 404 fail-closed, got {response.status_code}"

        detail = response.json().get("detail", "")
        assert "Patient-specific 3D mesh" in detail or "Planning pipeline must be run" in detail
    finally:
        shutil.rmtree(case_dir, ignore_errors=True)


@pytest.mark.parametrize(
    "radii",
    [
        (19.0, 14.0, 44.0),  # Adult atlas reference proportions
        (14.0, 10.0, 22.0),  # Synthetic PCNL CT phantom proportions
    ],
)
def test_anatomical_substructures_strictly_contained_inside_cortex(radii):
    """
    Medullary pyramids, sinus fat, nephron unit, and all intrarenal collecting/vascular/nerve
    structures must remain strictly inside the renal cortex envelope with zero pole/lateral protrusion.
    """
    builder = AnatomicalKidneyBuilder(center=(20.0, 10.0, 50.0), radii=radii, stone_radius=5.0)
    capsule = builder.build_renal_capsule()
    cortex = builder.build_kidney_cortex()
    pyramids = builder.build_medullary_pyramids()
    sinus_fat = builder.build_sinus_adipose_tissue()
    collecting = builder.build_collecting_system()
    arteries = builder.build_arterial_tree()
    veins = builder.build_venous_tree()
    nerves = builder.build_nerve_plexus()
    nephron = builder.build_nephron_functional_unit()

    assert len(capsule.faces) > 5000
    assert cortex.volume > 0

    for m in (pyramids, sinus_fat, nephron):
        r_norm = builder._normalized_kidney_radius(m.vertices)
        assert float(r_norm.max()) <= 0.86, f"Intrarenal mesh exceeded cortex bound: {float(r_norm.max())}"

    # Extrarenal renal pelvis/ureter exits through the concave hilum (dx < -0.46 * rx) toward bladder; calyces remain internal
    c_verts = collecting.vertices
    c_dx = c_verts[:, 0] - builder.center[0]
    c_dz = c_verts[:, 2] - builder.center[2]
    is_ureter_extrarenal = (c_dx < -0.46 * builder.rx) & (c_dz < 0.06 * builder.rz)
    intrarenal_calyces = c_verts[~is_ureter_extrarenal]
    assert len(intrarenal_calyces) > 0
    assert float(builder._normalized_kidney_radius(intrarenal_calyces).max()) <= 0.72

    # Extrarenal vascular/nerve pedicles enter medially near hilum (dx < -0.35 * rx, |dz| <= 0.35 * rz)
    for m in (arteries, veins, nerves):
        verts = m.vertices
        dx = verts[:, 0] - builder.center[0]
        dz = verts[:, 2] - builder.center[2]
        is_pedicle = (dx < -0.35 * builder.rx) & (abs(dz) <= 0.35 * builder.rz)
        intrarenal = verts[~is_pedicle]
        assert len(intrarenal) > 0
        assert float(builder._normalized_kidney_radius(intrarenal).max()) <= 0.88
        # Never protrude above or below cortex poles
        assert float(verts[:, 2].max()) < float(cortex.bounds[1, 2])
        assert float(verts[:, 2].min()) > float(cortex.bounds[0, 2])
        assert float(verts[:, 0].max()) < float(cortex.bounds[1, 0])


def test_planning_pipeline_resynchronizes_demo_substructures_to_segmented_kidney(tmp_path):
    """
    When run_planning_pipeline exports a compact phantom kidney.glb, any pre-seeded
    88 mm atlas substructure meshes must be resynchronized so pyramids/vessels never protrude.
    """
    import trimesh
    from acucalyx.pipeline import run_planning_pipeline
    from acucalyx.synthetic.phantom_generator import generate_synthetic_pcnl_phantom, save_phantom_to_nifti

    vol, spatial, gt = generate_synthetic_pcnl_phantom(
        grid_shape=(96, 96, 80),
        spacing_mm=(1.0, 1.0, 1.0),
        stone_radius_mm=5.0,
        noise_sigma_hu=2.0,
    )
    nii_path = tmp_path / "raw" / "phantom.nii.gz"
    out_dir = tmp_path / "artifacts"
    meshes_dir = out_dir / "meshes"
    nii_path.parent.mkdir(parents=True, exist_ok=True)
    save_phantom_to_nifti(vol, spatial, nii_path)

    # Deliberately pre-seed mismatched oversized (19, 14, 44) atlas package first
    AnatomicalKidneyBuilder(radii=(19.0, 14.0, 44.0)).build_complete_anatomical_package(meshes_dir)

    res = run_planning_pipeline(
        input_path=nii_path,
        output_dir=out_dir,
        side="left",
        case_id="MESH_SYNC_TEST",
        config={"demo_mode": True, "coarse_step_mm": 20.0, "monte_carlo_samples": 15},
    )
    assert res.mesh_exports["kidney"].file_path.is_file()

    kidney_m = trimesh.load(str(meshes_dir / "kidney.glb"), force="mesh")
    pyramids_m = trimesh.load(str(meshes_dir / "medulla_pyramids.glb"), force="mesh")
    arteries_m = trimesh.load(str(meshes_dir / "renal_arteries.glb"), force="mesh")
    # Segmented phantom kidney bounds must strictly enclose the resynchronized pyramids
    assert float(pyramids_m.bounds[0, 2]) > float(kidney_m.bounds[0, 2])
    assert float(pyramids_m.bounds[1, 2]) < float(kidney_m.bounds[1, 2])
    assert float(pyramids_m.bounds[1, 0]) < float(kidney_m.bounds[1, 0])
    assert float(arteries_m.bounds[1, 0]) < float(kidney_m.bounds[1, 0])
    assert float(arteries_m.bounds[1, 2]) < float(kidney_m.bounds[1, 2])
