"""RAG-grounded, longitudinal-aware specialized health coaching agents for VitalStride AI."""

from typing import Any, Optional

from Utils.health_analytics import compute_longitudinal_summary
from Utils.llm_service import LLMNotConfiguredError, llm_service
from Utils.MemoryManager import memory_manager
from Utils.rag_engine import rag_engine

AGENT_RAG_QUERIES: dict[str, str] = {
    "HealthSummary": (
        "latest body composition BMI body fat skeletal muscle visceral fat lab biomarkers "
        "longitudinal trend progress weekly changes chronic conditions medications goals"
    ),
    "FitnessTrainer": (
        "fitness level workout days equipment previous injuries current injuries pain limitations "
        "skeletal muscle body fat VO2 max resting heart rate marathon running endurance progress trend"
    ),
    "Nutritionist": (
        "dietary preferences food allergies restrictions meals budget cooking skill water intake "
        "weight BMI body fat BMR caloric target ferritin hemoglobin vitamin D B12 glucose cholesterol trend"
    ),
    "HealthAdvisor": (
        "sleep hours sleep quality stress level smoking alcohol medications supplements chronic conditions "
        "inflammation CRP cortisol thyroid vitamin D recovery marathon fatigue trend"
    ),
}

AGENT_OUTPUT_SECTIONS: dict[str, str] = {
    "HealthSummary": """1. **Overall Health Snapshot**: Encouraging, data-grounded overview referencing latest report date and weekly trajectory.
2. **Key Strengths**: 2–4 concrete positive findings (cite metrics/sources inline).
3. **Areas for Focus & Biomarker Watch**: 2–4 prioritized opportunities based on trends, out-of-range labs, or form-vs-report differences.
4. **Longitudinal Progress Note**: Clearly compare current vs previous/baseline measurements if multiple snapshots exist.
5. **Recommended Next Check-in**: What to track in the next weekly InBody/check-in.""",
    "FitnessTrainer": """1. **Training Strategy**: How this {duration}-week plan aligns with the client's goal, fitness level, and weekly body-composition trend (including endurance/marathon cues when relevant).
2. **Weekly Schedule**: Clean Markdown table of workout, cardio/running, mobility, and rest days.
3. **Warm-up & Cool-down Protocol**: Targeted mobility & activation steps.
4. **Detailed Daily Workout Breakdown**: Exercises, sets, reps/duration, intensity (RPE / heart-rate zone), and rest intervals using available equipment.
5. **Progression Plan**: Week-by-week advancement over {duration} weeks.
6. **Injury Prevention & Safety Notes**: Tailored precautions for past/current injuries and fatigue/recovery markers.""",
    "Nutritionist": """1. **Nutritional Strategy**: Daily calories ({caloric_target} kcal), macros (Protein {protein_g}g | Carbs {carbs_g}g | Fat {fat_g}g), and rationale tied to body-composition trends & lab biomarkers (e.g., iron/ferritin, vitamin D, lipids, glucose).
2. **Sample Full Day of Eating**: Exact meals matching {meals_per_day} meals/day, dietary preference, budget, and cooking skill — strictly excluding all allergies/restrictions.
3. **Weekly Meal Rotation Ideas**: Diverse, practical breakfasts, lunches, dinners, and snacks (plus pre-/post-workout fueling when applicable).
4. **Grocery List**: Organized weekly shopping list.
5. **Hydration, Supplementation Notes & Meal Prep Tips**: Practical guidance informed by labs/water intake (note: advise consulting a clinician before starting new supplements).""",
    "HealthAdvisor": """1. **Sleep & Recovery Strategy**: Actionable steps tailored to current sleep hours/quality and training load.
2. **Stress & Nervous System Management**: Concrete daily habits suited to the reported stress level.
3. **Habit Optimization**: Practical improvements addressing reported lifestyle habits and hydration.
4. **Clinical & Preventive Awareness**: Safe considerations for chronic conditions, medications, and flagged lab markers (always recommend physician follow-up for abnormal labs).
5. **Weekly Momentum & Mindset**: Simple accountability checkpoints for the next 4 weeks.""",
}

