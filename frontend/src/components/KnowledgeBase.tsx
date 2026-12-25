import React, { useState, useEffect, useCallback } from 'react';
import {
  api,
  HealthDocumentSummary,
  HealthDocumentDetail,
  RagStatus,
  RagSearchResponse,
  MemoryFact,
  LabMarkerInput,
} from '../services/api';

interface KnowledgeBaseProps {
  userId: number;
}

const EDITABLE_BODY_FIELDS: Array<{ key: string; label: string }> = [
  { key: 'weight_kg', label: 'Weight (kg)' },
  { key: 'height_cm', label: 'Height (cm)' },
  { key: 'bmi', label: 'BMI' },
  { key: 'body_fat_pct', label: 'Body Fat (%)' },
  { key: 'skeletal_muscle_kg', label: 'Skeletal Muscle (kg)' },
  { key: 'lean_body_mass_kg', label: 'Lean Body Mass (kg)' },
  { key: 'visceral_fat_level', label: 'Visceral Fat Level' },
  { key: 'bmr_kcal', label: 'BMR (kcal)' },
  { key: 'total_body_water_l', label: 'Body Water (L)' },
  { key: 'inbody_score', label: 'InBody Score' },
  { key: 'resting_hr_bpm', label: 'Resting HR (bpm)' },
  { key: 'vo2_max', label: 'VO2 Max' },
];

