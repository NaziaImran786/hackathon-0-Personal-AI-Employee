"""Daily CEO Briefing data-gathering utility.

This module collects structured data from the vault (logs, Needs_Action files,
financial snapshots, social media archive, and Business_Goals.md) and renders
it into a professional markdown briefing document.

It is intentionally a pure Python utility — no external API calls, no Claude
invocation. The briefing-specialist SKILL.md describes how Claude should
further enrich the output when running as the reasoning agent.

Usage (programmatic):
    from backend.utils.briefing_generator import gather_briefing_data, render_briefing
    data = gather_briefing_data(Path("./vault"))
    markdown = render_briefing(data)
    Path("vault/Briefings/2026-02-20-Briefing.md").write_text(markdown)
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.utils.frontmatter import extract_frontmatter
from backend.utils.logging_utils import read_logs_for_date
from backend.utils.timestamps import now_iso, today_iso


# ── Data classes ──────────────────────────────────────────────────────


@dataclass
class ActivitySummary:
    """Counts of actions taken by each watcher today."""
    emails_processed: int = 0
    email_senders: list[str] = field(default_factory=list)
    odoo_invoices_processed: int = 0
    odoo_expenses_processed: int = 0
    social_posts_processed: int = 0
    briefings_generated: int = 0
    total_actions: int = 0
    errors: int = 0
    action_type_counts: dict[str, int] = field(default_factory=dict)


@dataclass
class PendingItem:
    """A single item awaiting attention in vault/Needs_Action/."""
    title: str
    item_type: str    # "accounting", "email", "social_update", etc.
    priority: str     # "high" | "medium" | "low"
    source: str
    filename: str
    created: str = ""
    subtype: str = ""  # "invoice" | "expense" for accounting items
    amount: float = 0.0
    currency: str = ""
    due_date: str = ""


@dataclass
class FinancialSnapshot:
    """Outstanding invoices and expenses from vault/Needs_Action/."""
    outstanding_invoices: list[dict[str, Any]] = field(default_factory=list)
    pending_expenses: list[dict[str, Any]] = field(default_factory=list)
    total_outstanding_usd: float = 0.0
    total_expenses_usd: float = 0.0
    overdue_count: int = 0
    overdue_amount_usd: float = 0.0


@dataclass
class SocialSnapshot:
    """Social media activity for today."""
    posts_today: dict[str, int] = field(default_factory=dict)   # platform → count
    pending_drafts: int = 0
    total_published: int = 0


@dataclass
class BriefingData:
    """Complete dataset used to render the CEO briefing."""
    date: str
    generated_at: str
    activity: ActivitySummary
    high_priority_items: list[PendingItem]
    medium_priority_items: list[PendingItem]
    financial: FinancialSnapshot
    social: SocialSnapshot
    goals_content: str          # raw markdown body of vault/Business_Goals.md
    pending_approvals_count: int = 0
    total_pending_count: int = 0


# ── Data gatherers ────────────────────────────────────────────────────


def _gather_activity(logs_path: Path, date: str) -> ActivitySummary:
    """Parse today's action log and build activity counts."""
    summary = ActivitySummary()
    entries = read_logs_for_date(logs_path / "actions", date)

    for entry in entries:
        if entry.get("result") in {"dry_run"}:
            continue  # Only count real actions

        actor = entry.get("actor", "")
        action_type = entry.get("action_type", "")
        result = entry.get("result", "")

        if "error" in result.lower():
            summary.errors += 1
            continue

        summary.total_actions += 1
        summary.action_type_counts[action_type] = (
            summary.action_type_counts.get(action_type, 0) + 1
        )

        params = entry.get("parameters", {})

        if actor == "gmail_watcher" or action_type == "email_processed":
            summary.emails_processed += 1
            sender = params.get("sender", "")
            if sender and sender not in summary.email_senders:
                summary.email_senders.append(sender)

        elif actor == "odoo_watcher":
            subtype = params.get("subtype", "")
            if subtype == "invoice":
                summary.odoo_invoices_processed += 1
            elif subtype == "expense":
                summary.odoo_expenses_processed += 1

        elif actor == "social_media_watcher":
            summary.social_posts_processed += 1

        elif actor == "briefing_watcher":
            summary.briefings_generated += 1

    return summary


