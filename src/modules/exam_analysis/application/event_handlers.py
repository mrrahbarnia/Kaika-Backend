from src.modules.events import register_event

from .. import domain

register_event(domain.ExamAnalysisCompleted)
register_event(domain.ExamAnalysisReadByCounselor)
