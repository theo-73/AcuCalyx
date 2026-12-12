/**
 * Clinical Validation Gate View Component (Milestone M15-V)
 * Mounts multi-reader CT Urography cohort benchmark results, VMTK centerline MAE,
 * calyx sensitivity, and Hausdorff 95th percentile metrics.
 */

import { api } from '../services/api.js';
import { escapeHtml } from '../utils/dom.js';

export class ValidationView {
  constructor() {
    this.container = document.getElementById('view-validation');
    window.reEvaluateValidationGate = () => this.reEvaluateValidationGate();
  }

  async reEvaluateValidationGate() {
    const btn = document.getElementById('btn-re-evaluate-validation-gate');
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Running Validation Benchmark...';
    }
    try {
      await api.post('/api/validation/ctu/benchmark/run', {});
      if (typeof window.showToast === 'function') {
        window.showToast('CT Urography validation benchmark re-evaluated.', 'success');
      }
      await this.mount();
    } catch (err) {
      if (typeof window.showToast === 'function') {
        window.showToast(`Validation benchmark failed: ${err.message}`, 'error');
      }
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async mount() {
    const target = document.getElementById('validation-content-container');
    if (!target) return;
    try {
      const data = await api.get('/api/validation/m15-ctu-validation-gate');
      const cases = data.cases || data.report?.case_evaluations || [];
      const maeVal = data.summary_metrics?.centerline_mae_mean_mm ?? data.mean_surface_distance_mm ?? null;
      const sensVal = data.summary_metrics?.calyx_sensitivity_mean != null
        ? (data.summary_metrics.calyx_sensitivity_mean * 100)
        : (data.calyx_sensitivity_pct ?? null);
      const isPass = String(data.status || '').toUpperCase().includes('PASS');
      const maePct = maeVal != null ? Math.max(4, Math.min(100, (1 - Math.min(Number(maeVal), 1.0) / 1.0) * 100)) : 0;
      const sensPct = sensVal != null ? Math.max(0, Math.min(100, Number(sensVal))) : 0;
      const decisionHuman = data.all_cases_passed === false
        ? 'Cohort threshold review required'
        : 'All CT Urography & VMTK thresholds satisfied';

      const noticeBanner = data.benchmark_notice
        ? `<div role="note" class="provenance-notice-bar">
            <span class="provenance-notice-label">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
              Benchmark Provenance
            </span>
            <span style="flex: 1 1 320px;">${escapeHtml(data.benchmark_notice)}</span>
          </div>`
        : '';

      target.innerHTML = `
        ${noticeBanner}
        <div class="metrics-grid">
          <div class="metric-card">
            <div class="metric-title">
              <span>Validation Gate Decision</span>
              <span class="state-badge ${isPass ? 'state-planned' : 'state-rejected'}">${isPass ? 'Verified' : 'Attention'}</span>
            </div>
            <div class="metric-value" style="color: ${isPass ? 'var(--accent-teal)' : 'var(--accent-red)'};">${escapeHtml(data.status || '--')}</div>
            <div class="metric-sub">${escapeHtml(decisionHuman)}</div>
            ${data.executive_decision ? `<div><span class="code-subpill">${escapeHtml(data.executive_decision)}</span></div>` : ''}
          </div>
          <div class="metric-card">
            <div class="metric-title">
              <span>Centerline Mean Error (MAE)</span>
            </div>
            <div class="metric-value tabular-nums" style="color: var(--accent-cyan);">
              ${maeVal != null ? `${Number(maeVal).toFixed(2)}<span class="metric-unit">mm</span>` : '--'}
            </div>
            <div class="metric-sub">Specification threshold &lt; 1.00 mm</div>
            <div class="metric-meter" aria-hidden="true">
              <div class="metric-meter-fill" style="width: ${maePct.toFixed(0)}%; background: var(--accent-cyan);"></div>
            </div>
          </div>
          <div class="metric-card">
            <div class="metric-title">
              <span>Calyx Branch Sensitivity</span>
            </div>
            <div class="metric-value tabular-nums" style="color: var(--accent-teal);">
              ${sensVal != null ? `${Number(sensVal).toFixed(1)}<span class="metric-unit">%</span>` : '--'}
            </div>
            <div class="metric-sub">Specification threshold &ge; 90.0%</div>
            <div class="metric-meter" aria-hidden="true">
              <div class="metric-meter-fill" style="width: ${sensPct.toFixed(0)}%; background: var(--accent-teal);"></div>
            </div>
          </div>
        </div>

        <div class="section-container">
          <div class="section-header">
            <div class="view-header-copy">
              <h3 class="section-title">Multi-Reader Clinical CT Urography Cohort Evaluation</h3>
              <p class="view-subtitle" style="font-size: 12px;">Automated centerline and calyx detection agreement against manual expert urologist and radiologist consensus.</p>
            </div>
            <div class="view-header-actions">
              <button id="btn-re-evaluate-validation-gate" class="btn btn-sm btn-outline">
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>
                <span>Re-Evaluate Validation Gate</span>
              </button>
            </div>
          </div>

          <div style="overflow-x: auto;">
            <table class="comparison-matrix-table tabular-nums">
              <thead>
                <tr>
                  <th>Case ID</th>
                  <th>Pathology / Anatomy</th>
                  <th>Centerline MAE</th>
                  <th>Hausdorff H95</th>
                  <th>Calyx Sensitivity</th>
                  <th>Dice Coeff.</th>
                  <th>Decision</th>
                </tr>
              </thead>
              <tbody>
                ${cases.length > 0 ? cases.map(c => `
                  <tr>
                    <td><span style="font-family: var(--font-mono); font-weight: 700; color: var(--accent-cyan);">${escapeHtml(c.case_id)}</span></td>
                    <td>${escapeHtml(c.pathology || '--')}</td>
                    <td style="font-weight: 600; color: var(--accent-cyan);">${c.centerline_mae_mm != null ? `${c.centerline_mae_mm.toFixed(2)} mm` : '--'}</td>
                    <td>${c.hausdorff_distance_h95_mm != null ? `${c.hausdorff_distance_h95_mm.toFixed(2)} mm` : '--'}</td>
                    <td style="font-weight: 600; color: var(--accent-teal);">${c.calyx_sensitivity != null ? `${(c.calyx_sensitivity * 100).toFixed(1)}%` : '--'}</td>
                    <td>${c.dice_similarity_coefficient != null ? c.dice_similarity_coefficient.toFixed(3) : '--'}</td>
                    <td><span class="state-badge ${c.decision === 'FAIL' ? 'state-rejected' : 'state-planned'}">${escapeHtml(c.decision || '--')}</span></td>
                  </tr>
                `).join('') : `
                  <tr>
                    <td colspan="7" style="padding: 28px; text-align: center; color: var(--text-secondary);">
                      No CT Urography cohort evaluation cases recorded yet. Click <strong>"Re-Evaluate Validation Gate"</strong> to run the benchmark.
                    </td>
                  </tr>
                `}
              </tbody>
            </table>
          </div>
        </div>
      `;

      document.getElementById('btn-re-evaluate-validation-gate')?.addEventListener('click', () => {
        this.reEvaluateValidationGate();
      });
    } catch (err) {
      target.innerHTML = `<div style="color: var(--accent-red); padding: 20px;">Failed to load validation gate metrics: ${escapeHtml(err.message)}</div>`;
    }
  }
}
