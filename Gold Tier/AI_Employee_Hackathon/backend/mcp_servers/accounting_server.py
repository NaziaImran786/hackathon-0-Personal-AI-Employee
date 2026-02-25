"""Accounting MCP Server — exposes financial analysis tools via Model Context Protocol.

This is the ACTION layer entry point for accounting operations. It reads from
vault/Needs_Action/ (populated by odoo_watcher) and exposes two tools:

  - get_financial_summary:  Summarise outstanding invoices and pending expenses.
  - flag_overdue_payments:  Return invoices that are past their due date.

No direct Odoo connection is made here — data is always sourced from the vault,
keeping strict Separation of Concerns (Perception → Reasoning → Action).

Usage:
    uv run python -m backend.mcp_servers.accounting_server
"""

from __future__ import annotations

import logging
import os
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

# Resolve config/.env relative to this file so the server finds it regardless of CWD.
_ENV_PATH = Path(__file__).parent.parent.parent / "config" / ".env"

from backend.utils.frontmatter import extract_frontmatter
from backend.utils.logging_utils import log_action
from backend.utils.timestamps import now_iso, today_iso
from backend.utils.uuid_utils import correlation_id

# ── Configuration ────────────────────────────────────────────────────

load_dotenv(_ENV_PATH)

DEV_MODE = os.getenv("DEV_MODE", "true").lower() == "true"
VAULT_PATH = os.getenv("VAULT_PATH", "./vault")

# Logging MUST go to stderr — stdout is reserved for MCP JSON-RPC
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger(__name__)


# ── Vault reader ─────────────────────────────────────────────────────


def _read_accounting_items(vault_path: str) -> list[dict[str, Any]]:
    """Read all ``type: accounting`` files from ``vault/Needs_Action/``.

    Returns:
        List of frontmatter dicts, one per accounting action file found.
        Each dict has the file name injected as ``_file``.
    """
    needs_action = Path(vault_path) / "Needs_Action"
    if not needs_action.exists():
        return []

    items: list[dict[str, Any]] = []
    for md_file in sorted(needs_action.glob("accounting-*.md")):
        try:
            content = md_file.read_text(encoding="utf-8")
            frontmatter, _ = extract_frontmatter(content)
            if frontmatter.get("type") == "accounting":
                frontmatter["_file"] = md_file.name
                items.append(frontmatter)
        except (OSError, UnicodeDecodeError):
            logger.warning("Could not read accounting file: %s", md_file.name)

    return items


# ── Helpers ──────────────────────────────────────────────────────────


def _log_tool_action(
    action_type: str,
    target: str,
    result: str,
    cid: str,
    duration_ms: int = 0,
    parameters: dict[str, Any] | None = None,
) -> None:
    """Write an audit log entry to ``vault/Logs/actions/``."""
    log_dir = Path(VAULT_PATH) / "Logs" / "actions"
    try:
        log_action(
            log_dir,
            {
                "timestamp": now_iso(),
                "correlation_id": cid,
                "actor": "accounting_mcp",
                "action_type": action_type,
                "target": target,
                "result": result,
                "duration_ms": duration_ms,
                "parameters": parameters or {},
            },
        )
    except OSError:
        logger.exception("Failed to write audit log")


def _days_overdue(due_date_str: str) -> int | None:
    """Return how many days overdue a due date is.

    Positive means overdue; negative means it's still in the future.
    Returns ``None`` if the string is empty or cannot be parsed.
    """
    if not due_date_str:
        return None
    try:
        due = date.fromisoformat(due_date_str)
        today = date.fromisoformat(today_iso())
        return (today - due).days
    except (ValueError, TypeError):
        return None


def _priority_order(priority: str) -> int:
    """Return a sort key for priority strings (high → 0, medium → 1, low → 2)."""
    return {"high": 0, "medium": 1, "low": 2}.get(priority, 1)


# ── Lifespan ─────────────────────────────────────────────────────────


@dataclass
class AppContext:
    """Shared state injected into MCP tool handlers."""

    vault_path: str


@asynccontextmanager
async def app_lifespan(server: FastMCP) -> AsyncIterator[AppContext]:
    """Initialise server context on startup."""
    logger.info(
        "Accounting MCP server started (DEV_MODE=%s, vault=%s)",
        DEV_MODE,
        VAULT_PATH,
    )
    try:
        yield AppContext(vault_path=VAULT_PATH)
    finally:
        logger.info("Accounting MCP server shutting down")


