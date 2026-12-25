"""3-Tier Persistent Memory Manager for VitalStride AI.

Tiers:
1. Short-Term Buffer Window — exact recent turns loaded as real HumanMessage/AIMessage objects.
2. Rolling Session Summary — incrementally summarizes older turns outside the window (persisted in SQLite + RAG).
3. Cross-Session Episodic Memory (`user_memories`) — durable user facts (injuries, food dislikes, marathon dates,
   schedule constraints, preferences) shared across ALL agents and indexed into the Hybrid RAG Knowledge Base.

Fixes all legacy issues:
- Eliminates nested SQLite write locks.
- Removes deprecated LangChain 0.1 memory wrappers.
- Lazy LLM initialization (never crashes on import when API key is missing).
- Never creates phantom sessions inside clear_session().
"""

import hashlib
import re
from datetime import datetime
from typing import Any, Optional

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from Utils.config import settings
from Utils.database import db_session
from Utils.llm_service import llm_service


_MEMORY_PATTERNS: list[tuple[str, int, str]] = [
    # (regex pattern, importance 1-5, memory_type)
    (r"\b(i(?:'m| am) training for|my goal is|target race|marathon|half marathon|10k|5k)\b.{0,100}", 5, "goal"),
    (r"\b(my (?:left |right )?(?:knee|ankle|hip|back|shoulder|wrist|shin|hamstring|calf|foot)|i have (?:an? )?injury|i injured|hurts when|pain in)\b.{0,100}", 5, "injury"),
    (r"\b(i(?:'m| am) allergic to|allergy to|intolerant to|cannot eat|can't eat|don't eat|do not eat|hate eating|dislike)\b.{0,90}", 5, "constraint"),
    (r"\b(i prefer|i love|i like to|i work out (?:in the )?(?:morning|evening|night)|only have \d+|busy on)\b.{0,90}", 4, "preference"),
    (r"\b(i(?:'m| am) (?:vegan|vegetarian|pescatarian|keto|gluten[- ]free|dairy[- ]free|halal|fasting))\b.{0,80}", 4, "constraint"),
    (r"\b(i usually sleep|i struggle with sleep|high stress|i take |supplement|medication)\b.{0,90}", 4, "habit"),
    # Persian durable fact patterns
    (r"(?:ماراتن|مسابقه|هدف من|قراره بدوم).{0,100}", 5, "goal"),
    (r"(?:زانوم|زانو|کمرم|کمر|مچ|شونه|درد دارم|آسیب|مصدوم).{0,100}", 5, "injury"),
    (r"(?:حساسیت دارم|آلرژی دارم|دوست ندارم|نمی‌خورم|نمیخورم|گیاه‌خوار|وگان).{0,90}", 5, "constraint"),
    (r"(?:ترجیح می‌دم|ترجیح میدم|صبح‌ها ورزش|شب‌ها ورزش|فقط.{0,20}دقیقه وقت دارم).{0,90}", 4, "preference"),
]


def _memory_hash(text: str) -> str:
    norm = re.sub(r"\s+", " ", text.strip().lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:24]