def _gather_pending_items(needs_action_path: Path) -> list[PendingItem]:
    """Scan vault/Needs_Action/ and return all pending action files."""
    items: list[PendingItem] = []
    if not needs_action_path.exists():
        return items

    for path in sorted(needs_action_path.glob("*.md")):
        if path.name.startswith("."):
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except OSError:
            continue

        fm, _ = extract_frontmatter(content)
        if not fm or fm.get("status", "pending") not in {"pending", ""}:
            continue

        item_type = str(fm.get("type", "unknown"))
        priority = str(fm.get("priority", "low")).lower()

        # Build title depending on type
        if item_type == "accounting":
            subtype = str(fm.get("subtype", ""))
            name = str(fm.get("name", path.stem))
            partner = str(fm.get("partner", ""))
            amount = float(fm.get("amount_residual", 0))
            currency = str(fm.get("currency", ""))
            title = f"{name} — {partner} — {currency} {amount:,.2f}" if partner else name
        elif item_type == "email":
            title = str(fm.get("subject", path.stem))
        elif item_type == "social_update":
            title = str(fm.get("title", path.stem))
        else:
            title = str(fm.get("title", fm.get("name", path.stem)))

        items.append(
            PendingItem(
                title=title,
                item_type=item_type,
                priority=priority,
                source=str(fm.get("source", "")),
                filename=path.name,
                created=str(fm.get("created", "")),
                subtype=str(fm.get("subtype", "")),
                amount=float(fm.get("amount_residual", 0)),
                currency=str(fm.get("currency", "")),
                due_date=str(fm.get("due_date", "")),
            )
        )

    return items


def _gather_financial(needs_action_path: Path) -> FinancialSnapshot:
    """Build financial snapshot from vault/Needs_Action/accounting-*.md files."""
    snapshot = FinancialSnapshot()
    if not needs_action_path.exists():
        return snapshot

    today = datetime.now(UTC).date()

    for path in sorted(needs_action_path.glob("accounting-*.md")):
        try:
            content = path.read_text(encoding="utf-8")
        except OSError:
            continue

        fm, _ = extract_frontmatter(content)
        if fm.get("type") != "accounting":
            continue
        if fm.get("status", "pending") not in {"pending", ""}:
            continue

        record: dict[str, Any] = {
            "name": fm.get("name", path.stem),
            "partner": fm.get("partner", ""),
            "amount": float(fm.get("amount_residual", 0)),
            "currency": fm.get("currency", "USD"),
            "due_date": str(fm.get("due_date", "")),
            "priority": fm.get("priority", "low"),
            "subtype": fm.get("subtype", ""),
            "filename": path.name,
        }

        # Calculate days overdue
        due_str = record["due_date"]
        if due_str:
            try:
                due_date = datetime.fromisoformat(str(due_str)).date()
                days_over = (today - due_date).days
                record["days_overdue"] = max(0, days_over)
            except ValueError:
                record["days_overdue"] = 0
        else:
            record["days_overdue"] = 0

        if record["subtype"] == "invoice":
            snapshot.outstanding_invoices.append(record)
            if record["currency"] == "USD":
                snapshot.total_outstanding_usd += record["amount"]
            if record["days_overdue"] > 0:
                snapshot.overdue_count += 1
                snapshot.overdue_amount_usd += record["amount"]
        elif record["subtype"] == "expense":
            snapshot.pending_expenses.append(record)
            if record["currency"] == "USD":
                snapshot.total_expenses_usd += record["amount"]

    return snapshot