# ── Server ───────────────────────────────────────────────────────────

mcp = FastMCP(
    "accounting-mcp-server",
    instructions=(
        "Accounting tools for the AI Employee. "
        "get_financial_summary reads outstanding invoices and expenses from vault/Needs_Action/ "
        "(populated by the Odoo watcher). "
        "flag_overdue_payments identifies invoices past their due date. "
        "Payment reminders and reimbursements always require HITL approval before execution — "
        "move the relevant file to vault/Pending_Approval/ to start the approval workflow."
    ),
    lifespan=app_lifespan,
)


# ── Tool: get_financial_summary ──────────────────────────────────────


@mcp.tool()
async def get_financial_summary(include_expenses: bool = True) -> str:
    """Summarise outstanding invoices and pending expenses from the vault.

    Reads accounting action files in vault/Needs_Action/ (created by the Odoo
    watcher) and returns a formatted financial snapshot. No external API calls
    are made — data is sourced entirely from the vault.

    Args:
        include_expenses: Whether to include employee expenses in the summary
            (default True).
    """
    cid = correlation_id()
    start = time.time()

    items = _read_accounting_items(VAULT_PATH)
    invoices = [i for i in items if i.get("subtype") == "invoice"]
    expenses = [i for i in items if i.get("subtype") == "expense"] if include_expenses else []

    duration_ms = int((time.time() - start) * 1000)
    _log_tool_action(
        "get_financial_summary",
        "vault/Needs_Action",
        "success",
        cid,
        duration_ms,
        {
            "invoice_count": len(invoices),
            "expense_count": len(expenses),
            "dev_mode": DEV_MODE,
        },
    )

    if not items:
        hint = (
            "[DEV_MODE] " if DEV_MODE else ""
        ) + (
            "No accounting action files found in vault/Needs_Action/. "
            "Run the Odoo watcher to populate data: "
            "uv run python backend/watchers/odoo_watcher.py --once"
        )
        return hint

    lines: list[str] = ["## Financial Summary\n"]

    # ── Invoices ─────────────────────────────────────────────────
    lines.append(f"### Outstanding Invoices ({len(invoices)})\n")
    if invoices:
        totals: dict[str, float] = {}
        for inv in invoices:
            currency = inv.get("currency", "USD")
            totals[currency] = totals.get(currency, 0.0) + float(inv.get("amount_residual") or 0)

        for currency, total in sorted(totals.items()):
            lines.append(f"**Total Outstanding ({currency}):** {total:,.2f}")
        lines.append("")

        lines.append("| Priority | Invoice | Customer | Amount Due | Due Date | Status |")
        lines.append("|----------|---------|----------|------------|----------|--------|")
        for inv in sorted(invoices, key=lambda x: _priority_order(x.get("priority", "low"))):
            overdue = _days_overdue(inv.get("due_date", ""))
            if overdue is None:
                status_str = "—"
            elif overdue > 0:
                status_str = f"⚠ {overdue}d overdue"
            elif overdue == 0:
                status_str = "Due today"
            else:
                status_str = f"Due in {abs(overdue)}d"

            lines.append(
                f"| {inv.get('priority', '—')} "
                f"| {inv.get('name', '—')} "
                f"| {inv.get('partner', '—')} "
                f"| {float(inv.get('amount_residual') or 0):,.2f} {inv.get('currency', '')} "
                f"| {inv.get('due_date', '—')} "
                f"| {status_str} |"
            )
    else:
        lines.append("*No outstanding invoices found in vault.*")

    # ── Expenses ─────────────────────────────────────────────────
    if include_expenses:
        lines.append(f"\n### Pending Expenses ({len(expenses)})\n")
        if expenses:
            exp_totals: dict[str, float] = {}
            for exp in expenses:
                currency = exp.get("currency", "USD")
                exp_totals[currency] = exp_totals.get(currency, 0.0) + float(exp.get("amount_total") or 0)

            for currency, total in sorted(exp_totals.items()):
                lines.append(f"**Total Pending ({currency}):** {total:,.2f}")
            lines.append("")

            lines.append("| Priority | Description | Employee | Amount | Date | Status |")
            lines.append("|----------|-------------|----------|--------|------|--------|")
            for exp in expenses:
                lines.append(
                    f"| {exp.get('priority', '—')} "
                    f"| {exp.get('name', '—')} "
                    f"| {exp.get('partner', '—')} "
                    f"| {float(exp.get('amount_total') or 0):,.2f} {exp.get('currency', '')} "
                    f"| {exp.get('invoice_date', '—')} "
                    f"| {exp.get('payment_state', '—')} |"
                )
        else:
            lines.append("*No pending expenses found in vault.*")

    lines.append(
        f"\n*Generated: {now_iso()} · Source: vault/Needs_Action/ · DEV_MODE: {DEV_MODE}*"
    )
    return "\n".join(lines)


