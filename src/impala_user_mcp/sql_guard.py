"""Read-only SQL check.

This is a first line of defence only. The real per-user enforcement is Ranger,
because every query runs with the end user's own LDAP identity.
"""

import re

READ_ONLY_PREFIXES = {"select", "show", "describe", "desc", "with", "explain", "values"}
WRITE_KEYWORDS = re.compile(
    r"\b(insert|upsert|update|delete|merge|create|drop|alter|truncate|load|invalidate|"
    r"refresh|compute|grant|revoke|set|use)\b",
    re.IGNORECASE,
)
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$")


class QueryRejected(ValueError):
    pass


def _strip_comments(sql: str) -> str:
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    return re.sub(r"--[^\n]*", " ", sql)


def _strip_string_literals(sql: str) -> str:
    return re.sub(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", "''", sql)


def check_read_only(sql: str) -> str:
    """Return the normalized single statement, or raise QueryRejected."""
    cleaned = _strip_comments(sql).strip().rstrip(";").strip()
    if not cleaned:
        raise QueryRejected("Empty query.")
    no_strings = _strip_string_literals(cleaned)
    if ";" in no_strings:
        raise QueryRejected("Only a single statement is allowed.")
    first = no_strings.split(None, 1)[0].lower()
    if first not in READ_ONLY_PREFIXES:
        raise QueryRejected(f"Only read-only queries are allowed ({', '.join(sorted(READ_ONLY_PREFIXES))}).")
    if first in {"with", "explain"} and WRITE_KEYWORDS.search(no_strings):
        raise QueryRejected("Write statements are not allowed.")
    return cleaned


def check_identifier(name: str) -> str:
    if not IDENTIFIER.match(name or ""):
        raise QueryRejected(f"Invalid identifier: {name!r}")
    return name
