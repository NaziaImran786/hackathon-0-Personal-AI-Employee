"""Social Media Watcher — monitors vault/Inbox/ for social-update files.

This is a PERCEPTION layer component. It scans vault/Inbox/ for markdown files
tagged with ``type: social-update`` and creates action files in
``vault/Needs_Action/`` for the social-media-specialist skill to process.

Unlike browser-based watchers (LinkedIn, Gmail), this watcher reads local vault
files — no external API or browser automation required.

Privacy: All data stays local. No external network calls.

Usage:
    # Continuous polling (default 60 s interval)
    uv run python backend/watchers/social_media_watcher.py

    # Single check
    uv run python backend/watchers/social_media_watcher.py --once

    # Dry-run (no files written)
    uv run python backend/watchers/social_media_watcher.py --once --dry-run
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from backend.utils.frontmatter import create_file_with_frontmatter, extract_frontmatter
from backend.utils.logging_utils import log_action
from backend.utils.timestamps import format_filename_timestamp, now_iso
from backend.utils.uuid_utils import correlation_id, short_id
from backend.watchers.base_watcher import BaseWatcher

# Resolve config/.env relative to this file so the watcher finds it
# regardless of the CWD from which it is launched.
_ENV_PATH = Path(__file__).resolve().parents[2] / "config" / ".env"

load_dotenv(_ENV_PATH)

logger = logging.getLogger(__name__)

DEV_MODE = os.getenv("DEV_MODE", "true").lower() == "true"
DRY_RUN = os.getenv("DRY_RUN", "true").lower() == "true"
VAULT_PATH = os.getenv("VAULT_PATH", "./vault")
SOCIAL_CHECK_INTERVAL = int(os.getenv("SOCIAL_CHECK_INTERVAL", "60"))

# How many days to keep processed IDs in the dedup file before pruning
PROCESSED_IDS_RETENTION_DAYS = 7

# Platforms supported by the social-media-specialist skill
ALL_PLATFORMS = ["linkedin", "twitter", "instagram"]


# ── Helpers ───────────────────────────────────────────────────────────


def _slugify(text: str, max_len: int = 40) -> str:
    """Convert *text* to a URL-safe slug."""
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s-]", "", text)
    text = re.sub(r"[\s-]+", "-", text).strip("-")
    return text[:max_len]


def _classify_priority(item: dict[str, Any]) -> str:
    """Return 'high' | 'medium' | 'low' based on item fields."""
    explicit = str(item.get("priority", "")).lower()
    if explicit in {"high", "medium", "low"}:
        return explicit
    content_type = str(item.get("content_type", "")).lower()
    if content_type in {"urgent", "crisis", "press-release"}:
        return "high"
    if content_type in {"announcement", "promotion", "launch"}:
        return "medium"
    return "low"


# ── Watcher ───────────────────────────────────────────────────────────


class SocialMediaWatcher(BaseWatcher):
    """Watches ``vault/Inbox/`` for markdown files tagged ``type: social-update``.

    Each matched inbox file is converted into a ``type: social_update`` action
    file in ``vault/Needs_Action/`` so the social-media-specialist skill can
    generate platform-specific drafts and route them through the HITL workflow.
    """

    def __init__(
        self,
        vault_path: str,
        check_interval: int = SOCIAL_CHECK_INTERVAL,
        dry_run: bool = True,
        dev_mode: bool = True,
    ) -> None:
        super().__init__(vault_path, check_interval)
        self.dry_run = dry_run
        self.dev_mode = dev_mode
        self.inbox_path = self.vault_path / "Inbox"
        self._processed_ids: dict[str, str] = {}
        self._processed_ids_file = self.logs_path / "processed_social_inbox.json"
        self._load_processed_ids()

    # ── Deduplication helpers ─────────────────────────────────────────

    def _load_processed_ids(self) -> None:
        """Load processed IDs from disk."""
        if self._processed_ids_file.exists():
            try:
                data = json.loads(self._processed_ids_file.read_text(encoding="utf-8"))
                self._processed_ids = data.get("processed_ids", {})
            except Exception:
                logger.warning("Could not load processed_social_inbox.json — starting fresh.")
                self._processed_ids = {}
        else:
            self._processed_ids = {}

    def _save_processed_ids(self) -> None:
        """Persist processed IDs to disk."""
        self._processed_ids_file.parent.mkdir(parents=True, exist_ok=True)
        data = {"processed_ids": self._processed_ids, "last_updated": now_iso()}
        self._processed_ids_file.write_text(
            json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def _cleanup_old_ids(self) -> None:
        """Prune entries older than PROCESSED_IDS_RETENTION_DAYS."""
        cutoff = datetime.now(timezone.utc).replace(
            microsecond=0
        ) - __import__("datetime").timedelta(days=PROCESSED_IDS_RETENTION_DAYS)
        before = len(self._processed_ids)
        self._processed_ids = {
            k: v
            for k, v in self._processed_ids.items()
            if datetime.fromisoformat(v.replace("Z", "+00:00")) >= cutoff
        }
        removed = before - len(self._processed_ids)
        if removed:
            logger.info("Pruned %d old processed IDs.", removed)

    # ── Perception ────────────────────────────────────────────────────

    async def check_for_updates(self) -> list[dict[str, Any]]:
        """Scan ``vault/Inbox/`` for unprocessed ``type: social-update`` files."""
        if not self.inbox_path.exists():
            logger.info("Inbox directory not found: %s", self.inbox_path)
            return []

        self._cleanup_old_ids()
        items: list[dict[str, Any]] = []

        for file_path in sorted(self.inbox_path.glob("*.md")):
            if file_path.name.startswith("."):
                continue

            record_key = f"inbox_{file_path.stem}"
            if record_key in self._processed_ids:
                continue

            try:
                raw_content = file_path.read_text(encoding="utf-8")
            except OSError as exc:
                logger.warning("Cannot read %s: %s", file_path, exc)
                continue

            fm, body = extract_frontmatter(raw_content)
            if fm.get("type") != "social-update":
                continue

            items.append(
                {
                    "record_key": record_key,
                    "source_file": file_path.name,
                    "source_path": str(file_path),
                    "title": fm.get("title", file_path.stem),
                    "platforms": fm.get("platforms", ALL_PLATFORMS),
                    "content_type": fm.get("content_type", "general"),
                    "priority": _classify_priority(fm),
                    "raw_update": body,
                    **{k: v for k, v in fm.items() if k not in {"type", "title", "platforms", "content_type", "priority"}},
                }
            )
            logger.info("Detected social-update: %s", file_path.name)

        return items

    # ── Action file creation ──────────────────────────────────────────

    async def create_action_file(self, item: dict[str, Any]) -> Path | None:
        """Create a ``type: social_update`` action file in ``vault/Needs_Action/``."""
        ts = format_filename_timestamp()
        slug = _slugify(item["title"])
        filename = f"social-update-{slug}-{ts}.md"
        dest = self.needs_action / filename

        uid = short_id()
        created_ts = now_iso()
        platforms = item["platforms"]
        if isinstance(platforms, str):
            platforms = [p.strip() for p in platforms.split(",")]

        frontmatter: dict[str, Any] = {
            "type": "social_update",
            "id": f"SOCIAL_{uid}_{ts}",
            "source": "social_media_watcher",
            "source_file": item["source_file"],
            "title": item["title"],
            "platforms": platforms,
            "content_type": item["content_type"],
            "priority": item["priority"],
            "status": "pending",
            "created": created_ts,
        }

        body = f"""## Raw Business Update

