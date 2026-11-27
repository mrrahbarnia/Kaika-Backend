"""Builds structured user prompt payload for LLM report narrative synthesis."""

import json
from collections.abc import Mapping
from datetime import date

from .. import domain
from .prompts import (
    EBBINGHAUS_DECAY_EXAMPLES,
    EMPTY_REPORT_EXAMPLE,
    SPEED_DEFICIT_EXAMPLES,
    SYSTEM_PROMPT,
    EbbinghausDecaySubScenario,
    SpeedDeficitSubScenario,
)

__all__ = [
    "SYSTEM_PROMPT",
]


def _as_float(value: domain.DiagnosticValue) -> float | None:
    """Safely narrows a diagnostic scalar value to float, excluding booleans."""
    if isinstance(value, bool):
        return None

    if isinstance(value, (int, float)):
        return float(value)

    return None


def _classify_speed_deficit_sub_scenario(
    section: domain.InsightReportSection,
) -> SpeedDeficitSubScenario:
    """Maps a Speed Deficit section to its exact clinical sub-scenario."""
    facts = section.evidence.metrics.diagnostic_facts
    foundational_accuracy = _as_float(facts.get("foundational_accuracy"))
    pace_ratio = _as_float(facts.get("pace_ratio"))

    if foundational_accuracy is not None or (
        pace_ratio is None
        and section.recommendation.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    ):
        return SpeedDeficitSubScenario.FOUNDATIONAL

    if pace_ratio is None:
        return SpeedDeficitSubScenario.FALLBACK

    if pace_ratio <= 1.0:
        return SpeedDeficitSubScenario.DIFFICULTY_GAP

    if pace_ratio <= 1.30:
        return SpeedDeficitSubScenario.TIER_1

    if pace_ratio <= 1.70:
        return SpeedDeficitSubScenario.TIER_2

    return SpeedDeficitSubScenario.TIER_3


def _classify_ebbinghaus_decay_sub_scenario(
    section: domain.InsightReportSection,
) -> EbbinghausDecaySubScenario:
    """Maps an Ebbinghaus Decay section to its exact clinical sub-scenario."""
    if (
        section.recommendation.prescription_type
        is domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
    ):
        return EbbinghausDecaySubScenario.SCENARIO_B_PREMATURE

    facts = section.evidence.metrics.diagnostic_facts
    prior_7d = _as_float(facts.get("prior_7d_review_minutes"))
    standard_dosage = _as_float(facts.get("standard_review_dosage"))
    pre_exam_ratio = _as_float(facts.get("pre_exam_review_ratio"))

    if prior_7d is not None and standard_dosage is not None:
        if prior_7d < standard_dosage:
            return EbbinghausDecaySubScenario.SCENARIO_A_DEFICIT

        if pre_exam_ratio is not None and pre_exam_ratio < 0.25:
            return EbbinghausDecaySubScenario.SCENARIO_B_PREMATURE

        return EbbinghausDecaySubScenario.SCENARIO_C_PASSIVE

    if (
        section.evidence.metrics.student_value
        < section.evidence.metrics.recommended_value
    ):
        return EbbinghausDecaySubScenario.SCENARIO_A_DEFICIT

    return EbbinghausDecaySubScenario.SCENARIO_C_PASSIVE


def _select_example_for_section(
    section: domain.InsightReportSection,
) -> tuple[str, dict[str, object]] | None:
    """Returns a stable sub-scenario key and matching example payload for a section."""
    if section.pattern_type is domain.PatternType.SPEED_DEFICIT:
        sub_speed = _classify_speed_deficit_sub_scenario(section)
        return (
            f"{domain.PatternType.SPEED_DEFICIT.value}:{sub_speed.value}",
            SPEED_DEFICIT_EXAMPLES[sub_speed],
        )

    if section.pattern_type is domain.PatternType.EBBINGHAUS_DECAY:
        sub_decay = _classify_ebbinghaus_decay_sub_scenario(section)
        return (
            f"{domain.PatternType.EBBINGHAUS_DECAY.value}:{sub_decay.value}",
            EBBINGHAUS_DECAY_EXAMPLES[sub_decay],
        )

    return None


