"""Authorization filtering for indexed policy chunks.

The lexical/vector policy index is built from static company documents. Those
records do not currently carry a trustworthy ``company_id`` or ``site_id``
relationship. A caller with an unrestricted (all-sites) scope may still search
the full index, but a site-scoped caller must never receive a chunk whose site
ownership cannot be proven.

Rules
-----
* ``all_sites=True``              -> no site restriction.
* explicit chunk site metadata    -> only chunks matching an allowed site pass.
* chunk without site metadata     -> fails closed when an explicit site scope
  is required (``require_explicit_site=True``).
* public/anonymous caller         -> untagged global chunks pass, site-tagged
  chunks fail closed because no membership can be proven.
"""

from typing import Any, Dict, Iterable, Optional, Set


def normalize_site_ids(value: Any) -> Set[str]:
    """Normalize a site value into a set of non-empty string identifiers."""
    if value is None:
        return set()

    if isinstance(value, str):
        raw_values = [part for part in value.replace(";", ",").split(",")]
    elif isinstance(value, (list, tuple, set, frozenset)):
        raw_values = list(value)
    else:
        raw_values = [value]

    site_ids: Set[str] = set()
    for item in raw_values:
        if item is None:
            continue
        text = str(item).strip()
        if text:
            site_ids.add(text)
    return site_ids


def chunk_site_ids(result: Dict[str, Any]) -> Set[str]:
    """Extract declared site identifiers from a retrieval result.

    Supports the shapes the index may grow into without changing the failure
    mode: a scalar ``site_id``, a ``site_ids`` collection, or a ``metadata``
    object containing either key. Missing metadata returns an empty set and is
    therefore treated as unknown rather than global.
    """
    if not isinstance(result, dict):
        return set()

    headers = [result]
    metadata = result.get("metadata")
    if isinstance(metadata, dict):
        headers.append(metadata)

    site_ids: Set[str] = set()
    for header in headers:
        if "site_ids" in header:
            site_ids.update(normalize_site_ids(header.get("site_ids")))
        if "site_id" in header:
            site_ids.update(normalize_site_ids(header.get("site_id")))
    return site_ids


def chunk_company_id(result: Dict[str, Any]) -> Optional[str]:
    """Extract the declared company identifier from a retrieval result, if any."""
    if not isinstance(result, dict):
        return None
    headers = [result]
    metadata = result.get("metadata")
    if isinstance(metadata, dict):
        headers.append(metadata)
    for header in headers:
        value = header.get("company_id")
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def is_chunk_authorized(
    result: Dict[str, Any],
    *,
    all_sites: bool,
    allowed_site_ids: Optional[Iterable[Any]] = None,
    require_explicit_site: bool = False,
    company_id: Optional[Any] = None,
    require_explicit_company: bool = False,
) -> bool:
    """Return whether a policy chunk may be shown to the current caller."""
    # Company isolation applies even to all-sites callers: a chunk declared
    # for another company never passes for a company-scoped caller. Callers
    # without a company (super admins / public) are unrestricted here.
    declared_company: Optional[str] = None
    if company_id is not None and str(company_id).strip():
        declared_company = chunk_company_id(result)
        if declared_company is None:
            if require_explicit_company:
                return False
        elif declared_company != str(company_id).strip():
            return False

    if all_sites:
        return True

    declared_sites = chunk_site_ids(result)
    if declared_sites:
        if allowed_site_ids is None:
            # A public/anonymous caller cannot prove membership in any site.
            return False
        allowed = normalize_site_ids(allowed_site_ids)
        return bool(declared_sites & allowed)

    # Company-wide policies live in `policies` (company-owned, site_id=NULL).
    # Once company ownership is proven, site-scoped company employees may read
    # their own company's policies without failing closed on missing site_id.
    source_kind = str(result.get("source_type") or result.get("document_type") or "").strip().lower()
    if (
        company_id is not None
        and str(company_id).strip()
        and declared_company == str(company_id).strip()
        and source_kind == "policy"
    ):
        return True

    # No trustworthy site metadata. Public/global search may use these chunks,
    # but a site-scoped caller must fail closed.
    return not require_explicit_site


def filter_authorized_chunks(
    results: Iterable[Dict[str, Any]],
    *,
    all_sites: bool,
    allowed_site_ids: Optional[Iterable[Any]] = None,
    require_explicit_site: bool = False,
    company_id: Optional[Any] = None,
    require_explicit_company: bool = False,
) -> list:
    """Filter retrieval results before they can reach ranking or the caller."""
    return [
        result
        for result in results
        if is_chunk_authorized(
            result,
            all_sites=all_sites,
            allowed_site_ids=allowed_site_ids,
            require_explicit_site=require_explicit_site,
            company_id=company_id,
            require_explicit_company=require_explicit_company,
        )
    ]


def scope_for_context(context: Any) -> Dict[str, Any]:
    """Build keyword arguments for a trusted ``ToolContext``.

    ``context=None`` means an intentionally public policy search. The index
    only exposes untagged global chunks to that caller.
    """
    company_id = getattr(context, "company_id", None) if context is not None else None
    is_super_admin = getattr(context, "role", None) == "super_admin"
    require_explicit_company = bool(
        company_id is not None and str(company_id).strip() and not is_super_admin
    )

    if context is None:
        return {
            "all_sites": False,
            "allowed_site_ids": None,
            "require_explicit_site": False,
            "company_id": None,
            "require_explicit_company": False,
        }

    if getattr(context, "all_sites", False):
        return {
            "all_sites": True,
            "allowed_site_ids": None,
            "require_explicit_site": False,
            "company_id": None if is_super_admin else company_id,
            "require_explicit_company": require_explicit_company,
        }

    return {
        "all_sites": False,
        "allowed_site_ids": frozenset(getattr(context, "site_ids", ()) or ()),
        "require_explicit_site": True,
        "company_id": None if is_super_admin else company_id,
        "require_explicit_company": require_explicit_company,
    }
