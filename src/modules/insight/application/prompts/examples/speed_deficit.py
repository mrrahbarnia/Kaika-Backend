"""Speed Deficit few-shot example narratives for each clinical sub-scenario."""

from enum import StrEnum, auto

__all__ = [
    "SPEED_DEFICIT_DIFFICULTY_GAP_EXAMPLE",
    "SPEED_DEFICIT_EXAMPLES",
    "SPEED_DEFICIT_FALLBACK_EXAMPLE",
    "SPEED_DEFICIT_FOUNDATIONAL_EXAMPLE",
    "SPEED_DEFICIT_TIER_1_EXAMPLE",
    "SPEED_DEFICIT_TIER_2_EXAMPLE",
    "SPEED_DEFICIT_TIER_3_EXAMPLE",
    "SpeedDeficitSubScenario",
]


class SpeedDeficitSubScenario(StrEnum):
    """Distinct clinical sub-scenarios inside the Speed Deficit pattern."""

    FOUNDATIONAL = auto()
    DIFFICULTY_GAP = auto()
    TIER_1 = auto()
    TIER_2 = auto()
    TIER_3 = auto()
    FALLBACK = auto()


SPEED_DEFICIT_FOUNDATIONAL_EXAMPLE: dict[str, object] = {
    "pattern_type": "SPEED_DEFICIT",
    "sub_scenario": SpeedDeficitSubScenario.FOUNDATIONAL.value,
    "sample_input_context": {
        "section_id": "sec_speed_math_foundational",
        "category": "BOTTLENECK",
        "subject_name": "ریاضی",
        "topic_name": "حد و پیوستگی",
        "headline": "نیاز به تقویت یادگیری مفهومی و تست آموزشی یا تمرینی قبل از تست زمان‌دار",
        "confidence_level": "EMERGING",
        "repetition_count": 1,
        "stability": "isolated",
        "prescription_type": "STRENGTHEN_FOUNDATIONAL_PRACTICE",
        "triggered_in_exams": ["قلم‌چی ۱۹ مهر"],
        "clean_in_exams": [],
        "behavioral_facts": {
            "subject_name": "ریاضی",
            "topic_name": "حد و پیوستگی",
            "student_value": 38.0,
            "recommended_value": 50.0,
            "unit": "PERCENT",
            "foundational_accuracy": 38.0,
            "actual_pace_seconds": None,
            "standard_pace_seconds": 90,
            "pace_delta_seconds": None,
            "pace_ratio": None,
            "stepped_target_pace_seconds": None,
            "time_management_errors": 3,
            "total_wrong_count": 7,
            "prescribed_target_minutes": 90,
            "unreported_blocks_count": 0,
            "discipline": "computational",
            "weekly_variance_detected": False,
            "variance_note": None,
        },
        "action_prescription": "تمرکز بر حل تست‌های آموزشی یا تمرینی بدون در نظر گرفتن زمان جهت تثبیت مفاهیم و الگوهای حل (اختصاص ۴۵ دقیقه در هر هفته، در مجموع ۹۰ دقیقه برای دو هفته آینده)",
        "target_minutes": 90,
    },
    "sample_counselor_narrative": (
        "علی جان، در درس ریاضی و مبحث حد و پیوستگی، تحلیل آزمون «قلم‌چی ۱۹ مهر» نشان می‌دهد از ۷ تست غلط ثبت‌شده، "
        "۳ مورد به کمبود وقت و مدیریت زمان مرتبط بوده است، اما پیش از ورود به تمرین سرعت، شاخص دقت پایه‌ای تو "
        "در این درس ۳۸ درصد است که از آستانه حداقل ۵۰ درصد برای تست‌زنی زمان‌دار پایین‌تر قرار دارد. وقتی تسلط مفهومی "
        "هنوز به تثبیت کامل نرسیده است، فشار زمان‌سنج باعث تردید در انتخاب راه‌حل و هدررفت دقایق جلسه می‌شود. بنابراین "
        "در دو هفته آینده موقتاً تست زمان‌دار را کنار بگذار و هفته‌ای ۴۵ دقیقه (در مجموع ۹۰ دقیقه) را به حل تست‌های "
        "آموزشی یا تمرینی بدون در نظر گرفتن زمان و تحلیل دقیق پاسخ‌نامه اختصاص بده تا پس از عبور از مرز ۵۰ درصد، وارد فاز سرعت‌گیری شویم."
    ),
}

