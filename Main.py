"""VitalStride AI — Flask REST API Server.

Features:
- Auth with password hashing & signed HMAC bearer tokens
- Multi-step Profile CRUD + inline PDF/Image upload processing
- Document Library (InBody/BMI & Medical Lab PDFs/Images) with Vision LLM + fallback extraction
- Longitudinal Health History, Weekly Deltas, Biomarker Trends & Manual Check-ins
- Hybrid Personal Health RAG (Dense Vectors + BM25 + RRF + Temporal & Agent Reranking)
- 3-Tier Persistent Memory (Window + Rolling Summary + Cross-Session Episodic Memories)
- 4 RAG-Grounded Specialized Coaching Agents & Versioned Plan Updates
"""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from functools import wraps
from typing import Any, Optional

from flask import Flask, jsonify, request
from flask_cors import CORS
from werkzeug.security import check_password_hash, generate_password_hash

from Utils.Agents import FitnessTrainer, HealthAdvisor, HealthSummary, Nutritionist
from Utils.ChatAgent import VALID_AGENTS, enhanced_chat_manager
from Utils.config import settings
from Utils.database import db_session, init_db
from Utils.document_processor import (
    delete_document,
    get_document_detail,
    get_user_documents,
    ingest_uploaded_document,
    reprocess_document,
    update_document_data,
)
from Utils.health_analytics import (
    add_manual_metric_entry,
    calculate_energy_targets,
    compute_longitudinal_summary,
    delete_manual_metric_entry,
    get_full_user_profile,
    record_form_baseline_metric,
)
from Utils.llm_service import create_auth_token, llm_service, verify_auth_token
from Utils.MemoryManager import memory_manager
from Utils.rag_engine import rag_engine

# --- Flask Initialization ---
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = settings.MAX_UPLOAD_MB * 1024 * 1024
CORS(
    app,
    origins=settings.CORS_ORIGINS,
    methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
    supports_credentials=True,
)


# --- Helpers & Auth ---

def map_stress_level(level: Any) -> str:
    if isinstance(level, str):
        return level
    return {
        1: "very low", 2: "low", 3: "mild", 4: "moderate", 5: "moderate",
        6: "moderate", 7: "high", 8: "high", 9: "very high", 10: "extreme",
    }.get(level, "moderate")


def handle_errors(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        try:
            return f(*args, **kwargs)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except FileNotFoundError as exc:
            return jsonify({"error": str(exc)}), 404
        except Exception as exc:
            print(f"❌ Error in {f.__name__}: {exc}")
            return jsonify({"error": "Internal server error"}), 500
    return wrapper


def _extract_bearer_token() -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:].strip()
    return None


def _authorize_user(target_user_id: int) -> Optional[tuple[Any, int]]:
    """Verify signed bearer token matches target_user_id when AUTH_REQUIRED is enabled."""
    token = _extract_bearer_token()
    if token:
        payload = verify_auth_token(token)
        if not payload:
            return jsonify({"error": "Invalid or expired session token. Please log in again."}), 401
        if int(payload["uid"]) != int(target_user_id):
            return jsonify({"error": "Access denied for this user resource."}), 403
        return None
    if settings.AUTH_REQUIRED:
        return jsonify({"error": "Authentication required. Please log in."}), 401
    return None


@app.errorhandler(413)
def file_too_large(_err):
    return jsonify({"error": f"Uploaded file exceeds the {settings.MAX_UPLOAD_MB} MB limit."}), 413


# --- User & Profile DB Operations ---

