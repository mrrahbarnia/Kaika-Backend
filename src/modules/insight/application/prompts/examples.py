"""Few-shot example narratives and clinical guidance for pattern synthesis."""

from ... import domain

SPEED_DEFICIT_EXAMPLE: dict[str, object] = {
    "pattern_type": "SPEED_DEFICIT",
    "description": "کسری سرعت متوسط (Tier 2) و نیاز به کاهش پله‌ای زمان به همراه استراتژی ضربدر و منها",
    "sample_input_context": {
        "section_id": "sec_speed_chemistry",
        "category": "BOTTLENECK",
        "subject_name": "شیمی",
        "topic_name": "سینتیک شیمیایی",
        "headline": "نیاز به تنظیم ریتم ثانیه‌ها و مدیریت هوشمندانه دفترچه",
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
    "sample_action_text": "کاهش پله‌ای زمان حل تست به سمت ۷۵ ثانیه در واحدهای تستی و تمرین استراتژی ضربدر و منها (اختصاص ۳۰ دقیقه در هر هفته، در مجموع ۶۰ دقیقه برای دو هفته آینده)",
}

EBBINGHAUS_DECAY_EXAMPLE: dict[str, object] = {
    "pattern_type": "EBBINGHAUS_DECAY",
    "description": "افت تسلط ناشی از مرور زودهنگام و فاصله زیاد تا روز آزمون (Scenario B - Premature Review / Temporal Fading)",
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

# WINNING_FORMULA_EXAMPLE: dict[str, object] = {
#     "pattern_type": "WINNING_FORMULA",
#     "description": "نقطه قوت و الگوی مطالعاتی موفق (جهش تراز یا پاسخگویی بدون خطا)",
#     "sample_input_facts": {
#         "subject_name": "فیزیک",
#         "topic_name": "نوسان و موج",
#         "student_value": 85.0,
#         "recommended_value": 65.0,
#         "unit": "PERCENT",
#         "accuracy_rate": 0.85,
#         "wrong_count": 0,
#     },
#     "sample_counselor_narrative": (
#         "علی جان، عملکرد درخشانت در درس فیزیک نشان‌دهنده یک الگوی مطالعاتی فوق‌العاده است. دقت پاسخگویی‌ات به ۸۵ درصد "
#         "رسیده و بدون هیچ غلط ناشی از بی‌دقتی یا کمبود وقت، یک سر و گردن از میانگین مبنای قبلی‌ات (۶۵ درصد) فراتر رفته‌ای. "
#         "این نتیجه قطعی نشان می‌دهد روش مطالعه و تمرین مستمرت دقیقاً فرمول برنده تو برای این درس است."
#     ),
#     "sample_action_text": "تثبیت و استمرار الگوی مطالعاتی فعلی در درس فیزیک",
# }

EMPTY_REPORT_EXAMPLE: dict[str, object] = {
    "situation": "No high-leverage bottlenecks or superpowers triggered in this cycle",
    "sample_general_narrative": (
        "علی جان، عملکرد و کارنامه مطالعاتی دو هفته اخیر شما نشان‌دهنده پایداری و استمرار قابل توجه در اجرای برنامه است. "
        "در این دوره هیچ افت بحرانی یا خطای پرتکراری در آزمون‌ها ثبت نشد که بیانگر تسلط مناسب بر مباحث جاری است. برای "
        "حفظ این روند مثبت و شناسایی دقیق‌تر ریتم‌های بهینه آزمونی، ثبت پیوسته گزارش واحدهای مطالعاتی و استفاده از "
        "اتاق مطالعه کایکا را با همین نظم ادامه بده."
    ),
    "sample_counselor_narrative": (
        "علی جان، عملکرد و کارنامه مطالعاتی دو هفته اخیر شما نشان‌دهنده پایداری و استمرار قابل توجه در اجرای برنامه است. "
        "در این دوره هیچ افت بحرانی یا خطای پرتکراری در آزمون‌ها ثبت نشد که بیانگر تسلط مناسب بر مباحث جاری است. برای "
        "حفظ این روند مثبت و شناسایی دقیق‌تر ریتم‌های بهینه آزمونی، ثبت پیوسته گزارش واحدهای مطالعاتی و استفاده از "
        "اتاق مطالعه کایکا را با همین نظم ادامه بده."
    ),
    "sample_sections": [],
}

PATTERN_EXAMPLES: dict[domain.PatternType, dict[str, object]] = {
    domain.PatternType.SPEED_DEFICIT: SPEED_DEFICIT_EXAMPLE,
    domain.PatternType.EBBINGHAUS_DECAY: EBBINGHAUS_DECAY_EXAMPLE,
    # domain.PatternType.WINNING_FORMULA: WINNING_FORMULA_EXAMPLE,  # Superpowers temporarily disabled
}
