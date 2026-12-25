"""Longitudinal health history, weekly trend analytics, caloric targets, and marathon insights."""

import json
from datetime import datetime
from typing import Any, Optional

from Utils.database import db_session

TRACKED_METRICS: list[tuple[str, str, str, bool]] = [
    # (column, label, unit, lower_is_better_usually)
    ("weight_kg", "Weight", "kg", True),
    ("bmi", "BMI", "kg/m²", True),
    ("body_fat_pct", "Body Fat %", "%", True),
    ("body_fat_mass_kg", "Body Fat Mass", "kg", True),
    ("skeletal_muscle_kg", "Skeletal Muscle Mass", "kg", False),
    ("lean_body_mass_kg", "Lean Body Mass", "kg", False),
    ("visceral_fat_level", "Visceral Fat Level", "lvl", True),
    ("bmr_kcal", "Basal Metabolic Rate", "kcal", False),
    ("total_body_water_l", "Total Body Water", "L", False),
    ("inbody_score", "InBody Score", "pts", False),
    ("waist_hip_ratio", "Waist-Hip Ratio", "", True),
    ("resting_hr_bpm", "Resting Heart Rate", "bpm", True),
    ("vo2_max", "VO2 Max", "mL/kg/min", False),
]


def _safe_float(v: Any) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _days_between(d1: Optional[str], d2: Optional[str]) -> Optional[int]:
    if not d1 or not d2:
        return None
    try:
        dt1 = datetime.strptime(str(d1)[:10], "%Y-%m-%d")
        dt2 = datetime.strptime(str(d2)[:10], "%Y-%m-%d")
        return (dt2 - dt1).days
    except ValueError:
        return None


def get_body_metrics_series(user_id: int) -> list[dict[str, Any]]:
    with db_session() as conn:
        c = conn.cursor()
        c.execute(
            """SELECT m.*, d.original_filename AS document_name
               FROM body_metrics_history m
               LEFT JOIN health_documents d ON m.document_id = d.id
               WHERE m.user_id = ?
               ORDER BY m.recorded_date ASC, m.id ASC""",
            (user_id,),
        )
        rows = []
        for r in c.fetchall():
            item = dict(r)
            if item.get("extra_metrics_json"):
                try:
                    item["extra_metrics"] = json.loads(item["extra_metrics_json"])
                except json.JSONDecodeError:
                    item["extra_metrics"] = {}
            else:
                item["extra_metrics"] = {}
            item.pop("extra_metrics_json", None)
            rows.append(item)
        return rows


def get_lab_trends(user_id: int) -> list[dict[str, Any]]:
    """Group lab biomarkers across dates into trend records."""
    with db_session() as conn:
        c = conn.cursor()
        c.execute(
            """SELECT l.*, d.original_filename AS document_name
               FROM lab_results_history l
               LEFT JOIN health_documents d ON l.document_id = d.id
               WHERE l.user_id = ?
               ORDER BY l.marker_key ASC, l.recorded_date ASC, l.id ASC""",
            (user_id,),
        )
        grouped: dict[str, list[dict[str, Any]]] = {}
        for r in c.fetchall():
            item = dict(r)
            grouped.setdefault(item["marker_key"], []).append(item)

    trends: list[dict[str, Any]] = []
    for marker_key, entries in grouped.items():
        latest = entries[-1]
        previous = entries[-2] if len(entries) >= 2 else None
        delta = None
        pct_change = None
        if previous and latest["value_numeric"] is not None and previous["value_numeric"] is not None:
            delta = round(latest["value_numeric"] - previous["value_numeric"], 3)
            if previous["value_numeric"] != 0:
                pct_change = round((delta / previous["value_numeric"]) * 100, 1)

        trends.append({
            "marker_key": marker_key,
            "marker_name": latest["marker_name"],
            "category": latest["category"],
            "unit": latest["unit"],
            "reference_range": latest["reference_range"],
            "latest_value": latest["value_numeric"] if latest["value_numeric"] is not None else latest["value_text"],
            "latest_date": latest["recorded_date"],
            "latest_status": latest["status"],
            "previous_value": (
                previous["value_numeric"] if previous["value_numeric"] is not None else previous["value_text"]
            ) if previous else None,
            "previous_date": previous["recorded_date"] if previous else None,
            "delta": delta,
            "pct_change": pct_change,
            "history": [
                {
                    "date": e["recorded_date"],
                    "value": e["value_numeric"] if e["value_numeric"] is not None else e["value_text"],
                    "status": e["status"],
                    "document_id": e["document_id"],
                }
                for e in entries
            ],
        })

    # Surface abnormal/flagged markers first
    status_rank = {"high": 0, "low": 0, "borderline": 1, "normal": 2, "unknown": 3}
    trends.sort(key=lambda t: (status_rank.get(t["latest_status"], 3), t["category"], t["marker_name"]))
    return trends


