import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { api, AuthUser } from '../services/api';

interface LoginProps {
  onAuthSuccess: (user: AuthUser) => void;
}

const Login: React.FC<LoginProps> = ({ onAuthSuccess }) => {
  const [credentials, setCredentials] = useState({
    phoneNumber: '',
    nationalCode: '',
    password: '',
  });
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setCredentials((prev) => ({ ...prev, [e.target.name]: e.target.value }));
    if (error) setError('');
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsLoading(true);
    setError('');
    try {
      const response = await api.post('/login', credentials);
      onAuthSuccess({
        user_id: response.data.user_id,
        first_name: response.data.first_name,
        last_name: response.data.last_name,
        has_profile: Boolean(response.data.has_profile),
        token: response.data.token,
      });
    } catch (err: any) {
      setError(err.response?.data?.error || 'Sign-in failed. Please verify your credentials and that the backend is running.');
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="vs-auth-page">
      <section className="vs-auth-hero">
        <div>
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
            <span className="vs-brand-mark" style={{ background: 'rgba(255,255,255,0.18)', boxShadow: 'none' }}>
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />
              </svg>
            </span>
            <span style={{ fontWeight: 800, fontSize: '1.2rem' }}>VitalStride AI</span>
          </div>

          <h1>Your Personal Health &amp; Endurance Memory</h1>
          <p>
            Combine onboarding forms, weekly InBody / BMI scans, and blood lab PDFs into a
            living Hybrid RAG knowledge base that guides four specialized AI coaches over time.
          </p>

          <div className="vs-auth-features">
            <div className="vs-auth-feature">
              <strong>Multimodal PDF &amp; Image Extraction</strong>
              <span>Upload InBody sheets or lab panels weekly — metrics and biomarkers are structured automatically.</span>
            </div>
            <div className="vs-auth-feature">
              <strong>Hybrid RAG Knowledge Base</strong>
              <span>Dense vectors + BM25 + Reciprocal Rank Fusion with temporal awareness and inline source citations.</span>
            </div>
            <div className="vs-auth-feature">
              <strong>Longitudinal Multi-Agent Coaching</strong>
              <span>Fitness, nutrition, recovery, and analysis agents adapt to weekly trends and remember every conversation.</span>
            </div>
          </div>
        </div>
        <div style={{ fontSize: '0.8rem', opacity: 0.72, marginTop: 30 }}>
          Built for marathon prep, recomposition, and evidence-backed personal wellness.
        </div>
      </section>

      <section className="vs-auth-panel">
        <div className="vs-auth-card">
          <h2 style={{ margin: '0 0 6px', fontSize: '1.6rem', fontWeight: 800 }}>Welcome back</h2>
          <p style={{ margin: '0 0 22px', fontSize: '0.9rem', color: 'var(--vs-text-secondary)' }}>
            Sign in to access your health knowledge base and coaching plans.
          </p>

          {error && <div className="vs-alert vs-alert-error">{error}</div>}

          <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 15 }}>
            <div className="vs-field">
              <label className="vs-label" htmlFor="login-phone">Phone Number</label>
              <input
                id="login-phone"
                type="text"
                name="phoneNumber"
                value={credentials.phoneNumber}
                onChange={handleChange}
                className="vs-input"
                placeholder="e.g. 09123456789"
                required
              />
            </div>
            <div className="vs-field">
              <label className="vs-label" htmlFor="login-national">National Code</label>
              <input
                id="login-national"
                type="text"
                name="nationalCode"
                value={credentials.nationalCode}
                onChange={handleChange}
                className="vs-input"
                placeholder="Your national ID code"
                required
              />
            </div>
            <div className="vs-field">
              <label className="vs-label" htmlFor="login-password">Password</label>
              <input
                id="login-password"
                type="password"
                name="password"
                value={credentials.password}
                onChange={handleChange}
                className="vs-input"
                placeholder="••••••••"
                required
              />
            </div>
            <button type="submit" disabled={isLoading} className="vs-btn vs-btn-accent vs-btn-lg" style={{ marginTop: 6 }}>
              {isLoading ? <><span className="vs-spinner vs-spinner-white" /> Signing in...</> : 'Sign in'}
            </button>
          </form>

          <p style={{ marginTop: 20, textAlign: 'center', fontSize: '0.86rem', color: 'var(--vs-text-secondary)' }}>
            New to VitalStride AI? <Link to="/signup" style={{ fontWeight: 700 }}>Create an account</Link>
          </p>
        </div>
      </section>
    </div>
  );
};

export default Login;
