from src.shared.const import MessageError


class IdentityApplicationError(MessageError):
    default_message = "identity operation failed"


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
