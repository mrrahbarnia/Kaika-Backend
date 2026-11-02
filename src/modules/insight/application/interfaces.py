from typing import Protocol, runtime_checkable

from .models import SynthesizedReportPayload


@runtime_checkable
class NarrativeSynthesizer(Protocol):
    async def synthesize(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> SynthesizedReportPayload: ...
