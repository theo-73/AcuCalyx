<div align="center">

# AcuCalyx™ (KidneyStone 3D)
### PCNL Access Planning Workbench: Computational Geometry, Anatomical Hazard Analysis & Multi-Tract Comparison for Percutaneous Nephrolithotomy (PCNL)

[![Python 3.13](https://img.shields.io/badge/Python-3.13%2B-blue.svg?logo=python&logoColor=white)](https://python.org)
[![Tests Passing](https://img.shields.io/badge/Tests-465%2F465%20Passing-brightgreen.svg?logo=pytest&logoColor=white)](./tests)
[![Target Regulatory Architecture](https://img.shields.io/badge/Target%20Pathway-FDA%20Class%20II%20(LLZ)%20CDS-informational.svg)](./docs/regulatory)
[![Target Software Standard](https://img.shields.io/badge/Target%20Standard-IEC%2062304%20Class%20B%20DHF-blueviolet.svg)](./docs/regulatory/04_IEC_62304_SOFTWARE_LIFECYCLE_AND_SOUP.md)
[![HIPAA De-ID](https://img.shields.io/badge/HIPAA%20%2F%20PS%203.15-Cryptographic%20PHI%20Guard-success.svg)](./src/acucalyx/cybersecurity/phi_guard.py)
[![WebGL 3D](https://img.shields.io/badge/Viewer-Three.js%20WebGL%20PBR-orange.svg?logo=three.js&logoColor=white)](./app/frontend)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI%20REST-009688.svg?logo=fastapi&logoColor=white)](./app/api)

---

**A clinician-reviewed PCNL access planning workbench that translates routine thin-slice CT scans into side-by-side candidate trajectories, patient-specific 3D anatomical models, and calibrated C-Arm fluoroscopy gantry angles for existing operating room X-ray machines.**

[Key Innovations](#-key-architectural-innovations) •
[Interactive Cockpit](#-interactive-3d-rehearsal-cockpit) •
[Quick Start](#-quick-start--installation) •
[Verification](#-testing--verification-suite) •
[Regulatory DHF](#-complete-regulatory--clinical-documentation-suite) •
[Repository Tree](#-repository-structure)

</div>

---

## 📌 Executive Clinical Overview

In endourology, **Percutaneous Nephrolithotomy (PCNL)** is the definitive standard of care for large (>20 mm) or complex staghorn calculi, yet it carries the steepest learning curve of any urological procedure (requiring 60+ cases for baseline competency). 

Because surgeons are forced to mentally reconstruct complex 3D renal anatomy from hundreds of 2D CT slices in the OR:
* **80% of PCNL punctures in the US are outsourced to Interventional Radiology (IR)** due to spatial anxiety and lack of confident intraoperative targeting.
* **15% to 30% of complex cases require multiple puncture attempts**, escalating nephron loss, major hemorrhages requiring angioembolization (1–3%), and severe septic complications.
* **Retrorenal colon perforation occurs in 2% to 5% of cases**, a potentially fatal complication requiring emergent laparotomy.

**AcuCalyx™ supports clinicians during complex preoperative planning without requiring expensive surgical robots or tracking markers.** By running rigorous computational geometry on standard thin-slice CT scans, AcuCalyx:
1. Calculates true 3D stone volumetry and radiodensity profiles.
2. Evaluates continuous 3D clearance envelopes to surrounding viscera (colon, pleura, intercostal neurovascular bundles).
3. Evaluates access trajectories via a **Three-Tier Pareto Optimizer & Candidate Comparison Matrix**.
4. Simulates **C-Arm Fluoroscopy Gantry Angles (LAO/RAO and Cranial/Caudal)** to reproduce Bull's-Eye (co-axial) and 90° Progression views on standard surgical C-arms.

```
                              CURRENT CLINICAL WORKFLOW (CHALLENGING)
┌────────────────────────┐      ┌─────────────────────────┐      ┌──────────────────────────┐
│ Patient gets Non-      │ ───► │ Surgeon scrolls through │ ───► │ Surgeon mentally guesses │
│ Contrast CT (300 slices│      │ 300 flat 2D slices      │      │ 3D trajectory in the OR  │
└────────────────────────┘      └─────────────────────────┘      └─────────────┬────────────┘
                                                                               │
                                            ┌──────────────────────────────────┴──────────────────────────────────┐
                                            ▼                                                                     ▼
                               ┌─────────────────────────┐                                           ┌─────────────────────────┐
                               │ Multi-tract punctures   │                                           │ Visceral hazard injury  │
                               │ (15–30% complex cases)  │                                           │ (Retrorenal colon 2–5%) │
                               └─────────────────────────┘                                           └─────────────────────────┘

                              ACUCALYX™ WORKBENCH WORKFLOW
┌────────────────────────┐      ┌─────────────────────────┐      ┌──────────────────────────┐      ┌──────────────────────────┐
│ Routine Thin-Slice CT  │ ───► │ Verified 3D Anatomy     │ ───► │ Side-by-Side Candidate   │ ───► │ 1-Page Surgical          │
│ Ingested (<= 1.25mm)   │      │ & Distance Fields (SDF) │      │ Tract Comparison Matrix  │      │ Rehearsal Summary Card   │
└────────────────────────┘      └─────────────────────────┘      └──────────────────────────┘      └──────────────────────────┘
                                                                               │
                                                                               ▼
                                                                 ┌──────────────────────────┐
                                                                 │ Clinician-Reviewed Plan  │
                                                                 │ Transparent Hazard Margin│
                                                                 │ Explicit Uncertainty     │
                                                                 └──────────────────────────┘
```

---

## ⚡ Key Architectural Innovations

### 1. Authoritative DICOM Ingestion & Normal Projection
Standard slice thickness tags in DICOM headers (`0018,0050`) frequently fail to reflect true physical inter-slice spacing when gantry spacing varies. AcuCalyx computes physical slice spacing by projecting `ImagePositionPatient` vectors onto the slice normal:
$$d_k = \mathbf{P}_k \cdot (\mathbf{X} \times \mathbf{Y})$$
Enforces a fail-closed quality gate that detects gantry tilt, non-uniform slice intervals, and excessive slice thicknesses ($>2.5\text{ mm}$).

### 2. Anisotropic Euclidean Signed Distance Fields (SDF)
Computes true 3D spatial clearance fields to critical risk structures:
* **Retrorenal Colon:** Clearance threshold evaluated along the entire needle cylinder tract.
* **Pleural Reflection Envelope:** Supracostal rib trajectory classification (Subcostal, Intercostal 11–12, Supracostal 11, Supracostal 10).
* **Intercostal Neurovascular Bundles:** Superior rib margin targeting to prevent intercostal artery laceration.

### 3. Three-Tier Fail-Safe Pareto Optimizer
Trajectories are optimized using a constrained multi-objective formulation:
$$\min_{\mathbf{x}} \left[ L(\mathbf{x}), \frac{1}{1 + d_{\text{hazard}}(\mathbf{x})}, 1 - \Phi_{\text{stone}}(\mathbf{x}), \theta_{\text{deflection}}(\mathbf{x}) \right]$$
* **Tier 1 (Hard Safety Gate):** Rejects any trajectory violating working length ($>220\text{ mm}$), mechanical deflection ($>30^\circ$), or zero clearance ($d \le 0\text{ mm}$).
* **Fail-Closed State Machine:** Halts plan generation with `NO_PLAN_CRITICAL_HAZARD` or `NO_PLAN_INSUFFICIENT_EVIDENCE` if all candidates are unsafe.
* **Tier 2 (Non-Dominated Sorting):** Computes the strict Pareto-efficient frontier.
* **Tier 3 (Clinical Metadata):** Annotates Guy's Stone Score (I–IV) and S.T.O.N.E. nephrolithometry (5–13).

### 4. Virtual Fluoroscopy DRR Ray-Marching & C-Arm Kinematics
Projects 3D CT volumes into 2D digitally reconstructed radiographs (DRR) matching IEC 61217 C-arm geometry:
* **Bull's-Eye View (Co-Axial):** Gantry oriented collinear with the needle axis ($\mathbf{d}_{\text{needle}}$) such that the needle projects as a single concentric point over the target calyx fornix.
* **Progression View (Depth-Verification):** Gantry rotated $90^\circ$ orthogonal to the needle axis to measure real-time insertion depth and medial calyceal margin.
* **Hardware Profile Registry:** Built-in profiles for Siemens Cios Alpha, Philips Zenition 70, GE OEC 9900 Elite, and Ziehm Vision RFD.

### 5. Stochastic Monte Carlo Uncertainty Perturbation
Evaluates trajectory robustness across 200 random perturbations modeling:
* Diaphragmatic respiratory excursion ($\sigma = 2.5\text{ mm}$).
* Patient positioning shift and tissue relaxation ($\sigma = 1.5\text{ mm}$).
* Segmentation margin uncertainty ($\sigma = 1.0\text{ mm}$).
Emits exact 95% upper confidence bounds on collision probabilities using Clopper-Pearson binomial metrics.

### 6. HIPAA & DICOM PS 3.15 Annex E Cryptographic PHI Guard
All uploaded DICOM series are scrubbed at the point of ingestion:
* Direct identifiers (Name, MRN, Institution, Physician) are stripped or replaced with HMAC-SHA256 pseudonyms.
* Mandatory spatial geometry tags (`ImagePositionPatient`, `ImageOrientationPatient`, `PixelSpacing`) are strictly verified and preserved intact.

### 7. Clinical Usability & Fail-Safe Interlocks (U1–U6)
* **Interlock U1:** Two-step multi-evidence laterality verification gate (CT orientation + landmark checklist) locking plan execution until signed off by the attending surgeon.
* **Interlock U2:** Validated SE(3) spatial transformation modeling supine-to-prone anatomical kidney shift.
* **Interlock U4:** Sterile C-Arm Technologist Communication Card with exact verbal readback scripts.
* **Interlock U5:** Medial calyceal wall proximity alarm preventing counter-puncture vascular injury.

### 8. Multimodal Simulated B-Mode Ultrasound & Operative Positioning Uncertainty (M14)
* **Simulated B-Mode Ultrasound Renderer:** Synthesizes realistic 2D ultrasound frames from 3D CT attenuation volumes via calibrated acoustic impedance ($Z = \rho c$), multi-layer Rayleigh speckle noise, stone posterior acoustic shadowing cones, and calyceal fluid distal acoustic enhancement.
* **Needle Acoustic Visibility Index (NAVI):** Quantifies needle echogenicity based on specular beam-axis incidence angle ($\theta_i$), probe elevation slice thickness drop-off, and cannula acoustic impedance.
* **Flank Acoustic Window Planner:** Analyzes intercostal rib corridor occlusion %, pleural reflection clearance, skin contact conformance %, and target calyx visibility to output procedural probe tilt recommendations.
* **Stratified Operative Positioning Covariance:** Models organ displacement under prone/supine/oblique positions, body habitus (Normal vs Obese BMI $\ge 35$), mechanical ventilation tidal excursion vs end-expiratory apnea clamping, and probe contact pressure.
* **Monte Carlo Clearance Interlock:** Evaluates 2,000 stochastic perturbation draws against colon, spleen, pleura, and intercostal bundles with a mandatory fail-closed interlock if clearance probability drops below $95.0\%$.

### 9. Flexible Nephroscope Kinematic Reachability & Endoluminal Rehearsal (M15)
* **Continuous Caliceal Morphometry & Medial Axis Graph:** Extracts 3D topological centerline skeletons, infundibulopelvic angles (IPA), infundibular lengths ($L_{\text{inf}}$), and narrowest neck diameters ($D_{\text{inf}}$) using Frenet-Serret curvature frames.
* **Calibrated Instrument Registry:** Real-world physical profiles for standard rigid nephroscopes (Karl Storz 26 Fr, Olympus 24 Fr) and flexible ureterorenoscopes/nephroscopes (Boston Scientific LithoVue, Olympus URF-V, Karl Storz Flex-Xc) modeling secondary active deflection and empirical tool-loaded deflection degradation ($\Delta \theta \approx -18^\circ$ with laser fiber/basket).
* **Multi-Calyx Stone Access Coverage:** Geometric line-of-sight and reachability solver predicting single-tract stone clearance percentage, secondary calyx accessibility, and torquing stress thresholds on renal parenchyma.
* **Descriptive Access Caliber Profiles:** Evaluates standard PCNL (24–30 Fr) vs. Mini-PCNL (12–16 Fr) vs. Micro-PCNL (4.8–8 Fr) sheath profiles against estimated intra-renal pressure (IRP) and operative irrigation flow dynamics.
* **Open Medical Image Integrations (Optional Runtime Backends):** Adapter interfaces for TotalSegmentator v2, nnU-Net v2, and 3D Slicer / MONAI Label client bridges (requires external model/package installation; non-installed ML backends fail closed).

---

## 🖥️ Interactive 3D Rehearsal Cockpit

The web interface combines high-performance WebGL 3D rendering with synchronized 2D multi-planar CT imaging and real-time multimodal ultrasound / fluoroscopy simulation:

* **Three.js PBR Shaders:** Translucent renal cortex cutaway, ivory-gold crystalline calculi, vascular trees, skeletal ribs, and color-coded needle access corridors.
* **Synchronized 2D MPR Viewer:** Real-time Axial, Coronal, and Sagittal slice rendering with window/level presets (Soft Tissue, Bone, Kidney) and physical LPS cursor reticles.
* **Multimodal Tri-View Cockpit:** Synchronized side-by-side display of 3D anatomical cutaways, C-arm fluoroscopy DRR projection, and live simulated B-mode ultrasound.
* **Multi-Theme Support:** Clinical Dark, Standard Light, and Hybrid Ergonomic themes.

| Viewport / Render Artifact | Preview Path |
| :---: | :---: |
| **Axial Keyframe Render (Target Slice)** | ![Axial Keyframe](./data/anatomical_preview/keyframes/axial_keyframe.png) |
| **Coronal Keyframe Render (Calyx Axis)** | ![Coronal Keyframe](./data/anatomical_preview/keyframes/coronal_keyframe.png) |
| **C-Arm Bull's-Eye Projection** | ![Bullseye Keyframe](./data/anatomical_preview/keyframes/bullseye_keyframe.png) |

---

## 🚀 Quick Start & Installation

### Prerequisites
* **Python 3.10+** (tested on Python 3.11, 3.12, 3.13)
* Modern web browser supporting WebGL2 (Chrome, Firefox, Edge, Safari)

### 1. Clone the Repository
```bash
git clone https://github.com/theo-73/AcuCalyx.git
cd AcuCalyx
```

### 2. Create Virtual Environment & Install Dependencies
```bash
python -m venv venv
# On Windows:
.\venv\Scripts\activate
# On Linux/macOS:
source venv/bin/activate

pip install -r requirements.txt
pip install -e .
```

### 3. Launch the Web Application
```bash
python -m uvicorn app.api.main:app --host 0.0.0.0 --port 8000 --reload
```
Open **[http://localhost:8000](http://localhost:8000)** in your browser to access the AcuCalyx Surgical Planning Cockpit.

### 4. Running the AcuCalyx CLI
```bash
# Display help and subcommands
acucalyx --help

# Run full end-to-end planning on a CT volume
acucalyx plan --input path/to/scan.nii.gz --output path/to/output_dir --side left

# Run quality gate verification on a DICOM directory
acucalyx qc --dicom-dir path/to/dicom_series/
```

---

## 🧪 Testing & Verification Suite

AcuCalyx maintains a comprehensive, automated test suite spanning unit tests, clinical golden cases, property-based invariants, and end-to-end procedural integration:

```bash
python -m pytest tests/unit tests/golden tests/integration tests/property
```

### Test Suite Structure (465 Tests, 100% Passing):
* **Unit Tests (439 tests, alongside 20 Golden, 4 Property, 1 Integration, & 1 Browser E2E):**
  * Geometry, Coordinates & SimpleITK (`test_coordinates.py`, `test_volumetry.py`)
  * DICOM & NIfTI Ingestion (`test_dicom_ingestion.py`, `test_nifti_ingestion.py`, `test_quality_gate.py`)
  * Trajectory Corridors & Optimization (`test_planning_corridors.py`, `test_pareto.py`, `test_m12_pareto_planning.py`)
  * Virtual Fluoroscopy & DRR (`test_projection.py`, `test_drr_geometry.py`, `test_drr_advanced.py`, `test_m13_virtual_fluoroscopy.py`, `test_m13p_projection_metrology.py`)
  * Multimodal Ultrasound Simulation (`test_m14_ultrasound_simulation.py`)
  * Endoscopy Reachability & Kinematics (`test_m15_endoscopy_reachability.py`)
  * Integrations & External ML Pipelines (`test_m15_integrations.py`)
  * Usability & Safety Interlocks (`test_hazard_engine.py`, `test_usability_engine.py`, `test_phase45_calibration.py`)
  * Cybersecurity, RBAC & Sweeps (`test_security_sweep.py`, `test_auth_and_learning.py`, `test_regulatory_and_cybersecurity.py`, `test_premarket_submission_and_release.py`)
* **Golden Challenge Cases (19 tests):**
  * Normal anatomy, retrorenal colon hazard, staghorn calculus, supracostal high kidney, solitary kidney, severe hydronephrosis, thick-slice rejection, gantry tilt rejection, intercostal NV bundle risk.
* **Property-Based Invariants (4 tests):**
  * Voxel-to-physical roundtrip coordinate precision.
  * Rigid SE(3) transformation Euclidean distance invariance.
  * Distance field monotonicity under dilation.
  * Pareto non-dominance transitivity invariants.
* **Integration & E2E Tests (1 Integration + 1 Browser CDP E2E):**
  * Complete execution from synthetic phantom generation through quality gate, stone volumetry, Pareto optimization, Monte Carlo, DRRs, GLB export, and auditable PDF report, plus automated headless Chromium CDP workstation verification.

---

## 📂 Complete Regulatory & Clinical Documentation Suite

AcuCalyx includes pre-submission Design History File (DHF) templates and regulatory dossier documentation structured for FDA 510(k), IEC 62304, and ISO 14971 review (engineering prototypes requiring formal clinical validation and QA/RA sign-off prior to clinical deployment):

### 1. Foundational Architecture & Research Index
* [**`01_PROJECT_BLUEPRINT_AND_ARCHITECTURE.md`**](./01_PROJECT_BLUEPRINT_AND_ARCHITECTURE.md): Master 24-feature architecture across 7 tiers, clinical narratives, and system design.
* [**`02_IEEE_RESEARCH_AND_LITERATURE_AUDIT.md`**](./02_IEEE_RESEARCH_AND_LITERATURE_AUDIT.md): Deep-dive audit of latest IEEE papers (*TMRB*, *JBHI*, *OJIM*, *Access*); physical realities of kidney surgery.
* [**`03_RUTHLESS_COMPETITIVE_LANDSCAPE.md`**](./03_RUTHLESS_COMPETITIVE_LANDSCAPE.md): Commercial analysis of NDR Medical ANT-X, J&J MONARCH, Siemens syngo, Ceevra, and Avatar Medical.
* [**`04_FEASIBILITY_SELF_AUDIT_SCORECARD.md`**](./04_FEASIBILITY_SELF_AUDIT_SCORECARD.md): 17-point verification matrix of all clinical, physical, and mathematical claims.
* [**`05_DATA_MODELS_TRAINING_AND_TECH_STACK.md`**](./05_DATA_MODELS_TRAINING_AND_TECH_STACK.md): Implementation & ML roadmap, datasets (KiTS23, MSD, TCIA), and 3D Slicer protocols.
* [**`07_PRESENTATION_PITCH_AND_DOCTOR_QA.md`**](./07_PRESENTATION_PITCH_AND_DOCTOR_QA.md): 30-second pitch, clinical analogies, objection responses (*"Aren't doctors already trained for this?"*).
* [**`08_COMPREHENSIVE_CHAT_RESEARCH_ARCHIVE.md`**](./08_COMPREHENSIVE_CHAT_RESEARCH_ARCHIVE.md): Complete chronological record of every research inquiry, derivation, and architectural milestone.

### 2. Clinical Readiness Suite (`docs/clinical/`)
* [`00_M5_5_CLINICAL_READINESS_AND_PRESUB_PLAN.md`](./docs/clinical/00_M5_5_CLINICAL_READINESS_AND_PRESUB_PLAN.md): Premarket submission plan and FDA Q-Submission charter.
* [`01_INVESTIGATIONAL_PROTOCOL_ACU_PILOT_01.md`](./docs/clinical/01_INVESTIGATIONAL_PROTOCOL_ACU_PILOT_01.md): Multi-center prospective clinical feasibility trial protocol.
* [`02_INVESTIGATORS_BROCHURE_IB.md`](./docs/clinical/02_INVESTIGATORS_BROCHURE_IB.md): Investigator's Brochure detailing pre-clinical bench testing.
* [`03_FEASIBILITY_STATISTICAL_ANALYSIS_PLAN.md`](./docs/clinical/03_FEASIBILITY_STATISTICAL_ANALYSIS_PLAN.md): Formal SAP and hypothesis testing for single-tract success.
* [`04_CEC_AND_SAFETY_MONITORING_CHARTER.md`](./docs/clinical/04_CEC_AND_SAFETY_MONITORING_CHARTER.md): Clinical Events Committee & DSMB safety monitoring charter.
* [`05_SITE_INITIATION_AND_CALIBRATION_SPEC.md`](./docs/clinical/05_SITE_INITIATION_AND_CALIBRATION_SPEC.md): Site initiation and physical phantom calibration specification.

### 3. Regulatory DHF Suite (`docs/regulatory/`)
* [`01_DESIGN_AND_DEVELOPMENT_INPUTS_SRS.md`](./docs/regulatory/01_DESIGN_AND_DEVELOPMENT_INPUTS_SRS.md): Software Requirements Specification.
* [`03_ISO_14971_RISK_MANAGEMENT_FILE.md`](./docs/regulatory/03_ISO_14971_RISK_MANAGEMENT_FILE.md): ISO 14971 Risk Management File, FMEA, and Hazard Analysis.
* [`04_IEC_62304_SOFTWARE_LIFECYCLE_AND_SOUP.md`](./docs/regulatory/04_IEC_62304_SOFTWARE_LIFECYCLE_AND_SOUP.md): IEC 62304 Class B Software Lifecycle and SOUP management.
* [`05_CYBERSECURITY_MANAGEMENT_PLAN_AND_SPDF.md`](./docs/regulatory/05_CYBERSECURITY_MANAGEMENT_PLAN_AND_SPDF.md): FDA Secure Product Development Framework (SPDF).
* [`08_DICOM_CONFORMANCE_STATEMENT_PS32.md`](./docs/regulatory/08_DICOM_CONFORMANCE_STATEMENT_PS32.md): Official DICOM PS 3.2 Conformance Statement.
* [`10_PREMARKET_SUBMISSION_DOSSIER_MAP.md`](./docs/regulatory/10_PREMARKET_SUBMISSION_DOSSIER_MAP.md): 510(k) Premarket Notification dossier cross-reference map.
* [`15_HUMAN_FACTORS_AND_USABILITY_ENGINEERING_REPORT.md`](./docs/regulatory/15_HUMAN_FACTORS_AND_USABILITY_ENGINEERING_REPORT.md): IEC 62366 Usability Engineering report.

### 4. Postmarket Operations & eMDR (`docs/postmarket/` & `ops/regulatory/`)
* [`02_MEDICAL_DEVICE_FILE_MDF_INDEX.md`](./docs/postmarket/02_MEDICAL_DEVICE_FILE_MDF_INDEX.md): Medical Device File (MDF) ISO 13485 index.
* [`03_EMDR_PROCEDURE_AND_HL7_ICSR_SPEC.md`](./docs/postmarket/03_EMDR_PROCEDURE_AND_HL7_ICSR_SPEC.md): FDA 21 CFR 803 Electronic Medical Device Reporting (eMDR).
* [`04_HEALTH_HAZARD_ASSESSMENT_AND_RECALL_SOP.md`](./docs/postmarket/04_HEALTH_HAZARD_ASSESSMENT_AND_RECALL_SOP.md): Health Hazard Assessment (HHA) & 21 CFR 7 Recall SOP.
* Automated Ops Tools: [`emdr_icsr_builder.py`](./ops/regulatory/emdr_icsr_builder.py), [`health_hazard_assessor.py`](./ops/regulatory/health_hazard_assessor.py), [`mdf_indexer.py`](./ops/regulatory/mdf_indexer.py), [`pms_analyzer.py`](./ops/regulatory/pms_analyzer.py).

---

## 🗂️ Repository Structure

```
AcuCalyx/
├── 01_PROJECT_BLUEPRINT_AND_ARCHITECTURE.md
├── 02_IEEE_RESEARCH_AND_LITERATURE_AUDIT.md
├── 03_RUTHLESS_COMPETITIVE_LANDSCAPE.md
├── 04_FEASIBILITY_SELF_AUDIT_SCORECARD.md
├── 05_DATA_MODELS_TRAINING_AND_TECH_STACK.md
├── 07_PRESENTATION_PITCH_AND_DOCTOR_QA.md
├── 08_COMPREHENSIVE_CHAT_RESEARCH_ARCHIVE.md
├── README.md                          # Master documentation and quick start
├── pyproject.toml                     # Python packaging and test configuration
├── requirements.txt                   # Production dependencies
│
├── app/                               # Full-Stack Web Application
│   ├── api/                           # FastAPI backend server
│   │   ├── main.py                    # Case lifecycle, LRU volume cache, PHI scrubbing
│   │   ├── routes_drr.py              # Virtual fluoroscopy & DRR streaming
│   │   ├── routes_rehearsal.py        # Intraoperative rehearsal telemetry
│   │   ├── routes_usability.py        # Usability interlocks (U1–U6) & verbal cards
│   │   └── schemas.py                 # Strict Pydantic REST API contracts
│   └── frontend/                      # WebGL Surgical Cockpit
│       ├── index.html                 # UI cockpit layout, theme toggle, modals
│       ├── src/viewport/              # Modular ES6 WebGL 3D & 2D MPR Engines
│       │   ├── Viewer3D.js            # Three.js PBR 3D renderer, virtual scalpel & bivalve
│       │   └── MPRViewer.js           # 2D Multi-Planar Reconstruction slice crosshair renderer
│       └── style.css                  # Dark, Light, and Hybrid clinical themes
│
├── src/acucalyx/                      # Core Computational Geometry & Medical Domain
│   ├── anatomy/                       # Segmentation backends, confidence, thoracic risk
│   ├── audit/                         # Cryptographic SHA-256 provenance tracking
│   ├── clinical/                      # Intraoperative calibration & fidelity evaluator
│   ├── collecting_system/             # Calyceal infundibular visibility gating
│   ├── cybersecurity/                 # PHIGuard (PS 3.15), STRIDE threat model, SBOM
│   ├── dicom/                         # DICOM PS 3.2 conformance test harness
│   ├── data/                          # Dataset catalog and trusted research registry
│   ├── endoscopy/                     # Flexible/rigid scope kinematics, reachability & morphometry
│   ├── fluoroscopy/                   # C-arm kinematics, DRR raymarcher, ALARA metrics
│   ├── geometry/                      # Coordinates, transforms, SimpleITK bridge, SDF
│   ├── ingestion/                     # DICOM / NIfTI loaders and quality gate
│   ├── integrations/                  # TotalSegmentator v2, nnU-Net pipeline, Slicer/MONAI bridge
│   ├── phantom/                       # Physical 3D printable phantom & mold generator
│   ├── planning/                      # 3-tier Pareto optimizer, scope kinematics, reach
│   ├── regulatory/                    # ISO 14971 safety boundaries, plan integrity
│   ├── reports/                       # ReportLab PDF surgical planning report generator
│   ├── research/                      # Human factors, NASA-TLX, task analysis
│   ├── stones/                        # Calculus candidate detection, volumetry, scoring
│   ├── ultrasound/                    # Multimodal B-mode simulator, NAVI, covariance, acoustic window
│   ├── uncertainty/                   # Monte Carlo motion perturbation and risk scoring
│   ├── usability/                     # OR surgical protocols and safety interlocks
│   ├── validation/                    # ASTM F2554 procedural validation & Clopper-Pearson
│   ├── cli.py                         # Command-line interface entry points
│   └── pipeline.py                    # End-to-end PCNL multi-stage execution pipeline
│
├── docs/                              # Formal Regulatory & Clinical DHF Dossiers
│   ├── clinical/                      # Clinical trials, SAP, IB, site calibration
│   ├── postmarket/                    # Postmarket surveillance, eMDR, HHA recall SOP
│   ├── regulatory/                    # IEC 62304, ISO 14971, SPDF, DICOM PS 3.2
│   └── third_party/                   # Open-source and third-party license matrices
│
├── ops/regulatory/                    # Automated Medical Device Ops & Vigilance Scripts
│   ├── emdr_icsr_builder.py           # HL7 ICSR XML adverse event generator
│   ├── health_hazard_assessor.py      # Quantitative health hazard severity classifier
│   ├── mdf_indexer.py                 # Medical Device File (MDF) automated indexer
│   └── pms_analyzer.py                # Postmarket complaint trend & signal detector
│
├── tests/                             # Verification & Test Suite (465 Tests)
│   ├── e2e/                           # Automated headless Chromium CDP E2E journey (1 test)
│   ├── golden/                        # 20 golden validation & expert cohort checks
│   ├── integration/                   # Full end-to-end pipeline execution test (1 test)
│   ├── phantom/                       # Synthetic CT phantom generator fixture
│   ├── property/                      # Mathematical invariants (SE(3), SDF, Pareto; 4 tests)
│   └── unit/                          # 439 unit tests across all submodules
│
└── data/                              # Anatomical reference meshes & sample models
    └── anatomical_preview/            # High-resolution 3D GLB renal structures
```

---

## 🏥 Target Regulatory Framework & Exploratory Health Economics

* **Intended Regulatory Pathway (Pre-Submission Modeling):** FDA 510(k) Class II Medical Device (21 CFR 892.2050 - *Medical image management and processing system*, Product Code **LLZ**).
* **Clinical Decision Support Alignment:** Designed in alignment with FDA CDS Guidance (Sept 2022) to enable independent clinician review of input imaging, anatomical segmentation contours, and candidate clearance metrics.
* **Reference Predicate Landscape:** Ceevra (K173426), Avatar Medical (K232490), Philips syngo DynaCT (K151800).
* **Exploratory Reimbursement Alignment (Research Modeling):**
  * **CPT 76376 / 76377:** Investigated as potential procedural coding classifications for advanced 3D radiologic evaluation following regulatory clearance and clinical evidence development. No commercial billing clearance is currently claimed.
* **Institutional Economics Hypothesis:** Preclinical models hypothesize workflow efficiencies from structured 3D candidate comparison, subject to prospective clinical verification.

---

## 👥 Contributing & Team Collaboration

We welcome contributions from clinical researchers, software engineers, and biomedical data scientists.
Please review our [**Contributing Guidelines (CONTRIBUTING.md)**](CONTRIBUTING.md) for details on:
* **Zero-PHI Compliance:** Strict prohibition of raw patient data and enforcement of DICOM PS 3.15 de-identification
* **Collaboration Workflows:** Branch & PR workflow for teammates and Fork & PR workflow for community contributors
* **Commit Standards:** Conventional Commits (`feat`, `fix`, `docs`, `test`, `refactor`)
* **Quality Gates:** 100% pass requirement on the complete test suite (`pytest tests/unit tests/golden tests/integration tests/property`)

---

## ⚖️ Investigational & Research Software Disclaimer

> **CAUTION — Investigational & Nonclinical Research Software.**  
> AcuCalyx™ is an investigational software prototype developed for research and pre-procedural planning evaluation only. It is not cleared for diagnostic or therapeutic clinical use. The system does not provide autonomous surgical guidance, automate puncture execution, or guarantee clinical outcomes (such as complication avoidance or complete stone clearance). All trajectories, hazard clearances, and anatomical contours are computational decision support and must be independently evaluated by qualified medical professionals against native patient imaging.

---

<div align="center">
  <sub>Engineered by Tejas and the AcuCalyx Medical AI Systems Architecture Team • 2026</sub>
</div>
