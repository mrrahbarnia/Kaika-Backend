from src.modules.events import register_event

from .. import domain

register_event(domain.LearningCatalogReconciled)
