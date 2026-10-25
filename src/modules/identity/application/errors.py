from src.shared.const import MessageError


class IdentityApplicationError(MessageError):
    default_message = "identity operation failed"


class IdentityAccessDenied(IdentityApplicationError):
    default_message = "you are not allowed to perform this identity operation"


class StudentNotFound(IdentityApplicationError):
    default_message = "student not found"


class CounselorNotFound(IdentityApplicationError):
    default_message = "counselor not found"


class LookupRateLimited(IdentityApplicationError):
    default_message = "rate limit reached"


class UserProfilesNotFound(IdentityApplicationError):
    default_message = "one or more user profiles were not found"


class UserAlreadyExists(IdentityApplicationError):
    default_message = "user already exists"


class InvalidInvitationCode(IdentityApplicationError):
    default_message = "invalid invitation code"


class AuthenticationFailed(IdentityApplicationError):
    default_message = "invalid credentials"


class ActivationRequired(IdentityApplicationError):
    default_message = "account activation is required"


class InvalidOTP(IdentityApplicationError):
    default_message = "invalid or expired OTP"


class OTPRateLimited(IdentityApplicationError):
    default_message = "OTP rate limit reached"


class OTPUnavailable(IdentityApplicationError):
    default_message = "OTP service is temporarily unavailable"


class RegistrationAuthenticationRequired(IdentityApplicationError):
    default_message = "registration authentication is required"


class RegistrationStateConflict(IdentityApplicationError):
    default_message = "registration cannot continue from its current state"


class InvalidCurriculumSelection(IdentityApplicationError):
    default_message = "the selected curriculum is not available"
