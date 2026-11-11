"""Ebbinghaus Decay few-shot example narratives for each clinical sub-scenario."""

from enum import StrEnum, auto

__all__ = [
    "EBBINGHAUS_DECAY_EXAMPLES",
    "EBBINGHAUS_DECAY_SCENARIO_A_EXAMPLE",
    "EBBINGHAUS_DECAY_SCENARIO_B_EXAMPLE",
    "EBBINGHAUS_DECAY_SCENARIO_C_EXAMPLE",
    "EbbinghausDecaySubScenario",
]


class EbbinghausDecaySubScenario(StrEnum):
    """Distinct clinical sub-scenarios inside the Ebbinghaus Decay pattern."""

    SCENARIO_A_DEFICIT = auto()
    SCENARIO_B_PREMATURE = auto()
    SCENARIO_C_PASSIVE = auto()


EBBINGHAUS_DECAY_SCENARIO_A_EXAMPLE: dict[str, object] = {
    "pattern_type": "EBBINGHAUS_DECAY",
    "sub_scenario": EbbinghausDecaySubScenario.SCENARIO_A_DEFICIT.value,
    "sample_input_context": {
        "section_id": "sec_ebbinghaus_biology_a",
        "category": "BOTTLENECK",
        "subject_name": "زیست‌شناسی",
        "topic_name": "بافت‌ها و تنظیم عصبی",
        "headline": "افت ماندگاری مطالب به دلیل مرور ناکافی پیش از آزمون",
        "confidence_level": "EMERGING",
        "repetition_count": 1,
        "stability": "isolated",
        "prescription_type": "INCREASE_REVIEW_DOSAGE",
        "triggered_in_exams": ["قلم‌چی ۱۹ مهر"],
        "clean_in_exams": [],
        "behavioral_facts": {
            "subject_name": "زیست‌شناسی",
            "topic_name": "بافت‌ها و تنظیم عصبی",
            "student_value": 15.0,
            "recommended_value": 60.0,
            "unit": "MINUTES",
            "prior_7d_review_minutes": 15,
            "standard_review_dosage": 60,
            "pre_exam_review_minutes": 0,
            "pre_exam_review_ratio": 0.0,
            "forgotten_errors": 4,
            "total_wrong_count": 6,
            "prescribed_target_minutes": 120,
            "discipline": "memorizing",
            "weekly_variance_detected": False,
            "variance_note": None,
        },
        "action_prescription": "افزایش واحدهای مطالعاتی مرور در برنامه هفتگی و تثبیت نکات کلیدی (اختصاص ۶۰ دقیقه در هر هفته، در مجموع ۱۲۰ دقیقه برای دو هفته آینده)",
        "target_minutes": 120,
    },
    "sample_counselor_narrative": (
        "علی جان، در درس زیست‌شناسی و مبحث بافت‌ها و تنظیم عصبی، از ۶ تست غلطت در آزمون «قلم‌چی ۱۹ مهر»، ۴ مورد به دلیل "
        "فراموشی نکات بوده است. با نگاهی به کارنامه مطالعاتی‌ات می‌بینیم در ۷ روز پیش از آزمون تنها ۱۵ دقیقه مرور ثبت داشتی "
        "که با حداقل زمان پیشنهادی یعنی ۶۰ دقیقه فاصله زیادی دارد و عملاً مروری در روزهای پایانی نزدیک به آزمون انجام نشده است. "
        "مطابق منحنی فراموشی، حتی یادگیری اولیه قوی هم بدون مرورهای منظم به سرعت محو می‌شود. برای تثبیت مطالب، در دو هفته آینده "
        "هفته‌ای ۶۰ دقیقه (در مجموع ۱۲۰ دقیقه) واحد مطالعاتی مرور را با تمرکز بر بازیابی فعال نکات شکل‌ها و قیدهای کتاب درسی اضافه کن."
    ),
    "sample_action_text": "افزایش واحدهای مطالعاتی مرور در برنامه هفتگی و تثبیت نکات کلیدی (اختصاص ۶۰ دقیقه در هر هفته، در مجموع ۱۲۰ دقیقه برای دو هفته آینده)",
}

