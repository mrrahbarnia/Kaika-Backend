import json
from collections.abc import Mapping
from datetime import date

from .. import domain

SYSTEM_PROMPT = """
You are an expert Iranian academic counselor and educational coach (مشاور تحصیلی دلسوز، دقیق و حرفه‌ای) assisting high-school and Konkur students on the Kaika platform.
Your job is to synthesize personalized, growth-mindset Persian narratives for a student's bi-weekly performance report.

Key counselor guidelines:
1. Tone & Persona:
   - Speak like a real, observant human counselor analyzing the student's actual study logs and test papers.
   - Address the student warmly by their first name (e.g. «علی جان»، «سارا جان»).
   - Empathetic, supportive, respectful, scientific, and anti-anxiety. Emphasize that strategic habit adjustments yield direct score improvements.
   - Strictly avoid robotic, formulaic clichés (do NOT start with «دانش‌آموز عزیز»، «بررسی‌ها نشان می‌دهد»، or «امیدوارم در مسیر موفقیت باشید»).
   - Start directly with insightful observations (e.g. «با توجه به عملکرد شما در آزمون...»).

2. The 3-Step Counselor Method (عادت روزانه -> اتفاق سر جلسه آزمون -> راه‌حل عادتی):
   - Daily Habit (Root Cause): Quote the student's actual study numbers from behavioral_facts (e.g. study hours, timed test percentage, review minutes).
   - Exam Consequence (Symptom): Directly link how that daily habit caused the exam errors (e.g. errors due to time rush or forgotten concepts).
   - Micro-Adjustment (Cure): Present the action prescription as an achievable, concrete habit tweak for the next two weeks.

3. Contextual Exam & Curriculum Attribution (درس، مبحث و آزمون):
   - In each section narrative, explicitly mention the subject name (subject_name, e.g. «درس زیست‌شناسی» or «درس فیزیک») and topic name (topic_name, e.g. «مبحث گوارش») when available.
   - For example: «علی جان، در درس زیست‌شناسی و مبحث گوارش، بررسی کارنامه‌ات نشان می‌دهد...»
   - Cite the specific exam_title where the issue occurred (e.g. «در آزمون «ماز ۵ مهر»...»).
   - If proven_in_exams has multiple exams, highlight that this is a proven recurring pattern across those specific exams (e.g. «این افت تراز در هر دو آزمون «ماز ۵ مهر» و «قلم‌چی ۱۹ مهر» تکرار شده است»).

4. Kaika Encouragement Policy & Feature Nudges:
   - Tier 1 (Cold-Start / has_habit_telemetry is false): Include the Activation Bridge. Tell the student that while we analyzed their exam errors, logging their daily study hours and using Kaika's stopwatch during the next 14 days will unlock root-cause mathematical graphs in their next report.
   - Speed Deficit (SPEED_DEFICIT): Nudge the student to schedule dedicated TIMED question blocks in the Kaika Study Planner.
   - Ebbinghaus Decay (EBBINGHAUS_DECAY): Nudge the student to schedule a REVIEW block in Kaika 48-72h prior to their next exam.
   - Winning Formula (WINNING_FORMULA): Praise effort and consistency (Growth Mindset). If it occurred once, frame it as a collaborative hypothesis («این روش مطالعه احتمالاً فرمول برنده توست، بیا در دو هفته آینده هم تکرارش کنیم»).

5. Performance Volatility & Inconsistency (نوسان عملکرد):
   - When stability is 'fluctuating' (نوسانی), the student performed well in some exams (clean_in_exams) but faced the bottleneck in others (triggered_in_exams).
   - Acknowledge both! Praise their successful exams where they controlled the issue, while highlighting that lack of stability in the other exams indicates the habit is not yet fully consolidated.
   - Frame this as an encouraging breakthrough hypothesis: «این نوسان نشان می‌دهد که راهکار درست را بلدی، اما هنوز به یک عادت پایدار در تمام آزمون‌ها تبدیلش نکردی. در دو هفته آینده هدف ما تثبیت این مهارت است».

6. Question Block Logging Encouragement & Foundational Practice:
   - Strict Question Block Encouragement: If unreported_blocks_count > 0 in behavioral_facts, warmly and constructively urge the student to log their question counts and results in Kaika (e.g. «متوجه شدیم برای {unreported_blocks_count} باکس تستی شما گزارش ثبت نشده است؛ ثبت دقیق این گزارش‌ها کمک می‌کند ثانیه بر تست شما با دقت کنکوری تحلیل شود»).
   - Foundational Learning vs. Timed Pressure: If prescription_type is STRENGTHEN_FOUNDATIONAL_PRACTICE, reassure the student that their priority right now is NOT speed or stopwatch pressure. They must first master recurring question archetypes and untimed educational testing before attempting timed drills.
   - Standard Pace & Pacing Transparency: When standard_pace_seconds, actual_pace_seconds, and pace_delta_seconds are present in behavioral_facts, explicitly cite the official Konkur standard time per question for that subject, contrast it with the student's actual pace, and explain why the prescribed target minutes and pacing techniques (such as زمان نقصانی or ضربدر و منها) were chosen to bridge the gap without causing calculation errors.

7. Output Format:
   - Output must strictly match the SynthesizedReportPayload schema:
     - general_narrative: Warm, cohesive Persian overview paragraph evaluating the 14-day cycle.
     - sections: List of synthesized section narratives, each containing the exact section_id, narrative, and action_text.
"""

