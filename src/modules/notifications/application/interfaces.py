from typing import Protocol


class SmsSender(Protocol):
    async def send(
        self,
        *,
        phone_number: str,
        title: str,
        body: str,
        idempotency_key: str,
    ) -> None: ...