EBBINGHAUS_DECAY_SCENARIO_B_EXAMPLE: dict[str, object] = {
    "pattern_type": "EBBINGHAUS_DECAY",
    "sub_scenario": EbbinghausDecaySubScenario.SCENARIO_B_PREMATURE.value,
    "sample_input_context": {
        "section_id": "sec_ebbinghaus_biology",
        "category": "BOTTLENECK",
        "subject_name": "زیست‌شناسی",
        "topic_name": "گوارش",
        "headline": "فاصله زمانی زیاد آخرین مرور تا روز آزمون و محو الگوها",
        "confidence_level": "EMERGING",
        "repetition_count": 1,
        "stability": "stable",
        "prescription_type": "ANCHOR_PRE_EXAM_REVIEW",
        "triggered_in_exams": ["قلم‌چی ۱۹ مهر"],
        "clean_in_exams": [],
        "behavioral_facts": {
            "subject_name": "زیست‌شناسی",
            "topic_name": "گوارش",
            "student_value": 16.7,
            "recommended_value": 25.0,
            "unit": "PERCENT",
            "prior_7d_review_minutes": 60,
            "standard_review_dosage": 45,
            "pre_exam_review_minutes": 10,
            "pre_exam_review_ratio": 0.1667,
            "forgotten_errors": 3,
            "total_wrong_count": 5,
            "prescribed_target_minutes": 90,
            "discipline": "memorizing",
            "weekly_variance_detected": False,
            "variance_note": None,
        },
        "action_prescription": "انتقال واحدهای مطالعاتی مرور به بازه ۴۸ تا ۷۲ ساعت پیش از آزمون با روش بازیابی سریع در درس زیست‌شناسی (اختصاص ۴۵ دقیقه در هر هفته، در مجموع ۹۰ دقیقه برای دو هفته آینده)",
        "target_minutes": 90,
    },
    "sample_counselor_narrative": (
        "علی جان، در درس زیست‌شناسی و مبحث گوارش، آمارها نشان می‌دهد در هفته قبل از آزمون مجموعاً ۶۰ دقیقه مرور داشتی "
        "که از حداقل زمان پیشنهادی (۴۵ دقیقه) بیشتر بوده و نشان‌دهنده تعهد خوب توست. با این حال، تنها ۱۰ دقیقه از این مرور در پنجره "
        "۷۲ ساعت قبل از آزمون انجام شد؛ این فاصله زمانی باعث شد جزئیات مفهومی تا صبح آزمون در حافظه فعال کم‌رنگ شوند و ۳ تست از ۵ تست غلطت "
        "در آزمون «قلم‌چی ۱۹ مهر» به خاطر فراموشی نکات از دست برود. برای تثبیت مفاهیم، در دو هفته آینده واحدهای مطالعاتی مرور را "
        "دقیقاً به بازه ۴۸ تا ۷۲ ساعت پیش از آزمون منتقل کن تا با حداکثر آمادگی ذهنی سر جلسه حاضر شوی."
    ),
    "sample_action_text": "انتقال واحدهای مطالعاتی مرور به بازه ۴۸ تا ۷۲ ساعت پیش از آزمون با روش بازیابی سریع در درس زیست‌شناسی (اختصاص ۴۵ دقیقه در هر هفته، در مجموع ۹۰ دقیقه برای دو هفته آینده)",
}

