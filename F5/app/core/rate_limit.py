from fastapi import Request, Response, status
from datetime import time
from time import monotonic
from collections import deque

from app.core.exceptions import ProblemException

class SlidingWindowRateLimiter():
    def __init__(self) -> None:
        self._requests: dict[tuple[str, str], deque[float]] = {} # key: client_ip, bucket_name; value: monotonic()
        
    def check_rate_limit(self, client_ip: str, bucket_name: str, max_requests: int, window_seconds: int) -> tuple[bool, int, int]:
        now = monotonic()
        cutoff = now - window_seconds
        timestamps = self._requests.setdefault((client_ip, bucket_name), deque())
        
        while timestamps and timestamps[0] < cutoff:
            timestamps.popleft()
            
        if len(timestamps) >= max_requests:
            retry_after = max(1, int(window_seconds - (now - timestamps[0])) + 1)
            return (False, 0, retry_after)
        timestamps.append(now)
        return (True, max_requests - len(timestamps), 0)
    
    def reset(self) -> None:
        return self._requests.clear()
    
rate_limiter = SlidingWindowRateLimiter()    
    
def rate_limit(bucket_name: str, max_requests: int, window_seconds: int):
    async def _limiter(request: Request, response: Response) -> None:
        client_ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (request.client.host if request.client else "127.0.0.1")
        
        allowed, remaining, retry_after = rate_limiter.check_rate_limit(client_ip, bucket_name, max_requests, window_seconds)
        response.headers["X-RateLimit-Limit"] = str(max_requests)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        
        if not allowed:
            raise ProblemException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                title="Too Many Requests",
                detail=f"Rate limit exceeded for {bucket_name}. Try again in {retry_after} seconds.",
                type_uri="https://api.medconnect.local/errors/rate-limit-exceeded",
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(max_requests),
                    "X-RateLimit-Remaining": "0"
                }
            )
            
    return _limiter                