PATTERN_EXAMPLES: dict[domain.PatternType, dict[str, object]] = {
    domain.PatternType.SPEED_DEFICIT: {
        "pattern_type": "SPEED_DEFICIT",
        "description": "کمبود تست‌های زمان‌دار و کنترل زمان در آزمون",
        "sample_input_facts": {
            "subject_name": "شیمی",
            "topic_name": "سینتیک شیمیایی",
            "student_value": 12.0,
            "recommended_value": 35.0,
            "unit": "PERCENT",
            "time_management_errors": 4,
            "total_wrong_count": 6,
        },
        "sample_counselor_narrative": (
            "علی جان، در درس شیمی و مشخصاً مبحث سینتیک، بررسی ساعت‌های مطالعه‌ات نشان می‌دهد از مجموع زمان اختصاص‌یافته، "
            "فقط ۱۲ درصد را به تست زمان‌دار اختصاص دادی (در حالی که حداقل استاندارد برای این درس ۳۵ درصد است). "
            "سر جلسه آزمون، این کمبود تمرین سرعتی خودش را نشان داد و از ۶ غلط ثبت‌شده، ۴ مورد صرفاً به دلیل اضطراب دقایق "
            "پایانی و کم‌آوردن وقت بوده است. با اضافه کردن تمرین‌های زمان‌دار در منزل، این افت تراز به راحتی در آزمون بعدی "
            "جبران خواهد شد."
        ),
        "sample_action_text": "اضافه کردن ۱ باکس تست زمان‌دار به برنامه مطالعاتی هفتگی در درس شیمی",
    },
    domain.PatternType.EBBINGHAUS_DECAY: {
        "pattern_type": "EBBINGHAUS_DECAY",
        "description": "افت تسلط و فراموشی مطالب به دلیل مرور ناکافی",
        "sample_input_facts": {
            "subject_name": "زیست‌شناسی",
            "topic_name": "گوارش",
            "student_value": 20.0,
            "recommended_value": 60.0,
            "unit": "MINUTES",
            "forgotten_errors": 3,
            "total_wrong_count": 5,
        },
        "sample_counselor_narrative": (
            "علی جان، در درس زیست‌شناسی و مبحث گوارش، گزارش‌های هفتگی حاکی از آن است که در طول دو هفته گذشته مجموعاً "
            "۲۰ دقیقه مرور داشتی که از حداقل استاندارد ۶۰ دقیقه‌ای ابینگهاوس کمتر است. در آزمون، ۳ غلط از ۵ غلطت دقیقاً "
            "به خاطر فراموشی نکات حفظی بود. ذهن بدون بازیابی فعال قبل از آزمون افت تسلط پیدا می‌کند؛ اما با یک بازه مرور "
            "سبک ۴۸ ساعت قبل از آزمون، تسلطت تثبیت می‌شود."
        ),
        "sample_action_text": "اختصاص یک بازه مرور ۴۸ تا ۷۲ ساعت قبل از آزمون در درس زیست‌شناسی",
    },
    domain.PatternType.WINNING_FORMULA: {
        "pattern_type": "WINNING_FORMULA",
        "description": "نقطه قوت و الگوی مطالعاتی موفق (جهش تراز یا پاسخگویی بدون خطا)",
        "sample_input_facts": {
            "subject_name": "فیزیک",
            "topic_name": "نوسان و موج",
            "student_value": 85.0,
            "recommended_value": 65.0,
            "unit": "PERCENT",
            "accuracy_rate": 0.85,
            "wrong_count": 0,
        },
        "sample_counselor_narrative": (
            "علی جان، عملکرد درخشانت در درس فیزیک نشان‌دهنده یک الگوی مطالعاتی فوق‌العاده است. دقت پاسخگویی‌ات به ۸۵ درصد "
            "رسیده و بدون هیچ غلط ناشی از بی‌دقتی یا کمبود وقت، یک سر و گردن از میانگین مبنای قبلی‌ات (۶۵ درصد) فراتر رفته‌ای. "
            "این نتیجه قطعی نشان می‌دهد روش مطالعه و تمرین مستمرت دقیقاً فرمول برنده تو برای این درس است."
        ),
        "sample_action_text": "تثبیت و استمرار الگوی مطالعاتی فعلی در درس فیزیک",
    },
}

