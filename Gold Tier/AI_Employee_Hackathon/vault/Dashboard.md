---
title: AI Employee Dashboard
created: 2025-02-04
updated: 2026-02-23
type: dashboard
dev_mode: false
system_status: gold_complete
---

# AI Employee Dashboard

## System Status

| Component | Status | Last Check |
|-----------|--------|------------|
| DEV_MODE | `false` | 2026-02-20 |
| Email Watcher | Operational | 2026-02-10 |
| Calendar Watcher | Not Started | - |
| MCP Email Server | Not Started | - |
| Social Media Watcher | Operational | 2026-02-20 |
| Social Media MCP Server | Ready | 2026-02-20 |
| Accounting Watcher | Operational (mock — ODOO_URL not set) | 2026-02-20 |
| Accounting MCP Server | Ready | 2026-02-20 |
| Briefing Watcher | Operational | 2026-02-20 |
| Orchestrator | Not Started | - |

### Health Indicators

- **Vault**: Healthy
- **Tier**: ✅ Gold Complete — 4 watchers, 3 MCP servers, 5 skills
- **Watchers**: 4/4 operational (Gmail, Odoo mock, Social, Briefing)
- **Pending Approvals**: 1 (social plan awaiting review)
- **Errors (24h)**: 0
- **Accounting Items Pending**: 2 (1 overdue invoice, 1 expense)

---

## Active Tasks

> Items currently being processed by the AI Employee

| Task | Source | Priority | Status | Created |
|------|--------|----------|--------|---------|
| INV/2026/0001 — Acme Corp — $3,500 OVERDUE 5d | Odoo Watcher | **high** | pending | 2026-02-20 |
| Travel - Q1 Conference — Jane Doe — $850 expense | Odoo Watcher | medium | pending | 2026-02-20 |
| Gold Tier AI Employee Hackathon Milestone — awaiting HITL approval | Social Watcher | **high** | pending_approval | 2026-02-20 |

**Quick Links:**
- [[Needs_Action/|View Needs Action Queue]]
- [[Pending_Approval/|View Pending Approvals]]
- [[Plans/|View Active Plans]]

---

## Recent Activity

> Last 10 actions taken by the system

| Timestamp | Action | Target | Result |
|-----------|--------|--------|--------|
| 2026-02-23 07:01:32 | Email sent | EMAIL_send_test_manual.md → naziaimran.4df@gmail.com | Moved to Done/ |
| 2026-02-20 18:46:23 | Briefing generated | 2026-02-20-Briefing.md | Written to Briefings/ |
| 2026-02-20 18:44:24 | Social plan created | social-plan-gold-tier-hackathon-milestone-20260220T184424.md | Created in Pending_Approval |
| 2026-02-20 18:43:58 | Social update detected | social-update-gold-tier-ai-employee-hackathon-mileston-20260220T184358.md | Created in Needs_Action |
| 2026-02-20 18:43:34 | Invoice processed | accounting-invoice-inv-2026-0001-20260220T184334.md | Created in Needs_Action |
| 2026-02-20 18:43:34 | Expense processed | accounting-expense-travel-q1-conference-20260220T184334.md | Created in Needs_Action |
| 2026-02-10 02:40:12 | Email ingested | email-hiiiii-20260209T214012.md | Created in Needs_Action |

**View Full Logs:** [[Logs/|Browse All Logs]]

---

## Alerts

> Warnings and notifications requiring attention

### Critical

*No critical alerts*

### Warnings

*No warnings*

### Business Insights

- **INV/2026/0001 overdue 5 days** — Acme Corp owes $3,500.00 USD. Review `vault/Needs_Action/accounting-invoice-inv-2026-0001-*.md` and initiate payment reminder workflow.

### Info

- **ℹ STABLE_MOCK mode** — System running in STABLE_MOCK mode for demo purposes. Live Odoo connector is ready for deployment.
- System initialized on 2025-02-04
- DEV_MODE=false — live mode active (ODOO_URL required for real Odoo data)
- Bronze tier completed on 2026-02-10 - Gmail watcher operational
- **Gold Tier COMPLETE** — all modules verified end-to-end (2026-02-21)
- Odoo watcher + Accounting MCP server operational (2026-02-20)
- Social Media Watcher + Social Media MCP server operational (2026-02-20)
- Briefing Watcher operational — daily CEO briefings active (2026-02-20)
- E2E test: 30/30 checks passed (2026-02-20)

---

## Quick Actions

- **Process Inbox**: Review items in [[Inbox/]]
- **Review Approvals**: Check [[Pending_Approval/]] for items needing decision
- **View Briefing**: See latest [[Briefings/|CEO Briefing]]
- **Check Goals**: Review [[Business_Goals]]
- **Financial Records**: Browse [[Accounting/|Accounting]]
- **Social Content**: Browse [[Social_Media/|Social Media]]
- **Track Progress**: See [[Gold_Tier_Progress]]

---

## Daily Briefings

> Auto-generated each morning by `briefing_watcher`. Enriched by `briefing-specialist` skill.

| Date | File | Health | High Priority | Total Pending | Approvals |
|------|------|--------|---------------|---------------|-----------|
| 2026-02-20 | [[Briefings/2026-02-20-Briefing\|2026-02-20 Briefing]] | ⚠ Needs Attention | 2 | 12 | 2 |

**View All Briefings:** [[Briefings/|Browse Briefings Archive]]

> Configure briefing time: set `BRIEFING_HOUR` (UTC hour, default 8) in `config/.env`.

---

## Financial Snapshot

> Sourced from `vault/Accounting/` — populated by the Accounting Watcher (PERCEPTION layer).

| Metric | Period | Value | Updated |
|--------|--------|-------|---------|
| Revenue (Month) | Feb 2026 | _pending watcher_ | - |
| Outstanding Invoices | Current | **1 — $3,500.00 USD (⚠ overdue 5d — Acme Corp)** | 2026-02-21 |
| Pending Expenses | Current | **1 — $850.00 USD (Q1 Conference)** | 2026-02-21 |
| Payments Pending Approval | Current | 0 | 2026-02-21 |

**View Details:** [[Accounting/|Accounting Records]]

> ⚠ Payments > $100 or to new recipients always require HITL approval before execution.

---

## Social Media Engagement

> Sourced from `vault/Social_Media/` — populated by the Social Media Watcher (PERCEPTION layer).

| Platform | Followers | Posts (7d) | Engagement Rate | Updated |
|----------|-----------|------------|-----------------|---------|
| LinkedIn | _pending watcher_ | 0 | - | - |
| Twitter/X | _pending watcher_ | 0 | - | - |

**Pending Posts (Needs Approval):** [[Pending_Approval/|View Queue]]
**Published Posts:** [[Social_Media/|Browse Social Media]]

> ⚠ All public posts route through `Pending_Approval/` before execution. Rate limit: 5 posts/platform/day.

---

## Statistics (Today)

| Metric                     | Count |
| -------------------------- | ----- |
| Emails Processed           | 1     |
| Accounting Items Processed | 4     |
| Social Updates Detected    | 2     |
| Tasks Completed            | 1     |
| Approvals Pending          | 1     |
| Errors                     | 0     |

---

*Dashboard auto-updates when watchers are running. Last manual refresh: 2026-02-23 — Email to naziaimran.4df@gmail.com sent and archived to Done/. Next: Platinum Tier.*
