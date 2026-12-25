"""Enhanced RAG + 3-Tier Memory Chat Manager for VitalStride AI."""

import json
from typing import Any, Optional

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from Utils.database import db_session
from Utils.health_analytics import compute_longitudinal_summary, get_full_user_profile
from Utils.llm_service import LLMNotConfiguredError, llm_service
from Utils.MemoryManager import memory_manager
from Utils.rag_engine import rag_engine

VALID_AGENTS = {"HealthSummary", "FitnessTrainer", "Nutritionist", "HealthAdvisor"}

AGENT_PERSONALITIES: dict[str, dict[str, str]] = {
    "HealthSummary": {
        "role": "Professional Health Data Analyst",
        "personality": "analytical, clear, encouraging, data-focused",
        "expertise": "body-composition analysis, lab biomarker interpretation, longitudinal progress trends",
    },
    "FitnessTrainer": {
        "role": "Expert Personal Trainer & Endurance Coach",
        "personality": "motivating, safety-conscious, practical",
        "expertise": "workout design, marathon/running progression, exercise form, injury prevention",
    },
    "Nutritionist": {
        "role": "Certified Sports Nutritionist",
        "personality": "caring, practical, evidence-based",
        "expertise": "meal planning, macro calibration, allergy-safe substitutions, biomarker-informed nutrition",
    },
    "HealthAdvisor": {
        "role": "Holistic Health & Recovery Coach",
        "personality": "compassionate, grounded, holistic",
        "expertise": "sleep optimization, stress reduction, habit building, preventive wellness",
    },
}


