---
id: 007
title: Build Odoo Integration Module
stage: green
date: 2026-02-20
surface: agent
model: claude-sonnet-4-6
feature: odoo-integration
branch: 001-email-mcp-server
user: user
command: null
labels: ["gold-tier","odoo","accounting","mcp","watcher","json-rpc","hitl"]
links:
  spec: null
  ticket: null
  adr: null
  pr: null
files:
  - backend/watchers/odoo_watcher.py
  - backend/mcp_servers/accounting_server.py
  - skills/accounting-analyst/SKILL.md
  - config/mcp.json
  - config/.env.example
tests:
  - "uv run python backend/watchers/odoo_watcher.py --once (DEV_MODE mock data)"
  - "uv run python backend/watchers/odoo_watcher.py --test-connection"
  - "uv run python -m backend.mcp_servers.accounting_server"
---

## Prompt

I need to build the Odoo integration module.

Create a new watcher backend/watchers/odoo_watcher.py that connects to an Odoo instance via JSON-RPC.

It should fetch unpaid invoices and recent expenses, then create action files in vault/Needs_Action/ with the type accounting.

Create a new MCP tool in a new file backend/mcp_servers/accounting_server.py with capabilities: get_financial_summary and flag_overdue_payments.

Add a skill definition in skills/accounting-analyst/SKILL.md that instructs the AI on how to process these financial items.

## Response snapshot

Explored all existing watcher and MCP server files before writing any code to ensure exact pattern replication.

**Files created:**

1. `backend/watchers/odoo_watcher.py` (305 lines)
   - `OdooClient` — synchronous JSON-RPC client using httpx, API-key auth (Odoo 14+)
     - `authenticate()` → POST `/web/session/authenticate`
     - `fetch_unpaid_invoices()` → `account.move` search_read, domain: posted + not paid
     - `fetch_recent_expenses()` → `hr.expense` search_read, domain: draft/reported + date cutoff
     - `close()` → closes httpx session
   - `OdooWatcher(BaseWatcher)` — follows exact gmail_watcher.py patterns
     - Processed IDs deduplication via `vault/Logs/processed_odoo.json`
     - Priority classification: overdue=high, <7d=medium, else=low
     - DEV_MODE mock items when ODOO_URL is unset
     - dry_run / dev_mode flags with log_action audit trail
     - `--once` and `--test-connection` CLI flags
   - Action files: `accounting-{invoice|expense}-{slug}-{timestamp}.md`, `type: accounting`

2. `backend/mcp_servers/accounting_server.py` (200 lines)
   - No direct Odoo connection — reads vault/Needs_Action/ only (strict SoC)
   - `get_financial_summary(include_expenses)` — formats invoice + expense tables
   - `flag_overdue_payments(min_days_overdue)` — filters overdue invoices, renders HITL reminder
   - Follows exact email_server.py patterns: FastMCP, AppContext dataclass, asynccontextmanager lifespan, _log_tool_action helper, DEV_MODE messaging

3. `skills/accounting-analyst/SKILL.md`
   - Follows vault-manager SKILL.md format
   - Covers: Financial Snapshot, Overdue Identification, Expense Review, HITL Plan Creation, Daily Snapshot
   - All frontmatter schemas documented, HITL constraints explicit

**Files updated:**
- `config/mcp.json`: Added `accounting` server entry (enabled: true)
- `config/.env.example`: Expanded ODOO section with ODOO_CHECK_INTERVAL and ODOO_EXPENSE_DAYS

## Outcome

- ✅ Impact: Full Odoo perception + reasoning + action stack for Gold Tier accounting
- 🧪 Tests: Run `--once` in DEV_MODE to see mock accounting action files created in vault/Needs_Action/; run `--test-connection` with real credentials
- 📁 Files: 3 created, 2 updated
- 🔁 Next prompts: Wire real Odoo credentials; implement payment reminder email via email MCP; implement `vault/Accounting/` snapshot writer; add accounting tests
- 🧠 Reflection: Strict vault-reader pattern in accounting_server.py avoids Odoo dependency in ACTION layer — MCP server never calls Odoo directly, maintaining Perception→Reasoning→Action boundary cleanly

## Evaluation notes (flywheel)

- Failure modes observed: none
- Graders run and results (PASS/FAIL): n/a (no automated tests run)
- Prompt variant (if applicable): n/a
- Next experiment (smallest change to try): add `--dry-run=false` test with real Odoo sandbox to verify JSON-RPC field mapping for `account.move` and `hr.expense`
