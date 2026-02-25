"""Social Media MCP Server — exposes social publishing tools via Model Context Protocol.

This is the ACTION layer entry point for social media operations. It reads from
``vault/Approved/`` (populated after HITL approval of plans in
``vault/Pending_Approval/``) and exposes two tools:

  - publish_to_platforms:  Mock-publish approved social posts, log to
                           ``vault/Social_Media/posts_archive.md``.
  - get_social_drafts:     List social plans awaiting human approval in
                           ``vault/Pending_Approval/``.

No live social platform API calls are made here — publication is logged locally
(mock mode) until real platform credentials are configured.

Strict Separation of Concerns:
  Perception: social_media_watcher → vault/Needs_Action/
  Reasoning:  social-media-specialist skill → vault/Pending_Approval/
  Action:     this server → vault/Approved/ → vault/Social_Media/posts_archive.md

Usage:
    uv run python -m backend.mcp_servers.social_media_server
"""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

# Resolve config/.env relative to this file regardless of CWD.
_ENV_PATH = Path(__file__).parent.parent.parent / "config" / ".env"

from backend.utils.frontmatter import extract_frontmatter
from backend.utils.logging_utils import log_action
from backend.utils.timestamps import now_iso, today_iso
from backend.utils.uuid_utils import correlation_id, short_id

# ── Configuration ────────────────────────────────────────────────────

load_dotenv(_ENV_PATH)

DEV_MODE = os.getenv("DEV_MODE", "true").lower() == "true"
VAULT_PATH = os.getenv("VAULT_PATH", "./vault")
SOCIAL_RATE_LIMIT = int(os.getenv("SOCIAL_DAILY_RATE_LIMIT", "5"))

# Logging MUST go to stderr — stdout is reserved for MCP JSON-RPC
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger(__name__)


# ── App context ──────────────────────────────────────────────────────


@dataclass
class AppContext:
    vault_path: Path
    posts_archive: Path
    approved_dir: Path
    pending_dir: Path
    logs_path: Path
    published_today: dict[str, int] = field(default_factory=dict)  # platform → count


@asynccontextmanager
async def app_lifespan(server: FastMCP) -> AsyncIterator[AppContext]:
    vault = Path(VAULT_PATH)
    ctx = AppContext(
        vault_path=vault,
        posts_archive=vault / "Social_Media" / "posts_archive.md",
        approved_dir=vault / "Approved",
        pending_dir=vault / "Pending_Approval",
        logs_path=vault / "Logs",
    )
    # Count posts already published today to respect rate limits
    ctx.published_today = _count_posts_today(ctx.posts_archive)
    logger.info(
        "SocialMediaServer ready | vault=%s dev_mode=%s posts_today=%s",
        VAULT_PATH, DEV_MODE, ctx.published_today,
    )
    yield ctx


mcp = FastMCP("social-media-server", lifespan=app_lifespan)


# ── Vault helpers ─────────────────────────────────────────────────────


def _read_social_files(directory: Path, status_filter: str | None = None) -> list[dict[str, Any]]:
    """Read all social plan/update files from *directory*.

    Returns a list of frontmatter dicts with an extra ``_file`` key containing
    the file path.
    """
    results: list[dict[str, Any]] = []
    if not directory.exists():
        return results

    for path in sorted(directory.glob("*.md")):
        if path.name.startswith("."):
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except OSError:
            continue
        fm, body = extract_frontmatter(content)
        if fm.get("type") not in {"social_plan", "social_update"}:
            continue
        if status_filter and fm.get("status") != status_filter:
            continue
        fm["_file"] = str(path)
        fm["_filename"] = path.name
        fm["_body"] = body
        results.append(fm)
    return results


def _count_posts_today(archive_path: Path) -> dict[str, int]:
    """Count posts logged in posts_archive.md for today's date."""
    counts: dict[str, int] = {}
    if not archive_path.exists():
        return counts
    today = today_iso()
    for line in archive_path.read_text(encoding="utf-8").splitlines():
        if not line.startswith(f"| {today}"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) >= 3:
            platform = parts[2].lower()
            counts[platform] = counts.get(platform, 0) + 1
    return counts


