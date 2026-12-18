"""SiteSense unified ORM models.
Organized into 6 core operational groups:
A. User and site management (User, Site, RefreshToken)
B. Inspection and media (Inspection, Media, Job)
C. Computer Vision (Detection, TrackingResult, ZoneConfig)
D. Knowledge and compliance (Policy, PolicyChunk, Extraction, Rule, Finding)
E. Agent and human review (ChatSession, ChatMessage, Review, Ticket)
F. System management (Report, Notification, RequestTraceRecord)
"""

from app.models.base import Base, TimestampMixin, UUIDMixin
# from app.models.account_setup import AccountSetupToken  # Disabled while direct SMTP credentials flow is active
from app.models.password_reset import PasswordResetRequest, PasswordResetToken
from app.models.platform import PlatformCompanyRequest, PlatformSetting
from app.models.subscriptions import Subscription

# Group A: User and site management
from app.models.users_sites import (
    Company,
    RefreshToken,
    Site,
    User,
)

# Group B: Inspection and media
from app.models.inspections_media import (
    Inspection,
    Job,
    Media,
)

# Group C: Computer Vision
from app.models.computer_vision import (
    Detection,
    ObstacleClassification,
    TrackingResult,
    ZoneConfig,
)

# Group D: Knowledge and compliance
from app.models.knowledge_compliance import (
    Extraction,
    Finding,
    Policy,
    PolicyChunk,
    Rule,
)

# Group E: Agent and human review
from app.models.agent_review import (
    ChatAnalysis,
    ChatMessage,
    ChatSession,
    Review,
    Ticket,
)

# Group F: System management
from app.models.system import (
    AuditEvent,
    Notification,
    Report,
    RequestTraceRecord,
)

# Group G: Site Text Intelligence (OCR + Intelligence)
from app.models.site_text_intelligence import (
    SiteTextEntity,
    SiteTextReport,
)

__all__ = [
    "Base",
    "UUIDMixin",
    "TimestampMixin",
    # Group A
    "Company",
    "User",
    "Site",
    "RefreshToken",
    # "AccountSetupToken",
    "PasswordResetToken",
    "PasswordResetRequest",
    # Group B
    "Inspection",
    "Media",
    "Job",
    # Group C
    "Detection",
    "ObstacleClassification",
    "TrackingResult",
    "ZoneConfig",
    # Group D
    "Policy",
    "PolicyChunk",
    "Extraction",
    "Rule",
    "Finding",
    # Group E
    "ChatAnalysis",
    "ChatSession",
    "ChatMessage",
    "Review",
    "Ticket",
    # Group F
    "Report",
    "AuditEvent",
    "Notification",
    "RequestTraceRecord",
    "PlatformSetting",
    "PlatformCompanyRequest",
    "Subscription",
    # Group G: Site Text Intelligence
    "SiteTextReport",
    "SiteTextEntity",
]
