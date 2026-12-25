import React from 'react';

const Footer: React.FC = () => {
  const currentYear = new Date().getFullYear();

  return (
    <footer className="vs-footer">
      <p>
        <strong>VitalStride AI</strong> — Personal Health Knowledge Base &amp; Multi-Agent Coaching
      </p>
      <p>
        © {currentYear} · Built by <strong>Ali Moeinian</strong> ·{' '}
        <a href="https://ui.ac.ir/" target="_blank" rel="noopener noreferrer">
          RAG Branch, University of Isfahan
        </a>
      </p>
    </footer>
  );
};

export default Footer;