const KnowledgeBase: React.FC<KnowledgeBaseProps> = ({ userId }) => {
  const [documents, setDocuments] = useState<HealthDocumentSummary[]>([]);
  const [ragStatus, setRagStatus] = useState<RagStatus | null>(null);
  const [memories, setMemories] = useState<MemoryFact[]>([]);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  // Upload state
  const [file, setFile] = useState<File | null>(null);
  const [docType, setDocType] = useState<'inbody' | 'medical_lab' | 'clinical_note'>('inbody');
  const [reportDate, setReportDate] = useState(new Date().toISOString().slice(0, 10));
  const [weekLabel, setWeekLabel] = useState('');
  const [notes, setNotes] = useState('');
  const [uploading, setUploading] = useState(false);

  // RAG search state
  const [searchQuery, setSearchQuery] = useState('');
  const [searchAgent, setSearchAgent] = useState('');
  const [searching, setSearching] = useState(false);
  const [searchResult, setSearchResult] = useState<RagSearchResponse | null>(null);
  const [reindexing, setReindexing] = useState(false);

  // Memory add state
  const [newMemory, setNewMemory] = useState('');
  const [newMemoryType, setNewMemoryType] = useState('goal');

  // Inspect & Edit Modal state
  const [editingDoc, setEditingDoc] = useState<HealthDocumentDetail | null>(null);
  const [editBodyMetrics, setEditBodyMetrics] = useState<Record<string, string>>({});
  const [editLabs, setEditLabs] = useState<LabMarkerInput[]>([]);
  const [editSummary, setEditSummary] = useState('');
  const [editDate, setEditDate] = useState('');
  const [editWeek, setEditWeek] = useState('');
  const [editNotes, setEditNotes] = useState('');
  const [savingDoc, setSavingDoc] = useState(false);

  const loadAll = useCallback(async () => {
    try {
      const [docsRes, statusRes, memRes] = await Promise.all([
        api.get(`/documents/${userId}`),
        api.get(`/rag/status/${userId}`),
        api.get(`/memories/${userId}`),
      ]);
      setDocuments(docsRes.data.documents || []);
      setRagStatus(statusRes.data);
      setMemories(memRes.data.memories || []);
    } catch (err: any) {
      setError(err.response?.data?.error || 'Could not load Knowledge Base.');
    } finally {
      setLoading(false);
    }
  }, [userId]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) {
      setError('Select a PDF or image report to upload.');
      return;
    }
    setUploading(true);
    setError('');
    setNotice('');
    try {
      const fd = new FormData();
      fd.append('user_id', String(userId));
      fd.append('file', file);
      fd.append('docType', docType);
      fd.append('reportDate', reportDate);
      if (weekLabel.trim()) fd.append('weekLabel', weekLabel.trim());
      if (notes.trim()) fd.append('notes', notes.trim());

      const res = await api.post('/documents/upload', fd);
      setNotice(
        `Processed "${res.data.document.original_filename}" via ${res.data.document.extraction_method} and indexed ${res.data.chunks_indexed} chunk(s).`
      );
      setFile(null);
      setNotes('');
      setWeekLabel('');
      await loadAll();
    } catch (err: any) {
      setError(err.response?.data?.error || 'Upload or extraction failed.');
    } finally {
      setUploading(false);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!searchQuery.trim()) return;
    setSearching(true);
    setError('');
    try {
      const res = await api.post('/rag/search', {
        userId,
        query: searchQuery.trim(),
        topK: 6,
        agentType: searchAgent || undefined,
      });
      setSearchResult(res.data);
    } catch (err: any) {
      setError(err.response?.data?.error || 'RAG search failed.');
    } finally {
      setSearching(false);
    }
  };

  const handleReindex = async () => {
    setReindexing(true);
    setError('');
    setNotice('');
    try {
      const res = await api.post('/rag/reindex', { userId });
      setNotice(`Knowledge Base rebuilt successfully (${res.data.totals.total_chunks} total chunks).`);
      await loadAll();
    } catch (err: any) {
      setError(err.response?.data?.error || 'Re-indexing failed.');
    } finally {
      setReindexing(false);
    }
  };

  const openDocumentModal = async (docId: number) => {
    setError('');
    try {
      const res = await api.get(`/documents/${userId}/${docId}`);
      const doc: HealthDocumentDetail = res.data.document;
      setEditingDoc(doc);
      const bm = doc.extracted_data?.body_metrics || {};
      const strMap: Record<string, string> = {};
      EDITABLE_BODY_FIELDS.forEach(({ key }) => {
        strMap[key] = bm[key] !== null && bm[key] !== undefined ? String(bm[key]) : '';
      });
      setEditBodyMetrics(strMap);
      setEditLabs(doc.extracted_data?.lab_results || []);
      setEditSummary(doc.extracted_summary || '');
      setEditDate(doc.report_date || '');
      setEditWeek(doc.week_label || '');
      setEditNotes(doc.user_notes || '');
    } catch (err: any) {
      setError(err.response?.data?.error || 'Failed to open document details.');
    }
  };

  const handleSaveDocEdits = async () => {
    if (!editingDoc) return;
    setSavingDoc(true);
    setError('');
    try {
      const numericMetrics: Record<string, number | null> = {};
      EDITABLE_BODY_FIELDS.forEach(({ key }) => {
        const raw = editBodyMetrics[key]?.trim();
        numericMetrics[key] = raw ? parseFloat(raw) : null;
      });
      await api.put(`/documents/${userId}/${editingDoc.id}`, {
        report_date: editDate,
        week_label: editWeek,
        user_notes: editNotes,
        extracted_summary: editSummary,
        body_metrics: numericMetrics,
        lab_results: editLabs.filter((l) => l.marker_name.trim()),
      });
      setNotice('Extracted metrics verified, history updated, and RAG index refreshed.');
      setEditingDoc(null);
      await loadAll();
    } catch (err: any) {
      setError(err.response?.data?.error || 'Could not save document updates.');
    } finally {
      setSavingDoc(false);
    }
  };

  const handleReprocess = async (docId: number) => {
    setError('');
    setNotice('');
    try {
      const res = await api.post(`/documents/${userId}/${docId}/reprocess`);
      setNotice(`Re-extracted "${res.data.document.original_filename}" (${res.data.document.extraction_method}).`);
      await loadAll();
    } catch (err: any) {
      setError(err.response?.data?.error || 'Re-extraction failed.');
    }
  };

  const handleDeleteDoc = async (docId: number, name: string) => {
    if (!window.confirm(`Delete "${name}" and remove its extracted data & RAG chunks?`)) return;
    try {
      await api.delete(`/documents/${userId}/${docId}`);
      setNotice(`Deleted "${name}" and updated trends.`);
      await loadAll();
    } catch (err: any) {
      setError(err.response?.data?.error || 'Delete failed.');
    }
  };

  const handleAddMemory = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newMemory.trim()) return;
    try {
      await api.post(`/memories/${userId}`, {
        content: newMemory.trim(),
        memoryType: newMemoryType,
        importance: 5,
      });
      setNewMemory('');
      setNotice('Memory fact saved and indexed into Hybrid RAG.');
      await loadAll();
    } catch (err: any) {
      setError(err.response?.data?.error || 'Could not save memory.');
    }
  };

  const handleDeleteMemory = async (memId: number) => {
    try {
      await api.delete(`/memories/${userId}/${memId}`);
      await loadAll();
    } catch (err: any) {
      setError(err.response?.data?.error || 'Could not delete memory.');
    }
  };

  const statusBadge = (status: string) => {
    if (status === 'verified' || status === 'extracted') return 'vs-badge-green';
    if (status === 'partial') return 'vs-badge-amber';
    if (status === 'failed') return 'vs-badge-red';
    return 'vs-badge-gray';
  };

  if (loading) {
    return (
      <div className="vs-container" style={{ textAlign: 'center', paddingTop: 90 }}>
        <div className="vs-spinner vs-spinner-lg" />
      </div>
    );
  }

  return (
    <div className="vs-container">
      <div className="vs-page-header">
        <div>
          <h1 className="vs-title">Personal Knowledge Base &amp; Hybrid RAG</h1>
          <p className="vs-subtitle">
            Upload weekly InBody/BMI scans and lab PDFs. Every extracted metric, clinical note, and memory
            is indexed for hybrid Vector + BM25 + RRF retrieval across all coaches.
          </p>
        </div>
        <button onClick={handleReindex} disabled={reindexing} className="vs-btn vs-btn-secondary">
          {reindexing ? <><span className="vs-spinner" /> Re-indexing...</> : '↻ Rebuild RAG Index'}
        </button>
      </div>

      {/* RAG Telemetry Strip */}
      <div className="vs-grid-kpi">
        <div className="vs-kpi">
          <div className="vs-kpi-label">Indexed RAG Chunks</div>
          <div className="vs-kpi-value">{ragStatus?.total_chunks ?? 0}</div>
          <div className="vs-kpi-sub">{ragStatus?.bm25_engine || 'BM25Okapi'} + Dense Vectors</div>
        </div>
        <div className="vs-kpi">
          <div className="vs-kpi-label">Uploaded Reports</div>
          <div className="vs-kpi-value">{ragStatus?.document_count ?? 0}</div>
          <div className="vs-kpi-sub">Weekly InBody, BMI &amp; labs</div>
        </div>
        <div className="vs-kpi">
          <div className="vs-kpi-label">Episodic Memories</div>
          <div className="vs-kpi-value">{ragStatus?.active_memories ?? 0}</div>
          <div className="vs-kpi-sub">Shared across all 4 agents</div>
        </div>
        <div className="vs-kpi">
          <div className="vs-kpi-label">Embedding Engine</div>
          <div className="vs-kpi-value" style={{ fontSize: '1rem' }}>{ragStatus?.embedding_provider || '—'}</div>
          <div className="vs-kpi-sub">{ragStatus?.embedding_model || '—'}</div>
        </div>
      </div>

      {error && <div className="vs-alert vs-alert-error">{error}</div>}
      {notice && <div className="vs-alert vs-alert-success">{notice}</div>}

      <div className="vs-grid-2" style={{ alignItems: 'start', marginBottom: 22 }}>
        {/* Upload Card */}
        <div className="vs-card">
          <h2 className="vs-section-title">📤 Upload Weekly Health Report</h2>
          <form onSubmit={handleUpload} style={{ display: 'flex', flexDirection: 'column', gap: 13 }}>
            <div className="vs-grid-2" style={{ gap: 10 }}>
              <div className="vs-field">
                <label className="vs-label">Report Type</label>
                <select value={docType} onChange={(e) => setDocType(e.target.value as any)} className="vs-select">
                  <option value="inbody">InBody / BMI Scan</option>
                  <option value="medical_lab">Medical / Blood Lab</option>
                  <option value="clinical_note">Clinical Note / Prescription</option>
                </select>
              </div>
              <div className="vs-field">
                <label className="vs-label">Report Date</label>
                <input type="date" value={reportDate} onChange={(e) => setReportDate(e.target.value)} className="vs-input" required />
              </div>
            </div>

            <div className="vs-grid-2" style={{ gap: 10 }}>
              <div className="vs-field">
                <label className="vs-label">Week Label (optional)</label>
                <input type="text" value={weekLabel} onChange={(e) => setWeekLabel(e.target.value)} className="vs-input" placeholder="e.g. Week 4 Marathon Prep" />
              </div>
              <div className="vs-field">
                <label className="vs-label">Notes (optional)</label>
                <input type="text" value={notes} onChange={(e) => setNotes(e.target.value)} className="vs-input" placeholder="Fasted morning scan..." />
              </div>
            </div>

            <label className={`vs-dropzone ${file ? 'active' : ''}`}>
              <div style={{ fontSize: '1.5rem' }}>📄</div>
              <div style={{ fontWeight: 700, fontSize: '0.88rem', marginTop: 4 }}>
                {file ? file.name : 'Choose PDF, PNG, JPG, WEBP, or HEIC'}
              </div>
              <div style={{ fontSize: '0.75rem', color: 'var(--vs-text-muted)', marginTop: 3 }}>
                Vision LLM + PyMuPDF + pdfplumber tables → Structured DB + RAG index
              </div>
              <input
                type="file"
                accept="application/pdf,image/*,.heic,.heif,.txt,.md"
                onChange={(e) => setFile(e.target.files?.[0] || null)}
                style={{ display: 'none' }}
              />
            </label>

            <button type="submit" disabled={uploading || !file} className="vs-btn vs-btn-accent">
              {uploading ? <><span className="vs-spinner vs-spinner-white" /> Extracting &amp; indexing...</> : 'Upload, Extract & Index'}
            </button>
          </form>
        </div>

        {/* Interactive Hybrid RAG Explorer */}
        <div className="vs-card">
          <h2 className="vs-section-title">🔎 Hybrid RAG Retrieval Explorer</h2>
          <p style={{ margin: '0 0 12px', fontSize: '0.83rem', color: 'var(--vs-text-secondary)' }}>
            Test bilingual (English or Persian) queries against your personal health knowledge base and inspect BM25, vector cosine, and RRF scores.
          </p>
          <form onSubmit={handleSearch} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div style={{ display: 'flex', gap: 8 }}>
              <input
                dir="auto"
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="e.g. body fat progress, vitamin D, یا روند عضله و وزن"
                className="vs-input"
              />
              <button type="submit" disabled={searching} className="vs-btn vs-btn-primary">
                {searching ? '...' : 'Search'}
              </button>
            </div>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <span style={{ fontSize: '0.78rem', color: 'var(--vs-text-muted)' }}>Agent perspective:</span>
              <select value={searchAgent} onChange={(e) => setSearchAgent(e.target.value)} className="vs-select" style={{ maxWidth: 210, padding: '5px 9px', fontSize: '0.8rem' }}>
                <option value="">Balanced (All)</option>
                <option value="HealthSummary">Health Analyst</option>
                <option value="FitnessTrainer">Fitness Trainer</option>
                <option value="Nutritionist">Nutritionist</option>
                <option value="HealthAdvisor">Health Advisor</option>
              </select>
            </div>
          </form>

          {searchResult && (
            <div style={{ marginTop: 14 }}>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 10, fontSize: '0.75rem' }}>
                <span className="vs-badge vs-badge-teal">Intent: {searchResult.temporal_intent}</span>
                <span className="vs-badge vs-badge-gray">{searchResult.total_indexed} indexed</span>
                {searchResult.expanded_terms?.length > 0 && (
                  <span className="vs-badge vs-badge-blue">
                    Expanded: {searchResult.expanded_terms.slice(0, 4).join(', ')}
                  </span>
                )}
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: 9, maxHeight: 310, overflowY: 'auto' }}>
                {searchResult.chunks.length === 0 ? (
                  <div style={{ fontSize: '0.84rem', color: 'var(--vs-text-muted)' }}>No matching chunks found yet.</div>
                ) : (
                  searchResult.chunks.map((ch) => (
                    <div key={ch.chunk_id} className="vs-card-soft" style={{ padding: 11 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
                        <strong style={{ fontSize: '0.83rem' }}>{ch.title}</strong>
                        <span className="vs-badge vs-badge-teal">{ch.source_type}</span>
                      </div>
                      <div style={{ fontSize: '0.78rem', color: 'var(--vs-text-secondary)', margin: '5px 0', whiteSpace: 'pre-wrap' }}>
                        {ch.content.slice(0, 260)}{ch.content.length > 260 ? '…' : ''}
                      </div>
                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8, fontSize: '0.7rem', color: 'var(--vs-text-muted)', marginTop: 6 }}>
                        <div>
                          Vector: {ch.scores.vector.toFixed(3)}
                          <div className="vs-score-bar-track"><div className="vs-score-bar-fill" style={{ width: `${Math.min(100, ch.scores.vector * 140)}%` }} /></div>
                        </div>
                        <div>
                          BM25: {ch.scores.bm25.toFixed(2)}
                          <div className="vs-score-bar-track"><div className="vs-score-bar-fill" style={{ width: `${Math.min(100, ch.scores.bm25 * 22)}%` }} /></div>
                        </div>
                        <div>
                          Final: {ch.scores.final.toFixed(3)}
                          <div className="vs-score-bar-track"><div className="vs-score-bar-fill" style={{ width: `${Math.min(100, ch.scores.final * 70)}%` }} /></div>
                        </div>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Document Library */}
      <div className="vs-card" style={{ marginBottom: 22 }}>
        <h2 className="vs-section-title">📁 Uploaded Documents Library ({documents.length})</h2>
        {documents.length === 0 ? (
          <div style={{ textAlign: 'center', padding: '28px 16px', color: 'var(--vs-text-muted)', fontSize: '0.9rem' }}>
            No reports uploaded yet. Upload your first InBody sheet or medical PDF above to build your longitudinal KB!
          </div>
        ) : (
          <div className="vs-table-wrap">
            <table className="vs-table">
              <thead>
                <tr>
                  <th>Date / Week</th>
                  <th>Document</th>
                  <th>Type</th>
                  <th>Status</th>
                  <th>Extracted</th>
                  <th>Chunks</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {documents.map((doc) => (
                  <tr key={doc.id}>
                    <td>
                      <div style={{ fontWeight: 700 }}>{doc.report_date}</div>
                      {doc.week_label && <div style={{ fontSize: '0.75rem', color: 'var(--vs-text-muted)' }}>{doc.week_label}</div>}
                    </td>
                    <td>
                      <div style={{ fontWeight: 600 }}>{doc.original_filename}</div>
                      <div style={{ fontSize: '0.76rem', color: 'var(--vs-text-secondary)', maxWidth: 320 }}>
                        {doc.extracted_summary?.slice(0, 95) || '—'}
                      </div>
                    </td>
                    <td><span className="vs-badge vs-badge-blue">{doc.doc_type.replace('_', ' ')}</span></td>
                    <td>
                      <span className={`vs-badge ${statusBadge(doc.extraction_status)}`}>{doc.extraction_status}</span>
                      <div style={{ fontSize: '0.7rem', color: 'var(--vs-text-muted)', marginTop: 2 }}>{doc.extraction_method}</div>
                    </td>
                    <td style={{ fontSize: '0.8rem' }}>
                      {doc.metrics_count} metrics · {doc.labs_count} labs
                    </td>
                    <td><span className="vs-badge vs-badge-teal">{doc.chunk_count}</span></td>
                    <td>
                      <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
                        <button onClick={() => openDocumentModal(doc.id)} className="vs-btn vs-btn-secondary vs-btn-sm">Edit</button>
                        <button onClick={() => handleReprocess(doc.id)} className="vs-btn vs-btn-ghost vs-btn-sm" title="Re-extract">↻</button>
                        <button onClick={() => handleDeleteDoc(doc.id, doc.original_filename)} className="vs-btn vs-btn-danger vs-btn-sm">Del</button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Long-Term Episodic Memory */}
      <div className="vs-card">
        <h2 className="vs-section-title">🧠 Long-Term Shared Memories ({memories.length})</h2>
        <p style={{ margin: '0 0 12px', fontSize: '0.84rem', color: 'var(--vs-text-secondary)' }}>
          Facts automatically learned from your chats (or added here) are shared across all four coaches and indexed into RAG.
        </p>

        <form onSubmit={handleAddMemory} style={{ display: 'flex', gap: 8, marginBottom: 14, flexWrap: 'wrap' }}>
          <select value={newMemoryType} onChange={(e) => setNewMemoryType(e.target.value)} className="vs-select" style={{ maxWidth: 150 }}>
            <option value="goal">Goal</option>
            <option value="injury">Injury</option>
            <option value="constraint">Constraint / Diet</option>
            <option value="preference">Preference</option>
            <option value="habit">Habit</option>
            <option value="milestone">Milestone</option>
          </select>
          <input
            dir="auto"
            type="text"
            value={newMemory}
            onChange={(e) => setNewMemory(e.target.value)}
            placeholder="e.g. Training for half marathon on May 15; left knee sensitive on downhills"
            className="vs-input"
            style={{ flex: 1, minWidth: 240 }}
          />
          <button type="submit" className="vs-btn vs-btn-primary">Add Memory</button>
        </form>

        {memories.length === 0 ? (
          <div style={{ fontSize: '0.85rem', color: 'var(--vs-text-muted)' }}>No saved memories yet.</div>
        ) : (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: 10 }}>
            {memories.map((m) => (
              <div key={m.id} className="vs-card-soft" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 10 }}>
                <div dir="auto">
                  <span className="vs-badge vs-badge-purple" style={{ marginBottom: 5 }}>{m.memory_type}</span>
                  <div style={{ fontSize: '0.84rem' }}>{m.content}</div>
                </div>
                <button onClick={() => handleDeleteMemory(m.id)} className="vs-btn vs-btn-ghost vs-btn-sm" title="Remove">✕</button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Review / Edit Extracted Document Modal */}
      {editingDoc && (
        <div className="vs-modal-backdrop" onClick={(e) => { if (e.target === e.currentTarget) setEditingDoc(null); }}>
          <div className="vs-modal" style={{ maxWidth: 840 }}>
            <div className="vs-modal-header">
              <div>
                <h3 style={{ margin: 0, fontSize: '1.08rem', fontWeight: 800 }}>Verify &amp; Edit Extracted Data</h3>
                <div style={{ fontSize: '0.78rem', opacity: 0.85 }}>{editingDoc.original_filename}</div>
              </div>
              <button onClick={() => setEditingDoc(null)} className="vs-btn vs-btn-sm" style={{ background: 'rgba(255,255,255,0.16)', color: '#fff' }}>✕</button>
            </div>
            <div className="vs-modal-body" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              {editingDoc.warnings?.map((w, i) => (
                <div key={i} className="vs-alert vs-alert-warning" style={{ marginBottom: 0 }}>{w}</div>
              ))}

              <div className="vs-grid-3">
                <div className="vs-field">
                  <label className="vs-label">Report Date</label>
                  <input type="date" value={editDate} onChange={(e) => setEditDate(e.target.value)} className="vs-input" />
                </div>
                <div className="vs-field">
                  <label className="vs-label">Week Label</label>
                  <input type="text" value={editWeek} onChange={(e) => setEditWeek(e.target.value)} className="vs-input" />
                </div>
                <div className="vs-field">
                  <label className="vs-label">User Notes</label>
                  <input type="text" value={editNotes} onChange={(e) => setEditNotes(e.target.value)} className="vs-input" />
                </div>
              </div>

              <div className="vs-field">
                <label className="vs-label">Executive Summary</label>
                <textarea value={editSummary} onChange={(e) => setEditSummary(e.target.value)} className="vs-textarea" rows={2} />
              </div>

              <div>
                <div style={{ fontWeight: 700, fontSize: '0.9rem', marginBottom: 8 }}>Body Composition &amp; Vitals</div>
                <div className="vs-grid-4" style={{ gap: 10 }}>
                  {EDITABLE_BODY_FIELDS.map(({ key, label }) => (
                    <div key={key} className="vs-field">
                      <label className="vs-label" style={{ fontSize: '0.73rem' }}>{label}</label>
                      <input
                        type="number"
                        step="0.01"
                        value={editBodyMetrics[key] ?? ''}
                        onChange={(e) => setEditBodyMetrics((prev) => ({ ...prev, [key]: e.target.value }))}
                        className="vs-input"
                        style={{ padding: '6px 9px', fontSize: '0.84rem' }}
                      />
                    </div>
                  ))}
                </div>
              </div>

              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                  <strong style={{ fontSize: '0.9rem' }}>Lab Biomarkers ({editLabs.length})</strong>
                  <button
                    type="button"
                    className="vs-btn vs-btn-secondary vs-btn-sm"
                    onClick={() => setEditLabs((prev) => [...prev, { marker_name: '', value_numeric: null, unit: '', reference_range: '', status: 'normal', category: 'General' }])}
                  >
                    + Add Biomarker
                  </button>
                </div>
                {editLabs.map((lab, idx) => (
                  <div key={idx} style={{ display: 'grid', gridTemplateColumns: '1.5fr 0.8fr 0.7fr 1fr 0.9fr auto', gap: 6, marginBottom: 6 }}>
                    <input className="vs-input" placeholder="Marker" value={lab.marker_name} onChange={(e) => setEditLabs((p) => p.map((x, i) => (i === idx ? { ...x, marker_name: e.target.value } : x)))} style={{ padding: '5px 8px', fontSize: '0.8rem' }} />
                    <input className="vs-input" type="number" step="0.01" placeholder="Value" value={lab.value_numeric ?? ''} onChange={(e) => setEditLabs((p) => p.map((x, i) => (i === idx ? { ...x, value_numeric: e.target.value ? parseFloat(e.target.value) : null, value_text: e.target.value } : x)))} style={{ padding: '5px 8px', fontSize: '0.8rem' }} />
                    <input className="vs-input" placeholder="Unit" value={lab.unit || ''} onChange={(e) => setEditLabs((p) => p.map((x, i) => (i === idx ? { ...x, unit: e.target.value } : x)))} style={{ padding: '5px 8px', fontSize: '0.8rem' }} />
                    <input className="vs-input" placeholder="Ref range" value={lab.reference_range || ''} onChange={(e) => setEditLabs((p) => p.map((x, i) => (i === idx ? { ...x, reference_range: e.target.value } : x)))} style={{ padding: '5px 8px', fontSize: '0.8rem' }} />
                    <select className="vs-select" value={lab.status || 'unknown'} onChange={(e) => setEditLabs((p) => p.map((x, i) => (i === idx ? { ...x, status: e.target.value } : x)))} style={{ padding: '5px 6px', fontSize: '0.78rem' }}>
                      <option value="normal">normal</option>
                      <option value="low">low</option>
                      <option value="high">high</option>
                      <option value="borderline">borderline</option>
                      <option value="unknown">unknown</option>
                    </select>
                    <button type="button" onClick={() => setEditLabs((p) => p.filter((_, i) => i !== idx))} className="vs-btn vs-btn-danger vs-btn-sm">✕</button>
                  </div>
                ))}
              </div>
            </div>
            <div className="vs-modal-footer" style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
              <button onClick={() => setEditingDoc(null)} className="vs-btn vs-btn-secondary">Cancel</button>
              <button onClick={handleSaveDocEdits} disabled={savingDoc} className="vs-btn vs-btn-primary">
                {savingDoc ? 'Saving...' : 'Save & Re-index RAG'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default KnowledgeBase;
