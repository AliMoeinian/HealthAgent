import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { api, AuthUser } from '../services/api';

interface SignupProps {
  onAuthSuccess: (user: AuthUser) => void;
}

const Signup: React.FC<SignupProps> = ({ onAuthSuccess }) => {
  const [formData, setFormData] = useState({
    firstName: '',
    lastName: '',
    age: '',
    gender: 'male',
    phoneNumber: '',
    nationalCode: '',
    password: '',
  });
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);

  const handleChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    setFormData((prev) => ({ ...prev, [e.target.name]: e.target.value }));
    if (error) setError('');
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (formData.password.length < 6) {
      setError('Password must be at least 6 characters long.');
      return;
    }
    setIsLoading(true);
    setError('');
    try {
      const response = await api.post('/signup', {
        ...formData,
        age: parseInt(formData.age, 10),
      });
      if (response.data.user_id && response.data.token) {
        onAuthSuccess({
          user_id: response.data.user_id,
          first_name: response.data.first_name || formData.firstName,
          last_name: formData.lastName,
          has_profile: false,
          token: response.data.token,
        });
      }
    } catch (err: any) {
      setError(err.response?.data?.error || 'Could not create your account. Please check your details.');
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

          <h1>Start Building Your Health Timeline</h1>
          <p>
            Create your private account to store your onboarding profile, upload weekly BMI/InBody
            reports, and unlock personalized coaching backed by real longitudinal memory.
          </p>

          <div className="vs-auth-features">
            <div className="vs-auth-feature">
              <strong>Private &amp; User-Isolated</strong>
              <span>Every document, biomarker trend, memory fact, and RAG chunk is strictly scoped to your account.</span>
            </div>
            <div className="vs-auth-feature">
              <strong>Built for Marathon &amp; Wellness Goals</strong>
              <span>Set race targets, track recovery labs like ferritin and vitamin D, and adjust week by week.</span>
            </div>
          </div>
        </div>
        <div style={{ fontSize: '0.8rem', opacity: 0.72, marginTop: 30 }}>
          Next step after signup: complete your 6-step health profile and upload your first report.
        </div>
      </section>

      <section className="vs-auth-panel">
        <div className="vs-auth-card" style={{ maxWidth: 480 }}>
          <h2 style={{ margin: '0 0 6px', fontSize: '1.6rem', fontWeight: 800 }}>Create account</h2>
          <p style={{ margin: '0 0 20px', fontSize: '0.9rem', color: 'var(--vs-text-secondary)' }}>
            It takes less than a minute to get started.
          </p>

          {error && <div className="vs-alert vs-alert-error">{error}</div>}

          <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 13 }}>
            <div className="vs-grid-2" style={{ gap: 12 }}>
              <div className="vs-field">
                <label className="vs-label">First Name</label>
                <input type="text" name="firstName" value={formData.firstName} onChange={handleChange} className="vs-input" required />
              </div>
              <div className="vs-field">
                <label className="vs-label">Last Name</label>
                <input type="text" name="lastName" value={formData.lastName} onChange={handleChange} className="vs-input" required />
              </div>
            </div>

            <div className="vs-grid-2" style={{ gap: 12 }}>
              <div className="vs-field">
                <label className="vs-label">Age</label>
                <input type="number" name="age" min={13} max={110} value={formData.age} onChange={handleChange} className="vs-input" required />
              </div>
              <div className="vs-field">
                <label className="vs-label">Gender</label>
                <select name="gender" value={formData.gender} onChange={handleChange} className="vs-select">
                  <option value="male">Male</option>
                  <option value="female">Female</option>
                </select>
              </div>
            </div>

            <div className="vs-field">
              <label className="vs-label">Phone Number</label>
              <input type="text" name="phoneNumber" value={formData.phoneNumber} onChange={handleChange} className="vs-input" required />
            </div>

            <div className="vs-field">
              <label className="vs-label">National Code</label>
              <input type="text" name="nationalCode" value={formData.nationalCode} onChange={handleChange} className="vs-input" required />
            </div>

            <div className="vs-field">
              <label className="vs-label">Password (min. 6 characters)</label>
              <input type="password" name="password" value={formData.password} onChange={handleChange} className="vs-input" required />
            </div>

            <button type="submit" disabled={isLoading} className="vs-btn vs-btn-accent vs-btn-lg" style={{ marginTop: 6 }}>
              {isLoading ? <><span className="vs-spinner vs-spinner-white" /> Creating account...</> : 'Create account'}
            </button>
          </form>

          <p style={{ marginTop: 18, textAlign: 'center', fontSize: '0.86rem', color: 'var(--vs-text-secondary)' }}>
            Already have an account? <Link to="/login" style={{ fontWeight: 700 }}>Sign in</Link>
          </p>
        </div>
      </section>
    </div>
  );
};

export default Signup;
