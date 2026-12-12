<div align="center">

# AcuCalyx™ (KidneyStone 3D)
### PCNL Access Planning Workbench: Computational Geometry, Anatomical Hazard Analysis & Multi-Tract Simulation for Percutaneous Nephrolithotomy (PCNL)

[![Python 3.10–3.13](https://img.shields.io/badge/Python-3.10%2B%20(CI%3A%203.11%20%7C%203.12%20%7C%203.13)-blue.svg?logo=python&logoColor=white)](./pyproject.toml)
[![Tests Passing](https://img.shields.io/badge/Tests-472%2F472%20Passing-brightgreen.svg?logo=pytest&logoColor=white)](./tests)
[![Target Regulatory Architecture](https://img.shields.io/badge/Target%20Pathway-FDA%20Class%20II%20(LLZ)%20CDS-informational.svg)](./docs/regulatory)
[![Target Software Standard](https://img.shields.io/badge/Target%20Standard-IEC%2062304%20Class%20B%20DHF-blueviolet.svg)](./docs/regulatory/04_IEC_62304_SOFTWARE_LIFECYCLE_AND_SOUP.md)
[![HIPAA De-ID](https://img.shields.io/badge/HIPAA%20%2F%20PS%203.15-Cryptographic%20PHI%20Guard-success.svg)](./src/acucalyx/cybersecurity/phi_guard.py)
[![WebGL 3D](https://img.shields.io/badge/Viewer-Three.js%200.160%20%2B%20Vite%205-orange.svg?logo=three.js&logoColor=white)](./app/frontend)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI%20(82%20Endpoints)-009688.svg?logo=fastapi&logoColor=white)](./app/api)

---

**An investigational, clinician-reviewed PCNL preoperative planning workbench that transforms routine thin-slice CT volumes into Pareto-ranked access corridors, 3D anatomical models, simulated C-arm fluoroscopy views, B-mode ultrasound syntheses, and auditable planning reports.**

[Overview](#-executive-clinical-overview) •
[Architecture](#-system-architecture) •
[Workflows](#-core-workflows--safety-gates) •
[Capabilities](#-verified-computational--clinical-capabilities) •
[Quick Start](#-quick-start--deployment) •
[Testing & CI/CD](#-testing-ci-cd--verification) •
[Repository Structure](#-repository-structure)

</div>

---

## 📌 Executive Clinical Overview

In endourology, **Percutaneous Nephrolithotomy (PCNL)** is a standard surgical approach for large (`>20 mm`) or complex staghorn renal calculi, yet requires mentally reconstructing 3D visceral relationships from hundreds of 2D CT slices:
* Visceral puncture hazards include retrorenal colon loops, pleural reflection/diaphragm transit in supracostal tracts, and intercostal neurovascular bundles.
* Multi-tract access increases parenchymal trauma and bleeding risk when primary stone reachability or rigid/flexible endoscope angulation limits are misjudged preoperatively.

**AcuCalyx™** provides quantitative preoperative computational geometry and fail-closed safety interlocks without external robotics or optical trackers:
1. **Strict Geometric & De-Identification Gatekeeping:** Strips direct PHI per DICOM PS 3.15 Annex E (`PHIGuard`) at upload and validates true 3D CT spacing via `ImagePositionPatient` normal projection before any geometry is constructed.
2. **Dual-Mode Clinical Governance:** Isolates synthetic **Demo Phantom Rehearsal** from **Clinical Patient Intake** (which enforces signed clinician Laterality **U1** and Operative Pose **U2** interlocks and fails closed without native neural segmentation or approved masks).
3. **3-Tier Fail-Safe Trajectory Optimization:** Evaluates Euclidean Signed Distance Fields (SDF), hard mechanical scope envelopes, Monte Carlo collision risk, and non-dominated Pareto sorting with explicit `NO_PLAN_*` halts when safety bounds fail.
4. **Multimodal Preoperative Rehearsal:** Generates WebGL PBR 3D scenes, synchronized 2D MPR slices, Bull's-Eye & Progression C-arm DRR projections, simulated B-mode ultrasound with acoustic visibility metrics (NAVI), endoscopic calyx reachability, privacy-preserving DP-SGD local scoring updates, and 2-page PDF planning reports.

---

## 🏗️ System Architecture

```mermaid
flowchart TB
    subgraph Browser["Frontend SPA (app/frontend — Vite 5 + Three.js 0.160)"]
        Router["Hash Router (13 Views: Landing, Login, Dashboard, Cases, Case Detail, Cockpit, Workbench, Learning, Usability, Validation, Team, Settings, 404)"]
        Viewport3D["Viewer3D (Three.js PBR Cutaways, Virtual Scalpel, Needles)"]
        Viewport2D["MPRViewer (Axial / Coronal / Sagittal Windows + LPS Crosshair)"]
        Modals["Clinical Modals (Auth, U1 Laterality, U2 Pose, Comparison Matrix, Summary Card)"]
        Services["API & Auth Services (Authenticated Fetch Interceptor + Theme: Clinical / Dark OR)"]
    end

    subgraph FastAPI["Backend API Gateway (app/api — 82 REST Endpoints / 9 Routers)"]
        Auth["auth.py (/api/auth: PBKDF2 600k + HMAC Bearer Tokens + Lockout + Revocation)"]
        CoreAPI["main.py (/api/cases, plan, override, meshes, mpr, report, provenance)"]
        ModalityRouters["routes_drr | routes_ultrasound | routes_endoscopy | routes_rehearsal"]
        GovRouters["routes_usability (U1-U6) | routes_validation (CTU / M15-V) | routes_learning (DP-SGD)"]
        Store["case_store.py (case_rmw_lock + Multi-Tenant Doctor Vault + SHA-256 Hash Chain) + volume_cache.py"]
    end

    subgraph Engine["Core Computational Engine (src/acucalyx)"]
        Ingest["ingestion + cybersecurity (PHIGuard PS 3.15 + DICOM/NIfTI Quality Gate)"]
        Seg["anatomy + integrations + collecting_system (TotalSegmentator v2 / Masks / QC + PCS Visibility)"]
        Geom["geometry + stones (Anisotropic SDF, Calculus Volumetry, HU Attenuation)"]
        Opt["planning + uncertainty (Flank Entries, Calyx Cones, 3-Tier Pareto, Monte Carlo)"]
        Sim["fluoroscopy + ultrasound + endoscopy (DRR Raymarch, B-Mode Sim, Scope Kinematics)"]
        Audit["audit + reports + regulatory + ai (PDF Report, GLB/STL, Provenance, PatchVerifier Ed25519, DP-SGD)"]
    end

    subgraph Storage["Persistence & Tooling"]
        CasesFS[("data/cases/:case_id/ (Raw CT, Artifacts, Audit Trail, Provenance)")]
        StateFS[("data/doctors.json | data/revoked_tokens.json | data/federated_learning_state.json")]
        OpsDocs["docs/ (SRS, ISO 14971, IEC 62304, SPDF, Clinical) + ops/regulatory (eMDR, HHA, MDF, PMS)"]
    end

    Router --> Services
    Viewport3D --> Services
    Viewport2D --> Services
    Modals --> Services
    Services -->|"Bearer Token (HTTPS/HTTP JSON, GLB, PNG, PDF)"| Auth
    Services -->|"REST Calls"| CoreAPI
    Services -->|"Multimodal Simulation"| ModalityRouters
    Services -->|"Governance & DP-SGD"| GovRouters

    Auth --> StateFS
    CoreAPI --> Store
    ModalityRouters --> Store
    GovRouters --> Store
    Store --> CasesFS

    CoreAPI --> Ingest
    Ingest --> Seg --> Geom --> Opt --> Sim --> Audit
    ModalityRouters --> Sim
    GovRouters --> Audit
    Audit --> CasesFS
```

### Frontend View Map (`#/route`)
The single-page application in [index.html](./app/frontend/index.html) and [Router.js](./app/frontend/src/router/Router.js) renders 13 views with two ergonomic display modes (**`Clinical`** [`hybrid`, default] and **`Dark OR`** [`dark`]):
* **Public Routes:** `#/landing` (editorial overview & live sandboxes), `#/login` (physician sign-in, registration when enabled, and demo vault switcher).
* **Clinical Workspace (Authenticated):** `#/dashboard`, `#/cases` (multi-tenant Patient Directory), `#/cases/{id}` (Case Dossier & audit trail), `#/cockpit` (3D PBR + 2D MPR + C-arm/US workspace), `#/workbench` (detailed trajectory matrix & reports).
* **Governance & Operations (Authenticated):** `#/learning` (DP-SGD privacy budget & FedAvg rounds), `#/usability` (IEC 62366 interlocks, verbal cards & study sessions), `#/validation` (CT urography / benchmark validation gate), `#/team`, `#/settings` (Doctor Profile & theme preferences), plus `#/not-found` (`404` fallback).

---

## 🔄 Core Workflows & Safety Gates

### 1. Dual-Mode Planning Pipeline (Fail-Closed Execution Flow)

All planning jobs executed via `POST /api/cases/{case_id}/plan` or `acucalyx plan` run through the deterministic 12-step pipeline in [pipeline.py](./src/acucalyx/pipeline.py). Clinical patient cases are separated from synthetic demo cases at the server boundary:

```mermaid
flowchart TD
    Start(["CT Intake: ZIP / DCM / NIfTI or Demo Phantom"]) --> PHI{"Format Check + PHIGuard PS 3.15 Scrub"}
    PHI -->|"Corrupt / Zip-Slip / No DICOM"| Reject400["HTTP 400 / 422 Abort Upload"]
    PHI -->|"Scrubbed Input Stored"| ModeCheck{"Case Mode (Server-Controlled meta.is_demo)"}

    ModeCheck -->|"Patient Case (is_demo = false)"| Interlocks{"Interlock U1 Laterality + Interlock U2 Pose Confirmed?"}
    Interlocks -->|"Missing / Unconfirmed / Mismatch"| Block412["HTTP 412 / 400 Fail Closed (Planning Blocked)"]
    Interlocks -->|"Verified U1 + U2"| PipelineEntry["Step 1: DICOM/NIfTI Geometry Quality Gate"]

    ModeCheck -->|"Demo Phantom (is_demo = true)"| PipelineEntry

    PipelineEntry -->|"Slices < 10, Non-Ortho IOP, Spacing Std > 0.05mm, Tilt > 0.5 deg, Thickness > 2.5mm"| QGFail{"allow_marginal = true?"}
    QGFail -->|"No"| GateRejected["Status: GATE_REJECTED (quality.json + provenance.json only)"]
    QGFail -->|"Yes"| SegFork

    PipelineEntry -->|"Passed"| SegFork{"Segmentation Mode"}
    SegFork -->|"Patient Mode"| TSCheck{"TotalSegmentator Native Runner or Verified Masks?"}
    TSCheck -->|"Absent (Fail-Closed Default)"| HardFail422["ValueError / HTTP 422 Abort (No Heuristic Fallback)"]
    TSCheck -->|"Verified Neural / Expert Masks"| SegQC
    SegFork -->|"Demo Mode"| DemoSeg["Heuristic Anatomical Masks (DEMO Only)"] --> SegQC

    SegQC["Step 2-4: Segmentation QC, Stone Volumetry (Kidney-Masked), PCS Visibility"] --> Hazards{"Required Hazards + Provenance Valid?"}
    Hazards -->|"Missing Colon/Pleura/Ribs or Heuristic Provenance in Patient Mode"| NoPlanAnat["NO_PLAN_UNSUPPORTED_ANATOMY"]
    Hazards -->|"Supported"| OptLoop["Step 5-7: Flank Sampling, Anisotropic SDF, 3-Tier Pareto Optimizer"]

    OptLoop -->|"All Candidates Violate Clearance <= 0mm, Length > 220mm, or Deflection > 15 deg"| NoPlanCrit["NO_PLAN_CRITICAL_HAZARD / NO_PLAN_TARGET_UNIDENTIFIABLE"]
    OptLoop -->|"Pareto Survivors (Top 5 Ranked)"| MC["Step 8: Stochastic Monte Carlo Simulation (default 200 samples in pipeline)"]

    MC -->|"All Survivors Exceed Max Collision Prob (5.0%)"| NoPlanMC["NO_PLAN_UNCERTAINTY_EXCEEDED"]
    MC -->|"Safe Survivors Remain"| Artifacts["Step 9-12: C-Arm DRR Views, GLB/STL Meshes, 2-Page PDF Report, JSON Manifests, SHA-256 Provenance"]
```

### 2. Case State Machine & Interlock U6 Stale Invalidation

Overrides or target-side metadata changes automatically invalidate downstream artifacts (`is_stale = true`) and lock clinical selection/export until re-planned ([main.py](./app/api/main.py), [schemas.py](./app/api/schemas.py)):

```mermaid
stateDiagram-v2
    [*] --> READY: POST /api/cases/upload or POST /api/cases/demo
    READY --> VALIDATING: POST /api/cases/:id/plan (Semaphore + U1/U2 Checked)
    VALIDATING --> REJECTED: Quality Gate Failed or Fail-Closed Exception
    VALIDATING --> PLAN_GENERATED: Pipeline Completed (Candidates + Artifacts Written)
    PLAN_GENERATED --> CLINICIAN_REVIEW: POST /api/cases/:id/select (Blocked 409 if is_stale=true)
    PLAN_GENERATED --> PLAN_GENERATED: POST /api/cases/:id/override or PATCH target_side sets is_stale=true (Interlock U6)
    CLINICIAN_REVIEW --> PLAN_GENERATED: POST /api/cases/:id/override or PATCH target_side clears candidate and sets is_stale=true
    PLAN_GENERATED --> VALIDATING: Re-run POST /api/cases/:id/plan (Applies pending overrides and clears stale)
    REJECTED --> VALIDATING: Re-run with Validated Imaging or Parameters
```

### 3. Authentication, Vault Isolation & Privacy-Preserving Learning Flow

Every clinical route enforces HMAC-SHA256 bearer authentication, case-level doctor vault ownership (`403` isolation), and differential privacy accounting (`total_epsilon_cap = 8.0`):

```mermaid
sequenceDiagram
    actor Surgeon as "Attending Urologist"
    participant UI as "Browser SPA (fetch interceptor)"
    participant Auth as "auth.py (/api/auth/*)"
    participant API as "FastAPI Vault & Routes"
    participant FL as "Federated Coordinator (DP-SGD)"

    Surgeon->>UI: Open Landing or Login Route
    alt Clinical Account Login
        UI->>Auth: POST /api/auth/login (PBKDF2-HMAC-SHA256 600k iter)
    else Demo Sandbox (ACUCALYX_DEMO_MODE=1)
        UI->>Auth: POST /api/auth/demo-login
    end
    Auth-->>UI: Signed HMAC-SHA256 Bearer Token (24h TTL)

    Surgeon->>UI: Select Case & Run Workflow
    UI->>API: Request with Authorization Bearer Token
    API->>Auth: Verify Signature, Expiration, Revocation List & Vault Ownership
    alt Token Invalid / Revoked / Wrong Vault
        API-->>UI: HTTP 401 or HTTP 403 Forbidden
    else Authorized Doctor Vault
        API-->>UI: Vault-Scoped Cases, Meshes, DRR, US, PDF & Audit Trail
    end

    Surgeon->>UI: Trigger Local Model Update (Learning View)
    UI->>API: POST /api/learning/train-local
    API->>FL: Check Cumulative Budget (epsilon_spent below 8.0)
    FL->>FL: Extract 7 Trajectory Features, Clip L2 Norm (C=1.0), Add Gaussian Noise (sigma=1.45), Update FedAvg Weights
    FL-->>API: Redacted Privacy Audit Entry & Consensus Weights (Zero PHI Transmitted)
```

---

## ⚡ Verified Computational & Clinical Capabilities

### 1. Authoritative DICOM/NIfTI Ingestion & Quality Gate
* Physical inter-slice spacing is verified by projecting `ImagePositionPatient` onto the cross-product slice normal ($\mathbf{X} \times \mathbf{Y}$) from `ImageOrientationPatient` ([quality_gate.py](./src/acucalyx/ingestion/quality_gate.py)).
* **Fail-Closed Rejection Rules:** Rejects series with `< 10` slices, non-unit/non-orthogonal IOP cosines, slice-to-slice orientation drift, duplicate/non-advancing slice positions, inter-slice spacing standard deviation `> 0.05 mm`, gantry tilt `> 0.5°`, or slice thickness `> 2.5 mm`. Emits warnings for slice thickness `> 1.25 mm` or pixel spacing `> 1.2 mm`.

### 2. Anisotropic Euclidean Signed Distance Fields (SDF) & Topology Guard
* Computes true physical-space 3D clearance fields ([distance_fields.py](./src/acucalyx/geometry/distance_fields.py)) accounting for anisotropic voxel spacing and sub-voxel thin shells (`_hits_mask_voxel()` prevents thin-wall voxel skipping along candidate trajectories).
* Evaluates margins against segmented **colon**, **pleural recess**, **rib bone**, **liver**, **spleen**, and **intercostal neurovascular bundles**, combining geometry ($\sigma_{\text{geom}}$), segmentation ($\sigma_{\text{seg}}$), and positioning/motion ($\sigma_{\text{pos}}$) uncertainty margins.

### 3. Three-Tier Fail-Safe Pareto Optimizer
Evaluates all flank-to-calyx trajectories across three ordered tiers ([pareto_optimizer.py](./src/acucalyx/planning/pareto_optimizer.py), [scope_model.py](./src/acucalyx/planning/scope_model.py)):
* **Tier 1 (Hard Safety Gate):** Rejects any candidate with `min_effective_clearance_mm <= 0.0 mm`, `tract_length_mm > 220.0 mm` (`STANDARD_RIGID_NEPHROSCOPE` working length), or `required_scope_deflection_deg > 15.0°` (rigid instrument tolerance; `FLEXIBLE_CYSTONEPHROSCOPE` models `380.0 mm` / `210.0°`).
* **Tier 2 (Multi-Objective Pareto Frontier):** Extracts non-dominated tracts minimizing tract length $L_{\text{tract}}$, hazard risk $1 / (1 + d_{\text{clear}})$, unreached stone fraction $(1 - f_{\text{stone}})$, and required scope deflection $\theta_{\text{deflection}}$.
* **Tier 3 (Clinical Metadata & Fail-Safe States):** Annotates Guy's Stone Score (`I–IV`), S.T.O.N.E. nephrolithometry (`5–13`), costal approach (`SUBCOSTAL`, `INTERCOSTAL_11_12`, `SUPRACOSTAL_11`, `SUPRACOSTAL_10`), pleural relation, and diaphragm transit. Emits explicit `NO_PLAN_*` states when evidence or clearance fails.

### 4. Stochastic Monte Carlo Uncertainty Engine
* Trajectory perturbation ([monte_carlo.py](./src/acucalyx/uncertainty/monte_carlo.py)): Defaults to `num_iterations = 500` standalone and `cfg.get("monte_carlo_samples", 200)` in `pipeline.py`, sampling $\sigma_{\text{geom}} = 1.0\text{ mm}$, $\sigma_{\text{seg}} = 1.5\text{ mm}$, and $\sigma_{\text{pos}} = 2.5\text{ mm}$ across hazards (excluding pipeline survivors above `max_collision_probability = 0.05` and reporting 5th-percentile worst-case clearance).

### 5. Virtual Fluoroscopy DRR & Calibrated C-Arm Profiles
* Casts rays through calibrated CT HU volumes matching IEC 61217 C-arm kinematics ([drr_engine.py](./src/acucalyx/fluoroscopy/drr_engine.py), [carm_profile.py](./src/acucalyx/fluoroscopy/carm_profile.py)) to synthesize **Bull's-Eye** (co-axial) and **Progression** ($90^\circ$ depth-verification) radiographs.
* **Built-In Hardware Registry (`CARM_PROFILE_REGISTRY`):** `philips_zenition_70` (Philips Zenition 70 FD), `siemens_cios_alpha` (Siemens Cios Alpha FD), and `ge_oec_elite` (GE OEC Elite CFD).

### 6. Multimodal Simulated B-Mode Ultrasound & Positioning Covariance (M14)
* **B-Mode Simulator & Flank Acoustic Window ([bmode_simulator.py](./src/acucalyx/ultrasound/bmode_simulator.py), [acoustic_window.py](./src/acucalyx/ultrasound/acoustic_window.py)):** Synthesizes 2D ultrasound frames from CT attenuation using calibrated acoustic impedance, Rayleigh speckle noise, calculus posterior acoustic shadowing, fluid distal enhancement, and Needle Acoustic Visibility Index (NAVI).
* **Positioning Uncertainty Interlock ([position_uncertainty.py](./src/acucalyx/ultrasound/position_uncertainty.py)):** Models 2,000 Monte Carlo draws stratified by operative pose (`PRONE_STANDARD`, `PRONE_FLEXED`, `SUPINE_VALDIVIA`, `FLANK_LATERAL`), body habitus (`LOW_BMI < 22`, `NORMAL_BMI 22–29`, `HIGH_BMI >= 30`), and ventilation (`MECHANICAL_TIDAL`, `END_EXPIRATORY_APNEA`), classifying safety into `PREFERRED` ($\ge 99\%$ & $C_{0.05} \ge 10\text{ mm}$), `FEASIBLE` ($\ge 95\%$ & $C_{0.05} \ge 4\text{ mm}$), `CONDITIONAL` ($80\% \le P < 95\%$, requiring intraoperative US), and fail-closed `NO_PLAN` ($P < 80\%$).

### 7. Flexible Endoscope Kinematics & Access-Caliber Profiling (M15)
* **Collecting-System Centerlines ([skeletonizer.py](./src/acucalyx/endoscopy/skeletonizer.py), [reachability_engine.py](./src/acucalyx/endoscopy/reachability_engine.py)):** Extracts 3D medial-axis centerlines, infundibulopelvic angles (IPA), neck Feret widths, and Frenet curvature frames for sheath-coupled rigid/flexible reachability and endoluminal rehearsal keyframes.
* **Certified Instrument Registry (`STANDARD_ENDOSCOPES`, [instrument_registry.py](./src/acucalyx/endoscopy/instrument_registry.py)):**
  * `KARL_STORZ_27002BA`: Karl Storz Standard PCNL Nephroscope `24 Fr` (`220 mm` length, rigid)
  * `KARL_STORZ_MIP_27092`: Karl Storz Mini-PCNL Rigid Nephroscope (`16 Fr`, `220 mm` length)
  * `OLYMPUS_URF_V3`: Olympus URF-V3 Flexible Video Uretero-Renoscope (`8.4 Fr`, `670 mm` length, `275°` nominal -> `254°/252°` with 200um laser, `228°/225°` with 365um laser, `242°/240°` with 1.8 Fr basket)
  * `BOSTON_SCI_LITHOVUE`: Boston Scientific LithoVue Single-Use Digital Flexible Ureteroscope (`7.4 Fr` tip / `9.0 Fr` shaft, `650 mm` length, `270°` nominal -> `250°/248°`, `222°/220°`, `238°/235°` under loaded tools)
* **Access Caliber Profiles ([tract_sizing.py](./src/acucalyx/endoscopy/tract_sizing.py)):** Compares **`MINI_PCNL`** (`14–18 Fr`, `16 Fr` representative) vs. **`STANDARD_PCNL`** (`24–30 Fr`, `28 Fr` representative) against target infundibular Feret widths (`2026 EAU Guidelines` context, documenting intrarenal pressure considerations without unverified IRP modeling claims).

### 8. IEC 62366 Clinical Interlocks, Security & Tamper-Evident Provenance
* **Runtime Interlocks ([safety_interlocks.py](./src/acucalyx/usability/safety_interlocks.py), [or_protocol.py](./src/acucalyx/usability/or_protocol.py)):** **U1** (two-step multi-evidence laterality lock), **U2** (`SE(3)` CT-to-OR surgical pose matrix lock), **U4** (4-step verbal C-arm readback card + transposition/sign-inversion detector), **U5** (patient-specific depth & medial wall proximity stop alarm), **U6** (override/edit stale plan invalidation).
* **Cybersecurity & Integrity:** DICOM PS 3.15 Annex E `PHIGuard` scrubber ([phi_guard.py](./src/acucalyx/cybersecurity/phi_guard.py)), Ed25519 software patch verification + semantic anti-downgrade ([patch_verifier.py](./src/acucalyx/regulatory/patch_verifier.py)), CycloneDX 1.6 SBOM generator ([sbom_generator.py](./src/acucalyx/cybersecurity/sbom_generator.py)) & [soup_register.py](./src/acucalyx/cybersecurity/soup_register.py), and hash-chained per-case audit logs.

---

## 🖥️ Visual Workstation Previews

The frontend serves self-hosted fonts (`Inter`, `Source Serif 4`), a bundled `Three.js` PBR WebGL viewport, synchronized Axial/Coronal/Sagittal 2D MPR slice viewers, and multimodal Fluoroscopy/Ultrasound rehearsal panels.

| Preoperative Render / View | Checked-In Asset |
| :---: | :---: |
| **Axial Target Keyframe** | ![Axial Keyframe](./data/anatomical_preview/keyframes/axial_keyframe.png) |
| **Coronal Calyceal Axis Keyframe** | ![Coronal Keyframe](./data/anatomical_preview/keyframes/coronal_keyframe.png) |
| **C-Arm Bull's-Eye Projection Keyframe** | ![Bullseye Keyframe](./data/anatomical_preview/keyframes/bullseye_keyframe.png) |
| **AcuCalyx Multimodal Cockpit** | ![Workstation Cockpit](./app/frontend/assets/landing/real_cockpit.webp) |

---

## 🚀 Quick Start & Deployment

### Prerequisites
* **Python `>=3.10`** (verified on Python `3.11`, `3.12`, and `3.13`)
* **Node.js `22+` & npm** (for frontend TypeScript typechecking and Vite `dist/` bundling)
* WebGL2-capable browser (Chromium, Firefox, Edge, Safari)

### Option A: Local Development Setup (Backend + Prebuilt or Dev Frontend)
```bash
git clone https://github.com/theo-73/AcuCalyx.git
cd AcuCalyx

python -m venv venv
# Windows (PowerShell):
.\venv\Scripts\Activate.ps1
# Linux / macOS:
source venv/bin/activate

pip install -r requirements.txt
pip install -e .
```

Optional frontend production bundle (if omitted in non-production mode, FastAPI serves `app/frontend` directly via `/src` static mounts):
```bash
cd app/frontend
npm install
npm run typecheck
npm run build
cd ../..
```

Launch the FastAPI application server:
```bash
acucalyx server --host 127.0.0.1 --port 8000 --reload
# or:
python -m uvicorn app.api.main:app --host 127.0.0.1 --port 8000 --reload
```
Open **[http://127.0.0.1:8000](http://127.0.0.1:8000)** in your browser. For Vite HMR frontend development alongside FastAPI, run `npm run dev` inside `app/frontend`.

### Option B: Headless CLI (`acucalyx`)
Implemented in [cli.py](./src/acucalyx/cli.py):
```bash
acucalyx --help

# 1. DICOM / NIfTI Geometric Quality Gate Verification
acucalyx qc --dicom-dir path/to/dicom_series/
acucalyx qc --input path/to/scan.nii.gz

# 2. Full End-to-End Preoperative Planning Pipeline
acucalyx plan --input path/to/scan.nii.gz --output path/to/case_out --side left [--allow-marginal] [--config cfg.json]

# 3. Launch Web API Server
acucalyx server --host 0.0.0.0 --port 8000
```

### Option C: Production Container (`Docker` / `Docker Compose`)
The multi-stage [Dockerfile](./Dockerfile) builds the Vite `dist/` frontend, installs Python dependencies into an isolated venv, and runs as non-root user `acucalyx`:
```bash
cp .env.example .env
# Generate 32-byte hex secrets for ACUCALYX_AUTH_SECRET and ACUCALYX_DEID_SECRET before running production:
# openssl rand -hex 32
docker compose up --build -d
```

### Environment Variables
| Variable | Purpose | Default / Production Requirement |
| --- | --- | --- |
| `ACUCALYX_ENV` | Runtime mode (`development` or `production`) | Fails closed if secrets missing in `production` |
| `ACUCALYX_REQUIRE_AUTH` | Enforce Bearer auth on clinical API routes | Defaults `"1"`; production requires `"1"` |
| `ACUCALYX_AUTH_SECRET` | HMAC-SHA256 signing secret for session tokens | Required non-default secret in `production` |
| `ACUCALYX_DEID_SECRET` | Cryptographic secret for DICOM PS 3.15 pseudonyms | Required non-ephemeral secret in `production` |
| `ACUCALYX_PROVENANCE_SECRET` | Cryptographic secret for provenance/manifest HMACs | Set in `docker-compose.yml` (`ACUCALYX_AUTH_SECRET` fallback) |
| `ACUCALYX_DEMO_MODE` | Enable demo login profiles & synthetic rehearsal | Auto-disabled when `ACUCALYX_ENV=production` unless `"1"` |
| `ACUCALYX_ALLOW_REGISTRATION` | Allow self-service `/api/auth/register` | Controlled by auth config (`auth.py`) |
| `ACUCALYX_SERVE_DIST` | Serve built Vite bundle (`app/frontend/dist/`) | Auto-enabled when `dist/index.html` exists |
| `ACUCALYX_CORS_ORIGINS` | Comma-separated allowed CORS origins | Localhost defaults; explicit origins recommended |
| `ACUCALYX_COOKIE_SECURE` | Mark auth cookies `Secure` | Recommended `"1"` behind TLS |
| `ACUCALYX_TRUSTED_PROXIES` | Trusted proxy IPs for `X-Forwarded-For` rate limiting | Empty by default (`auth.py`) |
| `ACUCALYX_DEV_NO_AUTH` | Local dev bypass | Strictly blocked outside explicit dev override |

---

## 🧪 Testing, CI/CD & Verification

### Automated CI/CD Pipeline (`.github/workflows/ci.yml`)

```mermaid
flowchart LR
    Push["Push / PR to main or master"] --> Test311["Job: test (Python 3.11, ubuntu-latest)"]
    Push --> Test312["Job: test (Python 3.12, ubuntu-latest)"]
    Push --> E2E["Job: e2e-frontend (Node 22 + Python 3.12)"]

    Test311 -->|"pip install -r requirements.txt & -e ., compileall src app, pytest (471 tests)"| Gate{"All Upstream Checks Pass"}
    Test312 -->|"pip install -r requirements.txt & -e ., compileall src app, pytest (471 tests)"| Gate
    E2E -->|"node --check, tsc --noEmit, vite build, Playwright Chromium (1 E2E test)"| Gate

    Gate -->|"needs: [test, e2e-frontend]"| Docker["Job: docker-build (3-Stage Non-Root Production Container)"]
```

### Verification Commands & Suite Breakdown (`472` Total Tests Across `63` Test Files)
```bash
# Run complete backend unit, golden, integration & property suites (471 tests)
python -m pytest tests/unit tests/golden tests/integration tests/property

# Run headless Chromium browser end-to-end suite (1 test, requires Playwright Chromium)
python -m pytest tests/e2e/test_frontend_e2e.py

# Run frontend TypeScript & Vite build checks (inside app/frontend/)
npm run typecheck && npm run build
```

| Suite Directory | Files | Collected Tests | Coverage Scope |
| --- | :---: | :---: | --- |
| `tests/unit/` | `58` | **`446`** | API contracts & lifecycle CRUD, DICOM/NIfTI ingestion & quality gates, coordinates, SDF clearance & thin-shell voxel guard, Pareto planning, Monte Carlo, DRR metrology, M14 ultrasound/NAVI/positioning covariance, M15 endoscopy & CTU validation gate, usability interlocks (U1–U6), DP-SGD federated learning, security/PS 3.15 PHI/RBAC, Ed25519 patch verification, landing assets |
| `tests/golden/` | `2` | **`20`** | Clinical golden phantoms (retrorenal colon, staghorn calculus, supracostal high kidney, solitary kidney, hydronephrosis, thick-slice/gantry-tilt rejection, NV bundle risk) + expert annotation validation |
| `tests/integration/` | `1` | **`1`** | Full end-to-end CT phantom pipeline execution through QC, stone volumetry, Pareto optimization, Monte Carlo, DRR projections, GLB meshes, SHA-256 provenance & PDF report |
| `tests/property/` | `1` | **`4`** | Voxel-to-physical roundtrip precision, rigid `SE(3)` distance invariance, distance field dilation monotonicity, Pareto dominance transitivity |
| `tests/e2e/` | `1` | **`1`** | Automated Playwright headless Chromium workstation test (landing -> demo vault -> cockpit -> themes -> validation) |
| **Total** | **`63`** | **`472`** | **100% Automated Verification** |

---

## 🗂️ Repository Structure

```text
AcuCalyx/
├── .github/workflows/ci.yml           # CI/CD: Python 3.11/3.12 tests, Node 22/Vite + Playwright E2E, Docker build
├── .env.example                       # Production environment variable template
├── Dockerfile                         # 3-stage build: Node 22 Vite frontend -> Python venv -> Non-root runtime
├── docker-compose.yml                 # Local container deployment with healthcheck & secret guards
├── pyproject.toml                     # Package metadata, runtime dependencies & pytest configuration
├── requirements.txt                   # Locked/minimum Python runtime & test dependencies
├── CONTRIBUTING.md                    # Zero-PHI contribution rules, branch workflow & Conventional Commits
├── README.md                          # Architecture, verified capabilities, workflows & quick start
├── 01_PROJECT_BLUEPRINT_AND_ARCHITECTURE.md ... 08_COMPREHENSIVE_CHAT_RESEARCH_ARCHIVE.md
│
├── app/
│   ├── api/                           # FastAPI REST & static frontend host (82 endpoints across 9 routers)
│   │   ├── main.py                    # App lifecycle, case upload/plan/select/override, meshes, MPR, PDF, dist mount
│   │   ├── auth.py                    # PBKDF2-600k auth, HMAC tokens, revocation list, rate limiting, doctor vaults
│   │   ├── case_store.py              # Per-case RMW locks, hash-chained audit logs, vault containment
│   │   ├── schemas.py                 # Pydantic request/response contracts & CaseState state machine
│   │   ├── volume_cache.py            # Bounded thread-safe LRU CT volume cache
│   │   ├── routes_drr.py              # Bull's-Eye / Depth Verification fluoroscopy & ALARA endpoints
│   │   ├── routes_endoscopy.py        # M15 instrument profiles, reachability, stone coverage & rehearsal
│   │   ├── routes_learning.py         # DP-SGD local training, privacy budget & redacted FedAvg audit log
│   │   ├── routes_rehearsal.py        # Phantom calibration & procedural telemetry endpoints
│   │   ├── routes_ultrasound.py       # M14 B-mode synthesis, acoustic window & positioning uncertainty
│   │   ├── routes_usability.py        # IEC 62366 U1/U2/U4/U5 interlocks, verbal cards, TLX/SUS & study sessions
│   │   └── routes_validation.py       # CTU validation cohort & M15-V multi-reader gate
│   └── frontend/                      # Modular Vite 5 / Three.js 0.160 WebGL Surgical Workstation
│       ├── index.html                 # 13-view shell, Clinical & Dark OR themes, clinical modals
│       ├── landing.css / style.css    # Editorial landing styles & dual-theme clinical workstation CSS
│       ├── package.json / tsconfig.json / vite.config.js
│       ├── clinical-cockpit.js / portal.js / layout-manager.js
│       ├── assets/landing/            # Self-hosted landing renders, video & clinical case captures
│       ├── fonts/                     # Self-hosted Inter & Source Serif 4 WOFF2 fonts
│       └── src/
│           ├── main.js                # Application bootstrap & viewport orchestration
│           ├── router/Router.js       # Client hash router + unauthenticated redirect guards
│           ├── viewport/              # Viewer3D.js (Three.js PBR, virtual scalpel), MPRViewer.js
│           ├── views/                 # LandingView, LoginView, DashboardView, PatientDirectoryView, CaseDetailView,
│           │                          # CockpitView, WorkbenchView, LearningView, UsabilityView, ValidationView, TeamView, SettingsView
│           ├── components/            # Topbar, Sidebar, Toast, Modals (ComparisonMatrix, SummaryCard, DoctorLogin, Modal)
│           ├── services/ & utils/     # auth, api, caseService, endoscopyService, learningService, network, dom
│           └── types/                 # TypeScript contracts (clinical, doctor, endoscopy, learning, planning)
│
├── src/acucalyx/                      # Core Computational Geometry, Simulation & Regulatory Engine
│   ├── ai/                            # Federated DP-SGD scoring model & privacy accountant
│   ├── anatomy/                       # Segmentation backends, confidence, QC, thoracic risk
│   ├── audit/                         # Case SHA-256 provenance manifest generator
│   ├── clinical/                      # Intraoperative calibration gate & fidelity evaluation
│   ├── collecting_system/             # Pelvicalyceal contrast vs NCCT visibility gate
│   ├── cybersecurity/                 # PHIGuard (PS 3.15), STRIDE evaluator, CycloneDX SBOM, SOUP registry
│   ├── data/                          # Public dataset catalog & registry
│   ├── dicom/                         # DICOM PS 3.2 interoperability test harness
│   ├── endoscopy/                     # M15 instrument registry, skeletonizer, reachability, caliber, validation
│   ├── fluoroscopy/                   # C-arm profiles, DRR raymarcher, surgical pose, virtual contrast, ALARA
│   ├── geometry/                      # LPS coordinates, SE(3) transforms, SimpleITK bridge, SDF, GLB/STL meshes
│   ├── ingestion/                     # DICOM & NIfTI loaders + fail-closed quality gate
│   ├── integrations/                  # Optional TotalSegmentator v2, nnU-Net v2, 3D Slicer / MONAI Label bridges
│   ├── phantom/                       # Physical 3D-printable calibration phantom & mold generator
│   ├── planning/                      # Entry regions, target cones, scope model, stone reach, 3-tier Pareto
│   ├── regulatory/                    # Plan integrity, safety boundaries, Ed25519 PatchVerifier, RTM, anomalies
│   ├── reports/                       # ReportLab 2-page PDF planning report & MPR keyframe renderers
│   ├── research/human_factors/        # NASA-TLX, SUS, critical task analysis & usability study protocol
│   ├── stones/                        # Stone candidate detection, morphology & HU attenuation profiling
│   ├── ultrasound/                    # B-mode simulator, NAVI, acoustic window & positioning covariance
│   ├── uncertainty/                   # Monte Carlo trajectory perturbation engine
│   ├── usability/                     # U1-U6 clinical runtime interlocks & OR verbal C-arm communication cards
│   ├── validation/                    # Challenge benchmarks, paired DRR validation & Clopper-Pearson metrics
│   ├── cli.py                         # `acucalyx` CLI (`plan`, `qc`, `server`)
│   └── pipeline.py                    # End-to-end 12-stage PCNL computational pipeline
│
├── ops/regulatory/                    # Automated QMS / Vigilance Tools (eMDR, HHA, MDF Indexer, PMS)
├── docs/                              # Regulatory DHF, Clinical Protocols, Postmarket SOPs & License Matrices
├── configs/                           # Device & instrument configuration placeholders
├── data/                              # Checked-in anatomical preview GLB/STL/keyframes & seed JSON stores
└── tests/                             # 472 Automated Tests across unit (446), golden (20), integration (1), property (4), e2e (1)
```

---

## 📂 Complete Regulatory & Clinical Documentation Suite

AcuCalyx includes pre-submission Design History File (DHF) templates and regulatory dossier documentation structured for FDA 510(k) Class II (`21 CFR 892.2050`, Product Code `LLZ`), IEC 62304, and ISO 14971 review (engineering prototypes requiring formal clinical validation and QA/RA sign-off prior to clinical deployment):

* **Foundational Architecture & Research (`./`):** [`01_PROJECT_BLUEPRINT_AND_ARCHITECTURE.md`](./01_PROJECT_BLUEPRINT_AND_ARCHITECTURE.md), [`02_IEEE_RESEARCH_AND_LITERATURE_AUDIT.md`](./02_IEEE_RESEARCH_AND_LITERATURE_AUDIT.md), [`03_RUTHLESS_COMPETITIVE_LANDSCAPE.md`](./03_RUTHLESS_COMPETITIVE_LANDSCAPE.md), [`04_FEASIBILITY_SELF_AUDIT_SCORECARD.md`](./04_FEASIBILITY_SELF_AUDIT_SCORECARD.md), [`05_DATA_MODELS_TRAINING_AND_TECH_STACK.md`](./05_DATA_MODELS_TRAINING_AND_TECH_STACK.md), [`07_PRESENTATION_PITCH_AND_DOCTOR_QA.md`](./07_PRESENTATION_PITCH_AND_DOCTOR_QA.md), [`08_COMPREHENSIVE_CHAT_RESEARCH_ARCHIVE.md`](./08_COMPREHENSIVE_CHAT_RESEARCH_ARCHIVE.md)
* **Clinical Readiness (`docs/clinical/`):** [`00_M5_5_CLINICAL_READINESS_AND_PRESUB_PLAN.md`](./docs/clinical/00_M5_5_CLINICAL_READINESS_AND_PRESUB_PLAN.md), [`01_INVESTIGATIONAL_PROTOCOL_ACU_PILOT_01.md`](./docs/clinical/01_INVESTIGATIONAL_PROTOCOL_ACU_PILOT_01.md), [`02_INVESTIGATORS_BROCHURE_IB.md`](./docs/clinical/02_INVESTIGATORS_BROCHURE_IB.md), [`03_FEASIBILITY_STATISTICAL_ANALYSIS_PLAN.md`](./docs/clinical/03_FEASIBILITY_STATISTICAL_ANALYSIS_PLAN.md), [`04_CEC_AND_SAFETY_MONITORING_CHARTER.md`](./docs/clinical/04_CEC_AND_SAFETY_MONITORING_CHARTER.md), [`05_SITE_INITIATION_AND_CALIBRATION_SPEC.md`](./docs/clinical/05_SITE_INITIATION_AND_CALIBRATION_SPEC.md)
* **Regulatory DHF (`docs/regulatory/`):** [`01_DESIGN_AND_DEVELOPMENT_INPUTS_SRS.md`](./docs/regulatory/01_DESIGN_AND_DEVELOPMENT_INPUTS_SRS.md), [`03_ISO_14971_RISK_MANAGEMENT_FILE.md`](./docs/regulatory/03_ISO_14971_RISK_MANAGEMENT_FILE.md), [`04_IEC_62304_SOFTWARE_LIFECYCLE_AND_SOUP.md`](./docs/regulatory/04_IEC_62304_SOFTWARE_LIFECYCLE_AND_SOUP.md), [`05_CYBERSECURITY_MANAGEMENT_PLAN_AND_SPDF.md`](./docs/regulatory/05_CYBERSECURITY_MANAGEMENT_PLAN_AND_SPDF.md), [`08_DICOM_CONFORMANCE_STATEMENT_PS32.md`](./docs/regulatory/08_DICOM_CONFORMANCE_STATEMENT_PS32.md), [`10_PREMARKET_SUBMISSION_DOSSIER_MAP.md`](./docs/regulatory/10_PREMARKET_SUBMISSION_DOSSIER_MAP.md), [`15_HUMAN_FACTORS_AND_USABILITY_ENGINEERING_REPORT.md`](./docs/regulatory/15_HUMAN_FACTORS_AND_USABILITY_ENGINEERING_REPORT.md)
* **Postmarket Operations (`docs/postmarket/` & `ops/regulatory/`):** [`02_MEDICAL_DEVICE_FILE_MDF_INDEX.md`](./docs/postmarket/02_MEDICAL_DEVICE_FILE_MDF_INDEX.md), [`03_EMDR_PROCEDURE_AND_HL7_ICSR_SPEC.md`](./docs/postmarket/03_EMDR_PROCEDURE_AND_HL7_ICSR_SPEC.md), [`04_HEALTH_HAZARD_ASSESSMENT_AND_RECALL_SOP.md`](./docs/postmarket/04_HEALTH_HAZARD_ASSESSMENT_AND_RECALL_SOP.md), plus automated Python modules [`emdr_icsr_builder.py`](./ops/regulatory/emdr_icsr_builder.py), [`health_hazard_assessor.py`](./ops/regulatory/health_hazard_assessor.py), [`mdf_indexer.py`](./ops/regulatory/mdf_indexer.py), and [`pms_analyzer.py`](./ops/regulatory/pms_analyzer.py)

---

## 👥 Contributing

Contributions are welcome under strict **Zero-PHI** rules (no raw patient DICOM/CT data, DICOM PS 3.15 scrubbing enforced, Conventional Commits, and 100% pass gate on the 472 automated tests). See [**CONTRIBUTING.md**](CONTRIBUTING.md) for full details.

---

## ⚖️ Investigational & Research Software Disclaimer

> **CAUTION — Investigational & Nonclinical Research Software.**  
> AcuCalyx™ is an investigational software prototype developed for research and pre-procedural planning evaluation only. It is not cleared for diagnostic or therapeutic clinical use. The system does not provide autonomous surgical guidance, automate puncture execution, or guarantee clinical outcomes (such as complication avoidance or complete stone clearance). All trajectories, hazard clearances, and anatomical contours are computational decision support and must be independently evaluated by qualified medical professionals against native patient imaging.

---

<div align="center">
  <sub>Engineered by Tejas and the AcuCalyx Medical AI Systems Architecture Team • 2026</sub>
</div>