def _append_to_archive(
    archive_path: Path,
    platform: str,
    title: str,
    content_preview: str,
    source_file: str,
) -> None:
    """Append a row to posts_archive.md, creating the file+header if needed."""
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    ts = now_iso()
    today = ts[:10]
    preview = content_preview.replace("|", "—").replace("\n", " ")[:80]
    row = f"| {today} | {ts} | {platform.capitalize()} | {title} | {preview}... | {source_file} |\n"

    if not archive_path.exists():
        header = (
            "# Social Media Posts Archive\n\n"
            "> Mock publication log — populated by `publish_to_platforms` MCP tool.\n\n"
            "| Date | Timestamp | Platform | Title | Preview | Source File |\n"
            "|------|-----------|----------|-------|---------|-------------|\n"
        )
        archive_path.write_text(header + row, encoding="utf-8")
    else:
        with archive_path.open("a", encoding="utf-8") as f:
            f.write(row)


def _extract_platform_draft(body: str, platform: str) -> str:
    """Extract the draft section for *platform* from a plan file body."""
    markers = {
        "linkedin": ["### LinkedIn", "### linkedin"],
        "twitter": ["### Twitter/X", "### Twitter", "### twitter"],
        "instagram": ["### Instagram", "### instagram"],
    }
    headers = markers.get(platform.lower(), [f"### {platform.capitalize()}"])
    separators = ["---", "### LinkedIn", "### Twitter/X", "### Twitter", "### Instagram", "## Review"]

    for header in headers:
        if header not in body:
            continue
        start = body.index(header) + len(header)
        end = len(body)
        for sep in separators:
            idx = body.find(sep, start)
            if idx != -1 and idx < end and idx > start:
                end = idx
        return body[start:end].strip()
    return ""


def _is_expired(fm: dict[str, Any]) -> bool:
    """Return True if the plan's `expires` timestamp has passed."""
    expires_str = fm.get("expires", "")
    if not expires_str:
        return False
    try:
        expires = datetime.fromisoformat(str(expires_str).replace("Z", "+00:00"))
        return datetime.now(timezone.utc) > expires
    except ValueError:
        return False


# ── MCP Tools ────────────────────────────────────────────────────────


@mcp.tool()
async def publish_to_platforms(
    platform_filter: str = "",
    dry_run: bool = False,
) -> str:
    """Mock-publish approved social posts from vault/Approved/ to posts_archive.md.

    Reads all social plan files in ``vault/Approved/`` with ``status: approved``,
    extracts platform-specific drafts, checks rate limits, and appends entries
    to ``vault/Social_Media/posts_archive.md``.

    Args:
        platform_filter: Comma-separated list of platforms to publish to
                         (e.g. "linkedin,twitter"). Empty = all platforms.
        dry_run: If True, log what would be published without writing to archive.

    Returns:
        Formatted summary of published (or would-publish) posts.
    """
    ctx: AppContext = mcp.get_context().request_context.lifespan_context
    approved = _read_social_files(ctx.approved_dir, status_filter="approved")

    filter_platforms = (
        [p.strip().lower() for p in platform_filter.split(",") if p.strip()]
        if platform_filter
        else []
    )

    if not approved:
        return (
            "## Social Media Publisher\n\n"
            "No approved social posts found in `vault/Approved/`.\n\n"
            "**Workflow reminder:**\n"
            "1. `social_media_watcher` detects files in `vault/Inbox/` → creates `vault/Needs_Action/`\n"
            "2. `social-media-specialist` skill generates drafts → creates `vault/Pending_Approval/`\n"
            "3. Human reviews and sets `status: approved` → moves file to `vault/Approved/`\n"
            "4. This tool reads `vault/Approved/` and publishes (mock).\n"
        )

    published: list[str] = []
    skipped: list[str] = []
    rate_limited: list[str] = []

    cid = correlation_id()
    log_entries: list[dict[str, Any]] = []

    for plan in approved:
        title = plan.get("title", plan.get("action_summary", plan["_filename"]))
        platforms = plan.get("platforms", ["linkedin", "twitter", "instagram"])
        if isinstance(platforms, str):
            platforms = [p.strip() for p in platforms.split(",")]
        source_file = plan["_filename"]

        if _is_expired(plan):
            skipped.append(f"- **{title}** — SKIPPED (plan expired: {plan.get('expires')})")
            continue

        for platform in platforms:
            if filter_platforms and platform.lower() not in filter_platforms:
                continue

            today_count = ctx.published_today.get(platform.lower(), 0)
            if today_count >= SOCIAL_RATE_LIMIT:
                rate_limited.append(
                    f"- **{title}** → {platform.capitalize()} — RATE LIMITED "
                    f"({today_count}/{SOCIAL_RATE_LIMIT} posts today)"
                )
                continue

            draft = _extract_platform_draft(plan["_body"], platform)
            preview = draft[:120] if draft else "[no draft found in plan file]"

            log_entry: dict[str, Any] = {
                "timestamp": now_iso(),
                "correlation_id": cid,
                "actor": "social_media_server",
                "action_type": "social_post_published",
                "target": source_file,
                "parameters": {
                    "platform": platform,
                    "title": title,
                    "dry_run": dry_run,
                    "dev_mode": DEV_MODE,
                    "mock": True,
                },
            }

            if dry_run:
                log_entry["result"] = "dry_run"
                published.append(
                    f"- **{title}** → {platform.capitalize()} — [DRY-RUN] would publish\n"
                    f"  Preview: _{preview}_"
                )
            else:
                _append_to_archive(
                    ctx.posts_archive, platform, title, draft, source_file
                )
                ctx.published_today[platform.lower()] = today_count + 1
                log_entry["result"] = "success (mock)"
                published.append(
                    f"- **{title}** → {platform.capitalize()} — ✅ logged to posts_archive.md\n"
                    f"  Preview: _{preview}_"
                )

            log_entries.append(log_entry)

    for entry in log_entries:
        log_action(ctx.logs_path, entry)

    lines: list[str] = ["## Social Media Publisher\n"]

    if published:
        verb = "Would Publish" if dry_run else "Published"
        lines.append(f"### {verb} ({len(published)} posts)\n")
        lines.extend(published)
        lines.append("")

    if rate_limited:
        lines.append(f"### Rate Limited ({len(rate_limited)} skipped)\n")
        lines.extend(rate_limited)
        lines.append("")

    if skipped:
        lines.append(f"### Skipped ({len(skipped)})\n")
        lines.extend(skipped)
        lines.append("")

    if not published and not rate_limited and not skipped:
        lines.append("No posts matched the selected platforms.")

    lines.append(
        f"\n> ⚠ Mock mode — no real platform API calls made. "
        f"Posts logged to `vault/Social_Media/posts_archive.md`."
    )
    return "\n".join(lines)


