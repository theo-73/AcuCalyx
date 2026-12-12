/**
 * Clinical Landing View Component (#/landing)
 * Public v4 editorial entry experience with #view-landing scroll choreography,
 * sticky 3-stage workstation screenshot crossfade, looping 3D WebM orbit controls,
 * cursor-tracked card sheen, mobile drawer navigation, and direct Sign In / Demo Persona hooks.
 */

import { authService } from '../services/auth.js';
import { showToast } from '../components/Toast.js';

const STAGE_META = [
  {
    route: 'AcuCalyx Cockpit · Synthetic phantom',
    badgeText: 'PLAN_GENERATED',
    badgeClass: 'clinical-state state-pass-dark',
    desc: 'X-ray kidney silhouette · Pareto ranking & axial CT slice',
  },
  {
    route: 'AcuCalyx Cockpit · Precondition gate halt',
    badgeText: 'HALTED · 0 TRACTS',
    badgeClass: 'clinical-state state-reject-dark',
    desc: 'Fail-closed rejection when Interlock U1 or clearance bounds fail',
  },
  {
    route: 'Preoperative Briefing · ReportLab PDF export',
    badgeText: 'PDF BRIEFING',
    badgeClass: 'clinical-state state-caution-dark',
    desc: 'Two-page PDF with CT keyframes, C-arm angles & SHA-256 hash',
  },
];

export class LandingView {
  constructor() {
    this.container = document.getElementById('view-landing');
    this._bound = false;
  }