class HealthAgentMemoryManager:
    """Thread-safe SQLite-backed 3-tier memory manager with RAG indexing integration."""

    def get_active_session_id(self, user_id: int, agent_type: str, create_if_missing: bool = True) -> Optional[str]:
        with db_session() as conn:
            c = conn.cursor()
            c.execute(
                """SELECT session_id FROM conversation_sessions
                   WHERE user_id = ? AND agent_type = ? AND status = 'active'
                   ORDER BY last_activity DESC, id DESC LIMIT 1""",
                (user_id, agent_type),
            )
            row = c.fetchone()
            if row:
                session_id = row["session_id"]
                c.execute(
                    "UPDATE conversation_sessions SET last_activity = CURRENT_TIMESTAMP WHERE session_id = ?",
                    (session_id,),
                )
                return session_id

            if not create_if_missing:
                return None

            session_id = f"{agent_type}_{user_id}_{int(datetime.now().timestamp() * 1000)}"
            c.execute(
                """INSERT INTO conversation_sessions
                   (user_id, agent_type, session_id, session_name, status)
                   VALUES (?, ?, ?, ?, 'active')""",
                (user_id, agent_type, session_id, f"{agent_type} Coaching Session"),
            )
            return session_id

    # Keep legacy method name alias for compatibility
    def get_session_id(self, user_id: int, agent_type: str) -> str:
        return self.get_active_session_id(user_id, agent_type, create_if_missing=True) or f"fallback_{agent_type}_{user_id}"

    def add_message(
        self,
        user_id: int,
        agent_type: str,
        human_message: str,
        ai_response: str,
        contains_plan_update: bool = False,
        sources: Optional[list[dict[str, Any]]] = None,
        processing_time_ms: Optional[int] = None,
    ) -> dict[str, Any]:
        """Atomically persist a human+AI turn, context references, and extracted episodic memories."""
        import json

        session_id = self.get_session_id(user_id, agent_type)
        sources_json = json.dumps(sources or [], ensure_ascii=False) if sources else None

        with db_session() as conn:
            c = conn.cursor()
            c.execute(
                "SELECT COALESCE(MAX(message_order), 0) + 1 FROM conversations WHERE session_id = ?",
                (session_id,),
            )
            next_order = c.fetchone()[0]

            c.execute(
                """INSERT INTO conversations
                   (session_id, user_id, agent_type, message_type, content, message_order, contains_plan_update)
                   VALUES (?, ?, ?, 'human', ?, ?, 0)""",
                (session_id, user_id, agent_type, human_message, next_order),
            )
            human_conv_id = c.lastrowid

            c.execute(
                """INSERT INTO conversations
                   (session_id, user_id, agent_type, message_type, content, message_order,
                    contains_plan_update, sources_json, processing_time_ms)
                   VALUES (?, ?, ?, 'assistant', ?, ?, ?, ?, ?)""",
                (
                    session_id, user_id, agent_type, ai_response, next_order + 1,
                    bool(contains_plan_update), sources_json, processing_time_ms,
                ),
            )
            ai_conv_id = c.lastrowid

            c.execute(
                """UPDATE conversation_sessions
                   SET message_count = message_count + 2,
                       last_activity = CURRENT_TIMESTAMP
                   WHERE session_id = ?""",
                (session_id,),
            )

            # Save context references INSIDE the same transaction (fixes legacy SQLite lock bug!)
            self._insert_context_references(c, human_conv_id, human_message, user_id, agent_type)

        # Extract durable cross-session facts after commit
        extracted_memories = self.extract_and_store_memories(
            user_id=user_id,
            agent_type=agent_type,
            user_message=human_message,
            source_conversation_id=human_conv_id,
        )

        # Trigger rolling summary update if enough older turns accumulated
        new_summary = self.maybe_update_rolling_summary(user_id, agent_type, session_id)

        return {
            "session_id": session_id,
            "human_conversation_id": human_conv_id,
            "assistant_conversation_id": ai_conv_id,
            "extracted_memories": extracted_memories,
            "summary_updated": bool(new_summary),
        }

    def _insert_context_references(
        self, cursor, conversation_id: int, message: str, user_id: int, agent_type: str
    ) -> None:
        msg_lower = message.lower()
        plan_keywords = ("plan", "برنامه", "program", "routine", "schedule", "workout", "meal")
        if any(k in msg_lower for k in plan_keywords):
            cursor.execute(
                """SELECT id FROM agent_history
                   WHERE user_id = ? AND agent_type = ?
                   ORDER BY created_at DESC LIMIT 1""",
                (user_id, agent_type),
            )
            res = cursor.fetchone()
            if res:
                cursor.execute(
                    """INSERT INTO context_references
                       (conversation_id, reference_type, reference_id, reference_text, confidence_score)
                       VALUES (?, 'plan', ?, ?, 0.85)""",
                    (conversation_id, res[0], message[:200]),
                )

        ref_keywords = ("that", "previous", "earlier", "last time", "اون", "قبلی", "همون")
        if any(k in msg_lower for k in ref_keywords):
            cursor.execute(
                """INSERT INTO context_references
                   (conversation_id, reference_type, reference_text, confidence_score)
                   VALUES (?, 'previous_message', ?, 0.65)""",
                (conversation_id, message[:200]),
            )

    # --- Tier 1 & 2: Window Messages + Rolling Summary ---

    def get_conversation_context(
        self, user_id: int, agent_type: str, window_turns: int | None = None
    ) -> dict[str, Any]:
        """Single-connection read returning window messages, rolling summary, memories & metadata."""
        k_turns = window_turns or settings.MEMORY_WINDOW_TURNS
        session_id = self.get_active_session_id(user_id, agent_type, create_if_missing=True)

        with db_session() as conn:
            c = conn.cursor()
            c.execute(
                """SELECT message_type, content, timestamp, message_order
                   FROM conversations
                   WHERE session_id = ?
                   ORDER BY message_order DESC
                   LIMIT ?""",
                (session_id, k_turns * 2),
            )
            rows = list(reversed(c.fetchall()))

            c.execute(
                """SELECT summary_content, last_message_order
                   FROM memory_summaries
                   WHERE session_id = ? AND summary_type = 'session_summary' AND is_active = TRUE
                   ORDER BY created_at DESC, id DESC LIMIT 1""",
                (session_id,),
            )
            sum_row = c.fetchone()

            c.execute(
                "SELECT message_count FROM conversation_sessions WHERE session_id = ?",
                (session_id,),
            )
            mc_row = c.fetchone()

            c.execute(
                """SELECT id, memory_type, content, importance, agent_type, updated_at
                   FROM user_memories
                   WHERE user_id = ? AND is_active = TRUE
                   ORDER BY importance DESC, updated_at DESC
                   LIMIT 15""",
                (user_id,),
            )
            memories = [dict(r) for r in c.fetchall()]

        langchain_messages: list[BaseMessage] = []
        recent_messages: list[dict[str, str]] = []
        for r in rows:
            if r["message_type"] == "human":
                langchain_messages.append(HumanMessage(content=r["content"]))
                recent_messages.append({"role": "user", "content": r["content"], "timestamp": r["timestamp"]})
            else:
                langchain_messages.append(AIMessage(content=r["content"]))
                recent_messages.append({"role": "assistant", "content": r["content"], "timestamp": r["timestamp"]})

        return {
            "session_id": session_id,
            "recent_messages": recent_messages,
            "langchain_messages": langchain_messages,
            "summary": sum_row["summary_content"] if sum_row else "",
            "last_summarized_order": (sum_row["last_message_order"] or 0) if sum_row else 0,
            "message_count": mc_row[0] if mc_row else 0,
            "memories": memories,
        }

    def maybe_update_rolling_summary(self, user_id: int, agent_type: str, session_id: str) -> Optional[str]:
        """Incrementally summarize older turns outside the active buffer window."""
        if not llm_service.is_configured():
            return None

        window_msgs = settings.MEMORY_WINDOW_TURNS * 2
        with db_session() as conn:
            c = conn.cursor()
            c.execute("SELECT COUNT(*), COALESCE(MAX(message_order), 0) FROM conversations WHERE session_id = ?", (session_id,))
            total_count, max_order = c.fetchone()
            if total_count < max(settings.MEMORY_SUMMARY_TRIGGER, window_msgs + 4):
                return None

            c.execute(
                """SELECT id, summary_content, COALESCE(last_message_order, 0) AS last_ord
                   FROM memory_summaries
                   WHERE session_id = ? AND summary_type = 'session_summary' AND is_active = TRUE
                   ORDER BY id DESC LIMIT 1""",
                (session_id,),
            )
            existing = c.fetchone()
            prev_summary = existing["summary_content"] if existing else ""
            prev_last_ord = existing["last_ord"] if existing else 0

            cutoff_order = max_order - window_msgs
            if cutoff_order <= prev_last_ord or (cutoff_order - prev_last_ord) < 4:
                return None

            c.execute(
                """SELECT message_type, content, message_order FROM conversations
                   WHERE session_id = ? AND message_order > ? AND message_order <= ?
                   ORDER BY message_order ASC""",
                (session_id, prev_last_ord, cutoff_order),
            )
            to_summarize = c.fetchall()

        if not to_summarize:
            return None

        transcript = "\n".join(
            f"{'User' if r['message_type'] == 'human' else agent_type}: {r['content'][:600]}"
            for r in to_summarize
        )
        prompt = (
            "Update the concise running memory summary for this coaching conversation.\n"
            "Preserve: injuries, allergies, food dislikes, schedule changes, race/marathon dates, "
            "plan modifications agreed upon, progress feedback, and unresolved questions.\n\n"
            f"Previous summary:\n{prev_summary or '(none)'}\n\n"
            f"New conversation turns to merge:\n{transcript}\n\n"
            "Return ONLY the updated concise summary (max 220 words):"
        )

        try:
            summary_text = llm_service.invoke_text(prompt, role="summary", temperature=0.2)
        except Exception as exc:
            print(f"⚠️ Rolling summary skipped ({exc})")
            return None

        last_ord = int(to_summarize[-1]["message_order"])
        first_ord = int(to_summarize[0]["message_order"])
        with db_session() as conn:
            c = conn.cursor()
            c.execute(
                "UPDATE memory_summaries SET is_active = FALSE WHERE session_id = ? AND summary_type = 'session_summary'",
                (session_id,),
            )
            c.execute(
                """INSERT INTO memory_summaries
                   (session_id, user_id, agent_type, summary_type, summary_content,
                    message_range_start, message_range_end, last_message_order, is_active)
                   VALUES (?, ?, ?, 'session_summary', ?, ?, ?, ?, TRUE)""",
                (session_id, user_id, agent_type, summary_text, first_ord, last_ord, last_ord),
            )
            c.execute(
                "UPDATE conversation_sessions SET summary = ? WHERE session_id = ?",
                (summary_text, session_id),
            )

        # Index summary into RAG Knowledge Base
        try:
            from Utils.rag_engine import rag_engine
            rag_engine.index_conversation_summary(user_id, agent_type, session_id, summary_text)
        except Exception as exc:
            print(f"⚠️ Could not index conversation summary in RAG: {exc}")

        return summary_text

    # --- Tier 3: Long-Term Episodic Memory (`user_memories`) ---

    def extract_and_store_memories(
        self,
        user_id: int,
        agent_type: str,
        user_message: str,
        source_conversation_id: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        """Extract durable personal facts from a user message using deterministic bilingual rules (+ optional LLM)."""
        candidates: list[tuple[str, str, int]] = []
        msg = (user_message or "").strip()
        if len(msg) < 10:
            return []

        for pattern, importance, mem_type in _MEMORY_PATTERNS:
            for match in re.finditer(pattern, msg, flags=re.IGNORECASE):
                snippet = match.group(0).strip(" .,;:")
                if len(snippet) >= 12:
                    candidates.append((snippet[:220], mem_type, importance))

        # Deduplicate within this turn
        deduped: list[tuple[str, str, int]] = []
        seen_hashes: set[str] = set()
        for text, m_type, imp in candidates:
            h = _memory_hash(text)
            if h not in seen_hashes:
                seen_hashes.add(h)
                deduped.append((text, m_type, imp))

        saved: list[dict[str, Any]] = []
        for text, m_type, imp in deduped[:3]:
            mem = self.add_memory(
                user_id=user_id,
                content=text,
                memory_type=m_type,
                agent_type=agent_type,
                importance=imp,
                source_conversation_id=source_conversation_id,
            )
            if mem:
                saved.append(mem)
        return saved

    def add_memory(
        self,
        user_id: int,
        content: str,
        memory_type: str = "preference",
        agent_type: str = "all",
        importance: int = 3,
        source_conversation_id: Optional[int] = None,
    ) -> Optional[dict[str, Any]]:
        clean = (content or "").strip()
        if not clean:
            return None
        allowed_types = {"preference", "injury", "goal", "feedback", "constraint", "habit", "milestone"}
        if memory_type not in allowed_types:
            memory_type = "preference"
        imp = max(1, min(5, int(importance)))
        c_hash = _memory_hash(clean)

        with db_session() as conn:
            c = conn.cursor()
            c.execute(
                "SELECT id FROM user_memories WHERE user_id = ? AND content_hash = ? AND is_active = TRUE",
                (user_id, c_hash),
            )
            existing = c.fetchone()
            if existing:
                c.execute(
                    "UPDATE user_memories SET updated_at = CURRENT_TIMESTAMP, importance = MAX(importance, ?) WHERE id = ?",
                    (imp, existing["id"]),
                )
                return None  # Already remembered
            c.execute(
                """INSERT INTO user_memories
                   (user_id, agent_type, memory_type, content, content_hash, importance, source_conversation_id, is_active)
                   VALUES (?, ?, ?, ?, ?, ?, ?, TRUE)""",
                (user_id, agent_type, memory_type, clean, c_hash, imp, source_conversation_id),
            )
            mem_id = c.lastrowid
            c.execute("SELECT * FROM user_memories WHERE id = ?", (mem_id,))
            mem_record = dict(c.fetchone())

        try:
            from Utils.rag_engine import rag_engine
            rag_engine.index_memory_fact(user_id, mem_id)
        except Exception as exc:
            print(f"⚠️ Could not index memory fact in RAG: {exc}")

        return mem_record

    def get_user_memories(self, user_id: int) -> list[dict[str, Any]]:
        with db_session() as conn:
            c = conn.cursor()
            c.execute(
                """SELECT id, agent_type, memory_type, content, importance, created_at, updated_at
                   FROM user_memories
                   WHERE user_id = ? AND is_active = TRUE
                   ORDER BY importance DESC, updated_at DESC""",
                (user_id,),
            )
            return [dict(r) for r in c.fetchall()]

    def delete_memory(self, user_id: int, memory_id: int) -> bool:
        with db_session() as conn:
            c = conn.cursor()
            c.execute(
                "UPDATE user_memories SET is_active = FALSE, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?",
                (memory_id, user_id),
            )
            changed = c.rowcount > 0
        if changed:
            try:
                from Utils.rag_engine import rag_engine
                rag_engine.delete_source_chunks(user_id, "memory_fact", f"mem:{memory_id}")
            except Exception:
                pass
        return changed

    def clear_session(self, user_id: int, agent_type: str) -> bool:
        """Clear the active conversation session cleanly (without creating phantom sessions)."""
        session_id = self.get_active_session_id(user_id, agent_type, create_if_missing=False)
        if not session_id:
            return True

        with db_session() as conn:
            c = conn.cursor()
            c.execute("UPDATE conversation_sessions SET status = 'cleared', message_count = 0 WHERE session_id = ?", (session_id,))
            c.execute("DELETE FROM conversations WHERE session_id = ?", (session_id,))
            c.execute("DELETE FROM memory_summaries WHERE session_id = ?", (session_id,))

        try:
            from Utils.rag_engine import rag_engine
            rag_engine.delete_source_chunks(user_id, "conversation_summary", f"summary:{agent_type}")
        except Exception:
            pass
        return True

    def get_session_analytics(self, user_id: int, agent_type: str) -> dict[str, Any]:
        session_id = self.get_active_session_id(user_id, agent_type, create_if_missing=False)
        analytics = {
            "total_messages": 0,
            "plan_updates_count": 0,
            "session_duration_minutes": 0.0,
            "most_recent_activity": None,
        }
        if not session_id:
            return analytics
        with db_session() as conn:
            c = conn.cursor()
            c.execute(
                """SELECT COUNT(*),
                          SUM(CASE WHEN contains_plan_update = 1 THEN 1 ELSE 0 END),
                          MIN(timestamp), MAX(timestamp)
                   FROM conversations WHERE session_id = ?""",
                (session_id,),
            )
            res = c.fetchone()
            if res:
                analytics["total_messages"] = res[0] or 0
                analytics["plan_updates_count"] = res[1] or 0
                if res[2] and res[3]:
                    try:
                        first = datetime.fromisoformat(str(res[2]).replace("Z", "+00:00"))
                        last = datetime.fromisoformat(str(res[3]).replace("Z", "+00:00"))
                        analytics["session_duration_minutes"] = round((last - first).total_seconds() / 60.0, 1)
                        analytics["most_recent_activity"] = res[3]
                    except ValueError:
                        pass
        return analytics


memory_manager = HealthAgentMemoryManager()
