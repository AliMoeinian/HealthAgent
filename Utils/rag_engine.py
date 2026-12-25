"""Hybrid Personal Health RAG Engine (Dense Vectors + BM25 + RRF + Temporal & Agent Reranking).

Key capabilities:
- Strict per-user isolation scoped by user_id on every query and write.
- Multilingual Persian + English normalization, tokenization, and clinical query expansion.
- Pluggable embedding providers:
    * OpenAI-compatible remote embeddings (OpenRouter / OpenAI / Ollama / vLLM)
    * Optional local sentence-transformers model
    * Built-in deterministic 384-dim multilingual semantic-hash vector engine (zero download, offline-ready)
- BM25Okapi sparse retrieval with safe small-corpus handling and cached invalidation.
- Reciprocal Rank Fusion (RRF) + temporal intent reranking + agent affinity + safety boost + diversity filter.
- Structure-aware chunking for profile forms, InBody/lab PDFs & images, longitudinal trends, plans, and memories.
"""

import hashlib
import json
import math
import re
import threading
from datetime import datetime
from typing import Any, Optional

import numpy as np

from Utils.config import settings
from Utils.database import db_session
from Utils.health_analytics import compute_longitudinal_summary, get_full_user_profile

try:
    from rank_bm25 import BM25Okapi
    HAS_BM25 = True
except ImportError:
    HAS_BM25 = False


# --- Multilingual Text Normalization & Clinical Query Expansion ---

_PERSIAN_DIGIT_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫", "01234567890123456789.")
_ARABIC_CHAR_MAP = str.maketrans({"ي": "ی", "ك": "ک", "ة": "ه", "ؤ": "و", "إ": "ا", "أ": "ا", "آ": "ا"})
_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+(?:[.\-/][a-zA-Z0-9]+)*|[\u0600-\u06FF]+")

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "have", "has",
    "had", "not", "but", "what", "when", "where", "which", "who", "how", "why", "can", "could",
    "should", "would", "will", "about", "into", "over", "after", "before", "your", "our", "my",
    "is", "in", "on", "at", "to", "of", "by", "as", "an", "or", "be", "it", "if", "me", "do",
    "و", "در", "به", "از", "که", "را", "این", "آن", "است", "هست", "بود", "شد", "برای", "با",
    "تا", "یک", "های", "ها", "من", "تو", "او", "ما", "شما", "چه", "چند", "آیا", "می", "شود",
}

_SYNONYM_GROUPS: list[tuple[str, ...]] = [
    ("bmi", "body mass index", "شاخص توده بدنی", "بی ام آی"),
    ("weight", "kg", "mass", "وزن", "کیلو"),
    ("body fat", "pbf", "bfp", "fat percentage", "fat mass", "چربی", "درصد چربی"),
    ("muscle", "smm", "skeletal muscle", "lean mass", "lbm", "ffm", "عضله", "ماهیچه", "توده عضلانی"),
    ("visceral", "belly fat", "abdominal fat", "چربی احشایی", "شکم"),
    ("bmr", "basal metabolic rate", "metabolism", "متابولیسم", "سوخت ساز"),
    ("water", "tbw", "hydration", "آب بدن", "هیدراتاسیون", "آبرسانی"),
    ("inbody", "body composition", "اینبادی", "ترکیب بدنی"),
    ("ferritin", "iron", "anemia", "hemoglobin", "hgb", "آهن", "فریتین", "کم خونی", "هموگلوبین"),
    ("vitamin d", "25-oh", "vit d", "ویتامین دی", "ویتامین d"),
    ("b12", "vitamin b12", "ویتامین b12"),
    ("glucose", "blood sugar", "fbs", "hba1c", "a1c", "قند خون", "گلوکز", "دیابت"),
    ("cholesterol", "ldl", "hdl", "triglycerides", "lipid", "کلسترول", "چربی خون", "تری گلیسرید"),
    ("thyroid", "tsh", "t3", "t4", "تیروئید"),
    ("crp", "inflammation", "esr", "التهاب"),
    ("sleep", "insomnia", "rest", "recovery", "خواب", "ریکاوری", "استراحت"),
    ("stress", "cortisol", "anxiety", "استرس", "کورتیزول", "اضطراب"),
    ("injury", "pain", "knee", "ankle", "back", "shin", "آسیب", "درد", "زانو", "کمر", "مچ"),
    ("allergy", "allergic", "intolerance", "حساسیت", "آلرژی"),
    ("diet", "meal", "nutrition", "protein", "carbs", "calorie", "رژیم", "تغذیه", "پروتئین", "کربوهیدرات", "کالری"),
    ("marathon", "running", "run", "endurance", "pace", "vo2", "race", "ماراتن", "دویدن", "استقامت", "مسابقه"),
    ("heart rate", "rhr", "pulse", "blood pressure", "ضربان قلب", "فشار خون"),
    ("progress", "trend", "history", "compare", "change", "week", "روند", "پیشرفت", "تاریخچه", "مقایسه", "تغییر", "هفته"),
]

_HISTORY_INTENT_WORDS = {
    "history", "trend", "trends", "progress", "compare", "comparison", "previous", "before",
    "baseline", "change", "changed", "changes", "over time", "last week", "weeks", "monthly",
    "روند", "پیشرفت", "تاریخچه", "مقایسه", "تغییر", "تغییرات", "قبل", "گذشته", "هفته", "هفتگی",
}

_LATEST_INTENT_WORDS = {
    "latest", "current", "now", "today", "recent", "newest", "right now",
    "الان", "فعلی", "جدید", "آخرین", "امروز", "تازه",
}

_AGENT_SOURCE_AFFINITY: dict[str, dict[str, float]] = {
    "HealthSummary": {
        "trend_summary": 0.14, "inbody_report": 0.10, "medical_report": 0.10, "profile": 0.08,
        "memory_fact": 0.06, "clinical_note": 0.08,
    },
    "FitnessTrainer": {
        "profile": 0.10, "inbody_report": 0.12, "trend_summary": 0.10, "memory_fact": 0.09,
        "plan": 0.05, "medical_report": 0.04,
    },
    "Nutritionist": {
        "profile": 0.11, "medical_report": 0.12, "inbody_report": 0.10, "trend_summary": 0.09,
        "memory_fact": 0.09, "plan": 0.05,
    },
    "HealthAdvisor": {
        "profile": 0.10, "medical_report": 0.11, "trend_summary": 0.09, "clinical_note": 0.10,
        "memory_fact": 0.10, "conversation_summary": 0.06,
    },
}


