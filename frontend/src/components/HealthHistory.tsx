import React, { useState, useEffect, useCallback } from 'react';
import { api, LongitudinalSummary, BodyMetricRecord } from '../services/api';

interface HealthHistoryProps {
  userId: number;
}

const CHART_OPTIONS: Array<{ key: keyof BodyMetricRecord; label: string; unit: string; color: string }> = [
  { key: 'weight_kg', label: 'Weight', unit: 'kg', color: '#0f766e' },
  { key: 'bmi', label: 'BMI', unit: '', color: '#0284c7' },
  { key: 'body_fat_pct', label: 'Body Fat %', unit: '%', color: '#d97706' },
  { key: 'skeletal_muscle_kg', label: 'Skeletal Muscle', unit: 'kg', color: '#15803d' },
  { key: 'visceral_fat_level', label: 'Visceral Fat', unit: 'lvl', color: '#b91c1c' },
  { key: 'bmr_kcal', label: 'BMR', unit: 'kcal', color: '#6d28d9' },
  { key: 'inbody_score', label: 'InBody Score', unit: 'pts', color: '#0369a1' },
];

const TrendLineChart: React.FC<{
  series: BodyMetricRecord[];
  metricKey: keyof BodyMetricRecord;
  label: string;
  unit: string;
  color: string;
}> = ({ series, metricKey, label, unit, color }) => {
  const points = series
    .filter((s) => typeof s[metricKey] === 'number' && !Number.isNaN(s[metricKey] as number))
    .map((s) => ({
      date: s.recorded_date,
      week: s.week_label || s.recorded_date,
      value: s[metricKey] as number,
    }));

  if (points.length === 0) {
    return (
      <div style={{ textAlign: 'center', padding: '48px 16px', color: 'var(--vs-text-muted)', fontSize: '0.9rem' }}>
        No {label} measurements recorded yet. Upload an InBody report or log a manual check-in!
      </div>
    );
  }

  const width = 760;
  const height = 240;
  const padL = 52;
  const padR = 24;
  const padT = 24;
  const padB = 40;
  const innerW = width - padL - padR;
  const innerH = height - padT - padB;

  const vals = points.map((p) => p.value);
  const rawMin = Math.min(...vals);
  const rawMax = Math.max(...vals);
  const range = rawMax - rawMin || Math.max(1, rawMax * 0.1);
  const minVal = rawMin - range * 0.15;
  const maxVal = rawMax + range * 0.15;

  const xOf = (i: number) => (points.length === 1 ? padL + innerW / 2 : padL + (i / (points.length - 1)) * innerW);
  const yOf = (v: number) => padT + innerH - ((v - minVal) / (maxVal - minVal || 1)) * innerH;

  const linePath = points.map((p, i) => `${i === 0 ? 'M' : 'L'} ${xOf(i).toFixed(1)} ${yOf(p.value).toFixed(1)}`).join(' ');
  const areaPath =
    points.length > 1
      ? `${linePath} L ${xOf(points.length - 1).toFixed(1)} ${(padT + innerH).toFixed(1)} L ${xOf(0).toFixed(1)} ${(padT + innerH).toFixed(1)} Z`
      : '';

  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => minVal + (maxVal - minVal) * t);

  return (
    <div style={{ width: '100%', overflowX: 'auto' }}>
      <svg viewBox={`0 0 ${width} ${height}`} style={{ width: '100%', maxHeight: 280, display: 'block' }}>
        {ticks.map((tk, i) => {
          const y = yOf(tk);
          return (
            <g key={i}>
              <line x1={padL} y1={y} x2={width - padR} y2={y} stroke="#e2e8f0" strokeDasharray="4 4" />
              <text x={padL - 8} y={y + 4} textAnchor="end" fontSize="11" fill="#64748b">
                {tk.toFixed(1)}
              </text>
            </g>
          );
        })}

        {areaPath && <path d={areaPath} fill={color} fillOpacity="0.11" />}
        {points.length > 1 && <path d={linePath} fill="none" stroke={color} strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />}

        {points.map((p, i) => {
          const cx = xOf(i);
          const cy = yOf(p.value);
          return (
            <g key={i}>
              <circle cx={cx} cy={cy} r="5.5" fill="#fff" stroke={color} strokeWidth="3" />
              <text x={cx} y={cy - 12} textAnchor="middle" fontSize="11" fontWeight="700" fill="#0f1f24">
                {p.value} {unit}
              </text>
              <text x={cx} y={height - 14} textAnchor="middle" fontSize="10.5" fill="#64748b">
                {p.date.slice(5)}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
};

const HealthHistory: React.FC<HealthHistoryProps> = ({ userId }) => {
  const [data, setData] = useState<LongitudinalSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [activeChart, setActiveChart] = useState(CHART_OPTIONS[0]);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  // Quick manual check-in state
  const [showCheckinForm, setShowCheckinForm] = useState(false);
  const [checkin, setCheckin] = useState({
    recorded_date: new Date().toISOString().slice(0, 10),
    weight_kg: '',
    body_fat_pct: '',
    skeletal_muscle_kg: '',
    resting_hr_bpm: '',
    vo2_max: '',
    notes: '',
  });
  const [savingCheckin, setSavingCheckin] = useState(false);

  const loadHistory = useCallback(async () => {
    try {
      const res = await api.get(`/health-history/${userId}`);
      setData(res.data);
    } catch (err: any) {
      setError(err.response?.data?.error || 'Could not load longitudinal health history.');
    } finally {
      setLoading(false);
    }
  }, [userId]);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  const handleSaveCheckin = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingCheckin(true);
    setError('');
    setNotice('');
    try {
      await api.post(`/metrics/${userId}`, checkin);
      setNotice('Weekly check-in saved and trends re-indexed into your RAG Knowledge Base!');
      setCheckin({
        recorded_date: new Date().toISOString().slice(0, 10),
        weight_kg: '',
        body_fat_pct: '',
        skeletal_muscle_kg: '',
        resting_hr_bpm: '',
        vo2_max: '',
        notes: '',
      });
      setShowCheckinForm(false);
      await loadHistory();
    } catch (err: any) {
      setError(err.response?.data?.error || 'Could not save check-in.');
    } finally {
      setSavingCheckin(false);
    }
  };

  const handleDeleteManual = async (id: number) => {
    if (!window.confirm('Remove this manual check-in entry?')) return;
    try {
      await api.delete(`/metrics/${userId}/${id}`);
      await loadHistory();
    } catch (err: any) {
      setError(err.response?.data?.error || 'Could not delete check-in.');
    }
  };

  if (loading) {
    return (
      <div className="vs-container" style={{ textAlign: 'center', paddingTop: 90 }}>
        <div className="vs-spinner vs-spinner-lg" />
      </div>
    );
  }

  const deltas = data?.metric_deltas || [];
  const energy = data?.energy_targets;
  const totalMacroCals = energy?.protein_g && energy?.carbs_g && energy?.fat_g
    ? energy.protein_g * 4 + energy.carbs_g * 4 + energy.fat_g * 9
    : 0;

  return (
    <div className="vs-container">
      <div className="vs-page-header">
        <div>
          <h1 className="vs-title">Longitudinal Health Progress &amp; Lab Trends</h1>
          <p className="vs-subtitle">
            Week-by-week body composition shifts, biomarker changes, energy targets, and coaching observations
            fed directly into every AI agent prompt.
          </p>
        </div>
        <button onClick={() => setShowCheckinForm((s) => !s)} className="vs-btn vs-btn-primary">
          {showCheckinForm ? 'Close Form' : '+ Quick Weekly Check-in'}
        </button>
      </div>

      {error && <div className="vs-alert vs-alert-error">{error}</div>}
      {notice && <div className="vs-alert vs-alert-success">{notice}</div>}

      {showCheckinForm && (
        <div className="vs-card" style={{ marginBottom: 20 }}>
          <h3 className="vs-section-title">Log Manual Weekly Check-in</h3>
          <form onSubmit={handleSaveCheckin} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div className="vs-grid-3">
              <div className="vs-field">
                <label className="vs-label">Date</label>
                <input type="date" className="vs-input" value={checkin.recorded_date} onChange={(e) => setCheckin((p) => ({ ...p, recorded_date: e.target.value }))} />
              </div>
              <div className="vs-field">
                <label className="vs-label">Weight (kg)</label>
                <input type="number" step="0.1" className="vs-input" placeholder="72.4" value={checkin.weight_kg} onChange={(e) => setCheckin((p) => ({ ...p, weight_kg: e.target.value }))} />
              </div>
              <div className="vs-field">
                <label className="vs-label">Body Fat (%)</label>
                <input type="number" step="0.1" className="vs-input" placeholder="16.5" value={checkin.body_fat_pct} onChange={(e) => setCheckin((p) => ({ ...p, body_fat_pct: e.target.value }))} />
              </div>
              <div className="vs-field">
                <label className="vs-label">Skeletal Muscle (kg)</label>
                <input type="number" step="0.1" className="vs-input" placeholder="34.2" value={checkin.skeletal_muscle_kg} onChange={(e) => setCheckin((p) => ({ ...p, skeletal_muscle_kg: e.target.value }))} />
              </div>
              <div className="vs-field">
                <label className="vs-label">Resting HR (bpm)</label>
                <input type="number" className="vs-input" placeholder="54" value={checkin.resting_hr_bpm} onChange={(e) => setCheckin((p) => ({ ...p, resting_hr_bpm: e.target.value }))} />
              </div>
              <div className="vs-field">
                <label className="vs-label">VO2 Max</label>
                <input type="number" step="0.1" className="vs-input" placeholder="50.5" value={checkin.vo2_max} onChange={(e) => setCheckin((p) => ({ ...p, vo2_max: e.target.value }))} />
              </div>
            </div>
            <div className="vs-field">
              <label className="vs-label">Notes</label>
              <input type="text" className="vs-input" placeholder="e.g. Peak mileage week (48 km), felt slightly fatigued" value={checkin.notes} onChange={(e) => setCheckin((p) => ({ ...p, notes: e.target.value }))} />
            </div>
            <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
              <button type="submit" disabled={savingCheckin} className="vs-btn vs-btn-accent">
                {savingCheckin ? 'Saving...' : 'Save Check-in'}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Delta KPI Cards */}
      {deltas.length > 0 && (
        <div className="vs-grid-kpi">
          {deltas.slice(0, 6).map((d) => {
            const deltaVal = d.delta_previous;
            const isPositiveOutcome =
              deltaVal === null ? null : d.lower_better ? deltaVal <= 0 : deltaVal >= 0;
            const badgeCls =
              deltaVal === null
                ? 'vs-badge-gray'
                : deltaVal === 0
                  ? 'vs-badge-gray'
                  : isPositiveOutcome
                    ? 'vs-badge-green'
                    : 'vs-badge-amber';
            return (
              <div key={d.key} className="vs-kpi">
                <div className="vs-kpi-label">{d.label}</div>
                <div className="vs-kpi-value">
                  {d.latest} <span style={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--vs-text-muted)' }}>{d.unit}</span>
                </div>
                <div className="vs-kpi-sub">
                  {deltaVal !== null ? (
                    <span className={`vs-badge ${badgeCls}`}>
                      {deltaVal > 0 ? `+${deltaVal}` : deltaVal} vs prev
                    </span>
                  ) : (
                    <span>Baseline ({d.latest_date})</span>
                  )}
                  {d.delta_baseline !== null && d.baseline_date !== d.previous_date && (
                    <span>Total: {d.delta_baseline > 0 ? `+${d.delta_baseline}` : d.delta_baseline}</span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Trend Chart */}
      <div className="vs-card" style={{ marginBottom: 22 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap', marginBottom: 14 }}>
          <h2 className="vs-section-title" style={{ margin: 0 }}>📈 Metric Trend Over Time</h2>
          <div className="vs-tabs">
            {CHART_OPTIONS.map((opt) => (
              <button
                key={opt.key}
                type="button"
                className={`vs-tab ${activeChart.key === opt.key ? 'active' : ''}`}
                onClick={() => setActiveChart(opt)}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>
        <TrendLineChart
          series={data?.body_metrics_history || []}
          metricKey={activeChart.key}
          label={activeChart.label}
          unit={activeChart.unit}
          color={activeChart.color}
        />
      </div>

      {/* Energy Targets + Coaching Observations */}
      <div className="vs-grid-2" style={{ marginBottom: 22, alignItems: 'start' }}>
        <div className="vs-card">
          <h2 className="vs-section-title">🔥 Dynamic Energy &amp; Macro Targets</h2>
          {energy?.bmr ? (
            <>
              <div style={{ display: 'flex', gap: 18, flexWrap: 'wrap', marginBottom: 10 }}>
                <div>
                  <div className="vs-kpi-label">BMR</div>
                  <div style={{ fontSize: '1.3rem', fontWeight: 800 }}>{energy.bmr} kcal</div>
                </div>
                <div>
                  <div className="vs-kpi-label">TDEE</div>
                  <div style={{ fontSize: '1.3rem', fontWeight: 800 }}>{energy.tdee} kcal</div>
                </div>
                <div>
                  <div className="vs-kpi-label">Daily Target</div>
                  <div style={{ fontSize: '1.3rem', fontWeight: 800, color: 'var(--vs-primary)' }}>{energy.caloric_target} kcal</div>
                </div>
              </div>
              <div style={{ fontSize: '0.82rem', color: 'var(--vs-text-secondary)' }}>
                Method: <strong>{energy.method}</strong> · {energy.goal_note}
              </div>
              {totalMacroCals > 0 && (
                <>
                  <div className="vs-macro-bar">
                    <div style={{ width: `${((energy.protein_g || 0) * 4 / totalMacroCals) * 100}%`, background: '#0f766e' }} />
                    <div style={{ width: `${((energy.carbs_g || 0) * 4 / totalMacroCals) * 100}%`, background: '#0284c7' }} />
                    <div style={{ width: `${((energy.fat_g || 0) * 9 / totalMacroCals) * 100}%`, background: '#d97706' }} />
                  </div>
                  <div style={{ display: 'flex', gap: 14, fontSize: '0.82rem', fontWeight: 600 }}>
                    <span style={{ color: '#0f766e' }}>Protein {energy.protein_g}g</span>
                    <span style={{ color: '#0284c7' }}>Carbs {energy.carbs_g}g</span>
                    <span style={{ color: '#d97706' }}>Fat {energy.fat_g}g</span>
                  </div>
                </>
              )}
            </>
          ) : (
            <p style={{ color: 'var(--vs-text-muted)', fontSize: '0.88rem' }}>
              Complete your profile or upload an InBody report to unlock dynamic BMR/TDEE calculation.
            </p>
          )}
        </div>

        <div className="vs-card">
          <h2 className="vs-section-title">🧭 Coaching &amp; Endurance Signals</h2>
          {(data?.insights?.length || 0) === 0 && (data?.marathon_insights?.signals?.length || 0) === 0 ? (
            <p style={{ color: 'var(--vs-text-muted)', fontSize: '0.88rem' }}>
              Upload two or more weekly check-ins to surface recomposition, plateau, and endurance insights.
            </p>
          ) : (
            <ul style={{ margin: 0, paddingLeft: 18, display: 'flex', flexDirection: 'column', gap: 7, fontSize: '0.86rem' }}>
              {data?.insights?.map((ins, i) => <li key={`ins-${i}`}>{ins}</li>)}
              {data?.marathon_insights?.signals?.map((sig, i) => <li key={`sig-${i}`}>{sig}</li>)}
            </ul>
          )}
        </div>
      </div>

      {/* Lab Biomarker Longitudinal Table */}
      <div className="vs-card" style={{ marginBottom: 22 }}>
        <h2 className="vs-section-title">🧪 Lab Biomarker History ({data?.lab_trends?.length || 0})</h2>
        {!data?.lab_trends || data.lab_trends.length === 0 ? (
          <div style={{ fontSize: '0.88rem', color: 'var(--vs-text-muted)' }}>
            No blood test / lab biomarkers extracted yet. Upload a lab PDF in the Knowledge Base.
          </div>
        ) : (
          <div className="vs-table-wrap">
            <table className="vs-table">
              <thead>
                <tr>
                  <th>Biomarker</th>
                  <th>Category</th>
                  <th>Latest</th>
                  <th>Ref. Range</th>
                  <th>Status</th>
                  <th>Previous</th>
                  <th>Change</th>
                </tr>
              </thead>
              <tbody>
                {data.lab_trends.map((lab) => {
                  const statusCls =
                    lab.latest_status === 'normal'
                      ? 'vs-badge-green'
                      : lab.latest_status === 'borderline'
                        ? 'vs-badge-amber'
                        : lab.latest_status === 'low' || lab.latest_status === 'high'
                          ? 'vs-badge-red'
                          : 'vs-badge-gray';
                  return (
                    <tr key={lab.marker_key}>
                      <td style={{ fontWeight: 700 }}>{lab.marker_name}</td>
                      <td>{lab.category}</td>
                      <td>
                        <strong>{lab.latest_value}</strong> {lab.unit || ''}
                        <div style={{ fontSize: '0.72rem', color: 'var(--vs-text-muted)' }}>{lab.latest_date}</div>
                      </td>
                      <td>{lab.reference_range || '—'}</td>
                      <td><span className={`vs-badge ${statusCls}`}>{lab.latest_status}</span></td>
                      <td>{lab.previous_value !== null ? `${lab.previous_value} (${lab.previous_date})` : '—'}</td>
                      <td>{lab.delta !== null ? `${lab.delta > 0 ? '+' : ''}${lab.delta}${lab.pct_change !== null ? ` (${lab.pct_change > 0 ? '+' : ''}${lab.pct_change}%)` : ''}` : '—'}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Full Check-in Timeline */}
      <div className="vs-card">
        <h2 className="vs-section-title">🗓 Check-in Timeline ({data?.body_metrics_history?.length || 0})</h2>
        {!data?.body_metrics_history || data.body_metrics_history.length === 0 ? (
          <div style={{ fontSize: '0.88rem', color: 'var(--vs-text-muted)' }}>No measurements recorded yet.</div>
        ) : (
          <div className="vs-table-wrap">
            <table className="vs-table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Source</th>
                  <th>Weight</th>
                  <th>BMI</th>
                  <th>Body Fat</th>
                  <th>Muscle</th>
                  <th>BMR</th>
                  <th>Notes</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {[...data.body_metrics_history].reverse().map((row) => (
                  <tr key={row.id}>
                    <td>
                      <strong>{row.recorded_date}</strong>
                      {row.week_label && <div style={{ fontSize: '0.72rem', color: 'var(--vs-text-muted)' }}>{row.week_label}</div>}
                    </td>
                    <td><span className="vs-badge vs-badge-teal">{row.source}</span></td>
                    <td>{row.weight_kg != null ? `${row.weight_kg} kg` : '—'}</td>
                    <td>{row.bmi ?? '—'}</td>
                    <td>{row.body_fat_pct != null ? `${row.body_fat_pct}%` : '—'}</td>
                    <td>{row.skeletal_muscle_kg != null ? `${row.skeletal_muscle_kg} kg` : '—'}</td>
                    <td>{row.bmr_kcal != null ? `${row.bmr_kcal}` : '—'}</td>
                    <td style={{ fontSize: '0.8rem', color: 'var(--vs-text-secondary)' }}>{row.notes || row.document_name || '—'}</td>
                    <td>
                      {row.document_id === null && row.source === 'manual' && (
                        <button onClick={() => handleDeleteManual(row.id)} className="vs-btn vs-btn-danger vs-btn-sm">Del</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};

export default HealthHistory;
