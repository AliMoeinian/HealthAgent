import React, { useState, useEffect, useRef } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { api, AgentType, Citation } from '../services/api';

interface ChatMessage {
  human: string;
  ai: string;
  timestamp: string;
  isUpdate?: boolean;
  sources?: Citation[];
  savedMemories?: number;
}

interface ChatBotProps {
  userId: number;
  agentType: AgentType;
  agentTitle: string;
  isVisible: boolean;
  onClose: () => void;
}

const SAMPLE_QUESTIONS: Record<AgentType, string[]> = {
  HealthSummary: [
    'How has my weight, body fat, and muscle changed across my reports?',
    'Which lab biomarkers should I watch closely right now?',
    'Compare my latest scan to my onboarding form.',
  ],
  FitnessTrainer: [
    'Adjust my plan for marathon prep while protecting my knees.',
    'Give me a complete updated 4-day workout plan using my equipment.',
    'How should I structure recovery runs this week?',
  ],
  Nutritionist: [
    'Update my meal plan with higher protein and post-run carbs.',
    'What foods should I emphasize based on my blood tests?',
    'Create a budget-friendly breakfast rotation avoiding my allergies.',
  ],
  HealthAdvisor: [
    'How can I improve sleep quality during high-mileage weeks?',
    'Give me practical stress-management habits for busy days.',
    'Summarize the key lifestyle habits we discussed.',
  ],
};

const AGENT_EMOJI: Record<AgentType, string> = {
  HealthSummary: '📊',
  FitnessTrainer: '🏃',
  Nutritionist: '🥗',
  HealthAdvisor: '💙',
};