def get_full_user_profile(user_id: int) -> Optional[dict[str, Any]]:
    with db_session() as conn:
        c = conn.cursor()
        c.execute(
            """SELECT u.first_name, u.last_name, u.age AS user_age, u.gender,
                      p.*
               FROM users u
               LEFT JOIN profiles p ON u.id = p.user_id
               WHERE u.id = ?""",
            (user_id,),
        )
        row = c.fetchone()
        if not row:
            return None
        data = dict(row)
        try:
            data["equipment_list"] = json.loads(data.get("available_equipment") or "[]")
        except (json.JSONDecodeError, TypeError):
            data["equipment_list"] = []
        return data


def calculate_energy_targets(
    profile: Optional[dict[str, Any]],
    latest_metrics: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Compute BMR, TDEE, caloric target, and macro guidance using Katch-McArdle or Mifflin-St Jeor."""
    if not profile and not latest_metrics:
        return {"caloric_target": 2000, "bmr": None, "tdee": None, "method": "default"}

    p = profile or {}
    m = latest_metrics or {}

    weight = _safe_float(m.get("weight_kg")) or _safe_float(p.get("weight"))
    height = _safe_float(m.get("height_cm")) or _safe_float(p.get("height"))
    age = _safe_float(p.get("age")) or _safe_float(p.get("user_age"))
    gender = str(p.get("gender") or "male").lower()
    lbm = _safe_float(m.get("lean_body_mass_kg"))
    bfp = _safe_float(m.get("body_fat_pct"))
    inbody_bmr = _safe_float(m.get("bmr_kcal"))

    bmr = None
    method = "default"
    if inbody_bmr and 900 <= inbody_bmr <= 4000:
        bmr = inbody_bmr
        method = "InBody measured BMR"
    elif lbm and 20 <= lbm <= 150:
        bmr = 370 + (21.6 * lbm)
        method = "Katch-McArdle (from lean mass)"
    elif weight and bfp is not None and 3 <= bfp <= 60:
        lean = weight * (1.0 - bfp / 100.0)
        bmr = 370 + (21.6 * lean)
        method = "Katch-McArdle (from body fat %)"
    elif weight and height and age:
        base = (10 * weight) + (6.25 * height) - (5 * age)
        bmr = base + (5 if gender.startswith("m") else -161)
        method = "Mifflin-St Jeor"

    if not bmr:
        return {"caloric_target": 2000, "bmr": None, "tdee": None, "method": "default"}

    activity_map = {
        "sedentary": 1.2,
        "lightly_active": 1.375,
        "moderately_active": 1.55,
        "very_active": 1.725,
        "extremely_active": 1.9,
    }
    factor = activity_map.get(str(p.get("activity_level") or "moderately_active").lower(), 1.45)
    tdee = bmr * factor

    goal = str(p.get("primary_goal") or "").lower()
    specific = str(p.get("specific_goals") or "").lower()
    is_marathon = any(k in (goal + " " + specific) for k in ("marathon", "ماراتن", "half marathon", "endurance", "running", "دویدن"))

    if goal == "weight_loss":
        target = tdee - (350 if is_marathon else 450)
        goal_note = "moderate deficit preserving endurance recovery" if is_marathon else "sustainable fat-loss deficit"
    elif goal in {"weight_gain", "muscle_building"}:
        target = tdee + 300
        goal_note = "lean muscle surplus"
    elif goal == "marathon_prep" or is_marathon:
        target = tdee + 150
        goal_note = "endurance fueling slight surplus"
    else:
        target = tdee
        goal_note = "maintenance"

    caloric_target = int(max(1300, min(4800, round(target / 10) * 10)))
    protein_g = int(round((weight or 70) * (1.8 if is_marathon or goal == "muscle_building" else 1.6)))
    fat_g = int(round((caloric_target * 0.27) / 9))
    carbs_g = max(80, int(round((caloric_target - protein_g * 4 - fat_g * 9) / 4)))

    return {
        "bmr": int(round(bmr)),
        "tdee": int(round(tdee)),
        "caloric_target": caloric_target,
        "protein_g": protein_g,
        "carbs_g": carbs_g,
        "fat_g": fat_g,
        "method": method,
        "goal_note": goal_note,
    }


def _reconcile_profile_and_report(
    profile: Optional[dict[str, Any]],
    latest_metrics: Optional[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Detect discrepancies between the self-reported onboarding form and latest uploaded report."""
    if not profile or not latest_metrics:
        return []
    if latest_metrics.get("source") == "form":
        return []

    discrepancies = []
    form_w = _safe_float(profile.get("weight"))
    rep_w = _safe_float(latest_metrics.get("weight_kg"))
    if form_w and rep_w and abs(form_w - rep_w) >= 1.5:
        discrepancies.append({
            "field": "Weight",
            "form_value": f"{form_w:.1f} kg",
            "report_value": f"{rep_w:.1f} kg",
            "report_date": latest_metrics.get("recorded_date"),
            "note": f"Latest report differs by {rep_w - form_w:+.1f} kg from profile form; agents prioritize the report.",
        })

    form_bmi = _safe_float(profile.get("bmi"))
    rep_bmi = _safe_float(latest_metrics.get("bmi"))
    if form_bmi and rep_bmi and abs(form_bmi - rep_bmi) >= 0.7:
        discrepancies.append({
            "field": "BMI",
            "form_value": f"{form_bmi:.1f}",
            "report_value": f"{rep_bmi:.1f}",
            "report_date": latest_metrics.get("recorded_date"),
            "note": f"Latest report BMI differs by {rep_bmi - form_bmi:+.1f}; agents prioritize the report.",
        })
    return discrepancies


def _build_marathon_insights(
    profile: Optional[dict[str, Any]],
    latest_metrics: Optional[dict[str, Any]],
    lab_trends: list[dict[str, Any]],
) -> dict[str, Any]:
    p = profile or {}
    combined_goals = f"{p.get('primary_goal') or ''} {p.get('specific_goals') or ''}".lower()
    is_marathon_focused = any(
        kw in combined_goals
        for kw in ("marathon", "ماراتن", "half", "running", "10k", "5k", "endurance", "race", "دویدن", "استقامت")
    )

    signals: list[str] = []
    if is_marathon_focused:
        signals.append("Goal includes endurance / running preparation — prioritizing aerobic recovery, glycogen fueling, and injury prevention.")
    if p.get("current_injuries") and str(p["current_injuries"]).strip().lower() not in {"none", "n/a", ""}:
        signals.append(f"Active injury/limitation flagged: {p['current_injuries']}.")
    sleep_h = _safe_float(p.get("sleep_hours"))
    if sleep_h is not None and sleep_h < 7:
        signals.append(f"Average sleep is {sleep_h}h/night — below optimal 7–9h for recovery.")
    water_l = _safe_float(p.get("water_intake"))
    if water_l is not None and water_l < 2.2:
        signals.append(f"Water intake ({water_l}L/day) may need a boost on training days.")

    endurance_keys = {"ferritin", "hemoglobin", "vitamin_d", "vitamin_b12", "crp", "creatine_kinase", "sodium", "potassium"}
    for lab in lab_trends:
        if lab["marker_key"] in endurance_keys and lab["latest_status"] in {"low", "high", "borderline"}:
            signals.append(
                f"Lab watch: {lab['marker_name']} is {lab['latest_status']} ({lab['latest_value']} {lab['unit'] or ''}) as of {lab['latest_date']}."
            )

    if latest_metrics and latest_metrics.get("vo2_max"):
        signals.append(f"Latest VO2 Max recorded: {latest_metrics['vo2_max']} mL/kg/min.")
    if latest_metrics and latest_metrics.get("resting_hr_bpm"):
        signals.append(f"Latest Resting Heart Rate: {latest_metrics['resting_hr_bpm']} bpm.")

    return {
        "is_endurance_focused": is_marathon_focused,
        "target_race_date": p.get("target_race_date"),
        "target_distance": p.get("target_distance"),
        "signals": signals,
    }


def compute_longitudinal_summary(user_id: int) -> dict[str, Any]:
    """Build complete longitudinal progress analytics, deltas, targets, and agent-ready narrative."""
    profile = get_full_user_profile(user_id)
    series = get_body_metrics_series(user_id)
    lab_trends = get_lab_trends(user_id)

    non_form_series = [s for s in series if s.get("source") != "form"]
    latest = non_form_series[-1] if non_form_series else (series[-1] if series else None)
    previous = non_form_series[-2] if len(non_form_series) >= 2 else (series[-2] if len(series) >= 2 else None)
    baseline = non_form_series[0] if non_form_series else (series[0] if series else None)

    # Latest composite snapshot (most recent non-null value per tracked metric)
    # Prefer non-form entries when available so a stale/sparse form save never masks scan metrics.
    metric_source_series = non_form_series if non_form_series else series
    latest_composite: Optional[dict[str, Any]] = None
    if metric_source_series:
        latest_composite = dict(metric_source_series[-1])
        for col, _, _, _ in TRACKED_METRICS:
            if _safe_float(latest_composite.get(col)) is None:
                for entry in reversed(metric_source_series[:-1]):
                    v = _safe_float(entry.get(col))
                    if v is not None:
                        latest_composite[col] = v
                        break
        # Fill height from form if missing in scans
        if _safe_float(latest_composite.get("height_cm")) is None and profile:
            latest_composite["height_cm"] = _safe_float(profile.get("height"))

    metric_deltas: list[dict[str, Any]] = []
    if metric_source_series:
        for col, label, unit, lower_better in TRACKED_METRICS:
            entries_with_col = [e for e in metric_source_series if _safe_float(e.get(col)) is not None]
            if not entries_with_col:
                continue
            cur_entry = entries_with_col[-1]
            cur_val = _safe_float(cur_entry.get(col))
            if cur_val is None:
                continue
            prev_entry = entries_with_col[-2] if len(entries_with_col) >= 2 else None
            base_entry = entries_with_col[0] if len(entries_with_col) >= 2 else None

            prev_val = _safe_float(prev_entry.get(col)) if prev_entry else None
            base_val = _safe_float(base_entry.get(col)) if base_entry else None
            delta_prev = round(cur_val - prev_val, 2) if prev_val is not None else None
            delta_base = round(cur_val - base_val, 2) if base_val is not None else None
            days_span = _days_between(base_entry["recorded_date"], cur_entry["recorded_date"]) if base_entry else None
            weekly_rate = None
            if delta_base is not None and days_span and days_span >= 4:
                weekly_rate = round((delta_base / days_span) * 7.0, 2)

            metric_deltas.append({
                "key": col,
                "label": label,
                "unit": unit,
                "latest": round(cur_val, 2),
                "latest_date": cur_entry["recorded_date"],
                "previous": round(prev_val, 2) if prev_val is not None else None,
                "previous_date": prev_entry["recorded_date"] if prev_entry else None,
                "baseline": round(base_val, 2) if base_val is not None else None,
                "baseline_date": base_entry["recorded_date"] if base_entry else None,
                "delta_previous": delta_prev,
                "delta_baseline": delta_base,
                "weekly_rate": weekly_rate,
                "lower_better": lower_better,
            })

    # Detect key qualitative trajectory insights
    insights: list[str] = []
    delta_map = {d["key"]: d for d in metric_deltas}
    w = delta_map.get("weight_kg")
    bf = delta_map.get("body_fat_pct")
    smm = delta_map.get("skeletal_muscle_kg")

    if w and w["delta_baseline"] is not None:
        rate_str = f" (~{w['weekly_rate']:+.2f} kg/week)" if w["weekly_rate"] is not None else ""
        insights.append(
            f"Weight changed {w['delta_baseline']:+.2f} kg since {w['baseline_date']} ({w['baseline']} → {w['latest']} kg){rate_str}."
        )
    if bf and bf["delta_baseline"] is not None and smm and smm["delta_baseline"] is not None:
        if bf["delta_baseline"] <= -0.3 and smm["delta_baseline"] >= 0.0:
            insights.append("Positive body recomposition trend: body fat percentage decreased while skeletal muscle held or increased.")
        elif smm["delta_baseline"] <= -0.5:
            insights.append("Muscle preservation alert: skeletal muscle mass dropped since baseline — consider increasing protein intake and resistance stimulus.")
    if w and w["delta_previous"] is not None and abs(w["delta_previous"]) < 0.25:
        span = _days_between(w["previous_date"], w["latest_date"])
        if span and span >= 6:
            insights.append(f"Weight plateau signal: minimal change ({w['delta_previous']:+.2f} kg) over {span} days.")

    flagged_labs = [l for l in lab_trends if l["latest_status"] in {"low", "high", "borderline"}]
    if flagged_labs:
        flag_str = ", ".join(f"{l['marker_name']} ({l['latest_status']}: {l['latest_value']} {l['unit'] or ''})" for l in flagged_labs[:6])
        insights.append(f"Out-of-range / borderline lab markers to address: {flag_str}.")

    discrepancies = _reconcile_profile_and_report(profile, latest_composite)
    energy_targets = calculate_energy_targets(profile, latest_composite)
    marathon_insights = _build_marathon_insights(profile, latest_composite, lab_trends)

    # Build Markdown narrative for RAG indexing & direct LLM prompt injection
    narrative = _format_narrative(
        series=series,
        latest=latest_composite,
        metric_deltas=metric_deltas,
        lab_trends=lab_trends,
        insights=insights,
        discrepancies=discrepancies,
        energy_targets=energy_targets,
        marathon_insights=marathon_insights,
    )

    return {
        "check_in_count": len(series),
        "latest_date": latest_composite["recorded_date"] if latest_composite else None,
        "baseline_date": baseline["recorded_date"] if baseline else None,
        "latest_metrics": latest_composite,
        "previous_metrics": previous,
        "body_metrics_history": series,
        "metric_deltas": metric_deltas,
        "lab_trends": lab_trends,
        "flagged_labs": flagged_labs,
        "insights": insights,
        "discrepancies": discrepancies,
        "energy_targets": energy_targets,
        "marathon_insights": marathon_insights,
        "narrative_markdown": narrative,
    }


def _format_narrative(
    series: list[dict[str, Any]],
    latest: Optional[dict[str, Any]],
    metric_deltas: list[dict[str, Any]],
    lab_trends: list[dict[str, Any]],
    insights: list[str],
    discrepancies: list[dict[str, Any]],
    energy_targets: dict[str, Any],
    marathon_insights: dict[str, Any],
) -> str:
    lines: list[str] = []
    if latest:
        lines.append(
            f"### Longitudinal Health Summary ({len(series)} recorded snapshot(s), latest: {latest['recorded_date']})"
        )
    else:
        lines.append("### Longitudinal Health Summary (No body composition reports uploaded yet)")

    if metric_deltas:
        lines.append("#### Body Composition & Vital Trends")
        for d in metric_deltas:
            parts = [f"- **{d['label']}**: {d['latest']} {d['unit']} (as of {d['latest_date']})"]
            if d["delta_previous"] is not None:
                parts.append(f"prev Δ {d['delta_previous']:+.2f} {d['unit']}")
            if d["delta_baseline"] is not None and d["baseline_date"] != d["previous_date"]:
                parts.append(f"total Δ {d['delta_baseline']:+.2f} {d['unit']} since {d['baseline_date']}")
            if d["weekly_rate"] is not None:
                parts.append(f"rate {d['weekly_rate']:+.2f}/wk")
            lines.append(" | ".join(parts))

    if energy_targets.get("bmr"):
        lines.append(
            f"\n#### Estimated Energy & Macro Targets ({energy_targets['method']})\n"
            f"- BMR: {energy_targets['bmr']} kcal | TDEE: {energy_targets['tdee']} kcal | "
            f"Target: **{energy_targets['caloric_target']} kcal/day** ({energy_targets['goal_note']})\n"
            f"- Macros guide: Protein {energy_targets['protein_g']}g | Carbs {energy_targets['carbs_g']}g | Fat {energy_targets['fat_g']}g"
        )

    if lab_trends:
        lines.append("\n#### Latest Lab Biomarkers & Changes")
        for l in lab_trends[:18]:
            change_txt = f" (Δ {l['delta']:+.2f} vs {l['previous_date']})" if l["delta"] is not None else ""
            ref_txt = f" [ref: {l['reference_range']}]" if l["reference_range"] else ""
            lines.append(
                f"- **{l['marker_name']}** ({l['category']}): {l['latest_value']} {l['unit'] or ''}{ref_txt} "
                f"— status: `{l['latest_status']}` ({l['latest_date']}){change_txt}"
            )

    if insights:
        lines.append("\n#### Key Coaching Observations")
        for ins in insights:
            lines.append(f"- {ins}")

    if discrepancies:
        lines.append("\n#### Profile vs Latest Report Discrepancies")
        for disc in discrepancies:
            lines.append(f"- {disc['field']}: Form={disc['form_value']} vs Report={disc['report_value']} ({disc['report_date']}) — {disc['note']}")

    if marathon_insights.get("signals"):
        lines.append("\n#### Endurance & Recovery Signals")
        for sig in marathon_insights["signals"]:
            lines.append(f"- {sig}")

    return "\n".join(lines).strip()


def record_form_baseline_metric(user_id: int, profile_data: dict[str, Any]) -> None:
    """Save or update the onboarding form baseline measurement if height/weight/bmi were entered."""
    weight = _safe_float(profile_data.get("weight"))
    height = _safe_float(profile_data.get("height"))
    bmi = _safe_float(profile_data.get("bmi"))
    if bmi is None and weight and height and height > 50:
        bmi = round(weight / ((height / 100.0) ** 2), 2)
    if not weight and not bmi:
        return

    today = datetime.now().strftime("%Y-%m-%d")
    week_label = datetime.now().strftime("%Y-W%V")
    with db_session() as conn:
        c = conn.cursor()
        # Update existing 'form' entry for today to avoid duplicates on re-save
        c.execute(
            "SELECT id FROM body_metrics_history WHERE user_id = ? AND source = 'form' AND recorded_date = ?",
            (user_id, today),
        )
        existing = c.fetchone()
        if existing:
            c.execute(
                """UPDATE body_metrics_history
                   SET weight_kg = ?, height_cm = ?, bmi = ?, week_label = ?, notes = ?
                   WHERE id = ?""",
                (weight, height, bmi, week_label, "Updated from Profile Form", existing["id"]),
            )
        else:
            c.execute(
                """INSERT INTO body_metrics_history
                   (user_id, document_id, source, recorded_date, week_label, weight_kg, height_cm, bmi, notes)
                   VALUES (?, NULL, 'form', ?, ?, ?, ?, ?, ?)""",
                (user_id, today, week_label, weight, height, bmi, "Baseline from Profile Form"),
            )


def add_manual_metric_entry(user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    """Record a quick manual weekly check-in (no PDF required)."""
    recorded_date = str(payload.get("recorded_date") or datetime.now().strftime("%Y-%m-%d"))[:10]
    try:
        dt = datetime.strptime(recorded_date, "%Y-%m-%d")
        iso_y, iso_w, _ = dt.isocalendar()
        default_week = f"{iso_y}-W{iso_w:02d}"
    except ValueError:
        recorded_date = datetime.now().strftime("%Y-%m-%d")
        default_week = datetime.now().strftime("%Y-W%V")

    week_label = (payload.get("week_label") or default_week).strip()
    fields = [
        "weight_kg", "height_cm", "bmi", "body_fat_pct", "skeletal_muscle_kg",
        "lean_body_mass_kg", "body_fat_mass_kg", "visceral_fat_level", "bmr_kcal",
        "total_body_water_l", "inbody_score", "waist_hip_ratio", "resting_hr_bpm",
        "blood_pressure_sys", "blood_pressure_dia", "vo2_max",
    ]
    vals = {f: _safe_float(payload.get(f)) for f in fields}
    if vals["bmi"] is None and vals["weight_kg"] and vals["height_cm"] and vals["height_cm"] > 50:
        vals["bmi"] = round(vals["weight_kg"] / ((vals["height_cm"] / 100.0) ** 2), 2)

    if not any(v is not None for v in vals.values()):
        raise ValueError("Please provide at least one numeric health measurement.")

    notes = (payload.get("notes") or "").strip() or None
    cols = ["user_id", "document_id", "source", "recorded_date", "week_label"] + fields + ["notes"]
    row_vals = [user_id, None, "manual", recorded_date, week_label] + [vals[f] for f in fields] + [notes]

    with db_session() as conn:
        c = conn.cursor()
        c.execute(
            f"INSERT INTO body_metrics_history ({', '.join(cols)}) VALUES ({', '.join(['?'] * len(cols))})",
            row_vals,
        )
        new_id = c.lastrowid
        c.execute("SELECT * FROM body_metrics_history WHERE id = ?", (new_id,))
        return dict(c.fetchone())


def delete_manual_metric_entry(user_id: int, metric_id: int) -> bool:
    with db_session() as conn:
        c = conn.cursor()
        c.execute(
            "DELETE FROM body_metrics_history WHERE id = ? AND user_id = ? AND document_id IS NULL",
            (metric_id, user_id),
        )
        return c.rowcount > 0
