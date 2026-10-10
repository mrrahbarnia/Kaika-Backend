from src.shared.const import MessageError


class CounselorRelationsApplicationError(MessageError):
    default_message = "counselor relations operation failed"


class CounselorRelationsAccessDenied(CounselorRelationsApplicationError):
    default_message = "counselor relations access denied"


class StudentNotEligible(CounselorRelationsApplicationError):
    default_message = "student is not eligible for a counselor invitation"


class CounselorInvitationNotFound(CounselorRelationsApplicationError):
    default_message = "counselor invitation not found"


class InvalidStudentGradeFilter(CounselorRelationsApplicationError):
    default_message = "one or more student grade filters are invalid"
