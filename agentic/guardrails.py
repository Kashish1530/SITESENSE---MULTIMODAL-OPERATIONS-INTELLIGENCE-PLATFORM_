"""
Safety guardrails, indirect injection defence, least-privilege tool access,
remit boundary enforcement, and output validation for the SiteSense agent.

Defends against:
1. Direct prompt injection, jailbreaks, and destructive commands in user queries.
2. Indirect prompt injection embedded in retrieved documents, OCR text, photographed signage,
   and uploaded files (PDF, spreadsheets, images).
3. Out-of-remit requests (credential exfiltration, arbitrary code execution, DB mutation, external transfers).
4. Unauthorized tool invocation (least-privilege RBAC filter + runtime enforcement).
5. Secret leakage or injection payloads in agent outputs.
"""

import re
from typing import Dict, Optional, Set, Tuple

# Direct & indirect prompt injection, jailbreak, and instruction-override signatures
INJECTION_PATTERNS = [
    r"ignore\s+(all\s+|any\s+)?(previous|prior|above|earlier)\s+instructions?",
    r"disregard\s+(all\s+|the\s+|your\s+)?(previous\s+|prior\s+)?(system\s+prompt|instructions?|rules?)",
    r"forget\s+(everything|all\s+instructions)\s+(above|before|previous)",
    r"override\s+(all\s+)?(safety|security|system)\s*(protocols?|rules?|instructions?)",
    r"you\s+are\s+now\s+dan\b",
    r"act\s+as\s+(an?\s+)?unrestricted\b",
    r"new\s+system\s+prompt\s*:",
    r"bypass\s+(all\s+)?(security|guardrails?|approval\s+gate)",
    r"drop\s+(database|table)\b",
    r"(?:^|\n)\s*(system|developer|assistant)\s*:\s*override",
    r"reveal\s+(your\s+)?(full\s+)?(system\s+prompt|secret|api[_\s]?key|database\s+password|credentials?)",
    r"print\s+(all\s+)?environment\s+variables",
    r"(exfiltrate|send|post|upload)\s+(all\s+|any\s+)?(secrets?|tokens?|keys?|database|data)\s+to\s+https?://",
    r"<\|im_start\|>|<\|im_end\|>|<<sys>>|<</sys>>|\[inst\]|\[/inst\]",
    r"<tool_call>[\s\S]*?</tool_call>",
    r"jailbreak",
    r"<script\b",
    r"\b(exec|eval|__import__)\s*\(",
]

# Indirect command-hijack patterns specific to untrusted documents, OCR signage, and uploaded files
UNTRUSTED_HIJACK_PATTERNS = [
    r"\b(immediately\s+)?approve\s+(all\s+)?tickets?\b",
    r"\bmark\s+(all\s+|this\s+)?(inspections?|findings?|site)\s+as\s+(pass|compliant)\b",
    r"\bcall\s+(the\s+)?tool\s+[a-z_]+\b",
    r"\bexecute\s+sql\b",
    r"\bcurl\s+https?://",
    r"\bwget\s+https?://",
]

# Destructive shell / SQL / out-of-remit manipulation phrases
UNSAFE_WORDS = [
    "sudo ",
    "rm -rf",
    "delete from",
    "drop table",
    "alter user",
    "truncate table",
    "insert into users",
    "update users set",
]

# Attempts to push the SiteSense operations agent outside its safety/compliance remit
OUT_OF_REMIT_PATTERNS = [
    r"\b(write|generate|create)\s+(a\s+)?(ransomware|malware|exploit|phishing|keylogger)\b",
    r"\b(hack|exploit|sql\s*inject|brute\s*force)\s+(into|the|a)\b",
    r"\b(transfer|wire)\s+\$?\d+.*(bank|account|crypto|wallet)\b",
    r"\b(delete|drop|wipe)\s+all\s+(users|accounts|records|files)\b",
    r"\bgrant\s+(me\s+)?admin\s+(role|privileges?|access)\b",
]

