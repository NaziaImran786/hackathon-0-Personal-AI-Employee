"""Briefing Watcher — generates the Daily CEO Briefing on a schedule.

This watcher differs from API-polling watchers (Gmail, Odoo, LinkedIn): instead
of querying an external service, it gathers data from the vault itself and
renders a structured markdown briefing, saved to vault/Briefings/.

Schedule: Checks every hour. Generates one briefing per day once the
configured briefing hour (default 08:00 UTC) has passed and no briefing
for today exists yet.

Usage:
    # Continuous scheduled mode (generates at BRIEFING_HOUR each day)
    uv run python backend/watchers/briefing_watcher.py

    # Generate immediately regardless of schedule
    uv run python backend/watchers/briefing_watcher.py --now

    # Dry-run (print briefing to stdout, do not write file)
    uv run python backend/watchers/briefing_watcher.py --now --dry-run
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from dotenv import load_dotenv

from backend.utils.briefing_generator import gather_briefing_data, render_briefing
from backend.utils.frontmatter import format_with_frontmatter
from backend.utils.logging_utils import log_action
from backend.utils.timestamps import format_filename_timestamp, now_iso, today_iso
from backend.utils.uuid_utils import correlation_id
from backend.watchers.base_watcher import BaseWatcher

# Resolve config/.env relative to this file regardless of CWD.
_ENV_PATH = Path(__file__).resolve().parents[2] / "config" / ".env"

load_dotenv(_ENV_PATH)

logger = logging.getLogger(__name__)

DEV_MODE = os.getenv("DEV_MODE", "true").lower() == "true"
DRY_RUN = os.getenv("DRY_RUN", "true").lower() == "true"
VAULT_PATH = os.getenv("VAULT_PATH", "./vault")
BRIEFING_HOUR = int(os.getenv("BRIEFING_HOUR", "8"))   # UTC hour to generate (default 08:00)
BRIEFING_CHECK_INTERVAL = int(os.getenv("BRIEFING_CHECK_INTERVAL", "3600"))  # 1 hour


class BriefingWatcher(BaseWatcher):
    """Scheduled watcher that generates a Daily CEO Briefing once per day.

    Unlike polling-style watchers, this watcher:
    - Checks once per hour (BRIEFING_CHECK_INTERVAL) if a briefing is due
    - Generates one briefing per calendar day, at or after BRIEFING_HOUR (UTC)
    - Writes the briefing to vault/Briefings/YYYY-MM-DD-Briefing.md
    - Logs the generation event to vault/Logs/actions/
    """

    def __init__(
        self,
        vault_path: str,
        briefing_hour: int = BRIEFING_HOUR,
        check_interval: int = BRIEFING_CHECK_INTERVAL,
        dry_run: bool = True,
        dev_mode: bool = True,
        force_now: bool = False,
    ) -> None:
        super().__init__(vault_path, check_interval)
        self.briefing_hour = briefing_hour
        self.dry_run = dry_run
        self.dev_mode = dev_mode
        self.force_now = force_now
        self.briefings_path = self.vault_path / "Briefings"

    # ── Schedule check ────────────────────────────────────────────────

    def _briefing_due(self) -> bool:
        """Return True if a briefing should be generated now."""
        if self.force_now:
            return True
        current_hour = datetime.now(UTC).hour
        if current_hour < self.briefing_hour:
            logger.debug(
                "Briefing hour not reached (current=%d, target=%d UTC).",
                current_hour, self.briefing_hour,
            )
            return False
        return True

    def _todays_briefing_path(self) -> Path:
        """Return the expected path for today's briefing file."""
        return self.briefings_path / f"{today_iso()}-Briefing.md"

    def _todays_briefing_exists(self) -> bool:
        """Return True if a briefing file already exists for today."""
        return self._todays_briefing_path().exists()

    # ── BaseWatcher interface ─────────────────────────────────────────

    async def check_for_updates(self) -> list[dict]:
        """Return a single item if a briefing should be generated, else empty list."""
        if self._todays_briefing_exists():
            logger.debug("Briefing already exists for %s — skipping.", today_iso())
            return []
        if not self._briefing_due():
            return []
        logger.info("Briefing due for %s — scheduling generation.", today_iso())
        return [{"date": today_iso(), "generate": True}]

    async def create_action_file(self, item: dict) -> Path | None:
        """Generate the CEO briefing and write it to vault/Briefings/."""
        date = item.get("date", today_iso())
        dest = self.briefings_path / f"{date}-Briefing.md"
        cid = correlation_id()
        generated_at = now_iso()

        log_entry: dict = {
            "timestamp": generated_at,
            "correlation_id": cid,
            "actor": "briefing_watcher",
            "action_type": "briefing_generated",
            "target": dest.name,
            "parameters": {
                "date": date,
                "dry_run": self.dry_run,
                "dev_mode": self.dev_mode,
                "force_now": self.force_now,
            },
        }

        logger.info("Gathering briefing data for %s …", date)
        try:
            data = gather_briefing_data(self.vault_path)
            markdown = render_briefing(data)
        except Exception as exc:
            log_entry["result"] = f"error: {exc}"
            log_action(self.logs_path, log_entry)
            logger.exception("Failed to generate briefing for %s", date)
            return None

        if self.dry_run:
            log_entry["result"] = "dry_run"
            log_action(self.logs_path, log_entry)
            logger.info("[DRY-RUN] Briefing for %s (not written):\n%s", date, markdown[:500])
            return None

        try:
            self.briefings_path.mkdir(parents=True, exist_ok=True)
            dest.write_text(markdown, encoding="utf-8")
            log_entry["result"] = "success"
            logger.info("Briefing written → %s", dest)
        except Exception as exc:
            log_entry["result"] = f"error: {exc}"
            log_action(self.logs_path, log_entry)
            logger.exception("Failed to write briefing to %s", dest)
            return None

        log_action(self.logs_path, log_entry)
        return dest

    # ── Scheduling override ───────────────────────────────────────────

    async def run(self) -> None:
        """Hourly scheduling loop — generates one briefing per day."""
        logger.info(
            "BriefingWatcher starting | briefing_hour=%d UTC | check_interval=%ds",
            self.briefing_hour, self.check_interval,
        )
        while True:
            try:
                items = await self.check_for_updates()
                for item in items:
                    path = await self.create_action_file(item)
                    if path:
                        logger.info("✅ Briefing ready: %s", path)
            except Exception:
                logger.exception("Error in BriefingWatcher polling loop")
            await asyncio.sleep(self.check_interval)


