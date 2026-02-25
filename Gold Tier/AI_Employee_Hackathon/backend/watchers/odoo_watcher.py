"""Odoo watcher - monitors Odoo for unpaid invoices and recent expenses, creating vault action files.

This is a PERCEPTION layer component. It observes Odoo via JSON-RPC and writes
accounting action files to the vault. It never modifies Odoo records.

Usage:
    # Continuous polling
    uv run python backend/watchers/odoo_watcher.py

    # Single check and exit
    uv run python backend/watchers/odoo_watcher.py --once

    # Test connection only
    uv run python backend/watchers/odoo_watcher.py --test-connection
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

# Resolve config/.env relative to this file so the watcher works regardless of CWD.
_ENV_PATH = Path(__file__).parent.parent.parent / "config" / ".env"

from backend.utils.frontmatter import create_file_with_frontmatter
from backend.utils.logging_utils import log_action
from backend.utils.timestamps import format_filename_timestamp, now_iso, today_iso
from backend.utils.uuid_utils import correlation_id, short_id
from backend.watchers.base_watcher import BaseWatcher

logger = logging.getLogger(__name__)

# ── Constants ────────────────────────────────────────────────────────

MAX_RETRIES = 3
INITIAL_BACKOFF = 1.0
MAX_BACKOFF_SECONDS = 60.0
DEFAULT_EXPENSE_DAYS = 30

INVOICE_FIELDS = [
    "name",
    "partner_id",
    "amount_total",
    "amount_residual",
    "currency_id",
    "invoice_date_due",
    "invoice_date",
    "ref",
    "payment_state",
]

EXPENSE_FIELDS = [
    "name",
    "employee_id",
    "total_amount",
    "currency_id",
    "date",
    "sheet_id",
    "state",
]


# ── Helpers ──────────────────────────────────────────────────────────


def _slugify(text: str, max_length: int = 40) -> str:
    """Convert text to a filename-safe slug."""
    slug = str(text).lower()
    slug = re.sub(r"[^a-z0-9]+", "-", slug)
    slug = slug.strip("-")
    return slug[:max_length].rstrip("-")


def _classify_invoice_priority(due_date_str: str | None) -> str:
    """Classify invoice priority based on proximity to due date.

    Returns:
        "high"   — already overdue
        "medium" — due within 7 days
        "low"    — more than 7 days remaining or no due date
    """
    if not due_date_str:
        return "low"
    try:
        due = date.fromisoformat(due_date_str)
        today = date.fromisoformat(today_iso())
        delta = (due - today).days
        if delta <= 0:
            return "high"
        if delta <= 7:
            return "medium"
        return "low"
    except (ValueError, TypeError):
        return "low"


def _resolve_many2one(field_value: Any, fallback: str = "Unknown") -> str:
    """Resolve an Odoo many2one field (list or False) to a display string."""
    if isinstance(field_value, list) and len(field_value) >= 2:
        return str(field_value[1])
    return fallback


# ── Odoo JSON-RPC Client ─────────────────────────────────────────────


class OdooClient:
    """Synchronous Odoo JSON-RPC client using API-key authentication (Odoo 14+).

    Designed to be called via ``asyncio.to_thread()`` from async watchers.

    Args:
        url:      Odoo base URL (e.g. "https://mycompany.odoo.com").
        database: Odoo database name.
        username: Odoo login email.
        api_key:  API key generated in Settings → Users & Companies → Users → <user> → API Keys.
    """

    def __init__(self, url: str, database: str, username: str, api_key: str) -> None:
        self.url = url.rstrip("/")
        self.database = database
        self.username = username
        self.api_key = api_key
        self._uid: int | None = None
        self._session = httpx.Client(timeout=30.0, follow_redirects=True)

    def authenticate(self) -> int:
        """Authenticate via JSON-RPC and cache the user ID.

        Returns:
            The authenticated user ID (uid).

        Raises:
            RuntimeError: If credentials are rejected or the server returns an error.
        """
        payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "id": 1,
            "params": {
                "db": self.database,
                "login": self.username,
                "password": self.api_key,
            },
        }
        response = self._session.post(
            f"{self.url}/web/session/authenticate",
            json=payload,
            headers={"Content-Type": "application/json"},
        )
        response.raise_for_status()
        result = response.json()

        if "error" in result:
            raise RuntimeError(f"Odoo authentication failed: {result['error']}")

        uid = result.get("result", {}).get("uid")
        if not uid:
            raise RuntimeError(
                "Odoo authentication returned empty UID. "
                "Check ODOO_URL, ODOO_DATABASE, ODOO_USERNAME, and ODOO_API_KEY."
            )

        self._uid = uid
        logger.info("Odoo authenticated successfully (UID: %d)", uid)
        return uid

    def _call(
        self,
        model: str,
        method: str,
        args: list[Any],
        kwargs: dict[str, Any] | None = None,
    ) -> Any:
        """Execute an Odoo JSON-RPC ``call_kw`` request.

        Args:
            model:  Odoo model name (e.g. "account.move").
            method: Model method name (e.g. "search_read").
            args:   Positional arguments for the method.
            kwargs: Keyword arguments for the method.

        Returns:
            The ``result`` field of the JSON-RPC response.

        Raises:
            RuntimeError: If the RPC call returns an error block.
        """
        if self._uid is None:
            self.authenticate()

        payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "id": 1,
            "params": {
                "model": model,
                "method": method,
                "args": args,
                "kwargs": kwargs or {},
            },
        }
        response = self._session.post(
            f"{self.url}/web/dataset/call_kw",
            json=payload,
            headers={"Content-Type": "application/json"},
        )
        response.raise_for_status()
        data = response.json()

        if "error" in data:
            raise RuntimeError(f"Odoo RPC error on {model}.{method}: {data['error']}")

        return data.get("result")

    def fetch_unpaid_invoices(self, limit: int = 50) -> list[dict[str, Any]]:
        """Fetch posted customer invoices that have not been fully paid.

        Args:
            limit: Maximum number of records to return.

        Returns:
            List of invoice dicts with keys matching ``INVOICE_FIELDS``.
        """
        domain = [
            ["move_type", "=", "out_invoice"],
            ["state", "=", "posted"],
            ["payment_state", "not in", ["paid", "reversed"]],
        ]
        result = self._call(
            "account.move",
            "search_read",
            [domain],
            {"fields": INVOICE_FIELDS, "limit": limit, "order": "invoice_date_due asc"},
        )
        return result or []

    def fetch_recent_expenses(self, days_back: int = DEFAULT_EXPENSE_DAYS, limit: int = 50) -> list[dict[str, Any]]:
        """Fetch employee expense reports submitted in the last N days.

        Args:
            days_back: Number of days to look back from today.
            limit:     Maximum number of records to return.

        Returns:
            List of expense dicts with keys matching ``EXPENSE_FIELDS``.
        """
        cutoff = (date.today() - timedelta(days=days_back)).isoformat()
        domain = [
            ["state", "in", ["draft", "reported", "validate1"]],
            ["date", ">=", cutoff],
        ]
        result = self._call(
            "hr.expense",
            "search_read",
            [domain],
            {"fields": EXPENSE_FIELDS, "limit": limit, "order": "date desc"},
        )
        return result or []

    def close(self) -> None:
        """Close the underlying HTTP session."""
        self._session.close()


# ── OdooWatcher ──────────────────────────────────────────────────────


class OdooWatcher(BaseWatcher):
    """Watches Odoo for unpaid invoices and recent expenses, creating vault action files.

    Perception layer only — reads from Odoo and writes ``.md`` files to
    ``vault/Needs_Action/`` with ``type: accounting``. Never modifies Odoo records.
    """

    def __init__(
        self,
        vault_path: str,
        odoo_url: str,
        odoo_database: str,
        odoo_username: str,
        odoo_api_key: str,
        check_interval: int = 900,
        expense_days: int = DEFAULT_EXPENSE_DAYS,
        dry_run: bool = True,
        dev_mode: bool = True,
    ) -> None:
        super().__init__(vault_path, check_interval)
        self.odoo_url = odoo_url
        self.odoo_database = odoo_database
        self.odoo_username = odoo_username
        self.odoo_api_key = odoo_api_key
        self.expense_days = expense_days
        self.dry_run = dry_run
        self.dev_mode = dev_mode
        self._client: OdooClient | None = None
        self.processed_ids_path = self.logs_path / "processed_odoo.json"
        self._processed_ids: dict[str, str] = {}  # "{type}_{odoo_id}" → ISO timestamp
        self._last_cleanup: str | None = None
        self._consecutive_errors = 0
        self._backoff_delay = INITIAL_BACKOFF

    # ── Client lifecycle ────────────────────────────────────────────

    def _get_client(self) -> OdooClient:
        """Return an authenticated OdooClient, creating one if needed."""
        if self._client is None:
            self._client = OdooClient(
                url=self.odoo_url,
                database=self.odoo_database,
                username=self.odoo_username,
                api_key=self.odoo_api_key,
            )
            self._client.authenticate()
        return self._client

    # ── Processed IDs ───────────────────────────────────────────────

    def _load_processed_ids(self) -> None:
        """Load processed Odoo record IDs from disk."""
        if not self.processed_ids_path.exists():
            self._processed_ids = {}
            self._last_cleanup = None
            return
        try:
            data = json.loads(self.processed_ids_path.read_text(encoding="utf-8"))
            self._processed_ids = data.get("processed_ids", {})
            self._last_cleanup = data.get("last_cleanup")
        except (json.JSONDecodeError, KeyError):
            self.logger.warning("Corrupted processed_odoo.json, starting fresh")
            self._processed_ids = {}
            self._last_cleanup = None

    def _save_processed_ids(self) -> None:
        """Persist processed Odoo record IDs to disk."""
        self.processed_ids_path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "processed_ids": self._processed_ids,
            "last_cleanup": self._last_cleanup or now_iso(),
        }
        self.processed_ids_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def _cleanup_old_ids(self, retention_days: int = 90) -> None:
        """Remove processed IDs older than the retention window."""
        from backend.utils.timestamps import is_within_hours

        if self._last_cleanup and is_within_hours(self._last_cleanup, 24):
            return

        cutoff_keys = [
            key
            for key, ts in self._processed_ids.items()
            if not is_within_hours(ts, retention_days * 24)
        ]
        for key in cutoff_keys:
            del self._processed_ids[key]
        self._last_cleanup = now_iso()
        if cutoff_keys:
            self.logger.info("Cleaned up %d old processed Odoo IDs", len(cutoff_keys))

    # ── Data Fetching ───────────────────────────────────────────────

    def _fetch_all(self) -> list[dict[str, Any]]:
        """Fetch invoices and expenses from Odoo (synchronous).

        Returns:
            Combined list of parsed item dicts, filtered to exclude already-processed records.
        """
        client = self._get_client()
        items: list[dict[str, Any]] = []

        # ── Unpaid invoices ──────────────────────────────────────
        try:
            invoices = client.fetch_unpaid_invoices()
            for inv in invoices:
                record_key = f"invoice_{inv['id']}"
                if record_key in self._processed_ids:
                    continue
                items.append(
                    {
                        "subtype": "invoice",
                        "odoo_id": inv["id"],
                        "record_key": record_key,
                        "name": inv.get("name") or f"INV/{inv['id']}",
                        "partner": _resolve_many2one(inv.get("partner_id")),
                        "amount_total": float(inv.get("amount_total") or 0),
                        "amount_residual": float(inv.get("amount_residual") or 0),
                        "currency": _resolve_many2one(inv.get("currency_id"), "USD"),
                        "invoice_date": inv.get("invoice_date") or "",
                        "due_date": inv.get("invoice_date_due") or "",
                        "ref": inv.get("ref") or "",
                        "payment_state": inv.get("payment_state") or "not_paid",
                        "priority": _classify_invoice_priority(inv.get("invoice_date_due")),
                    }
                )
            self.logger.debug("Fetched %d unpaid invoices from Odoo", len(invoices))
        except Exception:
            self.logger.exception("Failed to fetch Odoo invoices")

        # ── Recent expenses ──────────────────────────────────────
        try:
            expenses = client.fetch_recent_expenses(days_back=self.expense_days)
            for exp in expenses:
                record_key = f"expense_{exp['id']}"
                if record_key in self._processed_ids:
                    continue
                sheet = exp.get("sheet_id")
                sheet_name = _resolve_many2one(sheet, "No expense report") if sheet else "No expense report"
                items.append(
                    {
                        "subtype": "expense",
                        "odoo_id": exp["id"],
                        "record_key": record_key,
                        "name": exp.get("name") or f"Expense/{exp['id']}",
                        "partner": _resolve_many2one(exp.get("employee_id")),
                        "amount_total": float(exp.get("total_amount") or 0),
                        "amount_residual": float(exp.get("total_amount") or 0),
                        "currency": _resolve_many2one(exp.get("currency_id"), "USD"),
                        "invoice_date": exp.get("date") or "",
                        "due_date": "",
                        "ref": sheet_name,
                        "payment_state": exp.get("state") or "draft",
                        "priority": "medium",
                    }
                )
            self.logger.debug("Fetched %d recent expenses from Odoo", len(expenses))
        except Exception:
            self.logger.exception("Failed to fetch Odoo expenses")

        return items

    def _fetch_with_retry(self) -> list[dict[str, Any]]:
        """Wrap ``_fetch_all`` with exponential-backoff retry for transient errors."""
        last_error: Exception | None = None

        for attempt in range(MAX_RETRIES):
            try:
                return self._fetch_all()
            except (httpx.NetworkError, httpx.TimeoutException) as exc:
                last_error = exc
                delay = min(INITIAL_BACKOFF * (2**attempt), MAX_BACKOFF_SECONDS)
                self.logger.warning(
                    "Network error (attempt %d/%d), retrying in %.1fs: %s",
                    attempt + 1,
                    MAX_RETRIES,
                    delay,
                    exc,
                )
                time.sleep(delay)
            except RuntimeError as exc:
                last_error = exc
                # Re-authenticate once on auth errors
                if "authentication" in str(exc).lower() and attempt == 0:
                    self.logger.warning("Auth error, re-authenticating: %s", exc)
                    self._client = None
                    continue
                raise

        if last_error:
            raise last_error
        return []

    def _mock_items(self) -> list[dict[str, Any]]:
        """Return stable mock items when DEV_MODE is on and no ODOO_URL is configured."""
        return [
            {
                "subtype": "invoice",
                "odoo_id": 9001,
                "record_key": "invoice_9001",
                "name": "INV/2026/0001",
                "partner": "Acme Corp",
                "amount_total": 3500.00,
                "amount_residual": 3500.00,
                "currency": "USD",
                "invoice_date": "2026-01-15",
                "due_date": "2026-02-15",
                "ref": "PO-2026-001",
                "payment_state": "not_paid",
                "priority": "high",
            },
            {
                "subtype": "expense",
                "odoo_id": 9002,
                "record_key": "expense_9002",
                "name": "Travel - Q1 Conference",
                "partner": "Jane Doe",
                "amount_total": 850.00,
                "amount_residual": 850.00,
                "currency": "USD",
                "invoice_date": "2026-02-10",
                "due_date": "",
                "ref": "Expense Report #42",
                "payment_state": "reported",
                "priority": "medium",
            },
        ]

    async def check_for_updates(self) -> list[dict[str, Any]]:
        """Poll Odoo for new unpaid invoices and recent expenses.

        Returns:
            List of item dicts that need action files created.
        """
        self._load_processed_ids()
        self._cleanup_old_ids()

        if not self.odoo_url:
            if self.dev_mode:
                self.logger.info("[DEV_MODE] ODOO_URL not set — returning mock accounting items")
            else:
                self.logger.warning(
                    "ODOO_URL is not configured. Set ODOO_URL in config/.env to connect to "
                    "a real Odoo instance. Returning mock data as fallback."
                )
            # Filter mock items by processed IDs so --once doesn't re-create them
            return [i for i in self._mock_items() if i["record_key"] not in self._processed_ids]

        try:
            items = await asyncio.to_thread(self._fetch_with_retry)
            self._consecutive_errors = 0
            self._backoff_delay = INITIAL_BACKOFF
            return items
        except Exception:
            self._consecutive_errors += 1
            self.logger.exception(
                "Error fetching Odoo data (consecutive errors: %d)",
                self._consecutive_errors,
            )
            self._log_error("odoo_api", "fetch_failed")
            return []

    # ── Action File Creation ────────────────────────────────────────

    async def create_action_file(self, item: dict[str, Any]) -> Path | None:
        """Create a markdown accounting action file in ``vault/Needs_Action/``.

        Args:
            item: Parsed item dict from ``check_for_updates``.

        Returns:
            Path to the created file, or ``None`` in dry-run mode.
        """
        subtype = item["subtype"]
        name_slug = _slugify(item["name"])
        timestamp = format_filename_timestamp()
        filename = f"accounting-{subtype}-{name_slug}-{timestamp}.md"
        file_path = self.needs_action / filename

        item_id = f"ACCOUNTING_{short_id()}_{timestamp}"
        amount_fmt = f"{item['amount_residual']:,.2f} {item['currency']}"

        frontmatter: dict[str, Any] = {
            "type": "accounting",
            "subtype": subtype,
            "id": item_id,
            "source": "odoo_watcher",
            "odoo_id": item["odoo_id"],
            "name": item["name"],
            "partner": item["partner"],
            "amount_total": item["amount_total"],
            "amount_residual": item["amount_residual"],
            "currency": item["currency"],
            "invoice_date": item["invoice_date"],
            "due_date": item["due_date"],
            "ref": item["ref"],
            "payment_state": item["payment_state"],
            "priority": item["priority"],
            "status": "pending",
        }

        if subtype == "invoice":
            body = f"""
