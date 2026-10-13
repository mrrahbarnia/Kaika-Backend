from src.shared.const import MessageError


class CounselorRelationsApplicationError(MessageError):
    default_message = "counselor relations operation failed"


class CounselorRelationsAccessDenied(CounselorRelationsApplicationError):
    default_message = "counselor relations access denied"


class StudentNotEligible(CounselorRelationsApplicationError):
    default_message = "student is not eligible for a counselor invitation"


class CounselorNotEligible(CounselorRelationsApplicationError):
    default_message = "counselor is not eligible for an invitation"


class StudentInvitationNotFound(CounselorRelationsApplicationError):
    default_message = "student invitation not found"


class InvalidStudentGradeFilter(CounselorRelationsApplicationError):
    default_message = "one or more student grade filters are invalid"


class StudentNotAssignedToCounselor(CounselorRelationsApplicationError):
    default_message = "the student is not assigned to this counselor"
