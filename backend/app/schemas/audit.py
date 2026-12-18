from datetime import datetime
from typing import Any, Dict, Optional
import uuid

from pydantic import BaseModel, ConfigDict


class AuditEventResponse(BaseModel):
    id: uuid.UUID
    action: str
    target_type: Optional[str] = None
    target_id: Optional[str] = None
    site_id: Optional[uuid.UUID] = None
    company_id: Optional[uuid.UUID] = None
    actor_id: Optional[uuid.UUID] = None
    actor_email: Optional[str] = None
    occurred_at: datetime
    details: Dict[str, Any]

    model_config = ConfigDict(from_attributes=True)