class EnhancedChatManager:
    """Conversational coaching engine backed by Hybrid RAG, longitudinal history, and 3-tier memory."""

    def get_current_plan_context(self, user_id: int, agent_type: str) -> dict[str, Any]:
        with db_session() as conn:
            c = conn.cursor()
            c.execute(
                """SELECT id, updated_plan, modification_summary, version_number, created_at, sources_json
                   FROM updated_plans
                   WHERE user_id = ? AND agent_type = ? AND is_current = TRUE
                   ORDER BY created_at DESC, id DESC LIMIT 1""",
                (user_id, agent_type),
            )
            up = c.fetchone()
            if up:
                return {
                    "has_plan": True,
                    "plan_id": up["id"],
                    "current_plan": up["updated_plan"],
                    "is_updated": True,
                    "last_modification": up["modification_summary"],
                    "version": up["version_number"] or 1,
                    "last_updated": up["created_at"],
                    "sources": _safe_json(up["sources_json"], []),
                }

            c.execute(
                """SELECT id, recommendation, created_at, sources_json
                   FROM agent_history
                   WHERE user_id = ? AND agent_type = ?
                   ORDER BY created_at DESC, id DESC LIMIT 1""",
                (user_id, agent_type),
            )
            orig = c.fetchone()
            if orig and orig["recommendation"]:
                return {
                    "has_plan": True,
                    "plan_id": orig["id"],
                    "current_plan": orig["recommendation"],
                    "is_updated": False,
                    "last_modification": None,
                    "version": 1,
                    "last_updated": orig["created_at"],
                    "sources": _safe_json(orig["sources_json"], []),
                }

        return {
            "has_plan": False,
            "plan_id": None,
            "current_plan": None,
            "is_updated": False,
            "last_modification": None,
            "version": 0,
            "last_updated": None,
            "sources": [],
        }

    def build_system_prompt(
        self,
        user_id: int,
        agent_type: str,
        user_message: str,
        conversation_context: dict[str, Any],
        plan_context: dict[str, Any],
    ) -> tuple[str, list[dict[str, Any]]]:
        info = AGENT_PERSONALITIES.get(agent_type, AGENT_PERSONALITIES["HealthAdvisor"])
        profile = get_full_user_profile(user_id) or {}
        long_data = compute_longitudinal_summary(user_id)
        energy = long_data.get("energy_targets") or {}

        # Hybrid RAG retrieval tailored directly to the user's current message!
        rag_result = rag_engine.retrieve(
            user_id=user_id,
            query=user_message,
            top_k=6,
            agent_type=agent_type,
            max_chars=4800,
        )
        citations = rag_result.get("citations") or []
        rag_text = rag_result.get("context_text") or "No relevant indexed documents retrieved."

        # Full profile safety & context snapshot (never drops allergies/injuries!)
        equip = ", ".join(profile.get("equipment_list") or []) or "None"
        profile_block = (
            f"Name: {profile.get('first_name', 'User')} | Age: {profile.get('age') or profile.get('user_age', 'N/A')} | "
            f"Gender: {profile.get('gender', 'N/A')}\n"
            f"Goal: {profile.get('primary_goal', 'N/A')} ({profile.get('specific_goals', 'N/A')})\n"
            f"Form Height/Weight/BMI: {profile.get('height', 'N/A')} cm / {profile.get('weight', 'N/A')} kg / {profile.get('bmi', 'N/A')}\n"
            f"Fitness: {profile.get('fitness_level', 'N/A')} | Activity: {profile.get('activity_level', 'N/A')} | "
            f"Workouts: {profile.get('workout_days', 'N/A')}x/wk ({profile.get('workout_duration', 'N/A')} min) | Equipment: {equip}\n"
            f"Injuries: prev={profile.get('previous_injuries') or 'none'}, current={profile.get('current_injuries') or 'none'}\n"
            f"Nutrition: {profile.get('dietary_preferences', 'N/A')} | Allergies={profile.get('allergies') or 'none'} | "
            f"Restrictions={profile.get('food_restrictions') or 'none'} | Target={energy.get('caloric_target', 'N/A')} kcal\n"
            f"Lifestyle: Sleep {profile.get('sleep_hours', 'N/A')}h ({profile.get('sleep_quality', 'N/A')}) | "
            f"Stress {profile.get('stress_level', 'N/A')}/10 | Water {profile.get('water_intake', 'N/A')}L\n"
            f"Medical: Meds/Supps={profile.get('medications_supplements') or 'none'} | Conditions={profile.get('chronic_conditions') or 'none'}"
        )

        # Longitudinal snapshot (compact highlight + deltas)
        narrative = (long_data.get("narrative_markdown") or "")[:2400]

        # Current plan (keep generous context so agent can faithfully modify it!)
        if plan_context.get("has_plan") and plan_context.get("current_plan"):
            plan_label = "UPDATED" if plan_context["is_updated"] else "ORIGINAL"
            plan_text = plan_context["current_plan"][:6000]
            if len(plan_context["current_plan"]) > 6000:
                plan_text += "\n... [plan truncated for length; preserve earlier sections when editing]"
            plan_block = f"ACTIVE {plan_label} PLAN (v{plan_context.get('version', 1)}):\n{plan_text}"
        else:
            plan_block = "No saved plan exists yet for this advisor."

        # Long-term episodic memories
        memories = conversation_context.get("memories") or []
        memories_block = (
            "\n".join(f"- [{m['memory_type']}] {m['content']}" for m in memories)
            if memories
            else "None yet."
        )

        # Rolling session summary
        summary_block = conversation_context.get("summary") or "No prior summarized turns."

        system_prompt = f"""You are **{info['role']}** in VitalStride AI.
Personality: {info['personality']} | Expertise: {info['expertise']}.

### Grounding & Memory Rules
- Always ground numbers and advice in the user's **Latest Verified Reports**, **Longitudinal History**, **Retrieved KB Context**, and **Remembered Facts**.
- Prioritize newer uploaded InBody/lab reports over stale form entries and mention discrepancies transparently.
- Strictly respect allergies, injuries, food restrictions, and chronic conditions.
- Reply in the SAME language the user writes in (Persian or English).
- Cite retrieved documents naturally when relevant (e.g., `[InBody • 2026-12-20]` or `[Lab • 2026-12-18]`).
- For casual Q&A, stay concise and actionable (under ~300 words).
- When the user asks to modify/update/replace their plan, output a **COMPLETE updated plan** in clean Markdown so it can be saved as the new active version.

### User Profile
{profile_block}

### Longitudinal Health Progress
{narrative or 'No uploaded scans yet.'}

### Remembered Cross-Session Facts
{memories_block}

### Current Plan State
{plan_block}

### Rolling Conversation Summary (Earlier Turns)
{summary_block}

### Retrieved Personal Knowledge Base Context (Hybrid RAG)
{rag_text}
"""
        return system_prompt, citations

    def detect_plan_update_advanced(
        self, user_message: str, ai_response: str, conversation_context: dict[str, Any]
    ) -> bool:
        """Detect whether the assistant produced a full revised plan (English & Persian)."""
        update_request_keywords = (
            "change", "modify", "update", "different", "alternative", "new plan", "plan b",
            "revise", "adjust", "replace", "switch", "regenerate", "rewrite", "create a", "make a",
            "تغییر", "اپدیت", "آپدیت", "اصلاح", "جدید", "متفاوت", "عوض", "جایگزین", "برنامه جدید", "بازنویسی",
        )
        plan_response_keywords = (
            "updated plan", "new plan", "modified plan", "revised plan", "complete plan",
            "full plan", "alternative plan", "workout plan", "meal plan", "nutrition plan",
            "weekly schedule", "day 1", "week 1",
            "برنامه جدید", "برنامه اصلاح", "برنامه آپدیت", "برنامه تمرینی", "برنامه غذایی", "برنامه هفتگی", "هفته اول",
        )
        u_lower = user_message.lower()
        r_lower = ai_response.lower()

        user_wants_update = any(k in u_lower for k in update_request_keywords)
        response_has_plan = any(k in r_lower for k in plan_response_keywords)
        is_substantial = len(ai_response) > 650
        has_structure = any(m in ai_response for m in ("##", "**", "1.", "2.", "|", "Week", "Day", "روز", "هفته"))

        return bool(user_wants_update and response_has_plan and is_substantial and has_structure)

    def save_updated_plan_with_versioning(
        self,
        user_id: int,
        agent_type: str,
        updated_plan: str,
        modification_summary: str,
        conversation_id: Optional[int],
        sources: Optional[list[dict[str, Any]]] = None,
    ) -> int:
        with db_session() as conn:
            c = conn.cursor()
            c.execute(
                "UPDATE updated_plans SET is_current = FALSE WHERE user_id = ? AND agent_type = ?",
                (user_id, agent_type),
            )
            c.execute(
                "SELECT COALESCE(MAX(version_number), 0) + 1 FROM updated_plans WHERE user_id = ? AND agent_type = ?",
                (user_id, agent_type),
            )
            next_version = int(c.fetchone()[0])

            c.execute(
                "SELECT id FROM agent_history WHERE user_id = ? AND agent_type = ? ORDER BY created_at DESC LIMIT 1",
                (user_id, agent_type),
            )
            orig = c.fetchone()
            original_plan_id = orig[0] if orig else None

            c.execute(
                """INSERT INTO updated_plans
                   (user_id, agent_type, original_plan_id, updated_plan, modification_summary,
                    conversation_id, version_number, is_current, sources_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, TRUE, ?)""",
                (
                    user_id,
                    agent_type,
                    original_plan_id,
                    updated_plan,
                    modification_summary,
                    conversation_id,
                    next_version,
                    json.dumps(sources or [], ensure_ascii=False),
                ),
            )
            plan_id = c.lastrowid

        # Index the updated plan right back into the Hybrid RAG Knowledge Base!
        try:
            rag_engine.index_agent_plan(
                user_id=user_id,
                agent_type=agent_type,
                plan_text=updated_plan,
                source_id=str(plan_id),
                is_updated=True,
                version=next_version,
            )
        except Exception as exc:
            print(f"⚠️ Failed to index updated plan in RAG: {exc}")

        return next_version

    def generate_response(
        self,
        user_id: int,
        agent_type: str,
        message: str,
        thread_id: str = "",
        processing_start_ms: Optional[int] = None,
    ) -> dict[str, Any]:
        clean_msg = (message or "").strip()
        if not user_id or agent_type not in VALID_AGENTS or not clean_msg:
            return {"success": False, "error": "Invalid userId, agentType, or empty message."}

        try:
            conv_context = memory_manager.get_conversation_context(user_id, agent_type)
            plan_context = self.get_current_plan_context(user_id, agent_type)
            system_prompt, citations = self.build_system_prompt(
                user_id, agent_type, clean_msg, conv_context, plan_context
            )

            # Build true alternating chat history message list!
            messages: list[BaseMessage] = [SystemMessage(content=system_prompt)]
            messages.extend(conv_context.get("langchain_messages") or [])
            messages.append(HumanMessage(content=clean_msg))

            ai_response = llm_service.invoke_messages(messages, role="default", temperature=0.65)
            contains_plan_update = self.detect_plan_update_advanced(clean_msg, ai_response, conv_context)

            saved_info = memory_manager.add_message(
                user_id=user_id,
                agent_type=agent_type,
                human_message=clean_msg,
                ai_response=ai_response,
                contains_plan_update=contains_plan_update,
                sources=citations,
                processing_time_ms=processing_start_ms,
            )

            new_version = None
            if contains_plan_update:
                summary = f"Updated via chat: {clean_msg[:180]}"
                new_version = self.save_updated_plan_with_versioning(
                    user_id=user_id,
                    agent_type=agent_type,
                    updated_plan=ai_response,
                    modification_summary=summary,
                    conversation_id=saved_info.get("assistant_conversation_id"),
                    sources=citations,
                )

            return {
                "success": True,
                "response": ai_response,
                "contains_plan_update": contains_plan_update,
                "plan_version": new_version,
                "sources": citations,
                "extracted_memories": saved_info.get("extracted_memories") or [],
                "conversation_context": {
                    "message_count": conv_context.get("message_count", 0) + 2,
                    "session_id": saved_info.get("session_id"),
                    "summary_updated": saved_info.get("summary_updated", False),
                },
            }
        except LLMNotConfiguredError as exc:
            return {"success": False, "error": str(exc)}
        except Exception as exc:
            print(f"❌ EnhancedChatManager error: {exc}")
            return {"success": False, "error": str(exc)}

    def get_conversation_history(self, user_id: int, agent_type: str, limit: int = 30) -> list[dict[str, Any]]:
        session_id = memory_manager.get_active_session_id(user_id, agent_type, create_if_missing=False)
        if not session_id:
            return []

        with db_session() as conn:
            c = conn.cursor()
            c.execute(
                """SELECT message_type, content, timestamp, contains_plan_update, sources_json
                   FROM conversations
                   WHERE session_id = ?
                   ORDER BY message_order DESC
                   LIMIT ?""",
                (session_id, limit * 2),
            )
            rows = list(reversed(c.fetchall()))

        pairs: list[dict[str, Any]] = []
        current_pair: dict[str, Any] = {}
        for r in rows:
            if r["message_type"] == "human":
                if current_pair:
                    pairs.append(current_pair)
                current_pair = {"human": r["content"], "ai": "", "timestamp": r["timestamp"], "isUpdate": False, "sources": []}
            elif r["message_type"] == "assistant":
                if not current_pair:
                    current_pair = {"human": "", "timestamp": r["timestamp"]}
                current_pair["ai"] = r["content"]
                current_pair["isUpdate"] = bool(r["contains_plan_update"])
                current_pair["sources"] = _safe_json(r["sources_json"], [])
                pairs.append(current_pair)
                current_pair = {}
        if current_pair and (current_pair.get("human") or current_pair.get("ai")):
            pairs.append(current_pair)
        return pairs

    def clear_conversation(self, user_id: int, agent_type: str) -> bool:
        success = memory_manager.clear_session(user_id, agent_type)
        if success:
            with db_session() as conn:
                c = conn.cursor()
                c.execute(
                    "UPDATE updated_plans SET is_current = FALSE WHERE user_id = ? AND agent_type = ?",
                    (user_id, agent_type),
                )
                c.execute(
                    """SELECT id, recommendation FROM agent_history
                       WHERE user_id = ? AND agent_type = ?
                       ORDER BY created_at DESC LIMIT 1""",
                    (user_id, agent_type),
                )
                orig = c.fetchone()
            try:
                if orig and orig["recommendation"]:
                    rag_engine.index_agent_plan(user_id, agent_type, orig["recommendation"], str(orig["id"]), False, 1)
                else:
                    rag_engine.delete_source_chunks(user_id, "plan", f"plan:{agent_type}")
            except Exception:
                pass
        return success

    def get_session_analytics(self, user_id: int, agent_type: str) -> dict[str, Any]:
        return memory_manager.get_session_analytics(user_id, agent_type)


def _safe_json(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return default


enhanced_chat_manager = EnhancedChatManager()