  async mount() {
    if (!this.container) {
      this.container = document.getElementById('view-landing');
    }
    if (!this.container || this._bound) return;
    this._bound = true;

    const scrollRoot = this.container;
    const prefersReduced = Boolean(
      window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches
    );

    // 1. Mobile navigation drawer toggle
    const navEl = document.getElementById('landing-nav');
    const menuBtn = document.getElementById('landing-mobile-menu-btn');
    const drawerEl = document.getElementById('landing-mobile-drawer');
    const closeDrawer = () => {
      if (!drawerEl || !menuBtn) return;
      drawerEl.classList.remove('open');
      navEl?.classList.remove('menu-open');
      menuBtn.setAttribute('aria-expanded', 'false');
    };

    menuBtn?.addEventListener('click', () => {
      if (!drawerEl) return;
      const open = drawerEl.classList.toggle('open');
      navEl?.classList.toggle('menu-open', open);
      menuBtn.setAttribute('aria-expanded', String(open));
    });

    // 2. Smooth-scroll anchor links without overwriting the SPA hash route
    scrollRoot.querySelectorAll('[data-landing-scroll]').forEach((link) => {
      link.addEventListener('click', (e) => {
        e.preventDefault();
        closeDrawer();
        const targetId = link.getAttribute('data-landing-scroll');
        const targetEl = document.getElementById(targetId);
        if (targetEl) {
          targetEl.scrollIntoView({ behavior: prefersReduced ? 'auto' : 'smooth', block: 'start' });
        }
      });
    });

    // 3. Scroll progress bar, frosted header transition, and gentle hero parallax
    const progressBar = document.getElementById('landing-scroll-progress-bar');
    const heroImg = document.getElementById('landing-hero-parallax-img');
    let scrollTicking = false;

    const onScrollFrame = () => {
      scrollTicking = false;
      const scrollTop = scrollRoot.scrollTop || 0;
      const maxScroll = Math.max(0, scrollRoot.scrollHeight - scrollRoot.clientHeight);
      const pct = maxScroll > 0 ? Math.min(100, Math.max(0, (scrollTop / maxScroll) * 100)) : 0;
      if (progressBar) {
        progressBar.style.width = `${pct.toFixed(2)}%`;
      }
      navEl?.classList.toggle('scrolled', scrollTop > 40);

      if (!prefersReduced && window.innerWidth >= 768 && heroImg && scrollTop < window.innerHeight * 1.15) {
        const offset = scrollTop * 0.12;
        heroImg.style.transform = `translate3d(0, ${offset.toFixed(1)}px, 0) scale(1.03)`;
      }
    };

    scrollRoot.addEventListener(
      'scroll',
      () => {
        if (!scrollTicking) {
          scrollTicking = true;
          requestAnimationFrame(onScrollFrame);
        }
      },
      { passive: true }
    );
    onScrollFrame();

    // 4. Subtle entrance reveals & cited statistic count-ups
    const revealEls = scrollRoot.querySelectorAll('.reveal');
    if (typeof IntersectionObserver !== 'undefined' && revealEls.length > 0) {
      const revealObserver = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (!entry.isIntersecting) return;
            entry.target.classList.add('in-view');
            entry.target.querySelectorAll('[data-count]').forEach((numEl) => {
              if (numEl.dataset.counted) return;
              numEl.dataset.counted = '1';
              const target = Number(numEl.dataset.count);
              const decimals = Number(numEl.dataset.decimals || 0);
              if (prefersReduced || Number.isNaN(target)) {
                numEl.textContent = Number.isNaN(target) ? numEl.textContent : target.toFixed(decimals);
                return;
              }
              const duration = 760;
              const start = performance.now();
              const step = (now) => {
                const t = Math.min(1, (now - start) / duration);
                const eased = 1 - Math.pow(1 - t, 3);
                numEl.textContent = (eased * target).toFixed(decimals);
                if (t < 1) requestAnimationFrame(step);
              };
              requestAnimationFrame(step);
            });
            revealObserver.unobserve(entry.target);
          });
        },
        { root: scrollRoot, threshold: 0.12, rootMargin: '0px 0px -30px 0px' }
      );
      revealEls.forEach((el) => revealObserver.observe(el));
    } else {
      revealEls.forEach((el) => el.classList.add('in-view'));
    }

    // 6. Sticky & clickable 3-stage workstation screenshot switcher
    const chapters = scrollRoot.querySelectorAll('.chapter');
    const stageBtns = scrollRoot.querySelectorAll('[data-stage-btn]');
    const slides = scrollRoot.querySelectorAll('.stage-slide');
    const winRoute = document.getElementById('landing-stage-route');
    const winState = document.getElementById('landing-stage-state');
    const capDesc = document.getElementById('landing-stage-desc');

    const setActiveStep = (idx) => {
      chapters.forEach((ch, i) => {
        const active = i === idx;
        ch.classList.toggle('active', active);
        ch.setAttribute('aria-selected', String(active));
      });
      stageBtns.forEach((btn) => {
        btn.classList.toggle('active', Number(btn.getAttribute('data-stage-btn')) === idx);
      });
      slides.forEach((sl, i) => sl.classList.toggle('active', i === idx));
      const meta = STAGE_META[idx];
      if (meta) {
        if (winRoute) winRoute.textContent = meta.route;
        if (winState) {
          winState.textContent = meta.badgeText;
          winState.className = meta.badgeClass;
        }
        if (capDesc) capDesc.textContent = meta.desc;
      }
    };

    chapters.forEach((ch) => {
      const idx = Number(ch.getAttribute('data-step'));
      ch.addEventListener('click', () => {
        if (!Number.isNaN(idx)) setActiveStep(idx);
      });
      ch.addEventListener('keydown', (e) => {
        if ((e.key === 'Enter' || e.key === ' ') && !Number.isNaN(idx)) {
          e.preventDefault();
          setActiveStep(idx);
        }
      });
    });

    stageBtns.forEach((btn) => {
      btn.addEventListener('click', () => {
        const idx = Number(btn.getAttribute('data-stage-btn'));
        if (!Number.isNaN(idx)) setActiveStep(idx);
      });
    });

    if (typeof IntersectionObserver !== 'undefined' && chapters.length > 0) {
      const chapterObserver = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (entry.isIntersecting) {
              const idx = Number(entry.target.getAttribute('data-step'));
              if (!Number.isNaN(idx)) setActiveStep(idx);
            }
          });
        },
        { root: scrollRoot, rootMargin: '-38% 0px -38% 0px', threshold: 0.01 }
      );
      chapters.forEach((ch) => chapterObserver.observe(ch));
    }

    // 7. Viewport-aware 3D corridor WebM orbit auto-pause & manual toggle
    const videoEl = document.getElementById('landing-corridor-video');
    const videoBtn = document.getElementById('landing-video-toggle');
    let userPausedVideo = prefersReduced;

    if (videoEl) {
      if (prefersReduced) {
        videoEl.pause();
        if (videoBtn) {
          videoBtn.textContent = 'Play 3D orbit';
          videoBtn.setAttribute('aria-pressed', 'true');
        }
      }

      if (typeof IntersectionObserver !== 'undefined') {
        const videoObserver = new IntersectionObserver(
          (entries) => {
            entries.forEach((entry) => {
              if (entry.isIntersecting && !userPausedVideo) {
                videoEl.play().catch(() => {});
              } else if (!entry.isIntersecting) {
                videoEl.pause();
              }
            });
          },
          { root: scrollRoot, threshold: 0.2 }
        );
        videoObserver.observe(videoEl);
      }

      videoBtn?.addEventListener('click', () => {
        if (videoEl.paused) {
          userPausedVideo = false;
          videoEl.play().catch(() => {});
          videoBtn.textContent = 'Pause 3D orbit';
          videoBtn.setAttribute('aria-pressed', 'false');
        } else {
          userPausedVideo = true;
          videoEl.pause();
          videoBtn.textContent = 'Play 3D orbit';
          videoBtn.setAttribute('aria-pressed', 'true');
        }
      });
    }

    // 8. Topbar / Hero CTAs opening unified Auth modal or #/login on the requested tab
    const openAuthTab = (tabName, prefillUsername = '') => {
      closeDrawer();
      if (typeof window.openAuthExperience === 'function') {
        window.openAuthExperience(tabName);
      } else if (typeof window.portalOpenLogin === 'function') {
        window.portalOpenLogin(tabName);
      } else {
        window.location.hash = '#/login';
      }
      if (prefillUsername) {
        const userEl = document.getElementById('login-username');
        if (userEl) userEl.value = prefillUsername;
        document.getElementById('login-password')?.focus();
      }
    };

    document.getElementById('landing-btn-signin')?.addEventListener('click', () => openAuthTab('signin'));
    document.getElementById('landing-hero-signin')?.addEventListener('click', () => openAuthTab('signin'));
    document.getElementById('landing-mobile-btn-signin')?.addEventListener('click', () => openAuthTab('signin'));
    document.getElementById('landing-btn-signup')?.addEventListener('click', () => openAuthTab('signup'));
    document.getElementById('landing-btn-launch-demo')?.addEventListener('click', () => openAuthTab('demo'));
    document.getElementById('landing-hero-demo')?.addEventListener('click', () => openAuthTab('demo'));

    // 9. Check if sandbox demo profiles are enabled on this backend
    const demoProfiles = await authService.listDemoProfiles();
    if (!Array.isArray(demoProfiles) || demoProfiles.length === 0) {
      const btnNavDemo = document.getElementById('landing-btn-launch-demo');
      const btnHeroDemo = document.getElementById('landing-hero-demo');
      if (btnNavDemo) btnNavDemo.style.display = 'none';
      if (btnHeroDemo) btnHeroDemo.style.display = 'none';
      const grid = scrollRoot.querySelector('.landing-doctors-grid');
      if (grid) {
        grid.innerHTML = `
          <div class="auth-demo-disabled-note" style="grid-column: 1 / -1;">
            <strong>Sandbox demo disabled in production — use Sign in</strong>
            <p>Passwordless demo personas are disabled in production mode. Sign in with your institutional clinician credentials or create an account.</p>
            <button type="button" class="landing-btn landing-btn-primary" id="landing-prod-signin-btn">Sign in</button>
          </div>
        `;
        document.getElementById('landing-prod-signin-btn')?.addEventListener('click', () => openAuthTab('signin'));
      }
      return;
    }

    // 10. 1-click Demo Persona cards
    scrollRoot.querySelectorAll('[data-demo-username]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const username = btn.getAttribute('data-demo-username');
        if (!username) return;
        const originalHtml = btn.innerHTML;
        btn.disabled = true;
        btn.textContent = 'Signing in...';
        try {
          const doc = await authService.loginDemoDoctor(username);
          showToast(`Signed in to ${doc.full_name}'s demo vault.`, 'success');
        } catch (err) {
          showToast(err.message, 'warning', 4500);
          if (err.status === 403 || err.status === 404 || err.code === 'DEMO_DISABLED') {
            openAuthTab('signin', username);
          } else {
            openAuthTab('signin');
          }
        } finally {
          btn.disabled = false;
          btn.innerHTML = originalHtml;
        }
      });
    });
  }
}