{item["raw_update"]}

## Suggested Actions

- [ ] Generate platform-specific drafts (LinkedIn, Twitter/X, Instagram)
- [ ] Review drafts and adjust tone/content per platform
- [ ] Create plan in `vault/Pending_Approval/` with HITL fields (`action_summary`, `risk_assessment`, `rollback_plan`)
- [ ] Get human approval before publishing (requires HITL approval)
- [ ] Publish to approved platforms via `publish_to_platforms` MCP tool
"""

        cid = correlation_id()
        log_entry: dict[str, Any] = {
            "timestamp": created_ts,
            "correlation_id": cid,
            "actor": "social_media_watcher",
            "action_type": "social_update_detected",
            "target": filename,
            "parameters": {
                "source_file": item["source_file"],
                "platforms": platforms,
                "content_type": item["content_type"],
                "priority": item["priority"],
                "dry_run": self.dry_run,
                "dev_mode": self.dev_mode,
            },
        }

        if self.dry_run:
            log_entry["result"] = "dry_run"
            logger.info("[DRY-RUN] Would create %s", dest)
            log_action(self.logs_path, log_entry)
            return None

        try:
            self.needs_action.mkdir(parents=True, exist_ok=True)
            create_file_with_frontmatter(dest, frontmatter, body)
            log_entry["result"] = "success"
            logger.info("Created %s", dest)
        except Exception as exc:
            log_entry["result"] = f"error: {exc}"
            self._log_error(item["source_file"], exc)
            log_action(self.logs_path, log_entry)
            return None

        log_action(self.logs_path, log_entry)

        # Mark processed only after successful file creation
        self._processed_ids[item["record_key"]] = created_ts
        self._save_processed_ids()

        return dest

    # ── Error logging ─────────────────────────────────────────────────

    def _log_error(self, source: str, exc: Exception) -> None:
        errors_dir = self.logs_path / "errors"
        errors_dir.mkdir(parents=True, exist_ok=True)
        today = now_iso()[:10]
        error_file = errors_dir / f"{today}-social-errors.json"
        entry = {"timestamp": now_iso(), "source": source, "error": str(exc)}
        try:
            existing: list = []
            if error_file.exists():
                existing = json.loads(error_file.read_text(encoding="utf-8"))
            existing.append(entry)
            error_file.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            logger.exception("Failed to write error log for %s", source)


# ── CLI entry-point ───────────────────────────────────────────────────


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Social Media Watcher — vault/Inbox/ monitor")
    p.add_argument("--once", action="store_true", help="Run one check then exit")
    p.add_argument("--dry-run", action="store_true", help="Parse files but do not write to vault")
    p.add_argument("--vault", default=VAULT_PATH, help="Path to vault directory")
    p.add_argument(
        "--interval",
        type=int,
        default=SOCIAL_CHECK_INTERVAL,
        help="Polling interval in seconds (ignored with --once)",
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

    watcher = SocialMediaWatcher(
        vault_path=args.vault,
        check_interval=args.interval,
        dry_run=dry_run,
        dev_mode=DEV_MODE,
    )

    logger.info(
        "SocialMediaWatcher starting | vault=%s dry_run=%s dev_mode=%s",
        args.vault, dry_run, DEV_MODE,
    )

    if args.once:
        items = await watcher.check_for_updates()
        if not items:
            logger.info("No new social-update files found in vault/Inbox/.")
        for item in items:
            path = await watcher.create_action_file(item)
            if path:
                logger.info("Action file: %s", path)
    else:
        await watcher.run()


if __name__ == "__main__":
    asyncio.run(_main())