def build_narrative_user_prompt(
    *,
    student_name: str,
    period_start: date,
    period_end: date,
    sections: tuple[domain.InsightReportSection, ...],
    has_habit_telemetry: bool,
    courses: tuple[domain.InsightCourseGroup, ...] = (),
    exam_titles: tuple[str, ...] = (),
    catalog_names: (Mapping[domain.CatalogId, tuple[str, str | None]] | None) = None,
    course_telemetry_summaries: (
        Mapping[domain.CatalogId, dict[str, object]] | None
    ) = None,
) -> str:
    """Builds structured JSON user prompt payload for LLM narrative synthesis."""
    targeted_examples: list[dict[str, object]] = []
    seen_example_keys: set[str] = set()
    for section in sections:
        matched = _select_example_for_section(section)
        if matched is None:
            continue

        example_key, example_payload = matched
        if example_key not in seen_example_keys:
            seen_example_keys.add(example_key)
            targeted_examples.append(example_payload)

    if not sections:
        targeted_examples.append(EMPTY_REPORT_EXAMPLE)

    primary_exam = exam_titles[0] if exam_titles else None

    courses_data: list[dict[str, object]] = []
    for c in courses:
        c_entry: dict[str, object] = {
            "course_id": str(c.course_id),
            "course_name": c.course_name,
            "score_percentage": c.score_percentage,
            "sections_count": len(c.sections),
            "section_ids": [s.section_id for s in c.sections],
        }
        if course_telemetry_summaries and c.course_id in course_telemetry_summaries:
            c_entry["activity_telemetry"] = course_telemetry_summaries[c.course_id]
        courses_data.append(c_entry)

    sections_data: list[dict[str, object]] = []
    for s in sections:
        facts: dict[str, object] = {
            "student_value": s.evidence.chart.student_value,
            "recommended_value": s.evidence.chart.recommended_value,
            "unit": s.evidence.chart.unit,
            "mark_impact": s.evidence.metrics.mark_impact,
            "historical_comparison": s.evidence.historical_comparison,
        }
        clinical_follow_up_keys = {
            "prior_prescription_type",
            "prior_target_minutes",
            "prior_completed_minutes",
            "prior_compliance_status",
            "prior_outcome_status",
            "prior_error_rate",
            "current_error_rate",
        }
        for k, v in s.evidence.metrics.diagnostic_facts.items():
            if k not in clinical_follow_up_keys:
                facts[k] = v

        is_recurring = (
            s.recommendation.confidence_level is domain.ConfidenceLevel.CONFIRMED
            or s.recommendation.repetition_count > 1
        )
        proven_exams = (
            list(exam_titles) if (is_recurring and len(exam_titles) > 1) else []
        )

        cat_info = catalog_names.get(s.catalog_id) if catalog_names else None
        subject_name = cat_info[0] if cat_info else None
        topic_name = cat_info[1] if cat_info else None

        sec_metrics = s.evidence.metrics
        stability = sec_metrics.stability.value
        triggered_exams: list[str] = (
            list(sec_metrics.triggered_exams)
            if sec_metrics.triggered_exams
            else (
                proven_exams
                if proven_exams
                else ([primary_exam] if primary_exam else [])
            )
        )
        clean_exams: list[str] = list(sec_metrics.clean_exams)

        sec_entry: dict[str, object] = {
            "section_id": s.section_id,
            "catalog_scope": s.catalog_scope.value,
            "category": s.category.value,
            "pattern_type": s.pattern_type.value,
            "subject_name": subject_name,
            "topic_name": topic_name,
            "headline": s.headline,
            "confidence_level": s.recommendation.confidence_level.value,
            "repetition_count": s.recommendation.repetition_count,
            "stability": stability,
            "prescription_type": (
                s.recommendation.prescription_type.value
                if s.recommendation.prescription_type is not None
                else None
            ),
            "triggered_in_exams": triggered_exams,
            "clean_in_exams": clean_exams,
            "behavioral_facts": facts,
            "action_prescription": s.recommendation.action_text,
            "target_minutes": s.recommendation.target_minutes,
        }
        if "prior_prescription_type" in s.evidence.metrics.diagnostic_facts:
            sec_entry["clinical_follow_up"] = {
                "prior_prescription": s.evidence.metrics.diagnostic_facts.get(
                    "prior_prescription_type"
                ),
                "target_minutes": s.evidence.metrics.diagnostic_facts.get(
                    "prior_target_minutes"
                ),
                "completed_minutes": s.evidence.metrics.diagnostic_facts.get(
                    "prior_completed_minutes"
                ),
                "compliance": s.evidence.metrics.diagnostic_facts.get(
                    "prior_compliance_status"
                ),
                "outcome": s.evidence.metrics.diagnostic_facts.get(
                    "prior_outcome_status"
                ),
                "prior_error_rate": s.evidence.metrics.diagnostic_facts.get(
                    "prior_error_rate"
                ),
                "current_error_rate": s.evidence.metrics.diagnostic_facts.get(
                    "current_error_rate"
                ),
            }

        sections_data.append(sec_entry)

    period_days = (period_end - period_start).days + 1
    time_window = (
        "دو هفته اخیر" if period_days in (14, 15) else f"{period_days} روز اخیر"
    )
    payload_dict: dict[str, object] = {
        "student_name": student_name,
        "period_start": str(period_start),
        "period_end": str(period_end),
        "time_window": time_window,
        "has_habit_telemetry": has_habit_telemetry,
        "courses": courses_data,
        "sections": sections_data,
        "targeted_few_shot_examples": targeted_examples,
    }
    if exam_titles:
        payload_dict["all_recent_exams"] = list(exam_titles)

    return json.dumps(payload_dict, ensure_ascii=False, indent=2)
