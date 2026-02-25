# Personal AI Employee

> A "Digital FTE" — an autonomous AI agent that proactively manages personal and business affairs 24/7 using Claude Code as the executor and Obsidian as the management dashboard.

**Current Tier: Gold ✅ Complete** | E2E tested 2026-02-21 | 30/30 checks pass

---

## What It Does

The Personal AI Employee runs continuously in the background, monitoring your business tools, analysing incoming items, and preparing recommended actions — all subject to your explicit approval before anything real happens.

- **Monitors** Gmail, Odoo (invoices/expenses), social media inbox, and the vault itself
- **Analyses** items and synthesises a daily CEO briefing, financial alerts, and draft posts
- **Proposes** platform-specific social media copy, payment reminders, email replies
- **Never acts** without Human-in-the-Loop approval on sensitive operations

---

## Architecture Summary

### Perception → Reasoning → Action

```
┌──────────────────────────────────────────────────────────────────────────────┐
│  PERCEPTION LAYER (Watchers)                                                 │
│                                                                              │
│   gmail_watcher.py        Polls Gmail API for new emails                     │
│   odoo_watcher.py         Polls Odoo JSON-RPC for unpaid invoices/expenses   │
│   social_media_watcher.py Scans vault/Inbox/ for social-update files         │
│   briefing_watcher.py     Scheduled daily data aggregation                   │
│                                    │                                         │
│                    Writes to  vault/Needs_Action/                            │
└─────────────────────────────────────┬────────────────────────────────────────┘
                                      │
                                      ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│  REASONING LAYER (Claude Code + Skills)                                      │
│                                                                              │
│   skills/accounting-analyst/       Interprets financial items, flags overdue │
│   skills/social-media-specialist/  Drafts LinkedIn, Twitter/X, Instagram     │
│   skills/briefing-specialist/      Enriches daily CEO briefing narrative     │
│   skills/email-triage/             Categorises and prioritises emails        │
│   skills/vault-manager/            Manages vault file lifecycle              │
│                                    │                                         │
│           Reads vault/Needs_Action/  →  Writes vault/Pending_Approval/       │
│           (with action_summary, risk_assessment, rollback_plan HITL fields)  │
└─────────────────────────────────────┬────────────────────────────────────────┘
                                      │
                              ┌───────┴────────┐
                              │ HUMAN APPROVES │  (moves file to vault/Approved/)
                              └───────┬────────┘
                                      │
                                      ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│  ACTION LAYER (MCP Servers via FastMCP)                                      │
│                                                                              │
│   email_server.py          search_email, draft_email, send_email             │
│   accounting_server.py     get_financial_summary, flag_overdue_payments      │
│   social_media_server.py   publish_to_platforms, get_social_drafts           │
│                                                                              │
│           Reads vault/Approved/  →  Executes (mock or live)                  │
│           Logs all actions to vault/Logs/actions/YYYY-MM-DD.json             │
└──────────────────────────────────────────────────────────────────────────────┘
```

### Vault Directory Map

```
vault/
├── Dashboard.md            Main status view (open in Obsidian)
├── Business_Goals.md       Q1 KPIs — referenced by briefing-specialist
├── Inbox/                  Drop social-update files here to trigger watcher
├── Needs_Action/           Raw observations from all watchers
├── Plans/                  AI-generated action plans (intermediate)
├── Pending_Approval/       HITL gate — review before any action executes
├── Approved/               Human-approved; MCP servers execute from here
├── Rejected/               Declined items (audit trail)
├── Done/                   Completed actions
├── Briefings/              Daily CEO briefings (YYYY-MM-DD-Briefing.md)
├── Accounting/             Financial records (populated by Odoo watcher)
├── Social_Media/           posts_archive.md (mock publication log)
└── Logs/
    ├── actions/            YYYY-MM-DD.json — full audit trail
    ├── errors/             Per-day error logs
    ├── processed_emails.json    Dedup for Gmail
    ├── processed_odoo.json      Dedup for Odoo
    └── processed_social_inbox.json  Dedup for social updates
```

---

## Tech Stack

| Component | Technology | Purpose |
|-----------|-----------|---------|
| Runtime | **Python 3.13+** | All backend components |
| Package manager | **uv** | Dependency management and virtualenv |
| AI Agent | **Claude Code (claude-sonnet-4-6)** | Reasoning layer executor |
| MCP Framework | **FastMCP** (`mcp.server.fastmcp`) | Action layer servers (stdio transport) |
| Vault / Dashboard | **Obsidian** (local markdown) | Human-readable management UI |
| Email | **Gmail API** (OAuth 2.0) | Perception: inbox monitoring |
| Accounting | **Odoo JSON-RPC** (`account.move`, `hr.expense`) | Perception: invoices & expenses |
| Browser Automation | **Playwright** (async) | LinkedIn + WhatsApp watchers |
| Config | **python-dotenv** | `config/.env` loaded by all modules |
| YAML Parsing | **PyYAML** | Frontmatter read/write utilities |
| HTTP | **httpx** (async) | Odoo JSON-RPC client |
| Async | **asyncio** | All watchers and MCP servers |

