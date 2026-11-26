import logging
import json
from pydantic import BaseModel
from typing import Any
from uuid import uuid4
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

class AuditEvent(BaseModel):
    event_id: str
    timestamp: str
    event_type: str
    actor_id: str
    actor_role: str
    resource_type: str
    resource_id: str
    metadata: dict[str, Any] = {}
    
class KafkaAuditProducer():
    def __init__(self, bootstrap_servers: str = "localhost:9092", topic: str = "medconnect.audit.events"):
        self.bootstrap_servers = bootstrap_servers
        self.topic = topic
        self._event_log: list[dict[str, Any]] = []
        self._producer: Any | None = None
        
        try:
            from kafka import KafkaProducer
            
            self._producer = KafkaProducer(
                bootstrap_servers=self.bootstrap_servers,
                request_timeout_ms=2000,
                max_block_ms=2000
            )
            logger.info("Connected to Kafka broker at %s (topic=%s)", self.bootstrap_servers, self.topic)
        except Exception as exc:
            self._producer = None
            logger.warning("Kafka broker unavailable or kafka client not installed (%s). Falling back to in-memory audit log.", exc)
        
        
    def publish_event(self, event_type: str, actor_id: str, actor_role: str, resource_type: str, resource_id: str, metadata: dict[str, Any] | None = None) -> AuditEvent:
        event = AuditEvent(
            event_id=str(uuid4()), 
            timestamp=datetime.now(timezone.utc).isoformat(), 
            event_type=event_type, 
            actor_id=actor_id, 
            actor_role=actor_role, 
            resource_type=resource_type,
            resource_id=resource_id,
            metadata=metadata or {})
        
        self._event_log.append(event.model_dump())
        
        try:
            if self._producer is not None:
                self._producer.send(self.topic, key=resource_id.encode(), value=event.model_dump_json().encode())
        except Exception as exc:
            logger.warning("Failed to publish audit event to Kafka: %s", exc)    
            
        return event
    
    def replay_events(self, resource_type: str | None = None) -> list[dict[str, Any]]:
        if resource_type is None:
            return list(self._event_log)
        return [e for e in self._event_log if e.get("resource_type") == resource_type]

audit_producer = KafkaAuditProducer()
def get_audit_producer() -> KafkaAuditProducer: return audit_producer            