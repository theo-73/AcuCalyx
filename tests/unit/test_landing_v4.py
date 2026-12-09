"""
Regression tests for the AcuCalyx v4 landing page:
- Air-gapped self-hosted WOFF2 fonts, WebP product captures, and 3D WebM orbit video
- Clinical credibility guardrails (cited literature, honest investigational notice, demo persona labels)
- Scoped CSS contracts (overflow: clip preserving sticky pipeline, WCAG AA contrast tokens)
- Live FastAPI static serving and required E2E DOM hooks
"""

from pathlib import Path
import re

from fastapi.testclient import TestClient

from app.api.main import app


FRONTEND_DIR = Path(__file__).resolve().parents[2] / "app" / "frontend"


def _extract_landing_section(html: str) -> str:
    match = re.search(
        r'<section id="view-landing"[^>]*>.*?</section>\s*<!-- VIEW 1:',
        html,
        flags=re.DOTALL,
    )
    assert match is not None, "Could not locate #view-landing section in app/frontend/index.html"
    return match.group(0)


def test_landing_v4_self_hosted_assets_and_fonts_exist():
    expected_files = [
        FRONTEND_DIR / "landing.css",
        FRONTEND_DIR / "fonts" / "SourceSerif4-Regular.woff2",
        FRONTEND_DIR / "fonts" / "SourceSerif4-Italic.woff2",
        FRONTEND_DIR / "fonts" / "Inter-Regular.woff2",
        FRONTEND_DIR / "fonts" / "Inter-SemiBold.woff2",
        FRONTEND_DIR / "assets" / "landing" / "hero_kidney_widescreen.webp",
        FRONTEND_DIR / "assets" / "landing" / "real_cockpit.webp",
        FRONTEND_DIR / "assets" / "landing" / "real_no_safe_plan.webp",
        FRONTEND_DIR / "assets" / "landing" / "real_timeout_pdf.webp",
        FRONTEND_DIR / "assets" / "landing" / "corridor_3d_orbit.webm",
        FRONTEND_DIR / "assets" / "landing" / "corridor_3d_poster.webp",
    ]
    for path in expected_files:
        assert path.is_file() and path.stat().st_size > 1024, f"Missing or empty landing asset: {path}"


def test_landing_v4_credibility_seo_and_dom_contracts():
    html = (FRONTEND_DIR / "index.html").read_text(encoding="utf-8")
    landing = _extract_landing_section(html)

    # Air-gapped compliance: zero external Google Fonts / CDN stylesheet links
    assert "fonts.googleapis.com" not in html
    assert 'rel="stylesheet" href="landing.css' in html
    assert 'name="description"' in html
    assert 'property="og:title"' in html

    # P0 credibility checks
    assert "Investigational research prototype. Not cleared or approved by the FDA." in landing
    assert "FDA Clinical Decision Support boundaries" not in landing
    assert "HIPAA § 164.502" not in landing
    assert "2–5%" not in landing
    assert "Per-physician case isolation (demo)" in landing
    assert "Demo persona" in landing
    assert "DICOM de-identification (in progress)" in landing

    # Peer-reviewed clinical citations present
    assert "Metzler IS et al." in landing
    assert "de la Rosette J et al." in landing
    assert "El-Nahas AR et al." in landing

    # Required E2E & auth hooks preserved
    for required_hook in (
        'id="landing-btn-signin"',
        'id="landing-btn-launch-demo"',
        'id="landing-hero-demo"',
        'id="landing-hero-signin"',
        'class="landing-doctors-grid"',
        'data-demo-username="elena.chen"',
        'data-demo-username="marcus.ramirez"',
        'data-demo-username="sarah.jenkins"',
        'id="landing-corridor-video"',
        "assets/landing/corridor_3d_orbit.webm",
        "assets/landing/real_cockpit.webp",
        "assets/landing/real_no_safe_plan.webp",
        "assets/landing/real_timeout_pdf.webp",
    ):
        assert required_hook in landing, f"Missing required v4 landing hook: {required_hook}"


def test_landing_v4_stylesheet_preserves_sticky_and_wcag_tokens():
    css = (FRONTEND_DIR / "landing.css").read_text(encoding="utf-8")

    # Overflow must use clip (never hidden) on .tinted-band so position: sticky works
    assert "overflow: clip;" in css
    assert "position: sticky;" in css
    assert "prefers-reduced-motion: reduce" in css

    # WCAG AA verified contrast tokens
    assert "--ink-muted: #5b6e74;" in css
    assert "--copper-accessible: #86561a;" in css

    # Strictly semantic clinical state palette
    assert "--state-reject-light: #b3392f;" in css
    assert "--state-reject-dark: #e5786d;" in css
    assert "--state-caution-dark: #e0b04a;" in css


def test_landing_v4_assets_served_by_fastapi():
    client = TestClient(app)
    for url in (
        "/",
        "/landing.css",
        "/src/views/LandingView.js",
        "/fonts/SourceSerif4-Regular.woff2",
        "/fonts/Inter-Regular.woff2",
        "/assets/landing/hero_kidney_widescreen.webp",
        "/assets/landing/real_cockpit.webp",
        "/assets/landing/corridor_3d_orbit.webm",
    ):
        resp = client.get(url)
        assert resp.status_code == 200, f"Expected 200 for {url}, got {resp.status_code}"