def _gather_social(vault_path: Path, date: str) -> SocialSnapshot:
    """Count today's social media posts from posts_archive.md."""
    snapshot = SocialSnapshot()
    archive = vault_path / "Social_Media" / "posts_archive.md"

    if archive.exists():
        for line in archive.read_text(encoding="utf-8").splitlines():
            if not line.startswith(f"| {date}"):
                continue
            parts = [p.strip() for p in line.split("|")]
            if len(parts) >= 3:
                platform = parts[2].lower()
                snapshot.posts_today[platform] = snapshot.posts_today.get(platform, 0) + 1
                snapshot.total_published += 1

    # Count pending drafts in Pending_Approval/
    pending_dir = vault_path / "Pending_Approval"
    if pending_dir.exists():
        for path in pending_dir.glob("*.md"):
            try:
                fm, _ = extract_frontmatter(path.read_text(encoding="utf-8"))
                if fm.get("type") == "social_plan" and fm.get("status") == "pending_approval":
                    snapshot.pending_drafts += 1
            except OSError:
                continue

    return snapshot


def _gather_goals(vault_path: Path) -> str:
    """Read vault/Business_Goals.md and return the body content."""
    goals_file = vault_path / "Business_Goals.md"
    if not goals_file.exists():
        return "_Business_Goals.md not found. Create vault/Business_Goals.md to track Q1 KPIs._"
    try:
        _, body = extract_frontmatter(goals_file.read_text(encoding="utf-8"))
        return body.strip()
    except OSError:
        return "_Could not read Business_Goals.md._"


def _count_pending_approvals(vault_path: Path) -> int:
    """Count files in vault/Pending_Approval/ awaiting human review."""
    pending_dir = vault_path / "Pending_Approval"
    if not pending_dir.exists():
        return 0
    return sum(
        1 for p in pending_dir.glob("*.md")
        if not p.name.startswith(".")
    )


# ── Main gather function ──────────────────────────────────────────────


def gather_briefing_data(vault_path: Path) -> BriefingData:
    """Collect all data needed for the CEO briefing.

    Args:
        vault_path: Absolute or relative path to the vault directory.

    Returns:
        BriefingData populated with today's activity, financials, and social data.
    """
    date = today_iso()
    logs_path = vault_path / "Logs"
    needs_action = vault_path / "Needs_Action"

    activity = _gather_activity(logs_path, date)
    pending_items = _gather_pending_items(needs_action)
    financial = _gather_financial(needs_action)
    social = _gather_social(vault_path, date)
    goals_content = _gather_goals(vault_path)
    pending_approvals = _count_pending_approvals(vault_path)

    high = [i for i in pending_items if i.priority == "high"]
    medium = [i for i in pending_items if i.priority == "medium"]

    return BriefingData(
        date=date,
        generated_at=now_iso(),
        activity=activity,
        high_priority_items=high,
        medium_priority_items=medium,
        financial=financial,
        social=social,
        goals_content=goals_content,
        pending_approvals_count=pending_approvals,
        total_pending_count=len(pending_items),
    )


# ── Renderer ──────────────────────────────────────────────────────────


def _health_status(data: BriefingData) -> str:
    """Return a health label based on high-priority items and errors."""
    if data.financial.overdue_count > 0 or len(data.high_priority_items) > 2:
        return "⚠ Needs Attention"
    if data.activity.errors > 0:
        return "⚠ Errors Detected"
    if data.total_pending_count == 0:
        return "✅ All Clear"
    return "🟡 Action Required"


