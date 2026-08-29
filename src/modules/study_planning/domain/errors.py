from src.shared.const import DomainError


class StudyPlanningDomainError(DomainError):
    default_message = "invalid study plan"


class InvalidStudyPlan(StudyPlanningDomainError):
    default_message = "study plan configuration is invalid"


class StudyPlanModificationNotAllowed(StudyPlanningDomainError):
    default_message = "study plan can no longer be modified"


class StudyPlanRevisionConflict(StudyPlanningDomainError):
    default_message = "study plan revision does not match"