---

## Quick Start (Gold Tier)

### Prerequisites

- Python 3.13+
- [uv](https://docs.astral.sh/uv/) package manager
- [Obsidian](https://obsidian.md/) (for viewing the vault — open `./vault` as vault)
- Claude Code CLI (`npm install -g @anthropic-ai/claude-code`)

### Installation

```bash
# Clone and enter project
cd AI_Employee_Hackathon

# Install all dependencies
uv sync

# Copy and configure environment
cp config/.env.example config/.env
# Edit config/.env — set DEV_MODE, VAULT_PATH, and any integration credentials
```

### Running the Watchers

Each watcher is an independent process. Run them in separate terminals (or as background services):

```bash
# Email: monitor Gmail inbox
uv run python backend/watchers/gmail_watcher.py --once        # one check
uv run python backend/watchers/gmail_watcher.py               # continuous

# Accounting: fetch Odoo invoices and expenses (mock if ODOO_URL is empty)
uv run python backend/watchers/odoo_watcher.py --once
uv run python backend/watchers/odoo_watcher.py --test-connection

# Social Media: scan vault/Inbox/ for social-update files
uv run python backend/watchers/social_media_watcher.py --once
uv run python backend/watchers/social_media_watcher.py

# Daily CEO Briefing: generate immediately
uv run python backend/watchers/briefing_watcher.py --now
uv run python backend/watchers/briefing_watcher.py            # scheduled at BRIEFING_HOUR
```

### Running the MCP Servers

MCP servers are registered in `config/mcp.json` and launched automatically by Claude Code:

```bash
# Start manually for testing:
uv run python -m backend.mcp_servers.email_server
uv run python -m backend.mcp_servers.accounting_server
uv run python -m backend.mcp_servers.social_media_server
```

### Triggering the Social Media Workflow

```bash
# 1. Drop a file in vault/Inbox/
cat > vault/Inbox/my-announcement.md << 'EOF'
---
type: social-update
title: My Announcement
platforms: [linkedin, twitter]
content_type: announcement
---
Your business update text here...
EOF

# 2. Run the watcher to pick it up
uv run python backend/watchers/social_media_watcher.py --once
# → Creates vault/Needs_Action/social-update-my-announcement-*.md

# 3. Open Claude Code and run the social-media-specialist skill
# → Creates vault/Pending_Approval/social-plan-*.md with LinkedIn + Twitter drafts

# 4. Review and approve:
#    Edit the plan: change status: pending_approval → status: approved
#    Move the file to vault/Approved/

# 5. Publish (mock):
# In Claude Code: "Run publish_to_platforms"
# → Appends to vault/Social_Media/posts_archive.md
```

### Checking the Daily Briefing

```bash
# Generate today's briefing
uv run python backend/watchers/briefing_watcher.py --now

# View it
cat vault/Briefings/$(date +%Y-%m-%d)-Briefing.md
# Or open vault/Briefings/ in Obsidian
```

---

## Safety Features

### DEV_MODE (Default: `true`)

When `DEV_MODE=true` in `config/.env`:
- No real emails are sent
- No real Odoo API calls (mock data used when `ODOO_URL` is empty)
- No real social media posts
- All actions logged for review

**Set `DEV_MODE=false` only when you are ready for live operations.**

### Human-in-the-Loop (HITL)

Every sensitive action follows this flow:

```
Needs_Action/  →  Plans/  →  Pending_Approval/  →  [YOU REVIEW]  →  Approved/ or Rejected/
```

Every plan file in `Pending_Approval/` contains three mandatory HITL fields:

| Field | Purpose |
|-------|---------|
| `action_summary` | One-line description of what will happen |
| `risk_assessment` | What could go wrong and at what severity |
| `rollback_plan` | How to undo the action if something goes wrong |

**Actions that always require HITL approval:**

| Action | Reason |
|--------|--------|
| Any public social post | Irreversible, reputational risk |
| Invoice creation | Financial obligation |
| Payment to new recipient | Fraud risk (requires double confirmation) |
| Payment > $100 | Policy threshold |
| Bulk email (> 5 recipients) | Spam / reputation risk |

### Rate Limits (enforced automatically)

| Channel | Limit | Config |
|---------|-------|--------|
| Email sends | 10 / hour | `config/rate_limits.json` |
| Payments | 3 / hour | `config/rate_limits.json` |
| Social posts | 5 / platform / day | `SOCIAL_DAILY_RATE_LIMIT` in `.env` |

---

## Gold Tier — What's Built

| Module | Files | Status |
|--------|-------|--------|
| Gmail Watcher | `backend/watchers/gmail_watcher.py` | ✅ Operational |
| Odoo Watcher | `backend/watchers/odoo_watcher.py` | ✅ Operational (mock) |
| Social Media Watcher | `backend/watchers/social_media_watcher.py` | ✅ Operational |
| Briefing Watcher | `backend/watchers/briefing_watcher.py` | ✅ Operational |
| Email MCP Server | `backend/mcp_servers/email_server.py` | ✅ Ready |
| Accounting MCP Server | `backend/mcp_servers/accounting_server.py` | ✅ Ready |
| Social Media MCP Server | `backend/mcp_servers/social_media_server.py` | ✅ Ready |
| Briefing Generator | `backend/utils/briefing_generator.py` | ✅ Ready |
| Email Triage Skill | `skills/email-triage/SKILL.md` | ✅ Done |
| Accounting Analyst Skill | `skills/accounting-analyst/SKILL.md` | ✅ Done |
| Social Media Specialist Skill | `skills/social-media-specialist/SKILL.md` | ✅ Done |
| Briefing Specialist Skill | `skills/briefing-specialist/SKILL.md` | ✅ Done |
| Vault Manager Skill | `skills/vault-manager/SKILL.md` | ✅ Done |

---

## Project Structure

```
AI_Employee_Hackathon/
├── backend/
│   ├── watchers/
│   │   ├── base_watcher.py         Abstract base class for all watchers
│   │   ├── gmail_watcher.py        Gmail inbox monitor (Bronze)
│   │   ├── linkedin_watcher.py     LinkedIn notifications (Bronze/Silver)
│   │   ├── whatsapp_watcher.py     WhatsApp messages (Silver)
│   │   ├── odoo_watcher.py         Odoo invoices + expenses (Gold)
│   │   ├── social_media_watcher.py vault/Inbox/ file watcher (Gold)
│   │   └── briefing_watcher.py     Daily briefing scheduler (Gold)
│   ├── mcp_servers/
│   │   ├── email_server.py         Email send/draft/search tools
│   │   ├── accounting_server.py    Financial summary + overdue flags
│   │   └── social_media_server.py  publish_to_platforms + get_social_drafts
│   └── utils/
│       ├── briefing_generator.py   Data gather + markdown render
│       ├── frontmatter.py          YAML frontmatter read/write
│       ├── logging_utils.py        Audit log helpers
│       ├── timestamps.py           ISO 8601 timestamp utilities
│       └── uuid_utils.py           Correlation ID + short ID
├── skills/
│   ├── accounting-analyst/SKILL.md
│   ├── briefing-specialist/SKILL.md
│   ├── email-triage/SKILL.md
│   ├── social-media-specialist/SKILL.md
│   └── vault-manager/SKILL.md
├── vault/                          Obsidian vault (open as vault in Obsidian)
├── config/
│   ├── .env.example                All environment variables documented
│   ├── mcp.json                    MCP server registry
│   └── rate_limits.json            Rate limit thresholds
├── history/prompts/                Prompt History Records (PHRs)
├── specs/                          Feature specs and plans
└── tests/                          Test suite
```

---

## Tier Progression

| Tier | Status | Key Deliverables |
|------|--------|-----------------|
| **Bronze** | ✅ Complete | Gmail watcher, email triage skill, vault structure |
| **Silver** | ✅ Complete | LinkedIn/WhatsApp watchers, email MCP server, HITL workflow |
| **Gold** | ✅ Complete | Odoo integration, social media pipeline, daily CEO briefing |
| **Platinum** | Roadmap | Voice interface, multi-agent orchestration, cloud deployment |

---

## Architecture Principles

1. **Local-First** — All data stays in your Obsidian vault; no external DB required
2. **Privacy-Centric** — Credentials in `config/.env`, never in code or vault files
3. **Separation of Concerns** — Strict Perception → Reasoning → Action layering; MCP servers never call external APIs directly, only read from vault
4. **Skills as First-Class Citizens** — All AI capabilities are modular `SKILL.md` files; swappable without code changes
5. **Human-in-the-Loop** — Sensitive actions always route through `Pending_Approval/` with `action_summary`, `risk_assessment`, and `rollback_plan` fields
6. **Deduplication** — Every watcher maintains a `vault/Logs/processed_*.json` file; no duplicate action files on repeated runs
7. **Full Audit Trail** — Every action logged to `vault/Logs/actions/YYYY-MM-DD.json` with correlation IDs
8. **Fail-Safe Defaults** — `DEV_MODE=true` and `DRY_RUN=true` out of the box

---

## Development

```bash
# Run tests
uv run pytest

# Lint + format
uv run ruff check .
uv run ruff format .

# Type check
uv run mypy backend/
```

---

## License

MIT

---

*Built for the Personal AI Employee Hackathon — Gold Tier complete 2026-02-21*
