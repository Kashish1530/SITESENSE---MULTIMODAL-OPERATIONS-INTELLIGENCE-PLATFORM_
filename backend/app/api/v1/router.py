from fastapi import APIRouter
from app.api.v1.endpoints import (
    admin,
    agent_runs,
    auth,
    chat,
    detections,
    findings,
    health,
    inspections,
    # invitations,  # Disabled while direct SMTP credentials flow is active
    jobs,
    locations,
    media,
    modules,
    notifications,
    platform,
    policies,  # harsh changes
    reports,
    reviews,
    rules,
    sites,
    subscriptions,
    tickets,
    traces,
    zones,
)

api_router = APIRouter()

# Core diagnostic and module registration
api_router.include_router(health.router, prefix="/health", tags=["Health & Diagnostics"])
api_router.include_router(modules.router, prefix="/modules", tags=["Platform Modules"])

# Authentication & Access Control (Component 3)
api_router.include_router(auth.router, prefix="/auth", tags=["Authentication & RBAC"])

# REST API Layer (Core Specification Surface)
api_router.include_router(sites.router, prefix="/sites", tags=["Sites & Locations"])
api_router.include_router(locations.router, prefix="/locations", tags=["Locations & Pincode Lookup"])
api_router.include_router(media.router, prefix="/media", tags=["Media & File Upload"])

# harsh changes starts
api_router.include_router(policies.router, prefix="/policies", tags=["Policy Knowledge Upload"])
# harsh changes end
api_router.include_router(jobs.router, prefix="/jobs", tags=["Job Status & Processing"])
api_router.include_router(inspections.router, prefix="/inspections", tags=["Inspections & Evidence"])
api_router.include_router(detections.router, prefix="/detections", tags=["Computer Vision Detections"])
api_router.include_router(findings.router, prefix="/findings", tags=["Compliance Findings"])
api_router.include_router(chat.router, prefix="/chat", tags=["Intelligence Chat"])
api_router.include_router(agent_runs.router, prefix="/agent-runs", tags=["Agent Traces"])
api_router.include_router(reviews.router, prefix="/reviews", tags=["Human Review Queue"])
api_router.include_router(reports.router, prefix="/reports", tags=["Inspection Reports"])
api_router.include_router(notifications.router, prefix="/notifications", tags=["Notifications"])
api_router.include_router(traces.router, prefix="/traces", tags=["End-to-End Tracing"])
api_router.include_router(admin.router, prefix="/admin", tags=["Admin & System Audit"])
api_router.include_router(platform.router, prefix="/platform", tags=["Platform Super Admin"])
api_router.include_router(subscriptions.router, prefix="/subscriptions", tags=["Subscriptions"])

# Domain & Orchestration Engines
api_router.include_router(rules.router, prefix="/rules", tags=["Compliance Rules"])
api_router.include_router(zones.router, prefix="/zones", tags=["Zone Engine & Geometries"])
api_router.include_router(tickets.router, prefix="/tickets", tags=["Tickets & Approvals"])
# api_router.include_router(invitations.router, tags=["Company Invitations"])  # Disabled while direct SMTP credentials flow is active
