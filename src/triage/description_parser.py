"""Extract routing fields (Project Name, Service Offering) from free text.

ServiceNow descriptions for this team commonly carry labeled lines like:

    Project Name: Claims Modernization
    Service Offering: Provider Data Services

The parser looks for those labels (case-insensitive, ':' / '=' / '-'
separators), captures to end of line (or a comma/semicolon), and returns
normalized values (lowercase, single-spaced) for routing-table lookups.
Missing labels return "".
"""
from __future__ import annotations

import re

_PROJECT_PATTERNS = [
    re.compile(r"\bproject\s+name\s*[:=\-]\s*([^\n\r;,]+)", re.I),
    re.compile(r"\bproject\s*[:=\-]\s*([^\n\r;,]+)", re.I),
]
_OFFERING_PATTERNS = [
    re.compile(r"\bservice\s+offering\s*[:=\-]\s*([^\n\r;,]+)", re.I),
    re.compile(r"\boffering\s*[:=\-]\s*([^\n\r;,]+)", re.I),
]


def _clean(value: str) -> str:
    value = re.sub(r"\s+", " ", value).strip()
    return value.strip(",;.").strip().lower()


def _first_match(patterns: list[re.Pattern], text: str) -> str:
    for pat in patterns:
        m = pat.search(text or "")
        if m:
            cleaned = _clean(m.group(1))
            if cleaned:
                return cleaned
    return ""


def extract_project_name(text: str) -> str:
    """Normalized project name from the text, or "" if not labeled."""
    return _first_match(_PROJECT_PATTERNS, text)


def extract_service_offering(text: str) -> str:
    """Normalized service offering from the text, or "" if not labeled."""
    return _first_match(_OFFERING_PATTERNS, text)


def extract_routing_fields(text: str) -> tuple[str, str]:
    """Returns (project_name, service_offering), each normalized or ""."""
    return extract_project_name(text), extract_service_offering(text)