def save_user(first_name, last_name, age, gender, phone_number, national_code, password) -> Optional[int]:
    try:
        with db_session() as conn:
            c = conn.cursor()
            hashed_password = generate_password_hash(password)
            c.execute(
                """INSERT INTO users
                   (first_name, last_name, age, gender, phone_number, national_code, password)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (first_name.strip(), last_name.strip(), int(age), gender, phone_number.strip(), national_code.strip(), hashed_password),
            )
            return c.lastrowid
    except sqlite3.IntegrityError:
        return None


def authenticate_user(phone_number: str, national_code: str, password: str) -> Optional[dict[str, Any]]:
    with db_session() as conn:
        c = conn.cursor()
        c.execute(
            "SELECT id, first_name, last_name, password FROM users WHERE phone_number = ? AND national_code = ?",
            (phone_number.strip(), national_code.strip()),
        )
        row = c.fetchone()
        if row and check_password_hash(row["password"], password):
            return {"id": row["id"], "first_name": row["first_name"], "last_name": row["last_name"]}
        return None


def check_profile_exists(user_id: int) -> bool:
    with db_session() as conn:
        c = conn.cursor()
        c.execute("SELECT id FROM profiles WHERE user_id = ?", (user_id,))
        return c.fetchone() is not None


def _safe_num(val: Any, cast=float, default=None):
    if val is None or val == "":
        return default
    try:
        return cast(val)
    except (TypeError, ValueError):
        return default


def save_profile_record(user_id: int, profile_data: dict[str, Any]) -> None:
    height = profile_data.get("height")
    weight = profile_data.get("weight")
    bmi = profile_data.get("bmi")
    if not bmi and height and weight:
        h_val = _safe_num(height)
        w_val = _safe_num(weight)
        if h_val and w_val and h_val > 50:
            bmi = f"{w_val / ((h_val / 100.0) ** 2):.1f}"

    equipment = profile_data.get("availableEquipment", [])
    if isinstance(equipment, str):
        try:
            equipment = json.loads(equipment)
        except json.JSONDecodeError:
            equipment = [e.strip() for e in equipment.split(",") if e.strip()]

    columns = [
        "user_id", "height", "weight", "age", "primary_goal", "specific_goals", "fitness_level",
        "activity_level", "workout_preference", "workout_days", "workout_duration",
        "available_equipment", "previous_injuries", "current_injuries", "dietary_preferences",
        "allergies", "food_restrictions", "meals_per_day", "cooking_skill", "budget",
        "sleep_hours", "sleep_quality", "stress_level", "water_intake", "smoking_status",
        "alcohol_consumption", "medications_supplements", "chronic_conditions", "bmi",
        "target_race_date", "target_distance", "updated_at",
    ]
    values = (
        user_id,
        str(height or ""),
        str(weight or ""),
        _safe_num(profile_data.get("age"), int),
        profile_data.get("primaryGoal"),
        profile_data.get("specificGoals"),
        profile_data.get("fitnessLevel"),
        profile_data.get("activityLevel"),
        profile_data.get("workoutPreference"),
        _safe_num(profile_data.get("workoutDays"), int, 3),
        profile_data.get("workoutDuration"),
        json.dumps(equipment if isinstance(equipment, list) else []),
        profile_data.get("previousInjuries"),
        profile_data.get("currentInjuries"),
        profile_data.get("dietaryPreferences"),
        profile_data.get("allergies"),
        profile_data.get("foodRestrictions"),
        _safe_num(profile_data.get("mealsPerDay"), int, 3),
        profile_data.get("cookingSkill"),
        profile_data.get("budget"),
        _safe_num(profile_data.get("sleepHours"), float, 7.0),
        profile_data.get("sleepQuality"),
        _safe_num(profile_data.get("stressLevel"), int, 5),
        _safe_num(profile_data.get("waterIntake"), float, 2.0),
        profile_data.get("smokingStatus"),
        profile_data.get("alcoholConsumption"),
        profile_data.get("medicationsSupplements"),
        profile_data.get("chronicConditions"),
        str(bmi or ""),
        (profile_data.get("targetRaceDate") or "").strip() or None,
        (profile_data.get("targetDistance") or "").strip() or None,
        datetime.now().isoformat(timespec="seconds"),
    )

    update_clause = ", ".join(f"{col} = excluded.{col}" for col in columns[1:])
    sql = (
        f"INSERT INTO profiles ({', '.join(columns)}) VALUES ({', '.join(['?'] * len(columns))}) "
        f"ON CONFLICT(user_id) DO UPDATE SET {update_clause}"
    )
    with db_session() as conn:
        conn.execute(sql, values)


def get_profile_for_agent(user_id: int) -> Optional[dict[str, Any]]:
    data = get_full_user_profile(user_id)
    if not data or not data.get("height"):
        return None
    long_data = compute_longitudinal_summary(user_id)
    energy = calculate_energy_targets(data, long_data.get("latest_metrics"))

    return {
        "name": data.get("first_name"),
        "gender": data.get("gender"),
        "height": data.get("height"),
        "weight": data.get("weight"),
        "age": data.get("age") or data.get("user_age"),
        "bmi": data.get("bmi"),
        "goals": data.get("primary_goal"),
        "specific_goals": data.get("specific_goals"),
        "target_race_date": data.get("target_race_date") or "N/A",
        "target_distance": data.get("target_distance") or "N/A",
        "duration": 4,
        "fitness_level": data.get("fitness_level"),
        "workout_preference": data.get("workout_preference"),
        "equipment": data.get("equipment_list") or ["none"],
        "workout_days": data.get("workout_days"),
        "workout_time": data.get("workout_duration"),
        "previous_injuries": data.get("previous_injuries") or "none",
        "restrictions": data.get("current_injuries") or "none",
        "diet_preferences": data.get("dietary_preferences"),
        "food_restrictions": data.get("food_restrictions") or "none",
        "allergies": data.get("allergies") or "none",
        "meals_per_day": data.get("meals_per_day") or 3,
        "cooking_skill": data.get("cooking_skill"),
        "budget": data.get("budget"),
        "caloric_target": energy.get("caloric_target", 2000),
        "protein_g": energy.get("protein_g", 120),
        "carbs_g": energy.get("carbs_g", 220),
        "fat_g": energy.get("fat_g", 65),
        "lifestyle": data.get("activity_level"),
        "sleep_quality": f"{data.get('sleep_hours')} hours, quality: {data.get('sleep_quality')}",
        "water_intake_liters": data.get("water_intake"),
        "stress_level": map_stress_level(data.get("stress_level")),
        "habits": f"Smoking: {data.get('smoking_status')}, Alcohol: {data.get('alcohol_consumption')}",
        "medications_supplements": data.get("medications_supplements") or "none",
        "chronic_conditions": data.get("chronic_conditions") or "none",
    }


def save_agent_plan(user_id: int, agent_type: str, recommendation: str, sources: list[dict[str, Any]]) -> int:
    today = datetime.now().strftime("%Y-%m-%d")
    with db_session() as conn:
        c = conn.cursor()
        c.execute(
            """INSERT INTO agent_history (user_id, agent_type, recommendation, sources_json, profile_snapshot_date)
               VALUES (?, ?, ?, ?, ?)""",
            (user_id, agent_type, recommendation, json.dumps(sources, ensure_ascii=False), today),
        )
        plan_id = c.lastrowid
        # Supersede old updated_plans so regenerated plan becomes the clean active baseline
        c.execute(
            "UPDATE updated_plans SET is_current = FALSE WHERE user_id = ? AND agent_type = ?",
            (user_id, agent_type),
        )
    try:
        rag_engine.index_agent_plan(user_id, agent_type, recommendation, str(plan_id), False, 1)
    except Exception as exc:
        print(f"⚠️ Could not index {agent_type} plan in RAG: {exc}")
    return plan_id


def generate_plans_parallel(user_data: dict[str, Any], user_id: int) -> dict[str, Any]:
    agents = {
        "HealthSummary": HealthSummary(user_data, user_id=user_id),
        "FitnessTrainer": FitnessTrainer(user_data, user_id=user_id),
        "Nutritionist": Nutritionist(user_data, user_id=user_id),
        "HealthAdvisor": HealthAdvisor(user_data, user_id=user_id),
    }
    results: dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(agent.generate): name for name, agent in agents.items()}
        for future in as_completed(futures):
            agent_name = futures[future]
            try:
                res = future.result()
                if res.get("success") and res.get("content"):
                    save_agent_plan(user_id, agent_name, res["content"], res.get("sources") or [])
                    results[agent_name] = {
                        "content": res["content"],
                        "is_updated": False,
                        "version": 1,
                        "sources": res.get("sources") or [],
                        "has_plan": True,
                        "error": None,
                    }
                else:
                    results[agent_name] = {
                        "content": "",
                        "is_updated": False,
                        "version": 0,
                        "sources": res.get("sources") or [],
                        "has_plan": False,
                        "error": res.get("error") or f"Failed to generate {agent_name} plan.",
                    }
            except Exception as exc:
                print(f"❌ {agent_name} exception: {exc}")
                results[agent_name] = {
                    "content": "",
                    "is_updated": False,
                    "version": 0,
                    "sources": [],
                    "has_plan": False,
                    "error": str(exc),
                }
    return results


# --- Health & System Endpoints ---

@app.route("/api/health", methods=["GET"])
def health_check():
    return jsonify({
        "status": "healthy",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "llm_configured": llm_service.is_configured(),
        "timestamp": datetime.now().isoformat(),
    }), 200


@app.route("/api/system-status", methods=["GET"])
def get_system_status():
    tables_to_check = [
        "users", "profiles", "health_documents", "body_metrics_history", "lab_results_history",
        "knowledge_chunks", "chunk_embeddings", "user_memories",
        "conversation_sessions", "conversations", "memory_summaries", "updated_plans",
    ]
    table_status = {}
    with db_session() as conn:
        c = conn.cursor()
        for table in tables_to_check:
            c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,))
            exists = c.fetchone() is not None
            count = c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] if exists else 0
            table_status[table] = {"exists": exists, "records": count}
        active_sessions = c.execute(
            "SELECT COUNT(*) FROM conversation_sessions WHERE status = 'active'"
        ).fetchone()[0]

    emb_provider = rag_engine.get_embedding_provider()
    return jsonify({
        "status": "healthy",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "llm_configured": llm_service.is_configured(),
        "llm_model": settings.LLM_MODEL,
        "vision_model": settings.VISION_LLM_MODEL,
        "embedding_provider": emb_provider.name,
        "embedding_model": emb_provider.model,
        "enhanced_memory_system": True,
        "rag_enabled": True,
        "auth_required": settings.AUTH_REQUIRED,
        "database_tables": table_status,
        "active_sessions": active_sessions,
        "timestamp": datetime.now().isoformat(),
    }), 200


# --- Auth Endpoints ---

@app.route("/api/signup", methods=["POST"])
@handle_errors
def signup():
    data = request.get_json() or {}
    required = ["firstName", "lastName", "age", "gender", "phoneNumber", "nationalCode", "password"]
    if not all(str(data.get(field, "")).strip() for field in required):
        return jsonify({"error": "Please fill in all required fields."}), 400

    if len(str(data["password"])) < 6:
        return jsonify({"error": "Password must be at least 6 characters."}), 400

    age_val = _safe_num(data["age"], int)
    if not age_val or age_val < 13 or age_val > 110:
        return jsonify({"error": "Please enter a valid age (13–110)."}), 400

    user_id = save_user(
        data["firstName"], data["lastName"], age_val, data["gender"],
        data["phoneNumber"], data["nationalCode"], data["password"],
    )
    if not user_id:
        return jsonify({"error": "Phone number or national code already exists."}), 409

    token = create_auth_token(user_id, data["firstName"].strip())
    return jsonify({
        "message": "Account created successfully!",
        "user_id": user_id,
        "first_name": data["firstName"].strip(),
        "has_profile": False,
        "token": token,
    }), 201


@app.route("/api/login", methods=["POST"])
@handle_errors
def login():
    data = request.get_json() or {}
    if not all(k in data and str(data[k]).strip() for k in ("phoneNumber", "nationalCode", "password")):
        return jsonify({"error": "Missing required credentials."}), 400

    user = authenticate_user(data["phoneNumber"], data["nationalCode"], data["password"])
    if not user:
        return jsonify({"error": "Invalid phone number, national code, or password."}), 401

    has_profile = check_profile_exists(user["id"])
    token = create_auth_token(user["id"], user["first_name"])
    return jsonify({
        "message": f"Welcome back, {user['first_name']}!",
        "user_id": user["id"],
        "first_name": user["first_name"],
        "last_name": user["last_name"],
        "has_profile": has_profile,
        "token": token,
    }), 200


@app.route("/api/me", methods=["GET"])
def get_me():
    token = _extract_bearer_token()
    payload = verify_auth_token(token or "")
    if not payload:
        return jsonify({"error": "Invalid or missing session token."}), 401
    uid = int(payload["uid"])
    with db_session() as conn:
        row = conn.execute("SELECT id, first_name, last_name FROM users WHERE id = ?", (uid,)).fetchone()
    if not row:
        return jsonify({"error": "User not found."}), 404
    return jsonify({
        "user_id": row["id"],
        "first_name": row["first_name"],
        "last_name": row["last_name"],
        "has_profile": check_profile_exists(uid),
    }), 200


# --- Profile Endpoints ---

@app.route("/api/profile/<int:user_id>", methods=["GET"])
@handle_errors
def get_profile_api(user_id: int):
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err

    profile = get_full_user_profile(user_id)
    if not profile:
        return jsonify({"error": "User not found."}), 404
    return jsonify({
        "user_id": user_id,
        "has_profile": bool(profile.get("height")),
        "profile": {
            "height": profile.get("height") or "",
            "weight": profile.get("weight") or "",
            "age": str(profile.get("age") or profile.get("user_age") or ""),
            "primaryGoal": profile.get("primary_goal") or "",
            "specificGoals": profile.get("specific_goals") or "",
            "targetRaceDate": profile.get("target_race_date") or "",
            "targetDistance": profile.get("target_distance") or "",
            "fitnessLevel": profile.get("fitness_level") or "beginner",
            "activityLevel": profile.get("activity_level") or "moderately_active",
            "workoutPreference": profile.get("workout_preference") or "mixed",
            "workoutDays": profile.get("workout_days") or 3,
            "workoutDuration": profile.get("workout_duration") or "30-45",
            "availableEquipment": profile.get("equipment_list") or [],
            "previousInjuries": profile.get("previous_injuries") or "",
            "currentInjuries": profile.get("current_injuries") or "",
            "dietaryPreferences": profile.get("dietary_preferences") or "balanced",
            "allergies": profile.get("allergies") or "",
            "foodRestrictions": profile.get("food_restrictions") or "",
            "mealsPerDay": profile.get("meals_per_day") or 3,
            "cookingSkill": profile.get("cooking_skill") or "intermediate",
            "budget": profile.get("budget") or "moderate",
            "sleepHours": profile.get("sleep_hours") if profile.get("sleep_hours") is not None else 7,
            "sleepQuality": profile.get("sleep_quality") or "good",
            "stressLevel": profile.get("stress_level") if profile.get("stress_level") is not None else 5,
            "waterIntake": profile.get("water_intake") if profile.get("water_intake") is not None else 2,
            "smokingStatus": profile.get("smoking_status") or "never",
            "alcoholConsumption": profile.get("alcohol_consumption") or "never",
            "medicationsSupplements": profile.get("medications_supplements") or "",
            "chronicConditions": profile.get("chronic_conditions") or "",
            "bmi": profile.get("bmi") or "",
        },
    }), 200


@app.route("/api/profile", methods=["POST"])
@handle_errors
def save_profile_api():
    """Save profile form AND ingest any uploaded InBody/medical PDF/image into Knowledge Base + RAG."""
    if request.is_json:
        profile_data = request.get_json() or {}
        user_id_raw = profile_data.get("user_id") or profile_data.get("userId")
    else:
        profile_data = {key: request.form[key] for key in request.form}
        user_id_raw = profile_data.get("user_id") or profile_data.get("userId")

    user_id = _safe_num(user_id_raw, int)
    if not user_id:
        return jsonify({"error": "Missing or invalid user_id."}), 400

    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err

    save_profile_record(user_id, profile_data)
    record_form_baseline_metric(user_id, profile_data)

    # Process uploaded InBody & Medical Report files (previously ignored!)
    ingested_docs = []
    upload_warnings = []
    report_date = profile_data.get("reportDate") or datetime.now().strftime("%Y-%m-%d")

    for field_name, doc_type in (("inbodyFile", "inbody"), ("medicalReports", "medical_lab")):
        file_obj = request.files.get(field_name)
        if file_obj and file_obj.filename:
            try:
                doc = ingest_uploaded_document(
                    user_id=user_id,
                    file_obj=file_obj,
                    doc_type=doc_type,
                    report_date=report_date,
                    user_notes=f"Uploaded with profile form ({field_name})",
                )
                chunks_added = rag_engine.index_health_document(user_id, doc["id"])
                doc["chunk_count"] = chunks_added
                ingested_docs.append({
                    "id": doc["id"],
                    "doc_type": doc["doc_type"],
                    "filename": doc["original_filename"],
                    "extraction_status": doc["extraction_status"],
                    "extraction_method": doc["extraction_method"],
                    "summary": doc["extracted_summary"],
                    "warnings": doc["warnings"],
                    "chunk_count": chunks_added,
                })
                if doc["warnings"]:
                    upload_warnings.extend(doc["warnings"])
            except Exception as exc:
                upload_warnings.append(f"Could not process {file_obj.filename}: {exc}")

    # Index updated profile & longitudinal trends into Hybrid RAG KB
    profile_chunks = rag_engine.index_user_profile(user_id)
    trend_chunks = rag_engine.index_longitudinal_trends(user_id)

    return jsonify({
        "message": "Profile saved and Knowledge Base updated successfully!",
        "user_id": user_id,
        "profile_chunks_indexed": profile_chunks,
        "trend_chunks_indexed": trend_chunks,
        "ingested_documents": ingested_docs,
        "warnings": upload_warnings,
    }), 200


# --- Health Documents & Knowledge Base Endpoints ---

@app.route("/api/documents/upload", methods=["POST"])
@handle_errors
def upload_health_document():
    """Upload weekly InBody/BMI or medical lab PDF/image, extract data, and index into RAG."""
    user_id = _safe_num(request.form.get("user_id") or request.form.get("userId"), int)
    if not user_id:
        return jsonify({"error": "Missing user_id."}), 400
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err

    file_obj = request.files.get("file")
    if not file_obj or not file_obj.filename:
        return jsonify({"error": "Please select a PDF or image file to upload."}), 400

    doc_type = (request.form.get("docType") or request.form.get("doc_type") or "inbody").strip()
    report_date = (request.form.get("reportDate") or request.form.get("report_date") or "").strip() or None
    week_label = (request.form.get("weekLabel") or request.form.get("week_label") or "").strip() or None
    user_notes = (request.form.get("notes") or request.form.get("user_notes") or "").strip() or None

    doc = ingest_uploaded_document(
        user_id=user_id,
        file_obj=file_obj,
        doc_type=doc_type,
        report_date=report_date,
        week_label=week_label,
        user_notes=user_notes,
    )
    chunks_added = rag_engine.index_health_document(user_id, doc["id"])
    trend_chunks = rag_engine.index_longitudinal_trends(user_id)
    doc["chunk_count"] = chunks_added

    return jsonify({
        "message": "Document processed and added to your Knowledge Base!",
        "document": doc,
        "chunks_indexed": chunks_added,
        "trend_chunks_indexed": trend_chunks,
    }), 201


@app.route("/api/documents/<int:user_id>", methods=["GET"])
@handle_errors
def list_documents(user_id: int):
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err
    return jsonify({"documents": get_user_documents(user_id)}), 200


@app.route("/api/documents/<int:user_id>/<int:doc_id>", methods=["GET"])
@handle_errors
def get_document(user_id: int, doc_id: int):
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err
    doc = get_document_detail(user_id, doc_id)
    if not doc:
        return jsonify({"error": "Document not found."}), 404
    return jsonify({"document": doc}), 200


@app.route("/api/documents/<int:user_id>/<int:doc_id>", methods=["PUT"])
@handle_errors
def edit_document(user_id: int, doc_id: int):
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err
    payload = request.get_json() or {}
    updated = update_document_data(user_id, doc_id, payload)
    if not updated:
        return jsonify({"error": "Document not found."}), 404
    chunks_added = rag_engine.index_health_document(user_id, doc_id)
    rag_engine.index_longitudinal_trends(user_id)
    updated["chunk_count"] = chunks_added
    return jsonify({
        "message": "Document verified and Knowledge Base re-indexed!",
        "document": updated,
    }), 200


@app.route("/api/documents/<int:user_id>/<int:doc_id>/reprocess", methods=["POST"])
@handle_errors
def reprocess_doc(user_id: int, doc_id: int):
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err
    doc = reprocess_document(user_id, doc_id)
    if not doc:
        return jsonify({"error": "Document not found."}), 404
    chunks_added = rag_engine.index_health_document(user_id, doc_id)
    rag_engine.index_longitudinal_trends(user_id)
    doc["chunk_count"] = chunks_added
    return jsonify({
        "message": "Document re-extracted and re-indexed!",
        "document": doc,
    }), 200


@app.route("/api/documents/<int:user_id>/<int:doc_id>", methods=["DELETE"])
@handle_errors
def remove_document(user_id: int, doc_id: int):
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err
    deleted = delete_document(user_id, doc_id)
    if not deleted:
        return jsonify({"error": "Document not found."}), 404
    rag_engine.delete_document_chunks(user_id, doc_id)
    rag_engine.index_longitudinal_trends(user_id)
    return jsonify({"message": "Document and indexed chunks deleted."}), 200


# --- Longitudinal Health History & Manual Check-ins ---

@app.route("/api/health-history/<int:user_id>", methods=["GET"])
@handle_errors
def health_history_api(user_id: int):
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err
    summary = compute_longitudinal_summary(user_id)
    return jsonify(summary), 200


@app.route("/api/metrics/<int:user_id>", methods=["POST"])
@handle_errors
def add_manual_metric(user_id: int):
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err
    payload = request.get_json() or {}
    entry = add_manual_metric_entry(user_id, payload)
    rag_engine.index_longitudinal_trends(user_id)
    return jsonify({"message": "Weekly check-in saved!", "metric": entry}), 201


@app.route("/api/metrics/<int:user_id>/<int:metric_id>", methods=["DELETE"])
@handle_errors
def delete_manual_metric(user_id: int, metric_id: int):
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err
    ok = delete_manual_metric_entry(user_id, metric_id)
    if not ok:
        return jsonify({"error": "Manual metric entry not found (document-linked entries are managed via Documents)."}), 404
    rag_engine.index_longitudinal_trends(user_id)
    return jsonify({"message": "Check-in removed."}), 200


# --- Hybrid RAG Knowledge Base Explorer Endpoints ---

@app.route("/api/rag/search", methods=["POST"])
@handle_errors
def rag_search_api():
    data = request.get_json() or {}
    user_id = _safe_num(data.get("userId") or data.get("user_id"), int)
    query = (data.get("query") or "").strip()
    if not user_id or not query:
        return jsonify({"error": "userId and query are required."}), 400
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err

    top_k = max(1, min(15, _safe_num(data.get("topK"), int, 6)))
    agent_type = data.get("agentType") if data.get("agentType") in VALID_AGENTS else None
    source_types = data.get("sourceTypes") if isinstance(data.get("sourceTypes"), list) else None

    result = rag_engine.retrieve(
        user_id=user_id,
        query=query,
        top_k=top_k,
        agent_type=agent_type,
        source_types=source_types,
    )
    return jsonify(result), 200


@app.route("/api/rag/status/<int:user_id>", methods=["GET"])
@handle_errors
def rag_status_api(user_id: int):
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err
    return jsonify(rag_engine.get_status(user_id)), 200


@app.route("/api/rag/reindex", methods=["POST"])
@handle_errors
def rag_reindex_api():
    data = request.get_json() or {}
    user_id = _safe_num(data.get("userId") or data.get("user_id"), int)
    if not user_id:
        return jsonify({"error": "userId is required."}), 400
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err
    totals = rag_engine.reindex_user_knowledge_base(user_id)
    return jsonify({"message": "Knowledge Base re-indexed successfully!", "totals": totals}), 200


# --- Long-Term Episodic Memory Endpoints ---

@app.route("/api/memories/<int:user_id>", methods=["GET"])
@handle_errors
def list_memories(user_id: int):
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err
    return jsonify({"memories": memory_manager.get_user_memories(user_id)}), 200


@app.route("/api/memories/<int:user_id>", methods=["POST"])
@handle_errors
def create_memory(user_id: int):
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err
    data = request.get_json() or {}
    content = (data.get("content") or "").strip()
    if not content:
        return jsonify({"error": "Memory content is required."}), 400
    mem = memory_manager.add_memory(
        user_id=user_id,
        content=content,
        memory_type=data.get("memoryType") or "preference",
        agent_type=data.get("agentType") or "all",
        importance=_safe_num(data.get("importance"), int, 4),
    )
    if not mem:
        return jsonify({"message": "This memory is already saved."}), 200
    return jsonify({"message": "Memory saved and indexed!", "memory": mem}), 201


@app.route("/api/memories/<int:user_id>/<int:memory_id>", methods=["DELETE"])
@handle_errors
def remove_memory(user_id: int, memory_id: int):
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err
    ok = memory_manager.delete_memory(user_id, memory_id)
    if not ok:
        return jsonify({"error": "Memory not found."}), 404
    return jsonify({"message": "Memory deleted."}), 200


# --- Coaching Agents & Plans Endpoints ---

@app.route("/api/generate-plan", methods=["POST"])
@handle_errors
def generate_plan_api():
    data = request.get_json() or {}
    user_id = _safe_num(data.get("userId") or data.get("user_id"), int)
    if not user_id:
        return jsonify({"error": "userId is required."}), 400
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err

    if not llm_service.is_configured():
        return jsonify({
            "error": "No LLM API key configured. Add OPENROUTER_API_KEY (or OPENAI_API_KEY) to apikey.env and restart the server."
        }), 503

    user_profile = get_profile_for_agent(user_id)
    if not user_profile:
        return jsonify({"error": "Profile not found. Please complete your profile first."}), 404

    # Ensure profile & longitudinal trends are indexed before agent RAG queries
    rag_engine.index_user_profile(user_id)
    rag_engine.index_longitudinal_trends(user_id)

    plans = generate_plans_parallel(user_profile, user_id)
    any_success = any(p.get("has_plan") for p in plans.values())
    status_code = 200 if any_success else 502
    return jsonify({"plans": plans, "any_success": any_success}), status_code


@app.route("/api/get-history", methods=["POST"])
@handle_errors
def get_history_api():
    data = request.get_json() or {}
    user_id = _safe_num(data.get("userId") or data.get("user_id"), int)
    if not user_id:
        return jsonify({"error": "userId is required."}), 400
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err

    with db_session() as conn:
        rows = conn.execute(
            """SELECT agent_type, recommendation FROM agent_history
               WHERE id IN (SELECT MAX(id) FROM agent_history WHERE user_id = ? GROUP BY agent_type)""",
            (user_id,),
        ).fetchall()
    return jsonify({r["agent_type"]: r["recommendation"] for r in rows}), 200


@app.route("/api/get-current-plans", methods=["POST"])
@handle_errors
def get_enhanced_current_plans():
    data = request.get_json() or {}
    user_id = _safe_num(data.get("userId") or data.get("user_id"), int)
    if not user_id:
        return jsonify({"error": "userId is required."}), 400
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err

    current_plans = {}
    has_any_plan = False
    for agent_type in ("HealthSummary", "FitnessTrainer", "Nutritionist", "HealthAdvisor"):
        plan_ctx = enhanced_chat_manager.get_current_plan_context(user_id, agent_type)
        analytics = memory_manager.get_session_analytics(user_id, agent_type)
        if plan_ctx["has_plan"]:
            has_any_plan = True
        current_plans[agent_type] = {
            "has_plan": plan_ctx["has_plan"],
            "content": plan_ctx["current_plan"] or "",
            "is_updated": plan_ctx["is_updated"],
            "modifications": plan_ctx["last_modification"],
            "version": plan_ctx["version"],
            "last_updated": plan_ctx["last_updated"],
            "sources": plan_ctx["sources"],
            "conversation_count": analytics["total_messages"],
            "enhanced_memory": True,
            "rag_enabled": True,
        }
    return jsonify({"has_any_plan": has_any_plan, "plans": current_plans}), 200


@app.route("/api/plan-updates-history", methods=["POST"])
@handle_errors
def get_plan_updates_history():
    data = request.get_json() or {}
    user_id = _safe_num(data.get("userId") or data.get("user_id"), int)
    agent_type = data.get("agentType")
    if not user_id or agent_type not in VALID_AGENTS:
        return jsonify({"error": "Valid userId and agentType are required."}), 400
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err

    with db_session() as conn:
        rows = conn.execute(
            """SELECT version_number, modification_summary, created_at, updated_plan, is_current
               FROM updated_plans
               WHERE user_id = ? AND agent_type = ?
               ORDER BY version_number DESC, created_at DESC
               LIMIT 15""",
            (user_id, agent_type),
        ).fetchall()

    updates = [
        {
            "version": r["version_number"],
            "summary": r["modification_summary"],
            "timestamp": r["created_at"],
            "is_current": bool(r["is_current"]),
            "preview": (r["updated_plan"][:240] + "...") if len(r["updated_plan"]) > 240 else r["updated_plan"],
        }
        for r in rows
    ]
    return jsonify({"updates": updates}), 200


@app.route("/api/reset-to-original", methods=["POST"])
@handle_errors
def reset_to_original_plan():
    data = request.get_json() or {}
    user_id = _safe_num(data.get("userId") or data.get("user_id"), int)
    agent_type = data.get("agentType")
    if not user_id or agent_type not in VALID_AGENTS:
        return jsonify({"error": "Valid userId and agentType are required."}), 400
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err

    with db_session() as conn:
        c = conn.cursor()
        c.execute("DELETE FROM updated_plans WHERE user_id = ? AND agent_type = ?", (user_id, agent_type))
        c.execute("DELETE FROM conversations WHERE user_id = ? AND agent_type = ?", (user_id, agent_type))
        c.execute("DELETE FROM memory_summaries WHERE user_id = ? AND agent_type = ?", (user_id, agent_type))
        c.execute(
            "UPDATE conversation_sessions SET status = 'cleared', message_count = 0 WHERE user_id = ? AND agent_type = ?",
            (user_id, agent_type),
        )
        orig = c.execute(
            "SELECT id, recommendation FROM agent_history WHERE user_id = ? AND agent_type = ? ORDER BY created_at DESC LIMIT 1",
            (user_id, agent_type),
        ).fetchone()

    rag_engine.delete_source_chunks(user_id, "conversation_summary", f"summary:{agent_type}")
    if orig and orig["recommendation"]:
        rag_engine.index_agent_plan(user_id, agent_type, orig["recommendation"], str(orig["id"]), False, 1)
    else:
        rag_engine.delete_source_chunks(user_id, "plan", f"plan:{agent_type}")

    return jsonify({"message": "Plan reset to original version successfully."}), 200


# --- Conversational Chat Endpoints ---

@app.route("/api/chat", methods=["POST"])
@handle_errors
def enhanced_chat_endpoint():
    data = request.get_json() or {}
    user_id = _safe_num(data.get("userId") or data.get("user_id"), int)
    agent_type = data.get("agentType")
    message = (data.get("message") or "").strip()
    thread_id = str(data.get("threadId") or "")

    if not user_id or agent_type not in VALID_AGENTS or not message:
        return jsonify({"error": "Valid userId, agentType, and message are required."}), 400
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err
    if len(message) > 3000:
        return jsonify({"error": "Message must be between 1 and 3000 characters."}), 400

    start = datetime.now()
    result = enhanced_chat_manager.generate_response(user_id, agent_type, message, thread_id)
    elapsed_ms = round((datetime.now() - start).total_seconds() * 1000)

    if result.get("success"):
        return jsonify({
            "success": True,
            "response": result["response"],
            "contains_plan_update": result.get("contains_plan_update", False),
            "plan_version": result.get("plan_version"),
            "sources": result.get("sources") or [],
            "extracted_memories": result.get("extracted_memories") or [],
            "conversation_context": result.get("conversation_context") or {},
            "processing_time_ms": elapsed_ms,
            "enhanced_memory": True,
            "rag_enabled": True,
        }), 200

    return jsonify({"success": False, "error": result.get("error", "Chat generation failed.")}), 503


@app.route("/api/chat-history", methods=["POST"])
@handle_errors
def get_chat_history_endpoint():
    data = request.get_json() or {}
    user_id = _safe_num(data.get("userId") or data.get("user_id"), int)
    agent_type = data.get("agentType")
    limit = _safe_num(data.get("limit"), int, 30)
    if not user_id or agent_type not in VALID_AGENTS:
        return jsonify({"error": "Valid userId and agentType are required."}), 400
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err

    history = enhanced_chat_manager.get_conversation_history(user_id, agent_type, limit)
    return jsonify({"success": True, "history": history, "enhanced_memory": True}), 200


@app.route("/api/clear-chat", methods=["POST"])
@handle_errors
def clear_chat_endpoint():
    data = request.get_json() or {}
    user_id = _safe_num(data.get("userId") or data.get("user_id"), int)
    agent_type = data.get("agentType")
    if not user_id or agent_type not in VALID_AGENTS:
        return jsonify({"error": "Valid userId and agentType are required."}), 400
    auth_err = _authorize_user(user_id)
    if auth_err:
        return auth_err

    success = enhanced_chat_manager.clear_conversation(user_id, agent_type)
    return jsonify({"success": success, "message": "Chat cleared and plan reset to original."}), 200


def bootstrap_app() -> None:
    settings.ensure_directories()
    init_db()


# Initialize schema whenever the module is imported or launched
bootstrap_app()

if __name__ == "__main__":
    print(f"🚀 Starting {settings.APP_NAME} v{settings.APP_VERSION}")
    print(f"📡 Listening on http://{settings.HOST}:{settings.PORT}")
    print(f"🧠 LLM Configured: {llm_service.is_configured()} ({settings.LLM_MODEL})")
    emb = rag_engine.get_embedding_provider()
    print(f"📚 Hybrid RAG Engine Ready: {emb.name} ({emb.model}) + BM25Okapi + RRF")
    app.run(debug=settings.FLASK_DEBUG, port=settings.PORT, host=settings.HOST)