SPEED_DEFICIT_TIER_1_EXAMPLE: dict[str, object] = {
    "pattern_type": "SPEED_DEFICIT",
    "sub_scenario": SpeedDeficitSubScenario.TIER_1.value,
    "sample_input_context": {
        "section_id": "sec_speed_physics_t1",
        "category": "BOTTLENECK",
        "subject_name": "فیزیک",
        "topic_name": "حرکت‌شناسی",
        "headline": "بهبود سرعت تست‌زنی با زمان نقصانی",
        "confidence_level": "EMERGING",
        "repetition_count": 1,
        "stability": "isolated",
        "prescription_type": "ADD_TIMED_TESTS",
        "triggered_in_exams": ["قلم‌چی ۱۹ مهر"],
        "clean_in_exams": [],
        "behavioral_facts": {
            "subject_name": "فیزیک",
            "topic_name": "حرکت‌شناسی",
            "student_value": 96.0,
            "recommended_value": 80.0,
            "unit": "SECONDS_PER_QUESTION",
            "actual_pace_seconds": 96.0,
            "standard_pace_seconds": 80,
            "pace_delta_seconds": 16.0,
            "pace_ratio": 1.2,
            "stepped_target_pace_seconds": None,
            "foundational_accuracy": None,
            "time_management_errors": 2,
            "total_wrong_count": 4,
            "prescribed_target_minutes": 60,
            "unreported_blocks_count": 0,
            "discipline": "computational",
            "weekly_variance_detected": False,
            "variance_note": None,
        },
        "action_prescription": "اجرای تست‌های زمان‌دار در واحدهای تستی بر اساس زمان استاندارد (۸۰ ثانیه) و تمرین زمان نقصانی (اختصاص ۳۰ دقیقه در هر هفته، در مجموع ۶۰ دقیقه برای دو هفته آینده)",
        "target_minutes": 60,
    },
    "sample_counselor_narrative": (
        "علی جان، در درس فیزیک و مبحث حرکت‌شناسی، پایه علمی و ریتم حل تست تو به استاندارد کنکور بسیار نزدیک است؛ "
        "میانگین زمان هر تستت ۹۶ ثانیه بوده که تنها ۱۶ ثانیه با استاندارد ۸۰ ثانیه‌ای این درس فاصله دارد. با این حال، "
        "همین اختلاف جزئی در آزمون «قلم‌چی ۱۹ مهر» موجب ۲ غلط مدیریت زمان از مجموع ۴ غلط تو شده است. از آنجا که تسلطت "
        "مناسب است و فقط به بهبود سرعت نیاز داری، در دو هفته آینده هفته‌ای ۳۰ دقیقه (در مجموع ۶۰ دقیقه) را در واحدهای تستی "
        "زمان‌دار بر اساس زمان استاندارد (۸۰ ثانیه) و با روش «زمان نقصانی» تمرین کن تا سرعت انتقالت روی استاندارد قفل شود."
    ),
}

