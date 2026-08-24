from uuid import UUID

from .. import domain


class ConsoleOTPNotifier:
    async def send(
        self, *, phone_number: domain.PhoneNumber, code: str, event_id: UUID
    ) -> None:
        print(
            "=============================== Printing OTP ==============================="
        )
        print(f"Identity OTP for {phone_number}: {code} (event {event_id})")
