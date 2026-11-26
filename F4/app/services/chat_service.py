from uuid import UUID
from fastapi import WebSocket
from datetime import datetime, timezone

from app.schemas.auth import CurrentUser

class ChatConnectionManager():
    def __init__(self):
        self._rooms: dict[UUID, list[tuple[WebSocket, CurrentUser]]] = {}
        self._history: dict[UUID, list[dict[str, str]]] = {}
        
    async def connect(self, session_id: UUID, websocket: WebSocket, user: CurrentUser) -> None:
       await websocket.accept()
       self._rooms.setdefault(session_id, []).append((websocket, user))
       
       await websocket.send_json({"type": "history", "messages": self._history.get(session_id, [])}) 
    
    def disconnect(self, session_id: UUID, websocket: WebSocket) -> None:
        if session_id not in self._rooms:
            return
        
        self._rooms[session_id] = [(ws, u) for ws, u in self._rooms[session_id] if ws is not websocket]
        
        if not self._rooms[session_id]:
            del self._rooms[session_id]
    
    async def broadcast(self, session_id: UUID, sender: CurrentUser, content: str) -> dict[str, str]:
        payload = {
            "type": "message",
            "session_id": str(session_id),
            "sender_id": str(sender.id),
            "sender_role": sender.role,
            "content": content,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
        self._history.setdefault(session_id, []).append(payload)
        
        for ws, _ in list(self._rooms.get(session_id, [])):
            await ws.send_json(payload)

        return payload
    
chat_manager = ChatConnectionManager()
def get_chat_manager() -> ChatConnectionManager: return chat_manager