SPEED_DEFICIT_TIER_2_EXAMPLE: dict[str, object] = {
    "pattern_type": "SPEED_DEFICIT",
    "sub_scenario": SpeedDeficitSubScenario.TIER_2.value,
    "sample_input_context": {
        "section_id": "sec_speed_chemistry",
        "category": "BOTTLENECK",
        "subject_name": "شیمی",
        "topic_name": "سینتیک شیمیایی",
        "headline": "بهبود پله‌ای سرعت تست‌زنی و مدیریت زمان",
        "confidence_level": "CONFIRMED",
        "repetition_count": 2,
        "stability": "stable",
        "prescription_type": "ADD_TIMED_TESTS",
        "triggered_in_exams": ["قلم‌چی ۱۹ مهر"],
        "clean_in_exams": [],
        "behavioral_facts": {
            "subject_name": "شیمی",
            "topic_name": "سینتیک شیمیایی",
            "student_value": 85.0,
            "recommended_value": 60.0,
            "unit": "SECONDS_PER_QUESTION",
            "actual_pace_seconds": 85.0,
            "standard_pace_seconds": 60,
            "pace_delta_seconds": 25.0,
            "pace_ratio": 1.42,
            "stepped_target_pace_seconds": 75,
            "time_management_errors": 4,
            "total_wrong_count": 6,
            "prescribed_target_minutes": 60,
            "unreported_blocks_count": 1,
            "discipline": "computational",
            "weekly_variance_detected": False,
            "variance_note": None,
        },
        "action_prescription": "کاهش پله‌ای زمان حل تست به سمت ۷۵ ثانیه در واحدهای تستی و تمرین استراتژی ضربدر و منها (اختصاص ۳۰ دقیقه در هر هفته، در مجموع ۶۰ دقیقه برای دو هفته آینده)",
        "target_minutes": 60,
    },
    "sample_counselor_narrative": (
        "علی جان، در درس شیمی و مبحث سینتیک، تحلیل گزارش‌های مطالعاتی‌ات نشان می‌دهد میانگین زمان صرف‌شده برای هر تست "
        "۸۵ ثانیه بوده است، در حالی که استاندارد مصوب کنکور برای شیمی ۶۰ ثانیه است. این اختلاف ریتم ۲۵ ثانیه‌ای در آزمون "
        "«قلم‌چی ۱۹ مهر» خود را نشان داد و از ۶ غلط ثبت‌شده در این درس، ۴ غلط مستقیماً ناشی از کمبود زمان و اضطراب دقایق پایانی بود. "
        "پرش ناگهانی به ریتم ۶۰ ثانیه ممکن است باعث افت دقت محاسباتی شود؛ بنابراین برای دو هفته آینده، هدف‌گذاری پله‌ای ما رسیدن به ۷۵ ثانیه "
        "با اجرای استراتژی ضربدر و منها در واحدهای تستی زمان‌دار است. همچنین با توجه به اینکه برای ۱ واحد تستی گزارشی ثبت نشده بود، "
        "ثبت دقیق تعداد تست‌ها در کایکا به ما کمک می‌کند سرعت واقعی‌ات را با دقت کنکوری تحلیل کنیم."
    ),
}

SPEED_DEFICIT_TIER_3_EXAMPLE: dict[str, object] = {
    "pattern_type": "SPEED_DEFICIT",
    "sub_scenario": SpeedDeficitSubScenario.TIER_3.value,
    "sample_input_context": {
        "section_id": "sec_speed_math_t3",
        "category": "BOTTLENECK",
        "subject_name": "ریاضی",
        "topic_name": "تابع و مثلثات",
        "headline": "چالش جدی در سرعت حل و نیاز به تسلط بر الگوهای تست",
        "confidence_level": "CONFIRMED",
        "repetition_count": 2,
        "stability": "stable",
        "prescription_type": "STRENGTHEN_FOUNDATIONAL_PRACTICE",
        "triggered_in_exams": ["قلم‌چی ۱۹ مهر"],
        "clean_in_exams": [],
        "behavioral_facts": {
            "subject_name": "ریاضی",
            "topic_name": "تابع و مثلثات",
            "student_value": 171.0,
            "recommended_value": 90.0,
            "unit": "SECONDS_PER_QUESTION",
            "actual_pace_seconds": 171.0,
            "standard_pace_seconds": 90,
            "pace_delta_seconds": 81.0,
            "pace_ratio": 1.9,
            "stepped_target_pace_seconds": None,
            "foundational_accuracy": None,
            "time_management_errors": 5,
            "total_wrong_count": 7,
            "prescribed_target_minutes": 120,
            "unreported_blocks_count": 0,
            "discipline": "computational",
            "weekly_variance_detected": False,
            "variance_note": None,
        },
        "action_prescription": "حل مجموعه‌های تستی با زمان آزاد در واحدهای تستی برای یادگیری تیپ‌بندی و افزایش سرعت محاسبات (اختصاص ۶۰ دقیقه در هر هفته، در مجموع ۱۲۰ دقیقه برای دو هفته آینده)",
        "target_minutes": 120,
    },
    "sample_counselor_narrative": (
        "علی جان، در درس ریاضی و مبحث تابع و مثلثات، میانگین زمان حل هر تستت ۱۷۱ ثانیه است که حدود ۱٫۹ برابر "
        "استاندارد ۹۰ ثانیه‌ای این درس (۸۱ ثانیه کندتر) محسوب می‌شود. این فاصله زیاد در آزمون «قلم‌چی ۱۹ مهر» فشار سنگینی "
        "ایجاد کرده و ۵ مورد از ۷ تست غلط تو به دلیل کمبود وقت بوده است. در این سطح از فاصله سرعت، تمرین با زمان‌سنج سخت‌گیرانه "
        "نه تنها سرعت را بالا نمی‌برد، بلکه موجب شتاب‌زدگی و خطای محاسباتی می‌شود؛ ریشه اصلی معمولاً مکث در تشخیص تیپ سؤال و "
        "کندی مسیر حل است. در دو هفته آینده، هفته‌ای ۶۰ دقیقه (در مجموع ۱۲۰ دقیقه) را در واحدهای تستی با زمان آزاد، به حل "
        "مجموعه‌های موضوعی برای تسلط بر تیپ‌بندی سؤالات و روان‌سازی محاسبات اختصاص بده."
    ),
}

