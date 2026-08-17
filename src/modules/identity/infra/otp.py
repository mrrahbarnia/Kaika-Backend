import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from redis.asyncio import Redis

from .. import domain


@dataclass(frozen=True)
class OTPVerificationRecord:
    user_id: domain.UserId
    valid: bool
    exhausted: bool = False


_ISSUE_SCRIPT = """
local event_key = KEYS[1]
local current_key = KEYS[2]
local challenge_key = KEYS[3]
local user_id = ARGV[1]
local challenge_id = ARGV[2]
local digest = ARGV[3]
local issued_at = tonumber(ARGV[4])
local ttl = tonumber(ARGV[5])
local ordering_ttl = tonumber(ARGV[6])

if redis.call('EXISTS', event_key) == 1 then
    local current = redis.call('HGET', current_key, 'challenge_id')
    if current == challenge_id and redis.call('EXISTS', challenge_key) == 1 then
        return 1
    else
        return 0
    end
end

local previous_time = tonumber(redis.call('HGET', current_key, 'issued_at') or '-1')
if previous_time > issued_at then
    redis.call('SET', event_key, challenge_id, 'EX', ordering_ttl)
    return 0
end

redis.call('HSET', challenge_key,
    'user_id', user_id,
    'digest', digest,
    'attempts', 0,
    'event_id', string.sub(event_key, string.len(event_key) - 35),
    'issued_at', issued_at)
redis.call('EXPIRE', challenge_key, ttl)
redis.call('HSET', current_key, 'challenge_id', challenge_id, 'issued_at', issued_at)
redis.call('EXPIRE', current_key, ordering_ttl)
redis.call('SET', event_key, challenge_id, 'EX', ordering_ttl)
return 1
"""

_VERIFY_SCRIPT = """
local challenge_key = KEYS[1]
local challenge_id = ARGV[1]
local supplied_digest = ARGV[2]
local max_attempts = tonumber(ARGV[3])
local current_prefix = ARGV[4]
if redis.call('EXISTS', challenge_key) == 0 then return nil end
local user_id = redis.call('HGET', challenge_key, 'user_id')
local current_key = current_prefix .. user_id
if redis.call('HGET', current_key, 'challenge_id') ~= challenge_id then return nil end
local attempts = tonumber(redis.call('HGET', challenge_key, 'attempts') or '0')
if attempts >= max_attempts then return {user_id, 0, 1} end
local expected = redis.call('HGET', challenge_key, 'digest')
if expected == supplied_digest then return {user_id, 1, 0} end
attempts = redis.call('HINCRBY', challenge_key, 'attempts', 1)
if attempts >= max_attempts then return {user_id, 0, 1} end
return {user_id, 0, 0}
"""

_INVALIDATE_SCRIPT = """
local challenge_key = KEYS[1]
local current_key = KEYS[2]
local challenge_id = ARGV[1]
if redis.call('HGET', current_key, 'challenge_id') == challenge_id then
    redis.call('DEL', current_key)
end
redis.call('DEL', challenge_key)
return 1
"""

_RESEND_SCRIPT = """
local cooldown_key = KEYS[1]
local window_key = KEYS[2]
local cooldown = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local maximum = tonumber(ARGV[3])
if redis.call('EXISTS', cooldown_key) == 1 then return 0 end
local count = tonumber(redis.call('GET', window_key) or '0')
if count >= maximum then return 0 end
count = redis.call('INCR', window_key)
if count == 1 then redis.call('EXPIRE', window_key, window) end
redis.call('SET', cooldown_key, '1', 'EX', cooldown)
return 1
"""


class HMACOTPCodeCodec:
    def __init__(self, *, secret_key: str, code_length: int) -> None:
        if not secret_key:
            raise ValueError("OTP secret key is required")

        if not 4 <= code_length <= 10:
            raise ValueError("OTP code length must be between 4 and 10")

        self._secret = secret_key.encode()
        self._code_length = code_length

    def code(self, challenge_id: domain.OtpChallengeId) -> str:
        digest = hmac.new(
            self._secret, str(challenge_id).encode(), hashlib.sha256
        ).digest()

        number = int.from_bytes(digest[:8], byteorder="big") % (10**self._code_length)
        return f"{number:0{self._code_length}d}"

    def digest(self, code: str) -> str:
        return hmac.new(self._secret, code.encode(), hashlib.sha256).hexdigest()


class RedisOTPStore:
    def __init__(
        self,
        *,
        redis: Redis,
        ttl_seconds: int,
        max_verify_attempts: int,
        resend_cooldown_seconds: int,
        max_resends_per_window: int,
        resend_window_seconds: int,
        prefix: str = "identity:otp",
    ) -> None:
        self._redis = redis
        self._ttl_seconds = ttl_seconds
        self._max_verify_attempts = max_verify_attempts
        self._resend_cooldown_seconds = resend_cooldown_seconds
        self._max_resends_per_window = max_resends_per_window
        self._resend_window_seconds = resend_window_seconds
        self._ordering_ttl_seconds = max(ttl_seconds, resend_window_seconds)
        self._prefix = prefix

    async def issue(
        self,
        *,
        event_id: UUID,
        challenge_id: domain.OtpChallengeId,
        user_id: domain.UserId,
        code_digest: str,
        issued_at: datetime,
    ) -> bool:
        result = await self._redis.eval(
            _ISSUE_SCRIPT,
            3,
            self._event_key(event_id),
            self._current_key(user_id),
            self._challenge_key(challenge_id),
            str(user_id),
            str(challenge_id),
            code_digest,
            str(issued_at.timestamp()),
            str(self._ttl_seconds),
            str(self._ordering_ttl_seconds),
        )

        return bool(result)

    async def verify(
        self, *, challenge_id: domain.OtpChallengeId, code_digest: str
    ) -> OTPVerificationRecord | None:

        result = await self._redis.eval(
            _VERIFY_SCRIPT,
            1,
            self._challenge_key(challenge_id),
            str(challenge_id),
            code_digest,
            str(self._max_verify_attempts),
            f"{self._prefix}:current:",
        )
        if result is None:
            return None

        values = list(result)
        user_id = domain.UserId(UUID(self._text(values[0])))
        return OTPVerificationRecord(
            user_id=user_id,
            valid=bool(int(values[1])),
            exhausted=bool(int(values[2])),
        )

    async def invalidate(
        self, *, challenge_id: domain.OtpChallengeId, user_id: domain.UserId
    ) -> None:
        await self._redis.eval(
            _INVALIDATE_SCRIPT,
            2,
            self._challenge_key(challenge_id),
            self._current_key(user_id),
            str(challenge_id),
        )

    async def reserve_resend(self, *, user_id: domain.UserId) -> bool:
        result = await self._redis.eval(
            _RESEND_SCRIPT,
            2,
            f"{self._prefix}:resend:cooldown:{user_id}",
            f"{self._prefix}:resend:window:{user_id}",
            str(self._resend_cooldown_seconds),
            str(self._resend_window_seconds),
            str(self._max_resends_per_window),
        )
        return bool(result)

    def _event_key(self, event_id: UUID) -> str:
        return f"{self._prefix}:event:{event_id}"

    def _current_key(self, user_id: domain.UserId) -> str:
        return f"{self._prefix}:current:{user_id}"

    def _challenge_key(self, challenge_id: domain.OtpChallengeId) -> str:
        return f"{self._prefix}:challenge:{challenge_id}"

    @staticmethod
    def _text(value: object) -> str:
        if isinstance(value, bytes):
            return value.decode()
        return str(value)