AGENT_ROLES: dict[str, str] = {
    "HealthSummary": "Senior Health Data Analyst",
    "FitnessTrainer": "Certified Personal Trainer & Endurance Coach",
    "Nutritionist": "Registered Sports Nutritionist & Meal Planner",
    "HealthAdvisor": "Holistic Health, Recovery & Lifestyle Advisor",
}


class Agent:
    """Base health coaching agent grounded with Hybrid RAG, longitudinal history, and user memories."""

    def __init__(self, user_data: Optional[dict[str, Any]] = None, role: str = "HealthSummary", user_id: Optional[int] = None):
        self.user_data = user_data or {}
        self.role = role
        self.user_id = user_id

    def build_context_bundle(self) -> dict[str, Any]:
        """Gather longitudinal analytics, Hybrid RAG context, and episodic memories for this user."""
        bundle: dict[str, Any] = {
            "longitudinal": {},
            "rag": {"context_text": "", "citations": []},
            "memories": [],
        }
        if not self.user_id:
            return bundle

        try:
            bundle["longitudinal"] = compute_longitudinal_summary(self.user_id)
        except Exception as exc:
            print(f"⚠️ [{self.role}] Longitudinal summary unavailable: {exc}")

        try:
            query = AGENT_RAG_QUERIES.get(self.role, "health profile BMI fitness nutrition lab report trend")
            specific_goals = str(self.user_data.get("specific_goals") or "")
            if specific_goals and specific_goals != "N/A":
                query = f"{query} {specific_goals[:120]}"
            bundle["rag"] = rag_engine.retrieve(
                user_id=self.user_id,
                query=query,
                top_k=7,
                agent_type=self.role,
                max_chars=5200,
            )
        except Exception as exc:
            print(f"⚠️ [{self.role}] RAG retrieval unavailable: {exc}")

        try:
            bundle["memories"] = memory_manager.get_user_memories(self.user_id)[:12]
        except Exception as exc:
            print(f"⚠️ [{self.role}] Memory load unavailable: {exc}")

        return bundle

    def build_prompt(self, bundle: dict[str, Any]) -> str:
        d = self.user_data
        long_data = bundle.get("longitudinal") or {}
        energy = long_data.get("energy_targets") or {}
        narrative = long_data.get("narrative_markdown") or "No uploaded reports or historical check-ins recorded yet."
        rag_text = (bundle.get("rag") or {}).get("context_text") or "No additional retrieved documents."
        memories = bundle.get("memories") or []
        memories_text = (
            "\n".join(f"- [{m['memory_type']}] {m['content']}" for m in memories)
            if memories
            else "None recorded yet."
        )

        caloric_target = energy.get("caloric_target") or d.get("caloric_target", 2000)
        protein_g = energy.get("protein_g") or d.get("protein_g", 120)
        carbs_g = energy.get("carbs_g") or d.get("carbs_g", 220)
        fat_g = energy.get("fat_g") or d.get("fat_g", 65)
        duration = d.get("duration", 4)
        meals_per_day = d.get("meals_per_day", 3)

        sections = AGENT_OUTPUT_SECTIONS[self.role].format(
            duration=duration,
            caloric_target=caloric_target,
            protein_g=protein_g,
            carbs_g=carbs_g,
            fat_g=fat_g,
            meals_per_day=meals_per_day,
        )

        return f"""You are a {AGENT_ROLES.get(self.role, self.role)} inside **VitalStride AI**.
Create a personalized, evidence-grounded response for **{d.get('name', 'Client')}** using the complete profile, longitudinal health history, retrieved Knowledge Base documents, and remembered user facts below.

### Grounding & Safety Rules
1. **Source Priority**: When a newer uploaded InBody or medical lab report disagrees with older onboarding form values, prioritize the **latest verified report** and politely mention the difference.
2. **Longitudinal Adaptation**: Actively use weekly deltas and biomarker changes (e.g., plateau, fat loss, muscle loss, low ferritin/vitamin D) to shape your recommendations.
3. **Strict Safety**: Never include foods matching reported allergies/restrictions, never prescribe exercises that aggravate listed injuries, and advise consulting a licensed physician for abnormal medical biomarkers or chronic conditions.
4. **Inline Citations**: Cite concrete facts naturally using bracketed tags like `[InBody • YYYY-MM-DD]`, `[Lab • YYYY-MM-DD]`, `[Profile]`, or `[Memory]`.
5. **No Fabrication**: Never invent lab numbers, weights, or scan values not present in the context.

### Client Profile Form
- **Name / Age / Gender**: {d.get('name', 'N/A')} | {d.get('age', 'N/A')} yrs | {d.get('gender', 'N/A')}
- **Form Height / Weight / BMI**: {d.get('height', 'N/A')} cm | {d.get('weight', 'N/A')} kg | {d.get('bmi', 'N/A')}
- **Primary Goal**: {d.get('goals', 'N/A')}
- **Specific Goals**: {d.get('specific_goals', 'N/A')}
- **Target Race / Distance**: {d.get('target_distance', 'N/A')} | Date: {d.get('target_race_date', 'N/A')}
- **Fitness Level / Activity**: {d.get('fitness_level', 'N/A')} | {d.get('lifestyle', 'N/A')}
- **Workout Setup**: {d.get('workout_preference', 'N/A')} | {d.get('workout_days', 'N/A')} days/week | {d.get('workout_time', 'N/A')} min | Equipment: {d.get('equipment', 'N/A')}
- **Injuries**: Previous: {d.get('previous_injuries', 'none')} | Current: {d.get('restrictions', 'none')}
- **Nutrition**: {d.get('diet_preferences', 'N/A')} | Meals/day: {meals_per_day} | Cooking: {d.get('cooking_skill', 'N/A')} | Budget: {d.get('budget', 'N/A')}
- **Allergies (CRITICAL)**: {d.get('allergies', 'none')} | Restrictions: {d.get('food_restrictions', 'none')}
- **Lifestyle**: Sleep: {d.get('sleep_quality', 'N/A')} | Stress: {d.get('stress_level', 'N/A')} | Water: {d.get('water_intake_liters', 'N/A')} L/day | Habits: {d.get('habits', 'N/A')}
- **Medical**: Medications/Supplements: {d.get('medications_supplements', 'none')} | Chronic Conditions: {d.get('chronic_conditions', 'none')}

### Longitudinal History & Calculated Targets
{narrative}

### Remembered Facts from Prior Conversations
{memories_text}

### Retrieved Personal Knowledge Base Context (Hybrid RAG)
{rag_text}

### Required Output Structure (Clean Markdown)
{sections}
"""

    def generate(self) -> dict[str, Any]:
        """Generate grounded plan and return structured result including citations."""
        bundle = self.build_context_bundle()
        citations = (bundle.get("rag") or {}).get("citations") or []
        prompt = self.build_prompt(bundle)
        try:
            content = llm_service.invoke_text(
                prompt=prompt,
                system_prompt=(
                    f"You are {AGENT_ROLES.get(self.role, self.role)}. "
                    "Be practical, accurate, encouraging, and strictly grounded in the provided client data."
                ),
                role="default",
                temperature=0.6,
            )
            return {
                "success": True,
                "content": content,
                "sources": citations,
                "error": None,
            }
        except LLMNotConfiguredError as exc:
            return {"success": False, "content": "", "sources": citations, "error": str(exc)}
        except Exception as exc:
            print(f"❌ [{self.role}] generation failed: {exc}")
            return {"success": False, "content": "", "sources": citations, "error": str(exc)}

    def run(self) -> str:
        """Backward-compatible string interface."""
        result = self.generate()
        if result["success"]:
            return result["content"]
        raise RuntimeError(result["error"] or f"{self.role} failed to generate plan.")


class HealthSummary(Agent):
    def __init__(self, user_data: Optional[dict[str, Any]] = None, user_id: Optional[int] = None):
        super().__init__(user_data, "HealthSummary", user_id=user_id)


class FitnessTrainer(Agent):
    def __init__(self, user_data: Optional[dict[str, Any]] = None, user_id: Optional[int] = None):
        super().__init__(user_data, "FitnessTrainer", user_id=user_id)


class Nutritionist(Agent):
    def __init__(self, user_data: Optional[dict[str, Any]] = None, user_id: Optional[int] = None):
        super().__init__(user_data, "Nutritionist", user_id=user_id)


class HealthAdvisor(Agent):
    def __init__(self, user_data: Optional[dict[str, Any]] = None, user_id: Optional[int] = None):
        super().__init__(user_data, "HealthAdvisor", user_id=user_id)
