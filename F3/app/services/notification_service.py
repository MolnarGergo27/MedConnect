import random
import asyncio
from typing import Any, Callable, Awaitable
from fastapi import status
from uuid import UUID

from app.core.exceptions import ProblemException

def compute_backoff_delay(attempt: int, base_delay: float = 0.2, max_delay: float = 5.0) -> float:
    cap = min(max_delay, base_delay * (2**attempt))
    return random.uniform(0, cap)

class NotificationDispatcher():
    def __init__(self):
        self._sent_notifications: list[dict[str, Any]] = []
        
    async def send_with_retry(self, recipient_id: UUID, message: str, sender_fn: Callable[[UUID, str], Awaitable[bool]], max_retries: int = 3, base_delay: float = 0.1, max_delay: float = 2.0) -> dict[str, Any]:
        delays: list[float] = [] 
        
        for attempt in range(max_retries + 1):
            try:
                delivered = await sender_fn(recipient_id, message)
                if not delivered:
                    raise RuntimeError("Sender returned False")
                
                result = {
                    "status": "delivered",
                    "attempts": attempt + 1,
                    "delays": delays
                }
                
                self._sent_notifications.append({"recipient_id": str(recipient_id), "message": message, "attempts": attempt + 1, "delays_used": delays})
                
                return result
            except Exception as exc:
                if attempt == max_retries:
                    raise ProblemException(status_code=status.HTTP_502_BAD_GATEWAY, title="Bad Gateway", detail=f"Notification delivery failed after {max_retries + 1} attempts: {exc}")
                delay = compute_backoff_delay(attempt, base_delay, max_delay)   
                delays.append(delay)
                
                await asyncio.sleep(delay)
                
        raise ProblemException(status_code=status.HTTP_502_BAD_GATEWAY, title="Bad Gateway", detail=f"Notification delivery failed after {max_retries + 1} attempts")
                
notification_dispatcher = NotificationDispatcher()                