## Invoice Details

- **Invoice Number:** {item['name']}
- **Customer:** {item['partner']}
- **Amount Due:** {amount_fmt}
- **Invoice Date:** {item['invoice_date'] or '—'}
- **Due Date:** {item['due_date'] or '—'}
- **Reference:** {item['ref'] or '—'}
- **Payment Status:** {item['payment_state']}

## Suggested Actions

- [ ] Review invoice details in Odoo
- [ ] Send payment reminder to {item['partner']}
- [ ] Escalate if overdue > 30 days (requires HITL approval)
- [ ] Mark as processed after payment received
"""
        else:
            body = f"""
## Expense Details

- **Description:** {item['name']}
- **Employee:** {item['partner']}
- **Amount:** {amount_fmt}
- **Expense Date:** {item['invoice_date'] or '—'}
- **Report:** {item['ref'] or '—'}
- **Status:** {item['payment_state']}

## Suggested Actions

- [ ] Review expense documentation
- [ ] Approve or reject expense report
- [ ] Process reimbursement if approved (requires HITL approval)
- [ ] Update expense status in Odoo
"""

        cid = correlation_id()
        log_entry: dict[str, Any] = {
            "timestamp": now_iso(),
            "correlation_id": cid,
            "actor": "odoo_watcher",
            "action_type": f"odoo_{subtype}_detected",
            "target": filename,
            "parameters": {
                "odoo_id": item["odoo_id"],
                "subtype": subtype,
                "name": item["name"],
                "amount_residual": item["amount_residual"],
                "currency": item["currency"],
                "priority": item["priority"],
                "dry_run": self.dry_run,
                "dev_mode": self.dev_mode,
            },
        }

        if self.dry_run:
            self.logger.info(
                "[DRY RUN] Would create: %s (%s, %s, priority: %s)",
                filename,
                subtype,
                amount_fmt,
                item["priority"],
            )
            log_action(self.logs_path / "actions", {**log_entry, "result": "dry_run"})
            return None

        self.needs_action.mkdir(parents=True, exist_ok=True)
        create_file_with_frontmatter(file_path, frontmatter, body)

        self._processed_ids[item["record_key"]] = now_iso()
        self._save_processed_ids()

        log_action(self.logs_path / "actions", {**log_entry, "action_type": f"odoo_{subtype}_processed", "result": "success"})
        self.logger.info(
            "Created accounting action file: %s (%s, %s, priority: %s)",
            filename,
            subtype,
            amount_fmt,
            item["priority"],
        )
        return file_path

    # ── Error Logging ───────────────────────────────────────────────

    def _log_error(self, target: str, error_msg: str) -> None:
        """Log an error to ``vault/Logs/errors/``."""
        try:
            log_action(
                self.logs_path / "errors",
                {
                    "timestamp": now_iso(),
                    "correlation_id": correlation_id(),
                    "actor": "odoo_watcher",
                    "action_type": "error",
                    "target": target,
                    "error": error_msg,
                    "details": {
                        "consecutive_errors": self._consecutive_errors,
                        "dev_mode": self.dev_mode,
                    },
                    "result": "failure",
                },
            )
        except Exception:
            self.logger.exception("Failed to write error log")


# ── CLI Entry Point ──────────────────────────────────────────────────


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Odoo Watcher - AI Employee Perception Layer")
    parser.add_argument("--once", action="store_true", help="Run a single check and exit")
    parser.add_argument(
        "--test-connection",
        action="store_true",
        help="Verify Odoo credentials and exit",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """CLI entry point for the Odoo watcher."""
    load_dotenv(_ENV_PATH)
    args = _parse_args(argv)

    log_level = os.getenv("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, log_level, logging.INFO),
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    )

    vault_path = os.getenv("VAULT_PATH", "./vault")
    odoo_url = os.getenv("ODOO_URL", "")
    odoo_database = os.getenv("ODOO_DATABASE", "")
    odoo_username = os.getenv("ODOO_USERNAME", "")
    odoo_api_key = os.getenv("ODOO_API_KEY", "")
    check_interval = int(os.getenv("ODOO_CHECK_INTERVAL", "900"))
    expense_days = int(os.getenv("ODOO_EXPENSE_DAYS", str(DEFAULT_EXPENSE_DAYS)))
    dry_run = os.getenv("DRY_RUN", "true").lower() == "true"
    dev_mode = os.getenv("DEV_MODE", "true").lower() == "true"

    if args.test_connection:
        if not odoo_url:
            logger.error("ODOO_URL is not set. Configure it in .env before testing.")
            return
        logger.info("Testing Odoo connection to %s ...", odoo_url)
        client = OdooClient(
            url=odoo_url,
            database=odoo_database,
            username=odoo_username,
            api_key=odoo_api_key,
        )
        try:
            uid = client.authenticate()
            logger.info("Connection successful. Authenticated as UID %d.", uid)
        except Exception as exc:
            logger.error("Connection failed: %s", exc)
        finally:
            client.close()
        return

    watcher = OdooWatcher(
        vault_path=vault_path,
        odoo_url=odoo_url,
        odoo_database=odoo_database,
        odoo_username=odoo_username,
        odoo_api_key=odoo_api_key,
        check_interval=check_interval,
        expense_days=expense_days,
        dry_run=dry_run,
        dev_mode=dev_mode,
    )

    if args.once:
        logger.info("Running single Odoo check...")

        async def single_check() -> None:
            items = await watcher.check_for_updates()
            for item in items:
                await watcher.create_action_file(item)
            logger.info("Check complete. Found %d new Odoo item(s).", len(items))

        asyncio.run(single_check())
        return

    logger.info(
        "Starting Odoo watcher (interval: %ds, dry_run: %s, dev_mode: %s)",
        check_interval,
        dry_run,
        dev_mode,
    )
    asyncio.run(watcher.run())


if __name__ == "__main__":
    main()
