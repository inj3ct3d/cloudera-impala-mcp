"""Thin stdio MCP server for Agent Studio.

It holds no Impala credentials. Each tool call carries the end user's session
token (issued by the login gateway) and the gateway runs the query with that
user's own LDAP identity, so Ranger policies apply per user.

Env (set in Agent Studio when registering / deploying the MCP):
    GATEWAY_URL            https://impala-login.<your CAI domain>
    GATEWAY_SHARED_SECRET  same value as on the gateway app
    CAI_API_KEY            optional; defaults to CDSW_APIV2_KEY that CAI injects in the pod
    GATEWAY_CA_BUNDLE      optional CA bundle path, or "false" to skip TLS verification (not recommended)
"""

import json
import os
import sys

import httpx
from mcp.server.fastmcp import FastMCP

from .sql_guard import QueryRejected, check_identifier

mcp = FastMCP("Impala Per-User MCP Server")


def _verify():
    v = os.getenv("GATEWAY_CA_BUNDLE", "").strip()
    if v.lower() == "false":
        return False
    return v or True


def _call(path: str, payload: dict) -> str:
    base = os.getenv("GATEWAY_URL", "").rstrip("/")
    if not base or base == "dummy":
        return "Error: GATEWAY_URL is not configured for this MCP server."
    headers = {"X-Gateway-Key": os.getenv("GATEWAY_SHARED_SECRET", "")}
    api_key = os.getenv("CAI_API_KEY") or os.getenv("CDSW_APIV2_KEY")
    if api_key:  # passes the CAI application proxy when called from a workflow pod
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        r = httpx.post(f"{base}{path}", json=payload, headers=headers, timeout=180, verify=_verify())
    except httpx.HTTPError as e:
        return f"Error: cannot reach Impala gateway: {e}"
    ctype = r.headers.get("content-type", "")
    if "application/json" not in ctype:
        return f"Error: gateway returned HTTP {r.status_code} ({ctype or 'no content-type'}). Check GATEWAY_URL / CAI API key."
    data = r.json()
    if r.status_code != 200:
        return f"Error ({r.status_code}): {data.get('detail', data)}"
    return json.dumps(data, ensure_ascii=False, default=str)


@mcp.tool()
def whoami(session_token: str) -> str:
    """Return which Impala (LDAP) user the session token belongs to and when it expires.

    session_token: the Impala session token the end user supplied as workflow input
    (starts with 'ius_'). Pass it exactly as given; never invent or reuse another user's token.
    """
    return _call("/api/whoami", {"token": session_token})


@mcp.tool()
def list_databases(session_token: str) -> str:
    """List Impala databases visible to the end user (filtered by Ranger for that user).

    session_token: the end user's Impala session token (workflow input, starts with 'ius_').
    """
    return _call("/api/execute", {"token": session_token, "sql": "SHOW DATABASES"})


@mcp.tool()
def get_schema(session_token: str, database: str = "") -> str:
    """List tables in a database (default database if empty), as the end user.

    session_token: the end user's Impala session token (workflow input, starts with 'ius_').
    database: optional database name.
    """
    try:
        sql = f"SHOW TABLES IN {check_identifier(database)}" if database else "SHOW TABLES"
    except QueryRejected as e:
        return f"Error: {e}"
    return _call("/api/execute", {"token": session_token, "sql": sql})


@mcp.tool()
def describe_table(session_token: str, table: str) -> str:
    """Show columns and types of a table ('db.table' or 'table'), as the end user.

    session_token: the end user's Impala session token (workflow input, starts with 'ius_').
    """
    try:
        sql = f"DESCRIBE {check_identifier(table)}"
    except QueryRejected as e:
        return f"Error: {e}"
    return _call("/api/execute", {"token": session_token, "sql": sql})


@mcp.tool()
def execute_query(session_token: str, query: str) -> str:
    """Run a read-only SQL query (SELECT/SHOW/DESCRIBE/WITH/EXPLAIN) on Impala as the end user.

    Returns JSON with columns, rows, row_count and truncated. Permission errors mean
    the end user is not allowed to see that data - report that, do not retry with other tokens.

    session_token: the end user's Impala session token (workflow input, starts with 'ius_').
    query: a single Impala SQL statement.
    """
    return _call("/api/execute", {"token": session_token, "sql": query})


@mcp.tool()
def search_catalog(session_token: str, keywords: str, database: str = "") -> str:
    """FIRST STEP for a data question: find tables in the Atlas catalog by business terms.

    Returns: definitions (official formula, filters, exclusions, date basis - follow them exactly),
    tables the end user can access with all columns, and joins (how to connect those tables).
    Normally enough to write the SQL without describe_table.

    session_token: the end user's Impala session token (starts with 'ius_').
    keywords: metric, subject and period words from the question, comma separated, max 5.
        Example: "약정금액,고객,지난달,순위"
    database: optional, limits the search to one database.
    """
    return _call("/api/catalog/search", {"token": session_token, "keywords": keywords, "database": database})


@mcp.tool()
def get_table_catalog(session_token: str, tables: str) -> str:
    """Atlas details (description, owner, columns, tags, glossary terms) of known tables.

    session_token: the end user's Impala session token (starts with 'ius_').
    tables: 'db.table', comma separated, max 5.
    """
    return _call("/api/catalog/tables", {"token": session_token, "table": tables})


@mcp.tool()
def get_table_lineage(session_token: str, table: str) -> str:
    """Where a table's data comes from and which tables use it (Atlas lineage).

    session_token: the end user's Impala session token (starts with 'ius_').
    table: one 'db.table'.
    """
    return _call("/api/catalog/lineage", {"token": session_token, "table": table})


@mcp.tool()
def get_my_access(session_token: str, table: str) -> str:
    """Ranger policies that apply to the end user on one table: allowed / denied actions, masking, row filter.

    Use it when the user asks about permissions, or to explain a permission error or masked values.
    session_token: the end user's Impala session token (starts with 'ius_').
    table: one 'db.table'.
    """
    return _call("/api/catalog/access", {"token": session_token, "table": table})


def main():
    transport = os.getenv("MCP_TRANSPORT", "stdio")
    print(f"Starting Impala Per-User MCP Server (transport={transport})", file=sys.stderr)  # stdout is the protocol
    mcp.run(transport=transport)


if __name__ == "__main__":
    main()
