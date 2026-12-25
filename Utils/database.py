"""SQLite database management and idempotent schema migrations for VitalStride AI."""

import sqlite3
from contextlib import contextmanager
from typing import Iterator
from Utils.config import settings


def get_db_connection(db_path: str | None = None) -> sqlite3.Connection:
    """Create a configured SQLite connection with WAL mode and busy timeout."""
    path = db_path or settings.DB_PATH
    conn = sqlite3.connect(path, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def db_session(db_path: str | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager yielding a SQLite connection that commits or rolls back cleanly."""
    conn = get_db_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _column_exists(cursor: sqlite3.Cursor, table: str, column: str) -> bool:
    cursor.execute(f"PRAGMA table_info({table})")
    return any(row[1] == column for row in cursor.fetchall())


def _add_column_if_missing(cursor: sqlite3.Cursor, table: str, column: str, definition: str) -> None:
    if not _column_exists(cursor, table, column):
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db(db_path: str | None = None) -> None:
    """Initialize and safely migrate the complete VitalStride AI schema."""
    with db_session(db_path) as conn:
        c = conn.cursor()

        # --- Core Existing Tables (100% backward compatible) ---
        c.execute('''CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            first_name TEXT NOT NULL,
            last_name TEXT NOT NULL,
            age INTEGER NOT NULL,
            gender TEXT NOT NULL,
            phone_number TEXT UNIQUE NOT NULL,
            national_code TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')

        c.execute('''CREATE TABLE IF NOT EXISTS profiles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER UNIQUE,
            height TEXT, weight TEXT, age INTEGER, primary_goal TEXT, specific_goals TEXT,
            fitness_level TEXT, activity_level TEXT, workout_preference TEXT, workout_days INTEGER,
            workout_duration TEXT, available_equipment TEXT, previous_injuries TEXT, current_injuries TEXT,
            dietary_preferences TEXT, allergies TEXT, food_restrictions TEXT, meals_per_day INTEGER,
            cooking_skill TEXT, budget TEXT, sleep_hours REAL, sleep_quality TEXT, stress_level INTEGER,
            water_intake REAL, smoking_status TEXT, alcohol_consumption TEXT, medications_supplements TEXT,
            chronic_conditions TEXT, bmi TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )''')

        c.execute('''CREATE TABLE IF NOT EXISTS agent_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            agent_type TEXT,
            recommendation TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )''')

        c.execute('''CREATE TABLE IF NOT EXISTS conversation_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            agent_type TEXT NOT NULL,
            session_id TEXT UNIQUE NOT NULL,
            session_name TEXT,
            status TEXT DEFAULT 'active',
            started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_activity TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            message_count INTEGER DEFAULT 0,
            summary TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )''')

        c.execute('''CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            agent_type TEXT NOT NULL,
            message_type TEXT NOT NULL,
            content TEXT NOT NULL,
            message_order INTEGER NOT NULL,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            contains_plan_update BOOLEAN DEFAULT FALSE,
            referenced_plan_id INTEGER,
            context_summary TEXT,
            token_count INTEGER,
            processing_time_ms INTEGER,
            FOREIGN KEY (session_id) REFERENCES conversation_sessions(session_id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (referenced_plan_id) REFERENCES agent_history(id) ON DELETE SET NULL
        )''')

        c.execute('''CREATE TABLE IF NOT EXISTS context_references (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id INTEGER NOT NULL,
            reference_type TEXT NOT NULL,
            reference_id INTEGER,
            reference_text TEXT,
            confidence_score REAL DEFAULT 1.0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
        )''')

        c.execute('''CREATE TABLE IF NOT EXISTS memory_summaries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            agent_type TEXT NOT NULL,
            summary_type TEXT NOT NULL,
            summary_content TEXT NOT NULL,
            message_range_start INTEGER,
            message_range_end INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_active BOOLEAN DEFAULT TRUE,
            FOREIGN KEY (session_id) REFERENCES conversation_sessions(session_id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )''')

        c.execute('''CREATE TABLE IF NOT EXISTS updated_plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            agent_type TEXT NOT NULL,
            original_plan_id INTEGER,
            updated_plan TEXT NOT NULL,
            modification_summary TEXT,
            conversation_id INTEGER,
            version_number INTEGER DEFAULT 1,
            is_current BOOLEAN DEFAULT TRUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (original_plan_id) REFERENCES agent_history(id) ON DELETE SET NULL,
            FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE SET NULL
        )''')

        # --- Safe Column Migrations on Existing Tables ---
        _add_column_if_missing(c, "users", "created_at", "TIMESTAMP")
        _add_column_if_missing(c, "profiles", "target_race_date", "TEXT")
        _add_column_if_missing(c, "profiles", "target_distance", "TEXT")
        _add_column_if_missing(c, "profiles", "updated_at", "TIMESTAMP")
        _add_column_if_missing(c, "agent_history", "sources_json", "TEXT")
        _add_column_if_missing(c, "agent_history", "profile_snapshot_date", "TEXT")
        _add_column_if_missing(c, "conversations", "sources_json", "TEXT")
        _add_column_if_missing(c, "memory_summaries", "last_message_order", "INTEGER DEFAULT 0")
        _add_column_if_missing(c, "updated_plans", "sources_json", "TEXT")

        # --- New Tables: Documents, Longitudinal Metrics, Labs, RAG & Episodic Memory ---
        c.execute('''CREATE TABLE IF NOT EXISTS health_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            doc_type TEXT NOT NULL DEFAULT 'inbody',
            original_filename TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            mime_type TEXT,
            file_size INTEGER DEFAULT 0,
            file_hash TEXT,
            report_date TEXT NOT NULL,
            week_label TEXT,
            user_notes TEXT,
            extraction_status TEXT DEFAULT 'pending',
            extraction_method TEXT,
            raw_text TEXT,
            extracted_summary TEXT,
            extracted_json TEXT,
            warnings_json TEXT,
            chunk_count INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )''')

        c.execute('''CREATE TABLE IF NOT EXISTS body_metrics_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            document_id INTEGER,
            source TEXT NOT NULL DEFAULT 'inbody',
            recorded_date TEXT NOT NULL,
            week_label TEXT,
            weight_kg REAL,
            height_cm REAL,
            bmi REAL,
            body_fat_pct REAL,
            skeletal_muscle_kg REAL,
            lean_body_mass_kg REAL,
            body_fat_mass_kg REAL,
            visceral_fat_level REAL,
            bmr_kcal REAL,
            total_body_water_l REAL,
            body_water_pct REAL,
            protein_kg REAL,
            mineral_kg REAL,
            inbody_score REAL,
            waist_hip_ratio REAL,
            target_weight_kg REAL,
            fat_control_kg REAL,
            muscle_control_kg REAL,
            resting_hr_bpm REAL,
            blood_pressure_sys REAL,
            blood_pressure_dia REAL,
            vo2_max REAL,
            extra_metrics_json TEXT,
            notes TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (document_id) REFERENCES health_documents(id) ON DELETE CASCADE
        )''')

        c.execute('''CREATE TABLE IF NOT EXISTS lab_results_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            document_id INTEGER,
            recorded_date TEXT NOT NULL,
            marker_name TEXT NOT NULL,
            marker_key TEXT NOT NULL,
            value_numeric REAL,
            value_text TEXT,
            unit TEXT,
            reference_range TEXT,
            status TEXT DEFAULT 'unknown',
            category TEXT DEFAULT 'General',
            notes TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (document_id) REFERENCES health_documents(id) ON DELETE CASCADE
        )''')

        c.execute('''CREATE TABLE IF NOT EXISTS knowledge_chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            source_type TEXT NOT NULL,
            source_id TEXT NOT NULL,
            title TEXT NOT NULL,
            section TEXT DEFAULT 'general',
            content TEXT NOT NULL,
            record_date TEXT,
            week_label TEXT,
            agent_scope TEXT DEFAULT 'all',
            metadata_json TEXT,
            content_hash TEXT NOT NULL,
            token_estimate INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )''')

        c.execute('''CREATE TABLE IF NOT EXISTS chunk_embeddings (
            chunk_id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            dimensions INTEGER NOT NULL,
            vector_blob BLOB NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (chunk_id) REFERENCES knowledge_chunks(id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )''')

        c.execute('''CREATE TABLE IF NOT EXISTS user_memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            agent_type TEXT DEFAULT 'all',
            memory_type TEXT NOT NULL DEFAULT 'preference',
            content TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            importance INTEGER DEFAULT 3,
            source_conversation_id INTEGER,
            is_active BOOLEAN DEFAULT TRUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (source_conversation_id) REFERENCES conversations(id) ON DELETE SET NULL
        )''')

        # --- Indexes ---
        indexes = [
            "CREATE INDEX IF NOT EXISTS idx_conversations_session ON conversations(session_id, message_order)",
            "CREATE INDEX IF NOT EXISTS idx_conversations_user_agent ON conversations(user_id, agent_type, timestamp)",
            "CREATE INDEX IF NOT EXISTS idx_context_references_conversation ON context_references(conversation_id, reference_type)",
            "CREATE INDEX IF NOT EXISTS idx_memory_summaries_session ON memory_summaries(session_id, is_active)",
            "CREATE INDEX IF NOT EXISTS idx_updated_plans_current ON updated_plans(user_id, agent_type, is_current)",
            "CREATE INDEX IF NOT EXISTS idx_health_documents_user_date ON health_documents(user_id, report_date DESC)",
            "CREATE INDEX IF NOT EXISTS idx_health_documents_hash ON health_documents(user_id, file_hash)",
            "CREATE INDEX IF NOT EXISTS idx_body_metrics_user_date ON body_metrics_history(user_id, recorded_date ASC, id ASC)",
            "CREATE INDEX IF NOT EXISTS idx_body_metrics_doc ON body_metrics_history(document_id)",
            "CREATE INDEX IF NOT EXISTS idx_lab_results_user_key_date ON lab_results_history(user_id, marker_key, recorded_date ASC)",
            "CREATE INDEX IF NOT EXISTS idx_lab_results_doc ON lab_results_history(document_id)",
            "CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_user_source ON knowledge_chunks(user_id, source_type, source_id)",
            "CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_user_date ON knowledge_chunks(user_id, record_date DESC)",
            "CREATE INDEX IF NOT EXISTS idx_chunk_embeddings_user_provider ON chunk_embeddings(user_id, provider, model)",
            "CREATE INDEX IF NOT EXISTS idx_user_memories_user_active ON user_memories(user_id, is_active, importance DESC)",
        ]
        for sql in indexes:
            c.execute(sql)