def normalize_text(text: str) -> str:
    if not text:
        return ""
    s = text.translate(_PERSIAN_DIGIT_MAP).translate(_ARABIC_CHAR_MAP)
    s = _DIACRITICS_RE.sub("", s)
    s = s.replace("\u200c", " ")  # Normalize Persian ZWNJ for consistent matching
    return re.sub(r"\s+", " ", s.lower()).strip()


def tokenize(text: str, drop_stopwords: bool = True) -> list[str]:
    norm = normalize_text(text)
    tokens = _TOKEN_RE.findall(norm)
    if drop_stopwords:
        filtered = [t for t in tokens if t not in _STOPWORDS and (len(t) > 1 or t.isdigit())]
        return filtered or tokens
    return tokens


def expand_query(query: str) -> tuple[str, list[str]]:
    """Expand query with bilingual EN/FA clinical and fitness synonyms."""
    norm = normalize_text(query)
    added_terms: list[str] = []
    seen = set(tokenize(norm))
    for group in _SYNONYM_GROUPS:
        if any(term in norm for term in group):
            for term in group[:5]:
                t_norm = normalize_text(term)
                if t_norm and t_norm not in seen and t_norm not in norm:
                    added_terms.append(t_norm)
                    seen.add(t_norm)
    expanded = f"{query} {' '.join(added_terms[:10])}".strip()
    return expanded, added_terms[:10]


def _detect_temporal_intent(query: str) -> str:
    norm = normalize_text(query)
    if any(w in norm for w in _HISTORY_INTENT_WORDS):
        return "history"
    if any(w in norm for w in _LATEST_INTENT_WORDS):
        return "latest"
    return "balanced"