SPEED_DEFICIT_FALLBACK_EXAMPLE: dict[str, object] = {
    "pattern_type": "SPEED_DEFICIT",
    "sub_scenario": SpeedDeficitSubScenario.FALLBACK.value,
    "sample_input_context": {
        "section_id": "sec_speed_physics_fallback",
        "category": "BOTTLENECK",
        "subject_name": "فیزیک",
        "topic_name": "الکتریسیته ساکن",
        "headline": "کمبود تست‌های زمان‌دار و کنترل زمان",
        "confidence_level": "EMERGING",
        "repetition_count": 1,
        "stability": "isolated",
        "prescription_type": "ADD_TIMED_TESTS",
        "triggered_in_exams": ["قلم‌چی ۱۹ مهر"],
        "clean_in_exams": [],
        "behavioral_facts": {
            "subject_name": "فیزیک",
            "topic_name": "الکتریسیته ساکن",
            "student_value": 0.0,
            "recommended_value": 80.0,
            "unit": "SECONDS_PER_QUESTION",
            "actual_pace_seconds": None,
            "standard_pace_seconds": 80,
            "pace_delta_seconds": None,
            "pace_ratio": None,
            "stepped_target_pace_seconds": None,
            "foundational_accuracy": None,
            "time_management_errors": 3,
            "total_wrong_count": 5,
            "prescribed_target_minutes": 60,
            "unreported_blocks_count": 2,
            "discipline": "computational",
            "weekly_variance_detected": False,
            "variance_note": None,
        },
        "action_prescription": "ثبت دقیق گزارش واحدهای تستی در برنامه و اختصاص ۳۰ دقیقه در هر هفته، در مجموع ۶۰ دقیقه برای دو هفته آینده به تست‌های زمان‌دار",
        "target_minutes": 60,
    },
    "sample_counselor_narrative": (
        "علی جان، در درس فیزیک و مبحث الکتریسیته ساکن، در آزمون «قلم‌چی ۱۹ مهر» از ۵ تست غلطت، ۳ غلط مستقیماً ناشی از کمبود زمان "
        "و فشار وقت در جلسه بوده است. بررسی گزارش‌های هفته‌ات نشان می‌دهد هیچ واحد تست زمان‌دار با گزارش سرعت در این درس ثبت "
        "نشده و سرعت حل واقعی‌ات برای مقایسه با استاندارد ۸۰ ثانیه‌ای فیزیک قابل محاسبه نبوده است. وقتی در طول هفته تمرین تست‌زنی "
        "با محدودیت زمانی انجام نشود، ذهن سر جلسه آزمون ناگهان با شوک شمارش معکوس روبه‌رو می‌شود. برای دو هفته آینده، هفته‌ای "
        "۳۰ دقیقه (در مجموع ۶۰ دقیقه) را به واحدهای تستی زمان‌دار اختصاص بده و تعداد تست‌های ۲ واحد تستی ثبت‌نشده و واحدهای جدید "
        "را دقیق در کایکا وارد کن تا سرعت واقعی‌ات سنجیده شود."
    ),
}

