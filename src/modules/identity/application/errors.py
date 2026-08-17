class IdentityApplicationError(Exception):
    pass


class UserAlreadyExists(IdentityApplicationError):
    pass


class AuthenticationFailed(IdentityApplicationError):
    pass


class ActivationRequired(IdentityApplicationError):
    pass


class InvalidOTP(IdentityApplicationError):
    pass


class OTPRateLimited(IdentityApplicationError):
    pass


class OTPUnavailable(IdentityApplicationError):
    pass
