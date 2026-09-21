from src.core.config import ENVS
from src.shared.const import Environment


class ConsoleSmsSender:
    async def send(
        self,
        *,
        phone_number: str,
        title: str,
        body: str,
        idempotency_key: str,
    ) -> None:
        if ENVS.ENVIRONMENT == Environment.DEVELOPMENT:
            print(
                f"Notification SMS to {phone_number} [{idempotency_key}]: "
                f"{title}\n{body}"
            )
