import React, { useState, useEffect } from 'react';
import { BrowserRouter as Router, Route, Routes, Navigate, useNavigate } from 'react-router-dom';

import Login from './components/Login';
import Signup from './components/Signup';
import ProfileForm from './components/ProfileForm';
import Agents from './components/Agents';
import KnowledgeBase from './components/KnowledgeBase';
import HealthHistory from './components/HealthHistory';
import Navbar from './components/Navbar';
import Footer from './components/Footer';
import { AuthUser, api } from './services/api';

const AppContent: React.FC = () => {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const navigate = useNavigate();

  useEffect(() => {
    const raw = localStorage.getItem('user');
    if (!raw) {
      setAuthChecked(true);
      return;
    }
    try {
      const parsed: AuthUser = JSON.parse(raw);
      if (!parsed?.user_id || !parsed?.token) {
        localStorage.removeItem('user');
        setAuthChecked(true);
        return;
      }
      setUser(parsed);
      api
        .get('/me')
        .then((res) => {
          const refreshed: AuthUser = {
            ...parsed,
            first_name: res.data.first_name || parsed.first_name,
            has_profile: Boolean(res.data.has_profile),
          };
          localStorage.setItem('user', JSON.stringify(refreshed));
          setUser(refreshed);
        })
        .catch((err) => {
          if (err.response?.status === 401) {
            localStorage.removeItem('user');
            setUser(null);
          }
        })
        .finally(() => setAuthChecked(true));
    } catch {
      localStorage.removeItem('user');
      setAuthChecked(true);
    }
  }, []);

  const handleAuthSuccess = (userData: AuthUser) => {
    localStorage.setItem('user', JSON.stringify(userData));
    setUser(userData);
    navigate(userData.has_profile ? '/agents' : '/profile');
  };

  const handleLogout = () => {
    localStorage.removeItem('user');
    setUser(null);
    navigate('/login');
  };

  const handleProfileSaved = () => {
    if (!user) return;
    const updated: AuthUser = { ...user, has_profile: true };
    localStorage.setItem('user', JSON.stringify(updated));
    setUser(updated);
    navigate('/agents');
  };

  if (!authChecked) {
    return (
      <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <div className="vs-spinner vs-spinner-lg" />
      </div>
    );
  }

  return (
    <div className="vs-app">
      {user && (
        <Navbar
          firstName={user.first_name}
          hasProfile={user.has_profile}
          onLogout={handleLogout}
        />
      )}

      <main className="vs-main">
        <Routes>
          <Route
            path="/login"
            element={!user ? <Login onAuthSuccess={handleAuthSuccess} /> : <Navigate to="/" replace />}
          />
          <Route
            path="/signup"
            element={!user ? <Signup onAuthSuccess={handleAuthSuccess} /> : <Navigate to="/" replace />}
          />

          <Route
            path="/profile"
            element={user ? <ProfileForm onSave={handleProfileSaved} userId={user.user_id} /> : <Navigate to="/login" replace />}
          />
          <Route
            path="/agents"
            element={
              user ? (
                user.has_profile ? <Agents userId={user.user_id} /> : <Navigate to="/profile" replace />
              ) : (
                <Navigate to="/login" replace />
              )
            }
          />
          <Route
            path="/knowledge-base"
            element={user ? <KnowledgeBase userId={user.user_id} /> : <Navigate to="/login" replace />}
          />
          <Route
            path="/history"
            element={user ? <HealthHistory userId={user.user_id} /> : <Navigate to="/login" replace />}
          />

          <Route
            path="/"
            element={
              user ? (
                <Navigate to={user.has_profile ? '/agents' : '/profile'} replace />
              ) : (
                <Navigate to="/login" replace />
              )
            }
          />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>

      {user && <Footer />}
    </div>
  );
};

const App: React.FC = () => (
  <Router>
    <AppContent />
  </Router>
);

export default App;