def render_briefing(data: BriefingData) -> str:
    """Render BriefingData into a markdown CEO briefing document.

    Args:
        data: Populated BriefingData from gather_briefing_data().

    Returns:
        Complete markdown string for the briefing file.
    """
    today = data.date
    ts = data.generated_at
    health = _health_status(data)
    a = data.activity
    f = data.financial
    s = data.social

    lines: list[str] = [
        f"---",
        f"title: Daily Briefing — {today}",
        f"date: {today}",
        f"generated_at: {ts}",
        f"type: briefing",
        f"health_status: {health}",
        f"high_priority_count: {len(data.high_priority_items)}",
        f"total_pending: {data.total_pending_count}",
        f"pending_approvals: {data.pending_approvals_count}",
        f"---",
        "",
        f"# Daily Briefing — {today}",
        "",
        f"> Generated: {ts} | Health: **{health}** | Pending Approvals: {data.pending_approvals_count}",
        "",
        "---",
        "",
    ]

    # ── 📈 Business Health ─────────────────────────────────────────
    lines += [
        "## 📈 Business Health",
        "",
        f"| Metric | Value |",
        f"|--------|-------|",
        f"| System Health | **{health}** |",
        f"| Total Actions Today | {a.total_actions} |",
        f"| Errors Today | {'⚠ ' + str(a.errors) if a.errors else '✅ None'} |",
        f"| Pending Items (Needs Action) | {data.total_pending_count} |",
        f"| High Priority Items | {'🔴 ' + str(len(data.high_priority_items)) if data.high_priority_items else '✅ None'} |",
        f"| Pending Approvals | {data.pending_approvals_count} |",
        "",
    ]

    if a.action_type_counts:
        lines.append("**Actions Breakdown:**")
        lines.append("")
        for action_type, count in sorted(a.action_type_counts.items()):
            lines.append(f"- `{action_type}`: {count}")
        lines.append("")

    lines.append("---")
    lines.append("")

    # ── 📧 Communications ──────────────────────────────────────────
    lines += [
        "## 📧 Communications",
        "",
        f"| Metric | Value |",
        f"|--------|-------|",
        f"| Emails Processed Today | {a.emails_processed} |",
    ]
    if a.email_senders:
        lines.append(f"| Senders | {', '.join(a.email_senders[:5])} |")
    lines.append("")

    if a.emails_processed == 0:
        lines.append("_No new emails processed today._")
    else:
        lines.append(
            f"✅ {a.emails_processed} email(s) ingested and filed in `vault/Needs_Action/`."
        )
        if a.email_senders:
            lines.append(f"Senders: {', '.join(a.email_senders)}")
    lines += ["", "---", ""]

    # ── 💰 Financial Summary ───────────────────────────────────────
    lines += [
        "## 💰 Financial Summary",
        "",
        f"| Metric | Value |",
        f"|--------|-------|",
        f"| Outstanding Invoices | {len(f.outstanding_invoices)} |",
        f"| Total Outstanding | **${f.total_outstanding_usd:,.2f} USD** |",
        f"| Overdue Invoices | {'🔴 ' + str(f.overdue_count) + ' — $' + f'{f.overdue_amount_usd:,.2f} USD' if f.overdue_count else '✅ None'} |",
        f"| Pending Expenses | {len(f.pending_expenses)} |",
        f"| Total Pending Expenses | **${f.total_expenses_usd:,.2f} USD** |",
        "",
    ]

    if f.outstanding_invoices:
        lines.append("**Outstanding Invoices:**")
        lines.append("")
        lines.append("| Invoice | Partner | Amount | Due Date | Days Overdue |")
        lines.append("|---------|---------|--------|----------|--------------|")
        for inv in f.outstanding_invoices:
            overdue_str = (
                f"🔴 **{inv['days_overdue']}d**" if inv["days_overdue"] > 0 else "✅ On time"
            )
            lines.append(
                f"| {inv['name']} | {inv['partner']} "
                f"| {inv['currency']} {inv['amount']:,.2f} "
                f"| {inv['due_date'] or '—'} | {overdue_str} |"
            )
        lines.append("")

    if f.pending_expenses:
        lines.append("**Pending Expenses:**")
        lines.append("")
        lines.append("| Description | Employee | Amount | Status |")
        lines.append("|-------------|----------|--------|--------|")
        for exp in f.pending_expenses:
            lines.append(
                f"| {exp['name']} | {exp['partner']} "
                f"| {exp['currency']} {exp['amount']:,.2f} "
                f"| {exp.get('priority', 'medium')} |"
            )
        lines.append("")

    if not f.outstanding_invoices and not f.pending_expenses:
        lines.append("_No accounting items in vault/Needs_Action/. Run `odoo_watcher --once` to fetch._")
        lines.append("")

    lines += ["---", ""]

    # ── 📱 Social Presence ─────────────────────────────────────────
    lines += [
        "## 📱 Social Presence",
        "",
        f"| Platform | Posts Today | Daily Limit |",
        f"|----------|------------|-------------|",
    ]
    all_platforms = ["linkedin", "twitter", "instagram"]
    for platform in all_platforms:
        count = s.posts_today.get(platform, 0)
        lines.append(f"| {platform.capitalize()} | {count} | 5 |")
    lines += [
        "",
        f"**Pending Drafts (awaiting approval):** {s.pending_drafts}",
        f"**Total Published (today):** {s.total_published}",
        "",
    ]
    if s.total_published == 0 and s.pending_drafts == 0:
        lines.append(
            "_No social activity today. Add a file with `type: social-update` to "
            "`vault/Inbox/` to trigger the social-media-specialist skill._"
        )
        lines.append("")
    lines += ["---", ""]

    # ── ⚠ Urgent Actions ──────────────────────────────────────────
    lines += ["## ⚠ Urgent Actions", ""]

    if not data.high_priority_items:
        lines.append("✅ No high-priority items. All clear.\n")
    else:
        lines.append(f"**{len(data.high_priority_items)} item(s) require immediate attention:**\n")
        lines.append("| # | Item | Type | Due Date | Action |")
        lines.append("|---|------|------|----------|--------|")
        for i, item in enumerate(data.high_priority_items, 1):
            due = item.due_date if item.due_date else "—"
            action = (
                "Review & initiate payment reminder"
                if item.item_type == "accounting" and item.subtype == "invoice"
                else "Review & act"
            )
            lines.append(f"| {i} | {item.title} | {item.item_type} | {due} | {action} |")
        lines.append("")

    if data.medium_priority_items:
        lines.append(f"**{len(data.medium_priority_items)} medium-priority item(s):**\n")
        for item in data.medium_priority_items:
            lines.append(f"- `{item.filename}` — {item.title}")
        lines.append("")

    lines += ["---", ""]

    # ── 🎯 Q1 2026 Goal Progress ───────────────────────────────────
    lines += [
        "## 🎯 Q1 2026 Goal Progress",
        "",
        "> Source: `vault/Business_Goals.md`",
        "",
    ]

    # Extract just the Key Results table if present, otherwise show full content
    kr_match = re.search(
        r"(### Key Results.*?)(?=\n---|\n##|\Z)", data.goals_content, re.DOTALL
    )
    if kr_match:
        lines.append(kr_match.group(1).strip())
    else:
        lines.append(
            "_Key Results not yet defined in vault/Business_Goals.md. "
            "Update the Goals file with your Q1 2026 OKRs._"
        )
    lines += ["", "**Full goals:** [[Business_Goals]]", "", "---", ""]

    # ── 📋 Today's Activity Log ────────────────────────────────────
    lines += [
        "## 📋 Today's Activity Log",
        "",
        f"| Component | Processed |",
        f"|-----------|-----------|",
        f"| Emails | {a.emails_processed} |",
        f"| Odoo Invoices | {a.odoo_invoices_processed} |",
        f"| Odoo Expenses | {a.odoo_expenses_processed} |",
        f"| Social Updates | {a.social_posts_processed} |",
        f"| Total Actions | {a.total_actions} |",
        f"| Errors | {a.errors} |",
        "",
        "**Full logs:** [[Logs/|Browse All Logs]]",
        "",
        "---",
        "",
        f"*Briefing auto-generated by `briefing_watcher` at {ts}.*",
        f"*Enrich with the `briefing-specialist` skill for executive narrative.*",
        "",
    ]

    return "\n".join(lines)
