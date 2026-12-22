"""Trusted authorization context for SiteSense agent tool execution.

Caller identity is derived from the authenticated application request and is
never accepted from LLM tool arguments or arbitrary client payloads. Tools read
this context from a context variable so their public function signatures remain
compatible with the existing agent contracts.

Security model
--------------
* ``ToolContext`` is created only from server-side records (ORM user, site
  memberships, chat session) or from an already-authenticated internal caller.
* ``authorization_error`` is the single fail-closed decision point used by both
  the registry and individual tools.
* The context variable is set for the duration of ``SiteSenseAgent.run`` and is
  reset in a ``finally`` block so no request can leak context into another.
"""

from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, Iterable, Optional, Set

# Roles allowed to run raw SQL. Raw SQL is always additionally constrained to
# an unrestricted (all-sites) scope; a site-partial caller could otherwise use
# hand-written SQL to read another site's rows.
DB_ROLES: Set[str] = {"admin", "super_admin", "supervisor", "manager"}
# Managers are scoped strictly to their explicitly accessible/owned sites so one
# manager cannot inspect or mutate another manager's sites in the same company.
ALL_SITES_ROLES: Set[str] = {"admin", "super_admin", "supervisor"}
REPORT_ROLES: Set[str] = {"admin", "super_admin", "supervisor", "manager"}
TICKET_ROLES: Set[str] = {"admin", "super_admin", "manager"}
REVIEW_ROLES: Set[str] = {"admin", "super_admin", "supervisor", "manager", "reviewer"}


@dataclass(frozen=True)
class ToolContext:
    """Server-derived caller identity and authorization scope."""

    user_id: str
    role: str
    site_ids: FrozenSet[str] = field(default_factory=frozenset)
    all_sites: bool = False
    company_id: Optional[str] = None
    authenticated: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "user_id", str(self.user_id))
        object.__setattr__(self, "role", (self.role or "field").lower().strip())
        object.__setattr__(
            self,
            "site_ids",
            frozenset(str(site_id) for site_id in (self.site_ids or ()) if site_id),
        )
        if self.company_id is not None:
            object.__setattr__(self, "company_id", str(self.company_id))

    @property
    def is_super_admin(self) -> bool:
        return self.role == "super_admin"

    @classmethod
    def create(
        cls,
        user_id: Optional[str],
        role: Optional[str] = None,
        site_ids: Optional[Iterable[Any]] = None,
        all_sites: Optional[bool] = None,
        company_id: Optional[str] = None,
    ) -> Optional["ToolContext"]:
        """Build a context only when a trusted user identity is available."""
        if not user_id:
            return None

        normalized_role = (role or "field").lower().strip()
        resolved_sites = frozenset(str(site_id) for site_id in (site_ids or ()) if site_id)
        resolved_all_sites = (
            normalized_role in ALL_SITES_ROLES
            if all_sites is None
            else bool(all_sites)
        )
        effective_company_id = None if normalized_role == "super_admin" else company_id
        return cls(
            user_id=str(user_id),
            role=normalized_role,
            site_ids=resolved_sites,
            all_sites=resolved_all_sites,
            company_id=effective_company_id,
        )

    @classmethod
    def from_user(
        cls,
        user: Any,
        session_site_id: Optional[Any] = None,
        site_ids: Optional[Iterable[Any]] = None,
        company_id: Optional[Any] = None,
    ) -> Optional["ToolContext"]:
        """Derive a context from an authenticated ORM user object.

        Site scope is read from the user's primary site and explicit site
        memberships. ``session_site_id`` can only confirm a site the user
        already belongs to; it can never widen scope. Non-super-admin users
        are always bound to their resolved ``company_id``.
        """
        user_id = getattr(user, "id", None)
        if not user_id:
            return None

        role = (getattr(user, "role", None) or "field").lower().strip()
        resolved_company_id = (
            None
            if role == "super_admin"
            else (company_id or getattr(user, "company_id", None))
        )
        if resolved_company_id is None and role != "super_admin":
            try:
                assigned_site = getattr(user, "assigned_site", None)
                if assigned_site is not None:
                    resolved_company_id = getattr(assigned_site, "company_id", None)
            except Exception:
                pass

        sites: Set[str] = set()
        if site_ids is not None:
            sites.update(str(site_id) for site_id in site_ids if site_id)
        else:
            direct_site_id = getattr(user, "site_id", None)
            if direct_site_id:
                sites.add(str(direct_site_id))
            try:
                assigned_site = getattr(user, "assigned_site", None)
                if assigned_site is not None:
                    sid = getattr(assigned_site, "id", None) or getattr(assigned_site, "site_id", None)
                    if sid:
                        sites.add(str(sid))
            except Exception:
                pass

        if role in ALL_SITES_ROLES:
            if role == "super_admin" or resolved_company_id is not None:
                resolved_sites: FrozenSet[str] = frozenset(sites)
                all_sites = True
            else:
                # Fail closed: a non-super_admin account whose company cannot
                # be proven must never receive cross-company all_sites=True.
                resolved_sites = frozenset(sites)
                all_sites = False
        else:
            # A chat session's site context is accepted only when the user is
            # already assigned to that site. It never widens scope.
            if session_site_id and str(session_site_id) in sites:
                sites.add(str(session_site_id))

            resolved_sites = frozenset(sites)
            all_sites = False

        return cls(
            user_id=str(user_id),
            role=role,
            site_ids=resolved_sites,
            all_sites=all_sites,
            company_id=str(resolved_company_id) if resolved_company_id is not None else None,
        )

    def can_access_company(self, company_id: Any) -> bool:
        if self.is_super_admin:
            return True
        if not self.company_id:
            return False
        if company_id is None or not str(company_id).strip():
            return False
        return str(company_id).strip() == self.company_id

    def can_access_site(self, site_id: Any, *, site_company_id: Any = None) -> bool:
        if not self.is_super_admin and self.company_id is not None:
            if site_company_id is not None and not self.can_access_company(site_company_id):
                return False
        if self.all_sites:
            return True
        return str(site_id) in self.site_ids

    def cache_scope(self, *, require_company: bool = False) -> Optional[str]:
        """Stable cache namespace containing every access-affecting dimension.

        ``require_company`` is used for agent responses, which may contain
        company-owned policy or inspection content. Until SEC07-01 introduces a
        reliable tenant/company relationship, a context without ``company_id``
        must not participate in the shared cache. Returning ``None`` makes the
        caller fail closed (no cache read and no cache write) instead of
        reusing an entry that cannot be proven to belong to the same company.
        """
        if require_company and not self.company_id:
            return None

        sites = "*" if self.all_sites else ",".join(sorted(self.site_ids))
        return (
            f"v1|user={self.user_id}|role={self.role}"
            f"|company={self.company_id or '-'}|sites={sites}"
            f"|all_sites={int(self.all_sites)}"
        )