function formatTime(raw: string): string {
  if (!raw) return '';
  const normalized = raw.includes('T') ? raw : `${raw.replace(' ', 'T')}Z`;
  const dt = new Date(normalized);
  if (Number.isNaN(dt.getTime())) return '';
  return dt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

const ChatBot: React.FC<ChatBotProps> = ({ userId, agentType, agentTitle, isVisible, onClose }) => {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [currentMessage, setCurrentMessage] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [isLoadingHistory, setIsLoadingHistory] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [openSourcesIdx, setOpenSourcesIdx] = useState<number | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isLoading]);

  useEffect(() => {
    if (!isVisible) return;
    let mounted = true;
    const loadHistory = async () => {
      setIsLoadingHistory(true);
      setError('');
      setNotice('');
      try {
        const res = await api.post('/chat-history', { userId, agentType, limit: 30 });
        if (mounted) setMessages(res.data.history || []);
      } catch (err: any) {
        if (mounted) setError(err.response?.data?.error || 'Failed to load chat history.');
      } finally {
        if (mounted) setIsLoadingHistory(false);
      }
    };
    loadHistory();
    return () => {
      mounted = false;
    };
  }, [isVisible, userId, agentType]);

  const sendMessage = async () => {
    const text = currentMessage.trim();
    if (!text || isLoading) return;
    setCurrentMessage('');
    setIsLoading(true);
    setError('');
    setNotice('');

    try {
      const res = await api.post('/chat', {
        userId,
        agentType,
        message: text,
        threadId: `${agentType}_${userId}`,
      });
      if (res.data.success) {
        const isUpdate = Boolean(res.data.contains_plan_update);
        const extracted = res.data.extracted_memories || [];
        setMessages((prev) => [
          ...prev,
          {
            human: text,
            ai: res.data.response,
            timestamp: new Date().toISOString(),
            isUpdate,
            sources: res.data.sources || [],
            savedMemories: extracted.length,
          },
        ]);
        if (isUpdate) {
          setNotice(`Plan updated to v${res.data.plan_version || 'new'} and indexed into your Knowledge Base.`);
        } else if (extracted.length > 0) {
          setNotice(`Saved ${extracted.length} new personal fact(s) into long-term memory.`);
        }
      } else {
        setError(res.data.error || 'Could not generate a response.');
      }
    } catch (err: any) {
      setError(err.response?.data?.error || 'Request failed. Check your API configuration in apikey.env.');
      setCurrentMessage(text);
    } finally {
      setIsLoading(false);
    }
  };

  const handleClear = async () => {
    if (!window.confirm('Clear this conversation and reset the agent plan back to the original version?')) return;
    try {
      await api.post('/clear-chat', { userId, agentType });
      setMessages([]);
      setNotice('Conversation cleared and plan restored to original.');
    } catch (err: any) {
      setError(err.response?.data?.error || 'Failed to clear chat.');
    }
  };

  if (!isVisible) return null;

  return (
    <div className="vs-modal-backdrop" onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="vs-modal" style={{ height: '86vh' }}>
        <div className="vs-modal-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <span style={{ fontSize: '1.6rem' }}>{AGENT_EMOJI[agentType]}</span>
            <div>
              <h3 style={{ margin: 0, fontSize: '1.08rem', fontWeight: 800 }}>Chat with {agentTitle}</h3>
              <div style={{ fontSize: '0.76rem', opacity: 0.88 }}>
                Hybrid RAG · Longitudinal Trends · 3-Tier Memory
              </div>
            </div>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <button onClick={handleClear} className="vs-btn vs-btn-sm" style={{ background: 'rgba(255,255,255,0.16)', color: '#fff' }} title="Clear chat and reset plan">
              Reset chat
            </button>
            <button onClick={onClose} className="vs-btn vs-btn-sm" style={{ background: 'rgba(255,255,255,0.16)', color: '#fff' }} aria-label="Close chat">
              ✕
            </button>
          </div>
        </div>

        {(error || notice) && (
          <div style={{ padding: '10px 18px 0', background: 'var(--vs-bg)' }}>
            {error && <div className="vs-alert vs-alert-error" style={{ marginBottom: 8 }}>{error}</div>}
            {notice && <div className="vs-alert vs-alert-success" style={{ marginBottom: 8 }}>{notice}</div>}
          </div>
        )}

        <div className="vs-modal-body" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {isLoadingHistory ? (
            <div style={{ margin: 'auto', textAlign: 'center' }}>
              <div className="vs-spinner vs-spinner-lg" />
              <p style={{ fontSize: '0.86rem', color: 'var(--vs-text-muted)', marginTop: 10 }}>Loading memory &amp; conversation...</p>
            </div>
          ) : messages.length === 0 ? (
            <div style={{ textAlign: 'center', maxWidth: 460, margin: 'auto', padding: 20 }}>
              <div style={{ fontSize: '2.4rem', marginBottom: 8 }}>{AGENT_EMOJI[agentType]}</div>
              <h4 style={{ margin: '0 0 6px', fontSize: '1.1rem' }}>Ask your {agentTitle} anything</h4>
              <p style={{ margin: '0 0 18px', fontSize: '0.86rem', color: 'var(--vs-text-secondary)' }}>
                Answers draw from your profile, uploaded InBody/lab PDFs, weekly progress history, and remembered facts — in English or Persian.
              </p>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 7 }}>
                {SAMPLE_QUESTIONS[agentType].map((q) => (
                  <button
                    key={q}
                    type="button"
                    onClick={() => setCurrentMessage(q)}
                    className="vs-btn vs-btn-secondary vs-btn-sm"
                    style={{ justifyContent: 'flex-start', textAlign: 'left', fontWeight: 500 }}
                  >
                    {q}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((msg, idx) => (
              <div key={idx} style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {msg.human && (
                  <div className="vs-chat-bubble-user" dir="auto">
                    <div style={{ fontSize: '0.9rem', whiteSpace: 'pre-wrap' }}>{msg.human}</div>
                    <div style={{ fontSize: '0.7rem', opacity: 0.78, marginTop: 4 }}>{formatTime(msg.timestamp)}</div>
                  </div>
                )}

                {msg.ai && (
                  <div className={`vs-chat-bubble-ai ${msg.isUpdate ? 'is-update' : ''}`} dir="auto">
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', marginBottom: 6 }}>
                      {msg.isUpdate && <span className="vs-badge vs-badge-green">Plan Updated</span>}
                      {msg.savedMemories && msg.savedMemories > 0 ? (
                        <span className="vs-badge vs-badge-purple">+{msg.savedMemories} memory saved</span>
                      ) : null}
                    </div>

                    <div className="vs-prose">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>{msg.ai}</ReactMarkdown>
                    </div>

                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginTop: 8, gap: 8, flexWrap: 'wrap' }}>
                      <span style={{ fontSize: '0.72rem', color: 'var(--vs-text-muted)' }}>{formatTime(msg.timestamp)}</span>
                      {msg.sources && msg.sources.length > 0 && (
                        <button
                          type="button"
                          onClick={() => setOpenSourcesIdx(openSourcesIdx === idx ? null : idx)}
                          className="vs-btn vs-btn-ghost vs-btn-sm"
                          style={{ padding: '2px 8px', fontSize: '0.74rem' }}
                        >
                          📚 {msg.sources.length} RAG source{msg.sources.length > 1 ? 's' : ''} {openSourcesIdx === idx ? '▲' : '▼'}
                        </button>
                      )}
                    </div>

                    {openSourcesIdx === idx && msg.sources && msg.sources.length > 0 && (
                      <div style={{ marginTop: 8, paddingTop: 8, borderTop: '1px solid var(--vs-border)' }}>
                        {msg.sources.map((src, sIdx) => (
                          <div key={sIdx} style={{ fontSize: '0.75rem', padding: '5px 8px', borderRadius: 7, background: 'var(--vs-surface-soft)', border: '1px solid var(--vs-border)', marginBottom: 4 }}>
                            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, fontWeight: 600 }}>
                              <span>{src.title}</span>
                              {src.scores && <span style={{ color: 'var(--vs-primary)' }}>score {src.scores.final.toFixed(2)}</span>}
                            </div>
                            {src.snippet && <div style={{ color: 'var(--vs-text-muted)', marginTop: 2 }}>{src.snippet}</div>}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))
          )}

          {isLoading && (
            <div className="vs-chat-bubble-ai" style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
              <span className="vs-spinner" />
              <span style={{ fontSize: '0.86rem', color: 'var(--vs-text-secondary)' }}>
                Retrieving Knowledge Base &amp; thinking...
              </span>
            </div>
          )}
          <div ref={messagesEndRef} />
        </div>

        <div className="vs-modal-footer">
          <div style={{ display: 'flex', gap: 10, alignItems: 'flex-end' }}>
            <textarea
              dir="auto"
              value={currentMessage}
              onChange={(e) => setCurrentMessage(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  sendMessage();
                }
              }}
              placeholder="Ask about your trends, labs, or request a full plan update... (English or Persian)"
              className="vs-textarea"
              rows={2}
              disabled={isLoading}
            />
            <button
              onClick={sendMessage}
              disabled={!currentMessage.trim() || isLoading}
              className="vs-btn vs-btn-accent"
              style={{ height: 48, padding: '0 20px' }}
            >
              Send
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

export default ChatBot;
