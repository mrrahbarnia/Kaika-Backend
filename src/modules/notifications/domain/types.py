from typing import NewType
from uuid import UUID

CampaignId = NewType("CampaignId", UUID)
NotificationId = NewType("NotificationId", UUID)
RecipientId = NewType("RecipientId", UUID)
