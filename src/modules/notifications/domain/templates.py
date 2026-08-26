from dataclasses import dataclass

from .notification import NotificationMetadata


@dataclass(frozen=True, kw_only=True)
class RenderedNotification:
    title: str
    body: str
    metadata: NotificationMetadata


def achievement_earned(*, code: str, level: int) -> RenderedNotification:
    names = {"consistency": "تداوم", "referrals": "دعوت دوستان"}
    name = names.get(code, code)
    return RenderedNotification(
        title="دستاورد جدید",
        body=f"شما به سطح {level} دستاورد «{name}» رسیدید.",
        metadata={"achievement_code": code, "achievement_level": level},
    )


def frozen_days_refilled(*, frozen_days: int) -> RenderedNotification:
    return RenderedNotification(
        title="روزهای فریز شما شارژ شد",
        body=f"موجودی روزهای فریز شما به {frozen_days} روز رسید.",
        metadata={"frozen_days": frozen_days},
    )


def counselor_invitation_received(
    *, invitation_id: str, counselor_id: str
) -> RenderedNotification:
    return RenderedNotification(
        title="درخواست جدید مشاور",
        body="یک مشاور برای شما درخواست همکاری ارسال کرده است.",
        metadata={
            "invitation_id": invitation_id,
            "counselor_id": counselor_id,
        },
    )


def counselor_invitation_answered(
    *, invitation_id: str, student_id: str, decision: str
) -> RenderedNotification:
    accepted = decision == "accepted"
    return RenderedNotification(
        title=(
            "درخواست مشاوره پذیرفته شد"
            if accepted
            else "درخواست مشاوره رد شد"
        ),
        body=(
            "دانش‌آموز درخواست شما را پذیرفت."
            if accepted
            else "دانش‌آموز درخواست شما را رد کرد."
        ),
        metadata={
            "invitation_id": invitation_id,
            "student_id": student_id,
            "decision": decision,
        },
    )
