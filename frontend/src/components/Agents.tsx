import React, { useState, useEffect, useCallback } from 'react';
import { Link } from 'react-router-dom';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import ChatBot from './ChatBot';
import { api, AgentType, PlansMap, RagStatus, LongitudinalSummary } from '../services/api';

interface AgentsProps {
  userId: number;
}

interface UpdateHistoryItem {
  version: number;
  summary: string;
  timestamp: string;
  preview: string;
  is_current?: boolean;
}

const AGENT_META: Array<{
  key: AgentType;
  title: string;
  subtitle: string;
  emoji: string;
  bg: string;
}> = [
  { key: 'HealthSummary', title: 'Health Analyst', subtitle: 'Holistic snapshot, trends & biomarker watch', emoji: '📊', bg: '#e0f2fe' },
  { key: 'FitnessTrainer', title: 'Fitness & Endurance Coach', subtitle: '4-week workouts, running progression & safety', emoji: '🏃', bg: '#e6f4f2' },
  { key: 'Nutritionist', title: 'Sports Nutritionist', subtitle: 'Dynamic calories, macros & allergy-safe meals', emoji: '🥗', bg: '#dcfce7' },
  { key: 'HealthAdvisor', title: 'Recovery & Wellness Advisor', subtitle: 'Sleep, stress, habits & preventive guidance', emoji: '💙', bg: '#ede9fe' },
];