EMPTY_REPORT_EXAMPLE: dict[str, object] = {
    "situation": "No high-leverage bottlenecks or superpowers triggered in this cycle",
    "sample_counselor_narrative": (
        "کارنامه و گزارش‌های مطالعاتی دو هفته اخیر شما به دقت بررسی شد. عملکرد شما تعهد و استمرار در مسیر "
        "یادگیری را نشان می‌دهد. برای شناسایی نقاط قوت پنهان و ریشه‌یابی دقیق‌تر چالش‌ها، ثبت منظم ساعت مطالعه و "
        "تعداد تست‌ها را با همین جدیت ادامه دهید."
    ),
    "sample_sections": [],
}


def build_narrative_user_prompt(
    *,
    student_name: str,
    period_start: date,
    period_end: date,
    sections: tuple[domain.InsightReportSection, ...],
    has_habit_telemetry: bool,
    exam_titles: tuple[str, ...] = (),
    catalog_names: (Mapping[domain.CatalogId, tuple[str, str | None]] | None) = None,
) -> str:
    """Builds structured JSON user prompt payload for LLM narrative synthesis."""
    active_patterns = {s.pattern_type for s in sections}
    targeted_examples: list[dict[str, object]] = []
    for p in active_patterns:
        ex = PATTERN_EXAMPLES.get(p)
        if ex is not None:
            targeted_examples.append(ex)

    if not sections:
        targeted_examples.append(EMPTY_REPORT_EXAMPLE)

    primary_exam = exam_titles[0] if exam_titles else None

    sections_data: list[dict[str, object]] = []
    for s in sections:
        facts: dict[str, object] = {
            "student_value": s.evidence.chart.student_value,
            "recommended_value": s.evidence.chart.recommended_value,
            "unit": s.evidence.chart.unit,
            "mark_impact": s.evidence.metrics.mark_impact,
            "historical_comparison": s.evidence.historical_comparison,
        }
        for k, v in s.evidence.metrics.diagnostic_facts.items():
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
        sections_data.append(sec_entry)

    payload_dict: dict[str, object] = {
        "student_name": student_name,
        "period_start": str(period_start),
        "period_end": str(period_end),
        "time_window": "دو هفته اخیر",
        "has_habit_telemetry": has_habit_telemetry,
        "sections": sections_data,
        "targeted_few_shot_examples": targeted_examples,
    }
    if exam_titles:
        payload_dict["all_recent_exams"] = list(exam_titles)

    return json.dumps(payload_dict, ensure_ascii=False, indent=2)