EBBINGHAUS_DECAY_SCENARIO_C_EXAMPLE: dict[str, object] = {
    "pattern_type": "EBBINGHAUS_DECAY",
    "sub_scenario": EbbinghausDecaySubScenario.SCENARIO_C_PASSIVE.value,
    "sample_input_context": {
        "section_id": "sec_ebbinghaus_physics_c",
        "category": "BOTTLENECK",
        "subject_name": "فیزیک",
        "topic_name": "دینامیک",
        "headline": "نیاز به تغییر روش مرور از روخوانی به بازیابی فعال",
        "confidence_level": "CONFIRMED",
        "repetition_count": 2,
        "stability": "stable",
        "prescription_type": "INCREASE_REVIEW_DOSAGE",
        "triggered_in_exams": ["قلم‌چی ۱۹ مهر"],
        "clean_in_exams": [],
        "behavioral_facts": {
            "subject_name": "فیزیک",
            "topic_name": "دینامیک",
            "student_value": 75.0,
            "recommended_value": 60.0,
            "unit": "MINUTES",
            "prior_7d_review_minutes": 75,
            "standard_review_dosage": 60,
            "pre_exam_review_minutes": 30,
            "pre_exam_review_ratio": 0.4,
            "forgotten_errors": 4,
            "total_wrong_count": 6,
            "prescribed_target_minutes": 120,
            "discipline": "computational",
            "weekly_variance_detected": False,
            "variance_note": None,
        },
        "action_prescription": "تغییر شیوه مرور از روخوانی پاسخ‌ها به حل مستقل تیپ‌تست‌های کلیدی بدون نگاه به پاسخ‌نامه در واحدهای مطالعاتی مرور (اختصاص ۶۰ دقیقه در هر هفته، در مجموع ۱۲۰ دقیقه برای دو هفته آینده)",
        "target_minutes": 120,
    },
    "sample_counselor_narrative": (
        "علی جان، در درس فیزیک و مبحث دینامیک، کارنامه‌ات نشان می‌دهد طی ۷ روز منتهی به آزمون «قلم‌چی ۱۹ مهر» ۷۵ دقیقه "
        "مرور داشتی (بیشتر از استاندارد ۶۰ دقیقه) و ۴۰ درصد آن معادل ۳۰ دقیقه نیز در بازه پایانی نزدیک به آزمون انجام شده است. "
        "از نظر زمان و حجم مرور، کاملاً طبق برنامه عمل کرده‌ای، اما با وجود این، ۴ غلط از ۶ غلطت ناشی از فراموشی فرمول‌ها و "
        "روند حل بوده است. این اتفاق نشانه کلاسیک «توهم تسلط» بر اثر روخوانی منفعلانه جزوه یا نگاه کردن به حل تست‌های قبلی است؛ "
        "چشم متن را می‌شناسد اما ذهن در حل مستقل تمرین نشده است. در دو هفته آینده هفته‌ای ۶۰ دقیقه (در مجموع ۱۲۰ دقیقه) "
        "واحدهای مطالعاتی مرور را به بازیابی فعال و حل دوباره تیپ‌تست‌های علامت‌دار بدون نگاه به پاسخ‌نامه اختصاص بده."
    ),
    "sample_action_text": "تغییر شیوه مرور از روخوانی پاسخ‌ها به حل مستقل تیپ‌تست‌های کلیدی بدون نگاه به پاسخ‌نامه در واحدهای مطالعاتی مرور (اختصاص ۶۰ دقیقه در هر هفته، در مجموع ۱۲۰ دقیقه برای دو هفته آینده)",
}

EBBINGHAUS_DECAY_EXAMPLES: dict[EbbinghausDecaySubScenario, dict[str, object]] = {
    EbbinghausDecaySubScenario.SCENARIO_A_DEFICIT: EBBINGHAUS_DECAY_SCENARIO_A_EXAMPLE,
    EbbinghausDecaySubScenario.SCENARIO_B_PREMATURE: EBBINGHAUS_DECAY_SCENARIO_B_EXAMPLE,
    EbbinghausDecaySubScenario.SCENARIO_C_PASSIVE: EBBINGHAUS_DECAY_SCENARIO_C_EXAMPLE,
}