_tool_context: ContextVar[Optional[ToolContext]] = ContextVar(
    "sitesense_tool_context", default=None
)


def get_tool_context() -> Optional[ToolContext]:
    """Return the trusted context for the current tool execution, if any."""
    return _tool_context.get()


def set_tool_context(context: Optional[ToolContext]) -> Token:
    return _tool_context.set(context)


def reset_tool_context(token: Token) -> None:
    _tool_context.reset(token)


@dataclass(frozen=True)
class ToolPolicy:
    """Declarative authorization policy for one registered agent tool."""

    requires_authentication: bool = True
    allowed_roles: Optional[FrozenSet[str]] = None
    require_all_sites: bool = False


def _roles(*roles: str) -> FrozenSet[str]:
    return frozenset(role.lower() for role in roles)


# Classification of every registered tool:
#   search_policies     public (read-only company policy content)
#   analyse_media       site-scoped (read-only)
#   query_database      privileged/admin-only + all-sites (read-only SQL)
#   commentary          authenticated scratchpad; SQL branch = query_database
#   generate_report     privileged (writes a PDF artefact)
#   raise_ticket        privileged (writes a proposed ticket)
#   review_extractions  user-scoped by role + site-scoped (read-only)
TOOL_POLICIES: Dict[str, ToolPolicy] = {
    "search_policies": ToolPolicy(requires_authentication=False),
    "analyse_media": ToolPolicy(),
    "get_inspections": ToolPolicy(),
    "query_database": ToolPolicy(
        allowed_roles=frozenset(DB_ROLES), require_all_sites=True
    ),
    # SQL-capable: the SQL branch additionally enforces the query_database
    # policy, and the function never accepts caller identity from arguments.
    "commentary": ToolPolicy(),
    "generate_report": ToolPolicy(allowed_roles=frozenset(REPORT_ROLES)),
    "generate_detection_report": ToolPolicy(allowed_roles=frozenset(REPORT_ROLES)),
    "generate_period_report": ToolPolicy(allowed_roles=frozenset(REPORT_ROLES)),
    "raise_ticket": ToolPolicy(allowed_roles=frozenset(TICKET_ROLES)),
    "review_extractions": ToolPolicy(allowed_roles=frozenset(REVIEW_ROLES)),
    "summarize_cross_site": ToolPolicy(allowed_roles=frozenset(DB_ROLES)),
    "summarize_session_toon": ToolPolicy(),
}

DEFAULT_TOOL_POLICY = ToolPolicy()


def _denied(tool_name: str, reason: str) -> Dict[str, Any]:
    return {
        "success": False,
        "authorization_denied": True,
        "error": f"Authorization denied for tool '{tool_name}': {reason}",
    }


def authorization_error(
    tool_name: str,
    context: Optional[ToolContext] = None,
) -> Optional[Dict[str, Any]]:
    """Return a fail-closed error payload when a tool call is not permitted."""
    ctx = context if context is not None else get_tool_context()
    policy = TOOL_POLICIES.get(tool_name, DEFAULT_TOOL_POLICY)

    # An explicitly invalid context is never trusted, even for public tools.
    if ctx is not None and not ctx.authenticated:
        return _denied(tool_name, "invalid authenticated caller context.")

    if policy.requires_authentication and ctx is None:
        return _denied(tool_name, "missing authenticated caller context.")

    if policy.allowed_roles is not None:
        if ctx is None or ctx.role not in policy.allowed_roles:
            return _denied(tool_name, "caller role is not permitted for this tool.")

    if policy.require_all_sites and (ctx is None or not ctx.all_sites):
        return _denied(
            tool_name,
            "caller does not have an unrestricted site scope required for this tool.",
        )

    return None


def is_authorized(tool_name: str, context: Optional[ToolContext] = None) -> bool:
    """Boolean convenience wrapper used by diagnostics and tests."""
    return authorization_error(tool_name, context) is None
