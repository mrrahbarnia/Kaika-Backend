from typing import NewType
from uuid import UUID

UserId = NewType("UserId", UUID)
SessionId = NewType("SessionId", UUID)
XPTransactionId = NewType("XPTransactionId", UUID)
RestId = NewType("RestId", UUID)
RecoveryChallengeId = NewType("RecoveryChallengeId", UUID)