# ── Tool: flag_overdue_payments ──────────────────────────────────────


@mcp.tool()
async def flag_overdue_payments(min_days_overdue: int = 1) -> str:
    """Return a list of customer invoices that are past their due date.

    Reads accounting action files in vault/Needs_Action/ and filters for
    invoices where today's date exceeds the ``due_date`` field by at least
    ``min_days_overdue`` days. No external API calls are made.

    Args:
        min_days_overdue: Minimum number of days past due to include in results
            (default 1, meaning any invoice past its due date).
    """
    cid = correlation_id()
    start = time.time()

    items = _read_accounting_items(VAULT_PATH)
    invoices = [i for i in items if i.get("subtype") == "invoice"]

    overdue: list[dict[str, Any]] = []
    for inv in invoices:
        days = _days_overdue(inv.get("due_date", ""))
        if days is not None and days >= min_days_overdue:
            overdue.append({**inv, "_days_overdue": days})

    overdue.sort(key=lambda x: x["_days_overdue"], reverse=True)

    duration_ms = int((time.time() - start) * 1000)
    _log_tool_action(
        "flag_overdue_payments",
        "vault/Needs_Action",
        "success",
        cid,
        duration_ms,
        {
            "total_invoices": len(invoices),
            "overdue_count": len(overdue),
            "min_days_overdue": min_days_overdue,
            "dev_mode": DEV_MODE,
        },
    )

    if not invoices:
        return (
            "No outstanding invoice files found in vault/Needs_Action/. "
            "Run the Odoo watcher to populate accounting data: "
            "uv run python backend/watchers/odoo_watcher.py --once"
        )

    if not overdue:
        return (
            f"No invoices overdue by {min_days_overdue}+ day(s). "
            f"All {len(invoices)} outstanding invoice(s) are within their due dates."
        )

    # Compute total overdue amounts per currency
    totals: dict[str, float] = {}
    for inv in overdue:
        currency = inv.get("currency", "USD")
        totals[currency] = totals.get(currency, 0.0) + float(inv.get("amount_residual") or 0)

    lines = [f"## Overdue Invoices — {len(overdue)} found (≥{min_days_overdue} day(s))\n"]
    for currency, total in sorted(totals.items()):
        lines.append(f"**Total Overdue ({currency}):** {total:,.2f}")
    lines.append("")

    lines.append("| Days Overdue | Invoice | Customer | Amount Due | Due Date | Priority |")
    lines.append("|:------------:|---------|----------|------------|----------|----------|")
    for inv in overdue:
        lines.append(
            f"| **{inv['_days_overdue']}** "
            f"| {inv.get('name', '—')} "
            f"| {inv.get('partner', '—')} "
            f"| {float(inv.get('amount_residual') or 0):,.2f} {inv.get('currency', '')} "
            f"| {inv.get('due_date', '—')} "
            f"| {inv.get('priority', '—')} |"
        )

    lines.append(
        "\n> ⚠ Payment reminders require human approval before sending. "
        "Move the relevant `accounting-invoice-*.md` file to `vault/Pending_Approval/` "
        "to initiate the HITL workflow."
    )
    lines.append(
        f"\n*Generated: {now_iso()} · Source: vault/Needs_Action/ · DEV_MODE: {DEV_MODE}*"
    )
    return "\n".join(lines)


# ── Entry Point ──────────────────────────────────────────────────────


def main() -> None:
    """CLI entry point for the accounting MCP server."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
