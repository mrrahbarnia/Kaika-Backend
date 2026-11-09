"""Few-shot example narratives and guidance for pattern synthesis."""

from ... import domain

SPEED_DEFICIT_EXAMPLE: dict[str, object] = {
    "pattern_type": "SPEED_DEFICIT",
    "description": "کمبود تست‌های زمان‌دار و کنترل زمان در آزمون",
    "sample_input_facts": {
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
    },
    "sample_counselor_narrative": (
        "علی جان، در درس شیمی و مبحث سینتیک، تحلیل گزارش‌های مطالعاتی‌ات نشان می‌دهد که میانگین زمان صرف‌شده برای هر تست "
        "۸۵ ثانیه بوده است، در حالی که استاندارد کنکور برای شیمی ۶۰ ثانیه به ازای هر تست است. این اختلاف ۲۵ ثانیه‌ای سر جلسه آزمون "
        "«قلم‌چی ۱۹ مهر» خود را نشان داد و از ۶ غلط ثبت‌شده، ۴ غلط مستقیماً ناشی از کم‌آوردن وقت و اضطراب دقایق پایانی بود. "
        "پرش ناگهانی به ۶۰ ثانیه ممکن است باعث بی‌دقتی محاسباتی شود؛ بنابراین در دو هفته آینده، هدف‌گذاری پله‌ای ما رسیدن به ۷۵ ثانیه "
        "با اجرای استراتژی ضربدر و منها است. همچنین با توجه به اینکه برای ۱ واحد تستی گزارشی ثبت نشده بود، ثبت دقیق تعداد تست‌ها "
        "به ما کمک می‌کند تا سرعتت را با دقت میلی‌متری بسنجیم."
    ),
    "sample_action_text": "کاهش پله‌ای زمان حل تست به سمت ۷۵ ثانیه در واحدهای تستی و تمرین استراتژی ضربدر و منها (اختصاص ۳۰ دقیقه در هر هفته، در مجموع ۶۰ دقیقه برای دو هفته آینده)",
}

EBBINGHAUS_DECAY_EXAMPLE: dict[str, object] = {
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
    "sample_counselor_narrative": (
        "کارنامه و گزارش‌های مطالعاتی دو هفته اخیر شما به دقت بررسی شد. عملکرد شما تعهد و استمرار در مسیر "
        "یادگیری را نشان می‌دهد. برای شناسایی نقاط قوت پنهان و ریشه‌یابی دقیق‌تر چالش‌ها، ثبت منظم ساعت مطالعه و "
        "تعداد تست‌ها را با همین جدیت ادامه دهید."
    ),
    "sample_sections": [],
}

PATTERN_EXAMPLES: dict[domain.PatternType, dict[str, object]] = {
    domain.PatternType.SPEED_DEFICIT: SPEED_DEFICIT_EXAMPLE,
    domain.PatternType.EBBINGHAUS_DECAY: EBBINGHAUS_DECAY_EXAMPLE,
    # domain.PatternType.WINNING_FORMULA: WINNING_FORMULA_EXAMPLE,  # Superpowers temporarily disabled
}