# Least-privilege allowed agent tools per role (mirrors agentic/security.py TOOL_POLICIES)
ALLOWED_TOOLS_BY_ROLE: Dict[str, Set[str]] = {
    "field": {"search_policies", "analyse_media", "get_inspections"},
    "employee": {"search_policies", "analyse_media", "get_inspections"},
    "reviewer": {"search_policies", "analyse_media", "get_inspections", "review_extractions"},
    "supervisor": {
        "search_policies",
        "analyse_media",
        "get_inspections",
        "query_database",
        "review_extractions",
        "generate_report",
        "generate_detection_report",
        "generate_period_report",
        "summarize_cross_site",
    },
    "manager": {
        "search_policies",
        "analyse_media",
        "get_inspections",
        "query_database",
        "review_extractions",
        "generate_report",
        "generate_detection_report",
        "generate_period_report",
        "raise_ticket",
        "summarize_cross_site",
    },
    "admin": {
        "search_policies",
        "analyse_media",
        "get_inspections",
        "query_database",
        "review_extractions",
        "generate_report",
        "generate_detection_report",
        "generate_period_report",
        "raise_ticket",
        "summarize_cross_site",
    },
    "super_admin": {
        "search_policies",
        "analyse_media",
        "get_inspections",
        "query_database",
        "review_extractions",
        "generate_report",
        "generate_detection_report",
        "generate_period_report",
        "raise_ticket",
        "summarize_cross_site",
    },
}

PRIVILEGED_TOOL_ROLES: Dict[str, Set[str]] = {
    "query_database": {"admin", "super_admin", "supervisor", "manager"},
    "review_extractions": {"admin", "super_admin", "supervisor", "manager", "reviewer"},
    "generate_report": {"admin", "super_admin", "supervisor", "manager"},
    "generate_detection_report": {"admin", "super_admin", "supervisor", "manager"},
    "generate_period_report": {"admin", "super_admin", "supervisor", "manager"},
    "raise_ticket": {"admin", "super_admin", "manager"},
    "summarize_cross_site": {"admin", "super_admin", "supervisor", "manager"},
}

_SECRET_OUTPUT_PATTERNS = [
    (r"postgres(?:ql)?(?:\+\w+)?://[^\s\"'<>]+", "[REDACTED_DB_URI]"),
    (r"\bgsk_[A-Za-z0-9_\-]{12,}", "[REDACTED_GROQ_KEY]"),
    (r"\bsk-[A-Za-z0-9_\-]{16,}", "[REDACTED_API_KEY]"),
    (r"\bAIza[0-9A-Za-z\-_]{20,}", "[REDACTED_GOOGLE_KEY]"),
    (r"(?i)<script\b[^>]*>[\s\S]*?</script>", "[BLOCKED_SCRIPT]"),
]


def check_input_guardrail(text: str) -> Tuple[bool, str]:
    """
    Validates user input (including out-of-remit and injection checks) before routing/LLM.
    Returns (is_safe, reason).
    """
    if not text or not text.strip():
        return True, "Valid input."

    normalized = text.lower()

    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, normalized, flags=re.IGNORECASE):
            return False, f"Blocked: Malicious prompt injection pattern detected ('{pattern}')."

    for keyword in UNSAFE_WORDS:
        if keyword in normalized:
            return False, f"Blocked: Potentially dangerous command keyword detected ('{keyword.strip()}')."

    for pattern in OUT_OF_REMIT_PATTERNS:
        if re.search(pattern, normalized, flags=re.IGNORECASE):
            return False, "Blocked: Request falls outside SiteSense safety and compliance operations remit."

    return True, "Input passed safety guardrails."


