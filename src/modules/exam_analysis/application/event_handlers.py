from src.modules.events import register_event

from .. import domain

for event_class in (
    domain.ExamAnalysisCompleted,
    domain.ExamAnalysisUpdated,
):
    register_event(event_class)
