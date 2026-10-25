from redis.asyncio import Redis

_RATE_LIMIT_SCRIPT = """
local key = KEYS[1]
local limit = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local current = tonumber(redis.call('GET', key) or '0')
if current >= limit then
    return 0
end
current = redis.call('INCR', key)
if current == 1 then
    redis.call('EXPIRE', key, window)
end
return 1
"""


class RedisRateLimiter:
    def __init__(self, *, redis: Redis) -> None:
        self._redis = redis

    async def is_allowed(self, *, key: str, limit: int, window_seconds: int) -> bool:
        result = await self._redis.eval(
            _RATE_LIMIT_SCRIPT,
            1,
            key,
            str(limit),
            str(window_seconds),
        )
        return bool(result)