def _content_hash(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()[:24]


def _estimate_tokens(text: str) -> int:
    return max(1, int(len(text) / 3.8))


# --- Embedding Providers ---

class BaseEmbeddingProvider:
    name: str = "base"
    model: str = "base"
    dimensions: int = 384

    def embed_texts(self, texts: list[str]) -> list[np.ndarray]:
        raise NotImplementedError


class LocalSemanticHashProvider(BaseEmbeddingProvider):
    """Deterministic zero-download multilingual embedding via signed feature hashing.

    Combines word unigrams, word bigrams, and character 3-5 n-grams into an L2-normalized
    384-dim float32 vector. Supports Persian + English morphology, incremental single-chunk
    updates without vocabulary refitting, and sub-millisecond query encoding.
    """

    name = "hash_tfidf"
    model = "multilingual-ngram-hash-384"

    def __init__(self, dimensions: int = 384) -> None:
        self.dimensions = dimensions

    def _hash_feature(self, feature: str) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        h = int.from_bytes(digest, byteorder="little", signed=False)
        idx = h % self.dimensions
        sign = 1.0 if ((h >> 32) & 1) == 0 else -1.0
        return idx, sign

    def embed_texts(self, texts: list[str]) -> list[np.ndarray]:
        vectors: list[np.ndarray] = []
        for text in texts:
            vec = np.zeros(self.dimensions, dtype=np.float32)
            tokens = tokenize(text, drop_stopwords=True)
            if not tokens:
                vectors.append(vec)
                continue

            # Term frequency weighting with sublinear TF scaling
            counts: dict[str, tuple[float, float]] = {}  # feature -> (count, weight)
            for t in tokens:
                c, _ = counts.get(f"w:{t}", (0.0, 1.8))
                counts[f"w:{t}"] = (c + 1.0, 1.8)
                # Character n-grams for morphological/typo resilience (Persian & English)
                if len(t) >= 3:
                    padded = f"<{t}>"
                    for n in (3, 4):
                        if len(padded) >= n:
                            for i in range(len(padded) - n + 1):
                                ng = f"c:{padded[i : i + n]}"
                                nc, _ = counts.get(ng, (0.0, 0.55))
                                counts[ng] = (nc + 1.0, 0.55)
            # Word bigrams for clinical phrases ("body fat", "vitamin d", "left knee")
            for i in range(len(tokens) - 1):
                bg = f"b:{tokens[i]}_{tokens[i + 1]}"
                bc, _ = counts.get(bg, (0.0, 1.3))
                counts[bg] = (bc + 1.0, 1.3)

            for feat, (cnt, base_w) in counts.items():
                idx, sign = self._hash_feature(feat)
                vec[idx] += sign * base_w * (1.0 + math.log(cnt))

            norm = float(np.linalg.norm(vec))
            if norm > 1e-8:
                vec /= norm
            vectors.append(vec)
        return vectors


class OpenAICompatibleEmbeddingProvider(BaseEmbeddingProvider):
    """Calls OpenRouter / OpenAI / Ollama compatible /embeddings endpoints."""

    name = "openai"

    def __init__(self, api_key: str, base_url: str, model: str) -> None:
        from openai import OpenAI

        self.model = model
        self.client = OpenAI(api_key=api_key, base_url=base_url, timeout=30.0)
        self.dimensions = 0

    def embed_texts(self, texts: list[str]) -> list[np.ndarray]:
        resp = self.client.embeddings.create(model=self.model, input=texts)
        vecs = [np.array(item.embedding, dtype=np.float32) for item in resp.data]
        normalized = []
        for v in vecs:
            n = float(np.linalg.norm(v))
            normalized.append(v / n if n > 1e-8 else v)
        if normalized:
            self.dimensions = int(normalized[0].shape[0])
        return normalized


class SentenceTransformerEmbeddingProvider(BaseEmbeddingProvider):
    """Optional local HuggingFace SentenceTransformer embedding provider."""

    name = "local"

    def __init__(self, model_name: str) -> None:
        from sentence_transformers import SentenceTransformer

        self.model = model_name
        self._st = SentenceTransformer(model_name)
        self.dimensions = int(self._st.get_sentence_embedding_dimension())

    def embed_texts(self, texts: list[str]) -> list[np.ndarray]:
        arr = self._st.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return [np.asarray(row, dtype=np.float32) for row in arr]


def _vec_to_blob(vec: np.ndarray) -> bytes:
    return np.asarray(vec, dtype=np.float32).tobytes()


def _blob_to_vec(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)


# --- Structure-Aware Chunker ---

def split_text_smart(text: str, chunk_size: int | None = None, overlap: int | None = None) -> list[str]:
    """Split text cleanly along markdown headings, tables, paragraphs, or sentences with overlap."""
    max_len = chunk_size or settings.RAG_CHUNK_SIZE
    ov = overlap or settings.RAG_CHUNK_OVERLAP
    cleaned = (text or "").strip()
    if not cleaned:
        return []
    if len(cleaned) <= max_len:
        return [cleaned]

    blocks = re.split(r"\n\s*\n+", cleaned)
    chunks: list[str] = []
    current = ""

    for block in blocks:
        block = block.strip()
        if not block:
            continue
        if len(block) > max_len:
            # Flush current first
            if current:
                chunks.append(current.strip())
                current = ""
            # Split oversized block on line or sentence boundaries
            lines = re.split(r"(?<=[.!?؟\n])\s+", block)
            sub = ""
            for piece in lines:
                piece = piece.strip()
                if not piece:
                    continue
                if len(sub) + len(piece) + 1 <= max_len:
                    sub = f"{sub}\n{piece}".strip()
                else:
                    if sub:
                        chunks.append(sub)
                    if len(piece) > max_len:
                        step = max(200, max_len - ov)
                        for i in range(0, len(piece), step):
                            chunks.append(piece[i : i + max_len])
                        sub = ""
                    else:
                        sub = piece
            if sub:
                chunks.append(sub)
            continue

        if len(current) + len(block) + 2 <= max_len:
            current = f"{current}\n\n{block}".strip()
        else:
            if current:
                chunks.append(current.strip())
            tail = current[-ov:].strip() if current and ov > 0 else ""
            current = f"{tail}\n\n{block}".strip() if tail and len(tail) + len(block) + 2 <= max_len else block

    if current.strip():
        chunks.append(current.strip())

    return chunks


# --- Hybrid RAG Engine ---

class HybridRAGEngine:
    """Personal health RAG knowledge base with hybrid vector + BM25 retrieval."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._fallback_provider = LocalSemanticHashProvider(dimensions=384)
        self._provider: Optional[BaseEmbeddingProvider] = None
        self._provider_init_attempted = False
        # Cache BM25 index per (user_id, corpus_signature)
        self._bm25_cache: dict[int, tuple[tuple[int, int, str], Any, list[dict[str, Any]]]] = {}

    def get_embedding_provider(self) -> BaseEmbeddingProvider:
        """Resolve configured embedding provider with safe fallback to built-in hash embeddings."""
        if self._provider is not None:
            return self._provider

        mode = settings.EMBEDDING_PROVIDER
        if mode == "hash_tfidf":
            self._provider = self._fallback_provider
            return self._provider

        if mode == "openai" and settings.EMBEDDING_API_KEY:
            try:
                self._provider = OpenAICompatibleEmbeddingProvider(
                    api_key=settings.EMBEDDING_API_KEY,
                    base_url=settings.EMBEDDING_BASE_URL,
                    model=settings.EMBEDDING_MODEL,
                )
                return self._provider
            except Exception as exc:
                print(f"⚠️ OpenAI-compatible embeddings unavailable ({exc}); using built-in multilingual vectors.")
                self._provider = self._fallback_provider
                return self._provider

        if mode == "local":
            try:
                self._provider = SentenceTransformerEmbeddingProvider(settings.LOCAL_EMBEDDING_MODEL)
                return self._provider
            except Exception as exc:
                print(f"⚠️ Local sentence-transformers unavailable ({exc}); using built-in multilingual vectors.")
                self._provider = self._fallback_provider
                return self._provider

        # 'auto' mode: only hit remote embeddings if explicitly requested via EMBEDDING_API_KEY
        # so offline startup & indexing never block or fail unexpectedly.
        import os
        if os.getenv("EMBEDDING_API_KEY", "").strip():
            try:
                self._provider = OpenAICompatibleEmbeddingProvider(
                    api_key=os.getenv("EMBEDDING_API_KEY", "").strip(),
                    base_url=settings.EMBEDDING_BASE_URL,
                    model=settings.EMBEDDING_MODEL,
                )
                return self._provider
            except Exception:
                pass

        self._provider = self._fallback_provider
        return self._provider

    def _safe_embed(self, texts: list[str]) -> tuple[list[np.ndarray], str, str]:
        if not texts:
            return [], self._fallback_provider.name, self._fallback_provider.model
        provider = self.get_embedding_provider()
        try:
            vecs = provider.embed_texts(texts)
            return vecs, provider.name, provider.model
        except Exception as exc:
            print(f"⚠️ Embedding call failed on {provider.name} ({exc}); falling back to {self._fallback_provider.name}.")
            vecs = self._fallback_provider.embed_texts(texts)
            return vecs, self._fallback_provider.name, self._fallback_provider.model

    def _invalidate_user_cache(self, user_id: int) -> None:
        with self._lock:
            self._bm25_cache.pop(user_id, None)

    def _replace_source_chunks(
        self,
        user_id: int,
        source_type: str,
        source_id: str,
        chunk_specs: list[dict[str, Any]],
    ) -> int:
        """Atomically replace all RAG chunks and embeddings for a (user_id, source_type, source_id)."""
        texts = [spec["content"] for spec in chunk_specs if (spec.get("content") or "").strip()]
        valid_specs = [spec for spec in chunk_specs if (spec.get("content") or "").strip()]

        vectors, provider_name, model_name = self._safe_embed(texts) if texts else ([], "", "")

        with db_session() as conn:
            c = conn.cursor()
            c.execute(
                "DELETE FROM knowledge_chunks WHERE user_id = ? AND source_type = ? AND source_id = ?",
                (user_id, source_type, str(source_id)),
            )

            for spec, vec in zip(valid_specs, vectors):
                content = spec["content"].strip()
                c_hash = _content_hash(content)
                c.execute(
                    """INSERT INTO knowledge_chunks
                       (user_id, source_type, source_id, title, section, content,
                        record_date, week_label, agent_scope, metadata_json, content_hash, token_estimate)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        user_id,
                        source_type,
                        str(source_id),
                        spec.get("title") or source_type.replace("_", " ").title(),
                        spec.get("section") or "general",
                        content,
                        spec.get("record_date"),
                        spec.get("week_label"),
                        spec.get("agent_scope") or "all",
                        json.dumps(spec.get("metadata") or {}, ensure_ascii=False),
                        c_hash,
                        _estimate_tokens(content),
                    ),
                )
                chunk_id = c.lastrowid
                c.execute(
                    """INSERT OR REPLACE INTO chunk_embeddings
                       (chunk_id, user_id, provider, model, dimensions, vector_blob, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)""",
                    (
                        chunk_id,
                        user_id,
                        provider_name,
                        model_name,
                        int(vec.shape[0]),
                        _vec_to_blob(vec),
                    ),
                )

        self._invalidate_user_cache(user_id)
        return len(valid_specs)

    def delete_source_chunks(self, user_id: int, source_type: str, source_id: str) -> int:
        with db_session() as conn:
            c = conn.cursor()
            c.execute(
                "DELETE FROM knowledge_chunks WHERE user_id = ? AND source_type = ? AND source_id = ?",
                (user_id, source_type, str(source_id)),
            )
            deleted = c.rowcount
        self._invalidate_user_cache(user_id)
        return deleted

    def delete_document_chunks(self, user_id: int, doc_id: int) -> int:
        with db_session() as conn:
            c = conn.cursor()
            c.execute(
                """DELETE FROM knowledge_chunks
                   WHERE user_id = ? AND source_id = ?
                     AND source_type IN ('inbody_report', 'medical_report', 'clinical_note', 'document')""",
                (user_id, f"doc:{doc_id}"),
            )
            deleted = c.rowcount
        self._invalidate_user_cache(user_id)
        return deleted

    # --- Source-Specific Indexers ---

    def index_user_profile(self, user_id: int) -> int:
        profile = get_full_user_profile(user_id)
        if not profile or not profile.get("height"):
            return 0

        today = (profile.get("updated_at") or datetime.now().strftime("%Y-%m-%d"))[:10]
        equip = ", ".join(profile.get("equipment_list") or []) or "None"
        race_info = ""
        if profile.get("target_race_date") or profile.get("target_distance"):
            race_info = f"\nTarget Event / Distance: {profile.get('target_distance') or 'Not specified'} | Race Date: {profile.get('target_race_date') or 'Not specified'}"

        specs = [
            {
                "title": "User Profile — Personal & Goals",
                "section": "personal_goals",
                "record_date": today,
                "agent_scope": "all",
                "content": (
                    f"User Profile — Personal Information & Goals (as of {today}):\n"
                    f"Name: {profile.get('first_name')} {profile.get('last_name') or ''}\n"
                    f"Age: {profile.get('age') or profile.get('user_age')} | Gender: {profile.get('gender')}\n"
                    f"Form Height: {profile.get('height')} cm | Form Weight: {profile.get('weight')} kg | Form BMI: {profile.get('bmi')}\n"
                    f"Primary Goal: {profile.get('primary_goal')}\n"
                    f"Specific Goals & Motivation: {profile.get('specific_goals')}{race_info}"
                ),
            },
            {
                "title": "User Profile — Fitness & Injury Safety",
                "section": "fitness_injuries",
                "record_date": today,
                "agent_scope": "FitnessTrainer",
                "content": (
                    f"User Profile — Fitness Background & Injury Restrictions:\n"
                    f"Fitness Level: {profile.get('fitness_level')} | Daily Activity Level: {profile.get('activity_level')}\n"
                    f"Workout Preference: {profile.get('workout_preference')} | Days/Week: {profile.get('workout_days')} | Duration: {profile.get('workout_duration')} min\n"
                    f"Available Equipment: {equip}\n"
                    f"Previous Injuries: {profile.get('previous_injuries') or 'None'}\n"
                    f"Current Injuries or Limitations: {profile.get('current_injuries') or 'None'}"
                ),
            },
            {
                "title": "User Profile — Nutrition & Allergies",
                "section": "nutrition_allergies",
                "record_date": today,
                "agent_scope": "Nutritionist",
                "content": (
                    f"User Profile — Dietary Preferences, Allergies & Constraints:\n"
                    f"Dietary Preference: {profile.get('dietary_preferences')}\n"
                    f"Food Allergies (CRITICAL SAFETY): {profile.get('allergies') or 'None reported'}\n"
                    f"Food Restrictions / Dislikes: {profile.get('food_restrictions') or 'None'}\n"
                    f"Meals Per Day: {profile.get('meals_per_day')} | Cooking Skill: {profile.get('cooking_skill')} | Budget: {profile.get('budget')}\n"
                    f"Daily Water Intake: {profile.get('water_intake')} L"
                ),
            },
            {
                "title": "User Profile — Sleep, Stress & Medical History",
                "section": "lifestyle_medical",
                "record_date": today,
                "agent_scope": "HealthAdvisor",
                "content": (
                    f"User Profile — Sleep, Stress, Lifestyle & Chronic Health Context:\n"
                    f"Sleep: {profile.get('sleep_hours')} hours/night | Sleep Quality: {profile.get('sleep_quality')}\n"
                    f"Stress Level: {profile.get('stress_level')}/10\n"
                    f"Smoking Status: {profile.get('smoking_status')} | Alcohol: {profile.get('alcohol_consumption')}\n"
                    f"Medications & Supplements: {profile.get('medications_supplements') or 'None'}\n"
                    f"Chronic Conditions (CRITICAL SAFETY): {profile.get('chronic_conditions') or 'None'}"
                ),
            },
        ]
        return self._replace_source_chunks(user_id, "profile", "profile:main", specs)

    def index_health_document(self, user_id: int, doc_id: int) -> int:
        with db_session() as conn:
            c = conn.cursor()
            c.execute("SELECT * FROM health_documents WHERE id = ? AND user_id = ?", (doc_id, user_id))
            doc = c.fetchone()
            if not doc:
                return 0
            doc_dict = dict(doc)

        doc_type = doc_dict["doc_type"]
        source_type_map = {
            "inbody": "inbody_report",
            "medical_lab": "medical_report",
            "clinical_note": "clinical_note",
            "other": "document",
        }
        source_type = source_type_map.get(doc_type, "document")
        title_base = f"{doc_type.replace('_', ' ').title()} ({doc_dict['report_date']})"
        if doc_dict.get("week_label"):
            title_base += f" [{doc_dict['week_label']}]"
        extracted = {}
        try:
            extracted = json.loads(doc_dict.get("extracted_json") or "{}")
        except json.JSONDecodeError:
            pass

        specs: list[dict[str, Any]] = []
        meta = {
            "doc_id": doc_id,
            "filename": doc_dict["original_filename"],
            "doc_type": doc_type,
            "extraction_method": doc_dict.get("extraction_method"),
            "extraction_status": doc_dict.get("extraction_status"),
        }

        # 1. Executive Summary + User Notes
        summary_lines = [f"Document: {doc_dict['original_filename']} | Type: {doc_type} | Date: {doc_dict['report_date']}"]
        if doc_dict.get("week_label"):
            summary_lines.append(f"Week: {doc_dict['week_label']}")
        if doc_dict.get("extracted_summary"):
            summary_lines.append(f"Summary: {doc_dict['extracted_summary']}")
        if doc_dict.get("user_notes"):
            summary_lines.append(f"User Notes: {doc_dict['user_notes']}")
        notes = extracted.get("clinical_notes") or []
        if notes:
            summary_lines.append("Clinical Notes:\n" + "\n".join(f"- {n}" for n in notes))

        specs.append({
            "title": f"{title_base} — Summary",
            "section": "summary",
            "record_date": doc_dict["report_date"],
            "week_label": doc_dict.get("week_label"),
            "agent_scope": "all",
            "metadata": meta,
            "content": "\n".join(summary_lines),
        })

        # 2. Structured Body Metrics
        bm = extracted.get("body_metrics") or {}
        bm_lines = [f"{k.replace('_', ' ').title()}: {v}" for k, v in bm.items() if v is not None]
        if bm_lines:
            specs.append({
                "title": f"{title_base} — Body Composition Metrics",
                "section": "body_composition",
                "record_date": doc_dict["report_date"],
                "week_label": doc_dict.get("week_label"),
                "agent_scope": "all",
                "metadata": meta,
                "content": f"Body Composition Measurements ({doc_dict['report_date']}, {doc_dict.get('week_label') or ''}):\n" + "\n".join(bm_lines),
            })

        # 3. Segmental / Extra Metrics
        seg = extracted.get("segmental_analysis") or {}
        extra = extracted.get("extra_metrics") or {}
        seg_lines = [f"- {k}: {v}" for k, v in seg.items() if v] + [f"- {k}: {v}" for k, v in extra.items() if v]
        if seg_lines:
            specs.append({
                "title": f"{title_base} — Segmental & Extra Metrics",
                "section": "segmental_extra",
                "record_date": doc_dict["report_date"],
                "week_label": doc_dict.get("week_label"),
                "agent_scope": "FitnessTrainer",
                "metadata": meta,
                "content": f"Segmental & Additional Metrics ({doc_dict['report_date']}):\n" + "\n".join(seg_lines),
            })

        # 4. Structured Lab Biomarkers grouped by category
        labs = extracted.get("lab_results") or []
        if labs:
            by_cat: dict[str, list[str]] = {}
            for lab in labs:
                cat = lab.get("category") or "General"
                val = lab.get("value_numeric") if lab.get("value_numeric") is not None else lab.get("value_text")
                unit = f" {lab.get('unit')}" if lab.get("unit") else ""
                ref = f" (ref: {lab.get('reference_range')})" if lab.get("reference_range") else ""
                st = lab.get("status") or "unknown"
                note = f" — {lab.get('notes')}" if lab.get("notes") else ""
                by_cat.setdefault(cat, []).append(f"- {lab.get('marker_name')}: {val}{unit}{ref} [{st}]{note}")
            for cat, lines in by_cat.items():
                specs.append({
                    "title": f"{title_base} — Lab: {cat}",
                    "section": f"lab_{cat.lower().replace(' ', '_')}",
                    "record_date": doc_dict["report_date"],
                    "week_label": doc_dict.get("week_label"),
                    "agent_scope": "all",
                    "metadata": {**meta, "category": cat},
                    "content": f"Lab Biomarkers — {cat} ({doc_dict['report_date']}):\n" + "\n".join(lines),
                })

        # 5. Raw extracted PDF text & tables (chunked cleanly for long reports)
        raw_text = (doc_dict.get("raw_text") or "").strip()
        if raw_text:
            text_chunks = split_text_smart(raw_text)
            for idx, chunk_text in enumerate(text_chunks[:18]):
                specs.append({
                    "title": f"{title_base} — Document Text #{idx + 1}",
                    "section": f"raw_text_part_{idx + 1}",
                    "record_date": doc_dict["report_date"],
                    "week_label": doc_dict.get("week_label"),
                    "agent_scope": "all",
                    "metadata": {**meta, "part": idx + 1},
                    "content": chunk_text,
                })

        # Clear any old chunk under another doc source type for safety
        self.delete_document_chunks(user_id, doc_id)
        count = self._replace_source_chunks(user_id, source_type, f"doc:{doc_id}", specs)

        with db_session() as conn:
            conn.execute(
                "UPDATE health_documents SET chunk_count = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?",
                (count, doc_id, user_id),
            )
        return count

    def index_longitudinal_trends(self, user_id: int) -> int:
        summary = compute_longitudinal_summary(user_id)
        narrative = summary.get("narrative_markdown", "").strip()
        if not narrative or summary.get("check_in_count", 0) == 0 and not summary.get("lab_trends"):
            self.delete_source_chunks(user_id, "trend_summary", "trends:latest")
            return 0

        rec_date = summary.get("latest_date") or datetime.now().strftime("%Y-%m-%d")
        chunks = split_text_smart(narrative)
        specs = [
            {
                "title": f"Longitudinal Health Trends (as of {rec_date})" + (f" [{i+1}]" if len(chunks) > 1 else ""),
                "section": "weekly_trends",
                "record_date": rec_date,
                "agent_scope": "all",
                "metadata": {"check_in_count": summary["check_in_count"]},
                "content": ch,
            }
            for i, ch in enumerate(chunks)
        ]
        return self._replace_source_chunks(user_id, "trend_summary", "trends:latest", specs)

    def index_agent_plan(
        self,
        user_id: int,
        agent_type: str,
        plan_text: str,
        source_id: str,
        is_updated: bool = False,
        version: int = 1,
    ) -> int:
        if not plan_text or not plan_text.strip():
            return 0
        today = datetime.now().strftime("%Y-%m-%d")
        label = "Updated" if is_updated else "Generated"
        # Replace previous current plan chunks for this agent so stale plans don't pollute retrieval
        chunks = split_text_smart(plan_text, chunk_size=1000, overlap=150)
        specs = [
            {
                "title": f"{agent_type} {label} Plan v{version}" + (f" (Part {i+1})" if len(chunks) > 1 else ""),
                "section": f"plan_{agent_type.lower()}",
                "record_date": today,
                "agent_scope": agent_type,
                "metadata": {"agent_type": agent_type, "version": version, "is_updated": is_updated, "ref_id": source_id},
                "content": ch,
            }
            for i, ch in enumerate(chunks[:10])
        ]
        return self._replace_source_chunks(user_id, "plan", f"plan:{agent_type}", specs)

    def index_memory_fact(self, user_id: int, memory_id: int) -> int:
        with db_session() as conn:
            c = conn.cursor()
            c.execute("SELECT * FROM user_memories WHERE id = ? AND user_id = ? AND is_active = TRUE", (memory_id, user_id))
            row = c.fetchone()
            if not row:
                self.delete_source_chunks(user_id, "memory_fact", f"mem:{memory_id}")
                return 0
            mem = dict(row)

        rec_date = str(mem.get("updated_at") or mem.get("created_at") or datetime.now().strftime("%Y-%m-%d"))[:10]
        return self._replace_source_chunks(
            user_id,
            "memory_fact",
            f"mem:{memory_id}",
            [{
                "title": f"Personal Memory ({mem['memory_type'].title()})",
                "section": mem["memory_type"],
                "record_date": rec_date,
                "agent_scope": mem.get("agent_type") or "all",
                "metadata": {"memory_id": memory_id, "importance": mem.get("importance", 3)},
                "content": f"Remembered user fact [{mem['memory_type']}]: {mem['content']}",
            }],
        )

    def index_conversation_summary(self, user_id: int, agent_type: str, session_id: str, summary_text: str) -> int:
        if not summary_text or not summary_text.strip():
            return 0
        today = datetime.now().strftime("%Y-%m-%d")
        return self._replace_source_chunks(
            user_id,
            "conversation_summary",
            f"summary:{agent_type}",
            [{
                "title": f"Conversation Summary ({agent_type})",
                "section": "chat_summary",
                "record_date": today,
                "agent_scope": agent_type,
                "metadata": {"session_id": session_id, "agent_type": agent_type},
                "content": f"Prior conversation summary with {agent_type}:\n{summary_text.strip()}",
            }],
        )

    def reindex_user_knowledge_base(self, user_id: int) -> dict[str, Any]:
        """Rebuild the user's entire RAG index cleanly from SQLite source records."""
        with db_session() as conn:
            c = conn.cursor()
            c.execute("DELETE FROM knowledge_chunks WHERE user_id = ?", (user_id,))
            c.execute("SELECT id FROM health_documents WHERE user_id = ?", (user_id,))
            doc_ids = [r[0] for r in c.fetchall()]
            c.execute("SELECT id FROM user_memories WHERE user_id = ? AND is_active = TRUE", (user_id,))
            mem_ids = [r[0] for r in c.fetchall()]
            # Active updated plans or latest original plans
            latest_plans: dict[str, tuple[str, str, bool, int]] = {}
            for agent_type in ("HealthSummary", "FitnessTrainer", "Nutritionist", "HealthAdvisor"):
                c.execute(
                    """SELECT id, updated_plan, version_number FROM updated_plans
                       WHERE user_id = ? AND agent_type = ? AND is_current = TRUE
                       ORDER BY created_at DESC LIMIT 1""",
                    (user_id, agent_type),
                )
                up = c.fetchone()
                if up:
                    latest_plans[agent_type] = (str(up[0]), up[1], True, up[2] or 1)
                else:
                    c.execute(
                        """SELECT id, recommendation FROM agent_history
                           WHERE user_id = ? AND agent_type = ?
                           ORDER BY created_at DESC LIMIT 1""",
                        (user_id, agent_type),
                    )
                    orig = c.fetchone()
                    if orig and orig[1]:
                        latest_plans[agent_type] = (str(orig[0]), orig[1], False, 1)

            c.execute(
                """SELECT agent_type, session_id, summary_content FROM memory_summaries
                   WHERE user_id = ? AND is_active = TRUE
                   ORDER BY created_at DESC""",
                (user_id,),
            )
            summaries = []
            seen_agents: set[str] = set()
            for r in c.fetchall():
                if r[0] not in seen_agents:
                    summaries.append((r[0], r[1], r[2]))
                    seen_agents.add(r[0])

        self._invalidate_user_cache(user_id)
        totals = {
            "profile": self.index_user_profile(user_id),
            "documents": sum(self.index_health_document(user_id, d_id) for d_id in doc_ids),
            "trends": self.index_longitudinal_trends(user_id),
            "memories": sum(self.index_memory_fact(user_id, m_id) for m_id in mem_ids),
            "plans": sum(
                self.index_agent_plan(user_id, ag, text, ref_id, is_up, ver)
                for ag, (ref_id, text, is_up, ver) in latest_plans.items()
            ),
            "summaries": sum(
                self.index_conversation_summary(user_id, ag, sid, txt)
                for ag, sid, txt in summaries
            ),
        }
        totals["total_chunks"] = sum(totals.values())
        return totals

    # --- Hybrid Retrieval Pipeline ---

    def _load_user_corpus(self, user_id: int) -> tuple[Any, list[dict[str, Any]]]:
        with db_session() as conn:
            c = conn.cursor()
            c.execute(
                """SELECT k.id, k.source_type, k.source_id, k.title, k.section, k.content,
                          k.record_date, k.week_label, k.agent_scope, k.metadata_json,
                          e.provider, e.model, e.dimensions, e.vector_blob
                   FROM knowledge_chunks k
                   LEFT JOIN chunk_embeddings e ON e.chunk_id = k.id
                   WHERE k.user_id = ?
                   ORDER BY k.id ASC""",
                (user_id,),
            )
            rows = c.fetchall()

        count = len(rows)
        max_id = rows[-1]["id"] if rows else 0
        provider = self.get_embedding_provider()
        sig = (count, max_id, provider.model)

        with self._lock:
            cached = self._bm25_cache.get(user_id)
            if cached and cached[0] == sig:
                return cached[1], cached[2]

        items: list[dict[str, Any]] = []
        tokenized_docs: list[list[str]] = []
        for r in rows:
            vec = _blob_to_vec(r["vector_blob"]) if r["vector_blob"] else None
            text_for_bm25 = f"{r['title']} {r['section']} {r['content']}"
            toks = tokenize(text_for_bm25, drop_stopwords=True)
            tokenized_docs.append(toks if toks else ["empty"])
            meta = {}
            try:
                meta = json.loads(r["metadata_json"] or "{}")
            except json.JSONDecodeError:
                pass
            items.append({
                "id": r["id"],
                "source_type": r["source_type"],
                "source_id": r["source_id"],
                "title": r["title"],
                "section": r["section"],
                "content": r["content"],
                "record_date": r["record_date"],
                "week_label": r["week_label"],
                "agent_scope": r["agent_scope"],
                "metadata": meta,
                "provider": r["provider"],
                "model": r["model"],
                "vector": vec,
                "tokens": set(toks),
            })

        bm25_index = BM25Okapi(tokenized_docs) if (HAS_BM25 and tokenized_docs) else None
        with self._lock:
            self._bm25_cache[user_id] = (sig, bm25_index, items)
        return bm25_index, items

    def retrieve(
        self,
        user_id: int,
        query: str,
        top_k: int | None = None,
        agent_type: Optional[str] = None,
        source_types: Optional[list[str]] = None,
        max_chars: int | None = None,
    ) -> dict[str, Any]:
        """Execute hybrid Dense + BM25 + RRF + temporal/agent reranking with diversity filtering."""
        k_limit = top_k or settings.RAG_TOP_K
        char_budget = max_chars or settings.RAG_MAX_CONTEXT_CHARS
        bm25_index, all_items = self._load_user_corpus(user_id)

        if not all_items:
            return {
                "query": query,
                "expanded_terms": [],
                "temporal_intent": "balanced",
                "chunks": [],
                "citations": [],
                "context_text": "",
                "total_indexed": 0,
            }

        expanded_query, expanded_terms = expand_query(query)
        temporal_intent = _detect_temporal_intent(query)
        query_tokens = tokenize(expanded_query, drop_stopwords=True)
        q_vecs, q_provider, q_model = self._safe_embed([expanded_query])
        q_vec = q_vecs[0] if q_vecs else None

        # Candidate mask if filtering by source_types
        allowed_set = set(source_types) if source_types else None
        candidate_indices = [
            idx for idx, it in enumerate(all_items)
            if allowed_set is None or it["source_type"] in allowed_set
        ]
        if not candidate_indices:
            return {
                "query": query,
                "expanded_terms": expanded_terms,
                "temporal_intent": temporal_intent,
                "chunks": [],
                "citations": [],
                "context_text": "",
                "total_indexed": len(all_items),
            }

        # 1. BM25 sparse lexical scores
        bm25_raw = np.zeros(len(all_items), dtype=np.float32)
        if bm25_index is not None and query_tokens:
            raw_scores = bm25_index.get_scores(query_tokens)
            # In tiny corpora BM25Okapi IDF can yield 0 or negative; shift safely when term overlap exists
            for idx in candidate_indices:
                s = float(raw_scores[idx])
                overlap = len(set(query_tokens) & all_items[idx]["tokens"])
                if s > 0:
                    bm25_raw[idx] = s
                elif overlap > 0:
                    bm25_raw[idx] = 0.25 * overlap / max(1, len(set(query_tokens)))
        else:
            q_set = set(query_tokens)
            for idx in candidate_indices:
                if q_set:
                    bm25_raw[idx] = len(q_set & all_items[idx]["tokens"]) / float(len(q_set))

        # 2. Dense vector cosine similarity scores
        vec_raw = np.zeros(len(all_items), dtype=np.float32)
        if q_vec is not None and np.linalg.norm(q_vec) > 1e-8:
            for idx in candidate_indices:
                it = all_items[idx]
                c_vec = it["vector"]
                if c_vec is not None and c_vec.shape == q_vec.shape and it["model"] == q_model:
                    vec_raw[idx] = max(0.0, float(np.dot(q_vec, c_vec)))
                else:
                    # Seamless cross-provider safety fallback (hash vector on the fly)
                    fb_q = self._fallback_provider.embed_texts([expanded_query])[0]
                    fb_c = self._fallback_provider.embed_texts([f"{it['title']} {it['content']}"])[0]
                    vec_raw[idx] = max(0.0, float(np.dot(fb_q, fb_c)))

        # Compute min-max normalization within candidates for tie-breaking & UI score transparency
        vec_vals = [float(vec_raw[i]) for i in candidate_indices]
        bm25_vals = [float(bm25_raw[i]) for i in candidate_indices]
        vec_max = max(vec_vals) if vec_vals and max(vec_vals) > 0 else 1.0
        bm25_max = max(bm25_vals) if bm25_vals and max(bm25_vals) > 0 else 1.0

        # 3. Reciprocal Rank Fusion (RRF)
        rrf_k = 60.0
        vec_ranked = sorted(candidate_indices, key=lambda i: vec_raw[i], reverse=True)
        bm25_ranked = sorted(candidate_indices, key=lambda i: bm25_raw[i], reverse=True)
        vec_rank_map = {idx: rank + 1 for rank, idx in enumerate(vec_ranked)}
        bm25_rank_map = {idx: rank + 1 for rank, idx in enumerate(bm25_ranked)}

        # Compute recency reference date
        now_dt = datetime.now()
        affinity_map = _AGENT_SOURCE_AFFINITY.get(agent_type or "", {})

        scored: list[tuple[float, int, dict[str, float]]] = []
        for idx in candidate_indices:
            it = all_items[idx]
            rrf_vec = (0.55 / (rrf_k + vec_rank_map[idx])) if vec_raw[idx] > 0 else 0.0
            rrf_bm25 = (0.45 / (rrf_k + bm25_rank_map[idx])) if bm25_raw[idx] > 0 else 0.0
            rrf_score = rrf_vec + rrf_bm25

            # Normalized magnitude signal (scales nicely alongside RRF)
            norm_vec = float(vec_raw[idx]) / vec_max
            norm_bm25 = float(bm25_raw[idx]) / bm25_max
            lexical_semantic_blend = 0.55 * norm_vec + 0.45 * norm_bm25

            # Temporal reranking bonus
            recency_bonus = 0.0
            if it.get("record_date"):
                try:
                    dt = datetime.strptime(str(it["record_date"])[:10], "%Y-%m-%d")
                    age_days = max(0, (now_dt - dt).days)
                    decay = math.exp(-age_days / 60.0)
                    if temporal_intent == "latest":
                        recency_bonus = 0.16 * decay
                    elif temporal_intent == "balanced":
                        recency_bonus = 0.07 * decay
                    else:
                        recency_bonus = 0.02 * decay  # History queries keep older reports competitive!
                except ValueError:
                    pass

            # Agent-specific source affinity & safety boost
            agent_bonus = affinity_map.get(it["source_type"], 0.0)
            if it.get("agent_scope") == agent_type:
                agent_bonus += 0.05
            safety_bonus = 0.06 if it["section"] in {"nutrition_allergies", "fitness_injuries", "lifestyle_medical"} and (
                "allerg" in normalize_text(query) or "injur" in normalize_text(query)
                or "pain" in normalize_text(query) or "درد" in normalize_text(query)
                or "آسیب" in normalize_text(query) or "حساسیت" in normalize_text(query)
            ) else 0.0
            history_trend_bonus = 0.12 if temporal_intent == "history" and it["source_type"] == "trend_summary" else 0.0

            final_score = (rrf_score * 35.0) * 0.55 + lexical_semantic_blend * 0.45 + recency_bonus + agent_bonus + safety_bonus + history_trend_bonus
            scored.append((final_score, idx, {
                "vector": round(float(vec_raw[idx]), 4),
                "bm25": round(float(bm25_raw[idx]), 4),
                "rrf": round(float(rrf_score), 5),
                "final": round(float(final_score), 4),
            }))

        scored.sort(key=lambda x: x[0], reverse=True)

        # 4. Diversity Deduplication (MMR-lite via token Jaccard) & Token Budget Packing
        selected: list[dict[str, Any]] = []
        used_chars = 0
        for final_score, idx, score_detail in scored:
            if len(selected) >= k_limit:
                break
            it = all_items[idx]
            # Skip near-identical chunks already picked
            duplicate = False
            for prev in selected:
                prev_toks = prev["_tokens"]
                if prev_toks and it["tokens"]:
                    inter = len(prev_toks & it["tokens"])
                    union = len(prev_toks | it["tokens"])
                    if union > 0 and (inter / union) > 0.84:
                        duplicate = True
                        break
            if duplicate:
                continue

            chunk_len = len(it["content"])
            if selected and (used_chars + chunk_len > char_budget):
                continue

            selected.append({
                "chunk_id": it["id"],
                "title": it["title"],
                "source_type": it["source_type"],
                "source_id": it["source_id"],
                "section": it["section"],
                "record_date": it["record_date"],
                "week_label": it["week_label"],
                "agent_scope": it["agent_scope"],
                "content": it["content"],
                "metadata": it["metadata"],
                "scores": score_detail,
                "_tokens": it["tokens"],
            })
            used_chars += chunk_len

        # 5. Format grounded context & citations
        context_blocks: list[str] = []
        citations: list[dict[str, Any]] = []
        for rank, ch in enumerate(selected, start=1):
            ch.pop("_tokens", None)
            date_tag = f" • {ch['record_date']}" if ch.get("record_date") else ""
            week_tag = f" ({ch['week_label']})" if ch.get("week_label") else ""
            header = f"[{rank}] {ch['title']}{date_tag}{week_tag} [type={ch['source_type']}]"
            context_blocks.append(f"{header}\n{ch['content']}")
            snippet = ch["content"][:240].strip() + ("…" if len(ch["content"]) > 240 else "")
            citations.append({
                "rank": rank,
                "chunk_id": ch["chunk_id"],
                "title": ch["title"],
                "source_type": ch["source_type"],
                "source_id": ch["source_id"],
                "section": ch["section"],
                "record_date": ch["record_date"],
                "week_label": ch["week_label"],
                "snippet": snippet,
                "scores": ch["scores"],
            })

        return {
            "query": query,
            "expanded_terms": expanded_terms,
            "temporal_intent": temporal_intent,
            "embedding_provider": q_provider,
            "embedding_model": q_model,
            "chunks": selected,
            "citations": citations,
            "context_text": "\n\n---\n\n".join(context_blocks),
            "total_indexed": len(all_items),
        }

    def get_status(self, user_id: int) -> dict[str, Any]:
        provider = self.get_embedding_provider()
        with db_session() as conn:
            c = conn.cursor()
            c.execute(
                """SELECT source_type, COUNT(*) AS cnt, MAX(record_date) AS latest_date
                   FROM knowledge_chunks WHERE user_id = ?
                   GROUP BY source_type""",
                (user_id,),
            )
            by_type = {r["source_type"]: {"count": r["cnt"], "latest_date": r["latest_date"]} for r in c.fetchall()}
            total = sum(v["count"] for v in by_type.values())
            c.execute("SELECT COUNT(*) FROM health_documents WHERE user_id = ?", (user_id,))
            doc_count = c.fetchone()[0]
            c.execute("SELECT COUNT(*) FROM user_memories WHERE user_id = ? AND is_active = TRUE", (user_id,))
            mem_count = c.fetchone()[0]

        return {
            "total_chunks": total,
            "by_source_type": by_type,
            "document_count": doc_count,
            "active_memories": mem_count,
            "embedding_provider": provider.name,
            "embedding_model": provider.model,
            "bm25_engine": "BM25Okapi" if HAS_BM25 else "lexical_fallback",
            "hybrid_fusion": "RRF (k=60) + temporal & agent-affinity reranking",
        }


rag_engine = HybridRAGEngine()
