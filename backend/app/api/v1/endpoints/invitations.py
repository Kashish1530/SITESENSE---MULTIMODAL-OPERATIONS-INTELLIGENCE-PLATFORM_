"""Disabled Company Invitations endpoints (kept commented for optional future invitation-link onboarding)."""

# from typing import Optional
# import uuid
# from fastapi import APIRouter, Depends, status
# from sqlalchemy.orm import Session
# from app.api.deps import get_current_user, get_db, require_admin
# from app.core.exceptions import NotFoundError
# from app.models.users_sites import User
# from app.schemas.invitations import (
#     InvitationAccept,
#     InvitationAcceptResponse,
#     InvitationCreate,
#     InvitationResponse,
#     InvitationStatusResponse,
# )
# from app.services.invitation_service import (
#     InvitationIssueResult,
#     accept_company_admin_invitation,
#     create_company_admin_invitation,
#     get_invitation_status,
#     revoke_company_admin_invitation,
# )
#
# router = APIRouter()
#
#
# @router.post(
#     "/invitations",
#     response_model=InvitationResponse,
#     status_code=status.HTTP_201_CREATED,
#     summary="Create Company Admin Invitation (Admin Only)",
#     description="Creates an inactive Company Admin account, binds a single-use setup token, and emails the recipient a secure activation link.",
# )
# def create_invitation(
#     payload: InvitationCreate,
#     admin_user: User = Depends(require_admin),
#     db: Session = Depends(get_db),
# ) -> InvitationResponse:
#     """Admin endpoint: issue a real Company Admin invitation email."""
#     delivery_result: InvitationIssueResult = create_company_admin_invitation(
#         db,
#         email=payload.email,
#         name=payload.name,
#         created_by=admin_user,
#         site_id=payload.site_id,
#         company_id=payload.company_id,
#         company_name=payload.company_name,
#         validity_days=payload.validity_days,
#     )
#
#     delivery = delivery_result.delivery
#     return InvitationResponse(
#         email=str(payload.email).strip().lower(),
#         status="sent" if delivery.success else "delivery_failed",
#         sent=delivery.success,
#         success=delivery.success,
#         error=delivery.error,
#         invitation_id=delivery_result.token_id,
#         expires_at=delivery_result.expires_at,
#     )
#
#
# @router.post(
#     "/invitations/{token}/accept",
#     response_model=InvitationAcceptResponse,
#     summary="Accept Company Admin Invitation",
#     description="Consumes a single-use invitation token, sets the recipient password, and activates the Company Admin account.",
# )
# def accept_invitation(
#     token: str,
#     payload: InvitationAccept,
#     db: Session = Depends(get_db),
# ) -> InvitationAcceptResponse:
#     """Public token-gated acceptance endpoint."""
#     user = accept_company_admin_invitation(
#         db,
#         token_value=token,
#         new_password=payload.new_password,
#     )
#     return InvitationAcceptResponse(
#         status="accepted",
#         user_id=user.id,
#         email=user.email,
#     )
#
#
# @router.get(
#     "/invitations/status/{token}",
#     response_model=InvitationStatusResponse,
#     summary="Check Company Admin Invitation Status",
#     description="Returns the lifecycle status (pending | expired | accepted | revoked) for a single-use invitation token without consuming it.",
# )
# def check_invitation_status(
#     token: str,
#     db: Session = Depends(get_db),
# ) -> InvitationStatusResponse:
#     """Public token-gated status lookup used by the invitation acceptance UI."""
#     status_value = get_invitation_status(db, token)
#     return InvitationStatusResponse(status=status_value)
#
#
# @router.post(
#     "/invitations/{token}/revoke",
#     response_model=InvitationAcceptResponse,
#     summary="Revoke Company Admin Invitation",
# )
# def revoke_invitation(
#     token: str,
#     admin_user: User = Depends(require_admin),
#     db: Session = Depends(get_db),
# ) -> InvitationAcceptResponse:
#     """Invalidate an outstanding invitation token."""
#     revoked = revoke_company_admin_invitation(db, token_value=token)
#     if not revoked:
#         raise NotFoundError(message="Invitation token is invalid or has already been used.")
#     return InvitationAcceptResponse(status="revoked")
