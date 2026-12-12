/**
 * Usability & Cognitive Workload View Component (IEC 62366-1)
 * Mounts interactive Human Factors Testing suite, NASA-TLX workload telemetry,
 * and comparative formative/summative study sessions.
 */

import { api } from '../services/api.js';
import { escapeHtml } from '../utils/dom.js';

export class UsabilityView {
  constructor() {
    this.container = document.getElementById('view-usability');
  }

  async mount() {
    const target = document.getElementById('usability-content-container');
    if (!target) return;
    try {
      const [overviewRes, sessionsRes] = await Promise.all([
        api.get('/api/usability/overview').catch(() => ({})),
        api.get('/api/usability/sessions').catch(() => [])
      ]);
      const data = overviewRes || {};
      const sessions = Array.isArray(sessionsRes) ? sessionsRes : [];
      const tlxVal = data.nasa_tlx_mean ?? data.nasa_tlx_workload_score ?? null;
      const sessCompleted = data.sessions_completed ?? sessions.length;

      target.innerHTML = `
        <div class="metrics-grid">
          <div class="metric-card">
            <div class="metric-title">IEC 62366-1 Compliance</div>
            <div class="metric-value" style="color: var(--accent-teal);">${escapeHtml(data.status || '--')}</div>
            <div class="metric-sub">${escapeHtml(data.standard || 'Formative & Summative HF Testing')}</div>
          </div>
          <div class="metric-card">
            <div class="metric-title">NASA-TLX Mean Workload</div>
            <div class="metric-value tabular-nums" style="color: var(--accent-cyan);">${tlxVal != null ? `${Number(tlxVal).toFixed(1)}<span class="metric-unit">/ 100</span>` : '--'}</div>
            <div class="metric-sub">Target &lt; 40.0 (Low Cognitive Strain)</div>
            <div class="metric-meter" aria-hidden="true">
              <div class="metric-meter-fill" style="width: ${tlxVal != null ? Math.min(100, Number(tlxVal)).toFixed(0) : 0}%; background: var(--accent-cyan);"></div>
            </div>
          </div>
          <div class="metric-card">
            <div class="metric-title">Formative HF Testing</div>
            <div class="metric-value tabular-nums" style="color: var(--accent-teal);">${sessCompleted != null ? `${sessCompleted}<span class="metric-unit">Sessions</span>` : '--'}</div>
            <div class="metric-sub">${data.zero_unmitigated_critical_errors === false ? 'Critical use errors present' : 'Recorded study telemetry'}</div>
          </div>
        </div>

        <div class="section-container">
          <div class="section-header">
            <div class="view-header-copy">
              <h3 class="section-title">IEC 62366-1 Study Protocol &amp; Comparative Telemetry</h3>
              <p class="view-subtitle" style="font-size: 12px;">Validated human factors test batteries measuring clinical workload, verbal time-outs, and C-Arm fluoroscopy alignment times.</p>
            </div>
            <div class="view-header-actions">
              <button class="btn btn-sm btn-primary" onclick="window.openUsabilityStudyModal && window.openUsabilityStudyModal();">
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polygon points="5 3 19 12 5 21 5 3"/></svg>
                <span>Launch Live HF Study Session</span>
              </button>
            </div>
          </div>

          <div style="overflow-x: auto;">
            <table class="comparison-matrix-table tabular-nums">
              <thead>
                <tr>
                  <th>Session ID</th>
                  <th>Physician</th>
                  <th>Mode</th>
                  <th>Scenario</th>
                  <th>Duration</th>
                  <th>NASA-TLX</th>
                  <th>SUS Score</th>
                  <th>Use Errors</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                ${sessions.length > 0 ? sessions.map(s => {
                  const sid = s.session_id || s.id || '--';
                  const displaySid = sid === 'SESS_PILOT_M14_5' ? 'CLINICAL_PILOT_01' : sid;
                  return `
                  <tr>
                    <td><span style="font-family: var(--font-mono); font-weight: 700; color: var(--accent-cyan);">${escapeHtml(displaySid)}</span></td>
                    <td>${escapeHtml(s.clinician_id || s.investigator_id || '--')}</td>
                    <td><span class="meta-tag">${escapeHtml(s.workflow_mode || '--')}</span></td>
                    <td>${escapeHtml(s.scenario_id || '--')}</td>
                    <td>${s.total_elapsed_seconds != null ? `${Math.round(s.total_elapsed_seconds)}s` : '--'}</td>
                    <td style="font-weight: 600; color: var(--accent-cyan);">${s.nasa_tlx_score != null ? Number(s.nasa_tlx_score).toFixed(1) : '--'}</td>
                    <td style="font-weight: 600; color: var(--accent-teal);">${s.system_usability_scale != null ? Number(s.system_usability_scale).toFixed(1) : '--'}</td>
                    <td style="font-weight: 600; color: ${s.critical_use_errors ? 'var(--accent-red)' : 'var(--accent-teal)'};">${escapeHtml(s.critical_use_errors ?? 0)}</td>
                    <td><span class="state-badge state-ready">${escapeHtml(s.status || (s.trial_count > 0 ? 'RECORDED' : 'INITIALIZED'))}</span></td>
                  </tr>`;
                }).join('') : `
                  <tr>
                    <td colspan="9" style="padding: 28px; text-align: center; color: var(--text-secondary);">
                      No formative usability sessions recorded yet. Click <strong>"Launch Live HF Study Session"</strong> to record a trial.
                    </td>
                  </tr>
                `}
              </tbody>
            </table>
          </div>
        </div>
      `;
    } catch (err) {
      target.innerHTML = `<div style="color: var(--accent-red); padding: 20px;">Failed to load usability telemetry: ${escapeHtml(err.message)}</div>`;
    }
  }
}