@mcp.tool()
async def get_social_drafts(
    include_expired: bool = False,
) -> str:
    """List social media plan files awaiting human approval in vault/Pending_Approval/.

    Args:
        include_expired: If True, include expired drafts in the output.

    Returns:
        Formatted table of pending social plans with status and expiry info.
    """
    ctx: AppContext = mcp.get_context().request_context.lifespan_context
    pending = _read_social_files(ctx.pending_dir)

    if not pending:
        return (
            "## Pending Social Drafts\n\n"
            "No social media plans awaiting approval in `vault/Pending_Approval/`.\n\n"
            "Run the `social-media-specialist` skill on a `type: social_update` "
            "action file to generate drafts."
        )

    lines = ["## Pending Social Drafts\n"]
    active_count = 0
    expired_count = 0

    for plan in pending:
        title = plan.get("action_summary", plan.get("title", plan["_filename"]))
        platforms = plan.get("platforms", [])
        if isinstance(platforms, list):
            platform_str = ", ".join(str(p).capitalize() for p in platforms)
        else:
            platform_str = str(platforms)
        created = str(plan.get("created", "unknown"))[:10]
        expires = str(plan.get("expires", "—"))[:16]
        sensitivity = plan.get("sensitivity", "—")
        expired = _is_expired(plan)

        if expired:
            expired_count += 1
            if not include_expired:
                continue
            status_badge = "⚠ EXPIRED"
        else:
            active_count += 1
            status_badge = "⏳ awaiting approval"

        lines.append(f"### {plan['_filename']}")
        lines.append(f"- **Summary:** {title}")
        lines.append(f"- **Platforms:** {platform_str}")
        lines.append(f"- **Sensitivity:** {sensitivity}")
        lines.append(f"- **Created:** {created}")
        lines.append(f"- **Expires:** {expires}")
        lines.append(f"- **Status:** {status_badge}")
        lines.append("")

    summary_parts = []
    if active_count:
        summary_parts.append(f"{active_count} awaiting approval")
    if expired_count:
        summary_parts.append(f"{expired_count} expired")

    lines.insert(1, f"> **{', '.join(summary_parts) or 'No drafts'}**\n")
    lines.append(
        "**To approve:** Set `status: approved` and move the file to `vault/Approved/`.\n"
        "**To reject:** Set `status: rejected` and add `rejection_reason` to frontmatter.\n"
        "Then run `publish_to_platforms` to mock-publish approved posts."
    )
    return "\n".join(lines)


# ── Server entry-point ────────────────────────────────────────────────

if __name__ == "__main__":
    mcp.run()