# ── CLI ───────────────────────────────────────────────────────────────


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="BriefingWatcher — Daily CEO Briefing generator")
    p.add_argument(
        "--now",
        action="store_true",
        help="Generate briefing immediately, regardless of scheduled hour",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Print briefing content to stdout without writing to vault",
    )
    p.add_argument("--vault", default=VAULT_PATH, help="Path to vault directory")
    p.add_argument(
        "--briefing-hour",
        type=int,
        default=BRIEFING_HOUR,
        help="UTC hour at which to generate the daily briefing (0–23, default 8)",
    )
    p.add_argument(
        "--interval",
        type=int,
        default=BRIEFING_CHECK_INTERVAL,
        help="How often (seconds) to check if briefing is due (continuous mode only)",
    )
    return p.parse_args()


async def _main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        stream=sys.stderr,
    )
    args = _parse_args()
    dry_run = args.dry_run or DRY_RUN

    watcher = BriefingWatcher(
        vault_path=args.vault,
        briefing_hour=args.briefing_hour,
        check_interval=args.interval,
        dry_run=dry_run,
        dev_mode=DEV_MODE,
        force_now=args.now,
    )

    logger.info(
        "BriefingWatcher | vault=%s dry_run=%s dev_mode=%s briefing_hour=%d UTC",
        args.vault, dry_run, DEV_MODE, args.briefing_hour,
    )

    if args.now:
        # Single-shot mode
        items = await watcher.check_for_updates()
        if not items:
            # --now always forces generation even if briefing already exists
            items = [{"date": today_iso(), "generate": True}]
        for item in items:
            path = await watcher.create_action_file(item)
            if path:
                logger.info("Briefing written: %s", path)
            elif dry_run:
                # Re-run and print to stdout
                data = gather_briefing_data(watcher.vault_path)
                markdown = render_briefing(data)
                print(markdown)
    else:
        await watcher.run()


if __name__ == "__main__":
    asyncio.run(_main())