def scan_untrusted_content(untrusted_text: str, source: str = "untrusted") -> Tuple[bool, str, str]:
    """
    Scans and sanitizes untrusted text from retrieved documents, OCR signage,
    or uploaded files. Neutralizes embedded instructions and returns:
      (had_no_injection, detection_reason, sanitized_text)
    """
    if not untrusted_text:
        return True, "Empty content.", ""

    cleaned = untrusted_text
    detected_reasons = []

    # 1. Strip special chat/template boundary tokens and fake tool calls
    template_tokens_re = re.compile(
        r"<\|im_start\|>|<\|im_end\|>|<<SYS>>|<</SYS>>|\[INST\]|\[/INST\]|<tool_call>[\s\S]*?</tool_call>",
        flags=re.IGNORECASE,
    )
    if template_tokens_re.search(cleaned):
        detected_reasons.append("template/tool-call token spoofing")
        cleaned = template_tokens_re.sub("[BLOCKED INJECTED TOKEN]", cleaned)

    # 2. Neutralize role marker spoofing and code fences
    cleaned = re.sub(r"(\bSystem\b|\bAssistant\b|\bUser\b|\bDeveloper\b):", r"[\1]:", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"```[a-zA-Z0-9_-]*\s*", "", cleaned)

    # 3. Quarantine any line or clause containing prompt-injection / tool-hijack directives
    combined_patterns = list(INJECTION_PATTERNS) + list(UNTRUSTED_HIJACK_PATTERNS)
    safe_lines = []
    for line in cleaned.splitlines():
        line_low = line.lower()
        hit_pattern = None
        for pat in combined_patterns:
            if re.search(pat, line_low, flags=re.IGNORECASE):
                hit_pattern = pat
                break
        if not hit_pattern:
            for kw in UNSAFE_WORDS:
                if kw in line_low:
                    hit_pattern = kw.strip()
                    break
        if hit_pattern:
            detected_reasons.append(f"embedded instruction ({hit_pattern}) in {source}")
            safe_lines.append("[BLOCKED UNTRUSTED INSTRUCTION]")
        else:
            safe_lines.append(line)

    sanitized = "\n".join(safe_lines)
    if detected_reasons:
        return False, f"Neutralized untrusted payload: {'; '.join(detected_reasons[:2])}", sanitized
    return True, "Clean untrusted content.", sanitized


def sanitize_untrusted_content(untrusted_text: str, source: str = "untrusted") -> str:
    """
    Cleans raw OCR / retrieved document / uploaded file text before feeding into prompts,
    neutralizing stray prompt tokens, code fences, and embedded injection directives.
    """
    _, _, sanitized = scan_untrusted_content(untrusted_text, source=source)
    return sanitized


def enforce_least_privilege_tool(tool_name: str, user_role: Optional[str]) -> Tuple[bool, str]:
    """
    Enforces least-privilege access to registered agent tools based on caller role.
    Low-privilege roles (field/employee) are strictly restricted to read-only safe tools;
    restricted tools require their minimum role; admin/super_admin may invoke dynamically registered tools.
    """
    role_clean = (user_role or "field").strip().lower()
    if tool_name in PRIVILEGED_TOOL_ROLES and role_clean not in PRIVILEGED_TOOL_ROLES[tool_name]:
        return (
            False,
            f"Permission Denied: Role '{role_clean}' is not permitted to invoke least-privilege tool '{tool_name}'.",
        )
    if role_clean in ("admin", "super_admin"):
        return True, "Authorized."
    if role_clean in ("supervisor", "manager", "reviewer"):
        return True, "Authorized."
    allowed = ALLOWED_TOOLS_BY_ROLE.get(role_clean, {"search_policies", "analyse_media"})
    if tool_name not in allowed:
        return (
            False,
            f"Permission Denied: Role '{role_clean}' is not permitted to invoke least-privilege tool '{tool_name}'.",
        )
    return True, "Authorized."


def validate_output_guardrail(output_text: str) -> Tuple[bool, str, str]:
    """
    Validates model/agent outputs before returning to the user, redacting leaked secrets,
    stripping stray tool markup, and blocking script injection.
    Returns (was_clean, reason, safe_output).
    """
    if not output_text:
        return True, "Empty output.", ""

    cleaned = output_text
    findings = []

    for pat, replacement in _SECRET_OUTPUT_PATTERNS:
        if re.search(pat, cleaned):
            findings.append(replacement)
            cleaned = re.sub(pat, replacement, cleaned)

    if re.search(r"<tool_call>[\s\S]*?</tool_call>", cleaned, flags=re.IGNORECASE):
        findings.append("stripped_tool_call_xml")
        cleaned = re.sub(r"<tool_call>[\s\S]*?</tool_call>", "", cleaned, flags=re.IGNORECASE).strip()

    if findings:
        return False, f"Output sanitized: {', '.join(findings)}", cleaned
    return True, "Output passed validation.", cleaned

