import React from 'react';
import { NavLink } from 'react-router-dom';

interface NavbarProps {
  firstName: string;
  hasProfile: boolean;
  onLogout: () => void;
}

const Navbar: React.FC<NavbarProps> = ({ firstName, hasProfile, onLogout }) => {
  return (
    <header className="vs-navbar">
      <div className="vs-navbar-inner">
        <NavLink to={hasProfile ? '/agents' : '/profile'} className="vs-brand">
          <span className="vs-brand-mark" aria-hidden="true">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />
            </svg>
          </span>
          <span>VitalStride</span>
          <span className="vs-brand-sub">AI</span>
        </NavLink>

        <nav className="vs-nav-links" aria-label="Primary Navigation">
          {hasProfile && (
            <>
              <NavLink to="/agents" className={({ isActive }) => `vs-nav-link ${isActive ? 'active' : ''}`}>
                Coach Plans
              </NavLink>
              <NavLink to="/knowledge-base" className={({ isActive }) => `vs-nav-link ${isActive ? 'active' : ''}`}>
                Knowledge Base
              </NavLink>
              <NavLink to="/history" className={({ isActive }) => `vs-nav-link ${isActive ? 'active' : ''}`}>
                Progress &amp; Labs
              </NavLink>
            </>
          )}
          <NavLink to="/profile" className={({ isActive }) => `vs-nav-link ${isActive ? 'active' : ''}`}>
            Profile
          </NavLink>
        </nav>

        <div className="vs-nav-user">
          <span className="vs-user-pill">Hi, {firstName}</span>
          <button onClick={onLogout} className="vs-btn vs-btn-secondary vs-btn-sm">
            Log out
          </button>
        </div>
      </div>
    </header>
  );
};

export default Navbar;