SPEED_DEFICIT_DIFFICULTY_GAP_EXAMPLE: dict[str, object] = {
    "pattern_type": "SPEED_DEFICIT",
    "sub_scenario": SpeedDeficitSubScenario.DIFFICULTY_GAP.value,
    "sample_input_context": {
        "section_id": "sec_speed_biology_diff_gap",
        "category": "BOTTLENECK",
        "subject_name": "زیست‌شناسی",
        "topic_name": "تنفس سلولی",
        "headline": "تفاوت سطح دشواری تست‌های تمرینی با آزمون و نیاز به تست زمان‌دار چالشی",
        "confidence_level": "EMERGING",
        "repetition_count": 1,
        "stability": "isolated",
        "prescription_type": "ADD_TIMED_TESTS",
        "triggered_in_exams": ["قلم‌چی ۱۹ مهر"],
        "clean_in_exams": [],
        "behavioral_facts": {
            "subject_name": "زیست‌شناسی",
            "topic_name": "تنفس سلولی",
            "student_value": 50.0,
            "recommended_value": 60.0,
            "unit": "SECONDS_PER_QUESTION",
            "actual_pace_seconds": 50.0,
            "standard_pace_seconds": 60,
            "pace_delta_seconds": -10.0,
            "pace_ratio": 0.83,
            "stepped_target_pace_seconds": None,
            "foundational_accuracy": None,
            "time_management_errors": 4,
            "total_wrong_count": 6,
            "prescribed_target_minutes": 60,
            "unreported_blocks_count": 0,
            "discipline": "memorizing",
            "weekly_variance_detected": False,
            "variance_note": None,
        },
        "action_prescription": "اجرای تست‌های زمان‌دار با سوالات سطح آزمون و چالشی بر اساس زمان استاندارد (۶۰ ثانیه) (اختصاص ۳۰ دقیقه در هر هفته، در مجموع ۶۰ دقیقه برای دو هفته آینده)",
        "target_minutes": 60,
    },
    "sample_counselor_narrative": (
        "علی جان، در درس زیست‌شناسی و مبحث تنفس سلولی، نکته بسیار جالبی در گزارش‌هایت دیده می‌شود: میانگین زمان "
        "حل تست تو در خانه ۵۰ ثانیه بوده که حتی ۱۰ ثانیه سریع‌تر از استاندارد ۶۰ ثانیه‌ای کنکور است! با این حال، "
        "در آزمون «قلم‌چی ۱۹ مهر» ۴ تست را به دلیل کمبود وقت از دست داده‌ای. این تضاد معمولاً یک دلیل مشخص دارد: "
        "سوالاتی که در خانه حل می‌کنی احتمالاً نسبت به سطح آزمون خیلی ساده‌تر و یک‌مرحله‌ای‌تر هستند و وقتی سر جلسه "
        "با تست‌های چالشی و ترکیبی روبه‌رو می‌شوی، ریتمت می‌شکند. برای دو هفته آینده، بیا هفته‌ای ۳۰ دقیقه (در مجموع ۶۰ دقیقه) "
        "تست زمان‌دار را مشخصاً از منابع و سوالات سطح آزمون و چالشی‌تر با استاندارد ۶۰ ثانیه تمرین کنیم تا سرعتت زیر فشار واقعی آزمون هم تثبیت شود."
    ),
}

SPEED_DEFICIT_EXAMPLES: dict[SpeedDeficitSubScenario, dict[str, object]] = {
    SpeedDeficitSubScenario.FOUNDATIONAL: SPEED_DEFICIT_FOUNDATIONAL_EXAMPLE,
    SpeedDeficitSubScenario.DIFFICULTY_GAP: SPEED_DEFICIT_DIFFICULTY_GAP_EXAMPLE,
    SpeedDeficitSubScenario.TIER_1: SPEED_DEFICIT_TIER_1_EXAMPLE,
    SpeedDeficitSubScenario.TIER_2: SPEED_DEFICIT_TIER_2_EXAMPLE,
    SpeedDeficitSubScenario.TIER_3: SPEED_DEFICIT_TIER_3_EXAMPLE,
    SpeedDeficitSubScenario.FALLBACK: SPEED_DEFICIT_FALLBACK_EXAMPLE,
}