const Agents: React.FC<AgentsProps> = ({ userId }) => {
  const [plans, setPlans] = useState<PlansMap | null>(null);
  const [hasAnyPlan, setHasAnyPlan] = useState(false);
  const [ragStatus, setRagStatus] = useState<RagStatus | null>(null);
  const [historySummary, setHistorySummary] = useState<LongitudinalSummary | null>(null);

  const [isLoading, setIsLoading] = useState(true);
  const [isGenerating, setIsGenerating] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  const [openPanels, setOpenPanels] = useState<Record<AgentType, boolean>>({
    HealthSummary: true,
    FitnessTrainer: false,
    Nutritionist: false,
    HealthAdvisor: false,
  });
  const [showSources, setShowSources] = useState<Record<AgentType, boolean>>({
    HealthSummary: false,
    FitnessTrainer: false,
    Nutritionist: false,
    HealthAdvisor: false,
  });
  const [showHistory, setShowHistory] = useState<Record<AgentType, boolean>>({
    HealthSummary: false,
    FitnessTrainer: false,
    Nutritionist: false,
    HealthAdvisor: false,
  });
  const [updateHistories, setUpdateHistories] = useState<Record<AgentType, UpdateHistoryItem[]>>({
    HealthSummary: [],
    FitnessTrainer: [],
    Nutritionist: [],
    HealthAdvisor: [],
  });
  const [activeChat, setActiveChat] = useState<AgentType | null>(null);

  const fetchDashboard = useCallback(async () => {
    try {
      const [plansRes, ragRes, histRes] = await Promise.all([
        api.post('/get-current-plans', { userId }),
        api.get(`/rag/status/${userId}`),
        api.get(`/health-history/${userId}`),
      ]);
      setPlans(plansRes.data.plans || null);
      setHasAnyPlan(Boolean(plansRes.data.has_any_plan));
      setRagStatus(ragRes.data);
      setHistorySummary(histRes.data);
    } catch (err: any) {
      setError(err.response?.data?.error || 'Could not load dashboard data.');
    } finally {
      setIsLoading(false);
    }
  }, [userId]);

  useEffect(() => {
    fetchDashboard();
  }, [fetchDashboard]);

  const handleGeneratePlans = async () => {
    setIsGenerating(true);
    setError('');
    setSuccess('');
    try {
      const res = await api.post('/generate-plan', { userId });
      setPlans(res.data.plans);
      setHasAnyPlan(Boolean(res.data.any_success));
      setOpenPanels({ HealthSummary: true, FitnessTrainer: false, Nutritionist: false, HealthAdvisor: false });
      setSuccess('New RAG-grounded coaching plans generated using your profile, reports, trends, and memories!');
      await fetchDashboard();
    } catch (err: any) {
      setError(err.response?.data?.error || 'Failed to generate coaching plans. Verify your LLM API key in apikey.env.');
    } finally {
      setIsGenerating(false);
    }
  };

  const toggleUpdateHistory = async (agentType: AgentType) => {
    const willOpen = !showHistory[agentType];
    if (willOpen) {
      try {
        const res = await api.post('/plan-updates-history', { userId, agentType });
        setUpdateHistories((prev) => ({ ...prev, [agentType]: res.data.updates || [] }));
      } catch {
        // ignore silently
      }
    }
    setShowHistory((prev) => ({ ...prev, [agentType]: willOpen }));
  };

  const handleReset = async (agentType: AgentType, title: string) => {
    if (!window.confirm(`Reset ${title} back to its original plan and clear its chat history?`)) return;
    try {
      await api.post('/reset-to-original', { userId, agentType });
      setSuccess(`${title} reset to original version.`);
      await fetchDashboard();
    } catch (err: any) {
      setError(err.response?.data?.error || 'Failed to reset plan.');
    }
  };

  if (isLoading) {
    return (
      <div className="vs-container" style={{ textAlign: 'center', paddingTop: 90 }}>
        <div className="vs-spinner vs-spinner-lg" />
        <p style={{ color: 'var(--vs-text-secondary)', marginTop: 14 }}>Loading your coaching dashboard...</p>
      </div>
    );
  }

  const latestMetrics = historySummary?.latest_metrics;
  const energy = historySummary?.energy_targets;
  const flaggedCount = historySummary?.flagged_labs?.length || 0;

  return (
    <div className="vs-container">
      <div className="vs-hero-banner">
        <div>
          <h1>Your Personal AI Health Team</h1>
          <p>
            Four specialized advisors grounded in your onboarding form, weekly InBody/lab PDFs,
            longitudinal trend deltas, and persistent 3-tier memory.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          <Link to="/knowledge-base" className="vs-btn vs-btn-sm" style={{ background: 'rgba(255,255,255,0.16)', color: '#fff' }}>
            + Upload Report
          </Link>
          <button onClick={handleGeneratePlans} disabled={isGenerating} className="vs-btn vs-btn-white vs-btn-lg">
            {isGenerating ? (
              <><span className="vs-spinner" /> Generating plans...</>
            ) : hasAnyPlan ? (
              'Regenerate All Plans'
            ) : (
              'Generate My Plans'
            )}
          </button>
        </div>
      </div>

      {/* KPI Readiness Strip */}
      <div className="vs-grid-kpi">
        <div className="vs-kpi">
          <div className="vs-kpi-label">Latest Weight / BMI</div>
          <div className="vs-kpi-value">
            {latestMetrics?.weight_kg ? `${latestMetrics.weight_kg} kg` : '—'}
          </div>
          <div className="vs-kpi-sub">
            {latestMetrics?.bmi ? `BMI ${latestMetrics.bmi}` : 'No scan yet'}
            {latestMetrics?.recorded_date && <span className="vs-badge vs-badge-gray">{latestMetrics.recorded_date}</span>}
          </div>
        </div>

        <div className="vs-kpi">
          <div className="vs-kpi-label">Daily Calorie Target</div>
          <div className="vs-kpi-value">{energy?.caloric_target ? `${energy.caloric_target}` : '—'}</div>
          <div className="vs-kpi-sub">{energy?.method || 'Complete profile'}</div>
        </div>

        <div className="vs-kpi">
          <div className="vs-kpi-label">RAG Knowledge Base</div>
          <div className="vs-kpi-value">{ragStatus?.total_chunks ?? 0} chunks</div>
          <div className="vs-kpi-sub">
            {ragStatus?.document_count ?? 0} report(s) · {ragStatus?.active_memories ?? 0} memories
          </div>
        </div>

        <div className="vs-kpi">
          <div className="vs-kpi-label">Biomarker Watch</div>
          <div className="vs-kpi-value">{flaggedCount}</div>
          <div className="vs-kpi-sub">
            {flaggedCount > 0 ? (
              <Link to="/history" style={{ fontWeight: 600, color: 'var(--vs-warning)' }}>Review flagged labs →</Link>
            ) : (
              'No abnormal flags'
            )}
          </div>
        </div>
      </div>

      {error && <div className="vs-alert vs-alert-error">{error}</div>}
      {success && <div className="vs-alert vs-alert-success">{success}</div>}

      {historySummary?.discrepancies && historySummary.discrepancies.length > 0 && (
        <div className="vs-alert vs-alert-warning">
          <div>
            <strong>Profile vs Report Discrepancy Detected:</strong>{' '}
            {historySummary.discrepancies.map((d) => `${d.field} (Form: ${d.form_value} → Report: ${d.report_value})`).join(' · ')}.{' '}
            Agents automatically prioritize your latest verified report.
          </div>
        </div>
      )}

      {!hasAnyPlan ? (
        <div className="vs-card" style={{ textAlign: 'center', padding: '44px 24px' }}>
          <div style={{ fontSize: '2.8rem', marginBottom: 12 }}>🧭</div>
          <h2 style={{ margin: '0 0 8px', fontSize: '1.35rem', fontWeight: 800 }}>Ready to generate your first grounded plans</h2>
          <p style={{ margin: '0 auto 22px', maxWidth: 520, color: 'var(--vs-text-secondary)', fontSize: '0.93rem' }}>
            Upload any InBody/BMI or blood test PDFs in the Knowledge Base first for even sharper recommendations,
            or click <strong>Generate My Plans</strong> right away.
          </p>
          <div style={{ display: 'flex', gap: 12, justifyContent: 'center', flexWrap: 'wrap' }}>
            <Link to="/knowledge-base" className="vs-btn vs-btn-secondary">Open Knowledge Base</Link>
            <button onClick={handleGeneratePlans} disabled={isGenerating} className="vs-btn vs-btn-accent">
              {isGenerating ? <><span className="vs-spinner vs-spinner-white" /> Generating...</> : 'Generate My Plans'}
            </button>
          </div>
        </div>
      ) : (
        <div>
          {AGENT_META.map(({ key, title, subtitle, emoji, bg }) => {
            const info = plans?.[key];
            if (!info) return null;
            const isOpen = openPanels[key];
            const sourcesOpen = showSources[key];
            const histOpen = showHistory[key];
            const updates = updateHistories[key] || [];

            return (
              <div key={key} className="vs-agent-card">
                <button
                  type="button"
                  className="vs-agent-header"
                  onClick={() => setOpenPanels((prev) => ({ ...prev, [key]: !prev[key] }))}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
                    <div className="vs-agent-icon" style={{ background: bg }}>{emoji}</div>
                    <div>
                      <div style={{ fontSize: '1.12rem', fontWeight: 800, color: 'var(--vs-text)' }}>{title}</div>
                      <div style={{ fontSize: '0.82rem', color: 'var(--vs-text-secondary)' }}>{subtitle}</div>
                      <div className="vs-agent-meta">
                        {info.has_plan ? (
                          <span className={`vs-badge ${info.is_updated ? 'vs-badge-green' : 'vs-badge-blue'}`}>
                            {info.is_updated ? `Updated v${info.version || 2}` : 'Original Plan'}
                          </span>
                        ) : (
                          <span className="vs-badge vs-badge-amber">Not generated yet</span>
                        )}
                        <span className="vs-badge vs-badge-teal">RAG Grounded ({info.sources?.length || 0} sources)</span>
                        {info.conversation_count ? (
                          <span className="vs-badge vs-badge-gray">{info.conversation_count} messages</span>
                        ) : null}
                      </div>
                    </div>
                  </div>
                  <span style={{ fontSize: '1rem', color: 'var(--vs-text-muted)', transform: isOpen ? 'rotate(180deg)' : 'none', transition: 'transform 0.2s' }}>
                    ▼
                  </span>
                </button>

                {isOpen && (
                  <div className="vs-agent-body">
                    {info.error && (
                      <div className="vs-alert vs-alert-error" style={{ marginTop: 14 }}>{info.error}</div>
                    )}

                    {info.is_updated && info.modifications && (
                      <div className="vs-alert vs-alert-success" style={{ marginTop: 14 }}>
                        <div><strong>Latest Chat Update:</strong> {info.modifications}</div>
                      </div>
                    )}

                    {info.has_plan ? (
                      <div className="vs-prose" style={{ marginTop: 16 }}>
                        <ReactMarkdown remarkPlugins={[remarkGfm]}>{info.content}</ReactMarkdown>
                      </div>
                    ) : (
                      <p style={{ color: 'var(--vs-text-muted)', marginTop: 16 }}>
                        Click Regenerate All Plans or open chat to build this plan.
                      </p>
                    )}

                    <div style={{ display: 'flex', gap: 9, flexWrap: 'wrap', marginTop: 20, paddingTop: 16, borderTop: '1px solid var(--vs-border)' }}>
                      <button onClick={() => setActiveChat(key)} className="vs-btn vs-btn-accent vs-btn-sm">
                        💬 Chat &amp; Refine
                      </button>
                      <button
                        onClick={() => setShowSources((prev) => ({ ...prev, [key]: !prev[key] }))}
                        className="vs-btn vs-btn-secondary vs-btn-sm"
                      >
                        📚 {sourcesOpen ? 'Hide' : 'Show'} RAG Sources ({info.sources?.length || 0})
                      </button>
                      <button onClick={() => toggleUpdateHistory(key)} className="vs-btn vs-btn-secondary vs-btn-sm">
                        🕒 {histOpen ? 'Hide' : 'Show'} Version History
                      </button>
                      {info.is_updated && (
                        <button onClick={() => handleReset(key, title)} className="vs-btn vs-btn-danger vs-btn-sm">
                          ↩ Reset to Original
                        </button>
                      )}
                    </div>

                    {sourcesOpen && (
                      <div className="vs-card-soft" style={{ marginTop: 14 }}>
                        <div style={{ fontWeight: 700, fontSize: '0.86rem', marginBottom: 8 }}>Knowledge Base Sources Used</div>
                        {!info.sources || info.sources.length === 0 ? (
                          <div style={{ fontSize: '0.82rem', color: 'var(--vs-text-muted)' }}>No retrieved citations recorded for this plan yet.</div>
                        ) : (
                          <div style={{ display: 'flex', flexDirection: 'column', gap: 7 }}>
                            {info.sources.map((src, i) => (
                              <div key={i} style={{ background: '#fff', border: '1px solid var(--vs-border)', borderRadius: 8, padding: '8px 10px', fontSize: '0.8rem' }}>
                                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, fontWeight: 600 }}>
                                  <span>{src.title}</span>
                                  <span className="vs-badge vs-badge-gray">{src.source_type}</span>
                                </div>
                                {src.snippet && <div style={{ color: 'var(--vs-text-secondary)', marginTop: 3 }}>{src.snippet}</div>}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}

                    {histOpen && (
                      <div className="vs-card-soft" style={{ marginTop: 14 }}>
                        <div style={{ fontWeight: 700, fontSize: '0.86rem', marginBottom: 8 }}>Version History</div>
                        {updates.length === 0 ? (
                          <div style={{ fontSize: '0.82rem', color: 'var(--vs-text-muted)' }}>No chat-driven revisions yet.</div>
                        ) : (
                          updates.map((u, i) => (
                            <div key={i} style={{ background: '#fff', border: '1px solid var(--vs-border)', borderRadius: 8, padding: '9px 11px', marginBottom: 7, fontSize: '0.8rem' }}>
                              <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                                <strong>v{u.version} {u.is_current ? '(Current)' : ''}</strong>
                                <span style={{ color: 'var(--vs-text-muted)' }}>{u.timestamp}</span>
                              </div>
                              <div>{u.summary}</div>
                            </div>
                          ))
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {activeChat && (
        <ChatBot
          userId={userId}
          agentType={activeChat}
          agentTitle={AGENT_META.find((a) => a.key === activeChat)?.title || activeChat}
          isVisible={Boolean(activeChat)}
          onClose={() => {
            setActiveChat(null);
            fetchDashboard();
          }}
        />
      )}
    </div>
  );
};

export default Agents;
