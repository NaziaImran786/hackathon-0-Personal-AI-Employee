---
name: accounting-analyst
version: 1.0.0
description: |
  Gold Tier skill for analysing financial data from the Odoo watcher. Processes
  outstanding invoices and pending employee expenses, generates summaries, flags
  overdue payments, and initiates the HITL approval workflow for payment reminders
  and expense reimbursements.

  TRIGGERS: Use this skill when you need to:
  - Summarise financial position ("what invoices are outstanding", "financial snapshot")
  - Identify overdue payments ("who owes us money", "flag overdue", "late invoices")
  - Review pending expenses ("expense report review", "pending reimbursements")
  - Prepare payment reminders for human approval ("draft reminder for Acme")
  - Update vault/Accounting/ with a daily financial snapshot
  - Triage accounting items from vault/Needs_Action/
dependencies:
  - vault-manager
permissions:
  - read: vault/Needs_Action/accounting-*.md
  - read: vault/Accounting/**
  - write: vault/Plans/accounting-*.md
  - write: vault/Pending_Approval/accounting-*.md
  - write: vault/Accounting/**
  - write: vault/Logs/**/*.json
  - mcp: accounting-mcp-server (get_financial_summary, flag_overdue_payments)
sensitivity: medium
hitl_required:
  - Payment reminders to customers
  - Expense reimbursement approvals
  - Any payment action > $0
---

# Accounting Analyst Skill

Process financial action items from the Odoo watcher, generate insights from
outstanding invoices and pending expenses, and route consequential actions
through the HITL approval workflow.

## Data Sources

| Source | Populated By | Read By |
|--------|-------------|---------|
| `vault/Needs_Action/accounting-*.md` | `odoo_watcher` (PERCEPTION) | This skill (REASONING) |
| `vault/Accounting/` | This skill (snapshot) | Dashboard, MCP server |
| MCP: `get_financial_summary` | `accounting_server` reads vault | This skill |
| MCP: `flag_overdue_payments` | `accounting_server` reads vault | This skill |

## Action File Schema (type: accounting)

Action files created by the Odoo watcher follow this frontmatter:

```yaml
---
type: accounting
subtype: invoice | expense
id: ACCOUNTING_{short_id}_{timestamp}
source: odoo_watcher
odoo_id: 9001                        # Odoo record ID (integer)
name: "INV/2026/0001"                # Invoice number or expense description
partner: "Acme Corp"                 # Customer name or employee name
amount_total: 3500.00                # Original amount
amount_residual: 3500.00             # Amount still owed
currency: "USD"
invoice_date: "2026-01-15"          # Invoice date or expense date
due_date: "2026-02-15"              # Payment due date (empty for expenses)
ref: "PO-2026-001"                   # Reference number or expense report name
payment_state: "not_paid"            # Odoo payment state
priority: high | medium | low        # Derived from due date (invoices) or medium (expenses)
status: pending
---
```

**Priority Classification (invoices only):**

| Condition | Priority |
|-----------|----------|
| `due_date` already passed | `high` |
| `due_date` within 7 days | `medium` |
| `due_date` more than 7 days away or absent | `low` |

Expenses always default to `medium` priority.

## Operations

### 1. Financial Snapshot

**Triggers:** "financial snapshot", "what invoices are outstanding", "show me the money",
"accounting summary", "how much do we have outstanding"

**Steps:**
1. Call MCP tool `get_financial_summary(include_expenses=True)`
2. Format and present the result
3. Write snapshot to `vault/Accounting/snapshot-{YYYY-MM-DD}.md`
4. Log to `vault/Logs/actions/`

**Output format:**
```markdown
## Financial Summary — 2026-02-20

### Outstanding Invoices (2)
**Total Outstanding (USD):** 4,350.00

| Priority | Invoice | Customer | Amount Due | Due Date | Status |
|----------|---------|----------|------------|----------|--------|
| high | INV/2026/0001 | Acme Corp | 3,500.00 USD | 2026-02-15 | ⚠ 5d overdue |
| low  | INV/2026/0002 | Beta Ltd  |   850.00 USD | 2026-03-10 | Due in 18d  |

### Pending Expenses (1)
**Total Pending (USD):** 850.00
...
```

### 2. Overdue Payment Identification

**Triggers:** "flag overdue", "who owes us", "late invoices", "overdue payments",
"payment reminder needed", "chase invoices"

**Steps:**
1. Call MCP tool `flag_overdue_payments(min_days_overdue=1)`
2. For each overdue invoice, confirm with user whether to draft a reminder
3. If confirmed → create plan file (see §4 below)

**Decision tree:**
```
Is there an overdue invoice?
├─ NO  → Report "All invoices within due dates"
└─ YES → For each:
         ├─ Days overdue ≤ 7  → Suggest gentle reminder
         ├─ Days overdue 8-30 → Suggest firm reminder
         └─ Days overdue > 30 → Suggest escalation to management
```

### 3. Expense Review

**Triggers:** "expense review", "pending reimbursements", "approve expenses",
"review Jane's expenses", "expense report"

**Steps:**
1. Read `vault/Needs_Action/accounting-expense-*.md` files
2. Sort by amount descending
3. Present each expense with employee, amount, and documentation status
4. If user approves → create approval plan (see §4)

### 4. Create Approval Plan (HITL Workflow)

**Triggers:** After user confirms action from operations above

**For payment reminders:**
```
File: vault/Plans/accounting-invoice-reminder-{slug}-{timestamp}.md
```

```yaml
---
type: plan
created: {now_iso}
status: pending_approval
objective: "Send payment reminder to {customer} for {invoice_name}"
action_summary: "Email reminder for {amount_residual} {currency} overdue {days} days"
requires_approval: true
sensitivity: medium
source_file: "accounting-invoice-{slug}.md"
risk_assessment: "Customer relationship impact; verify correct contact before sending"
rollback_plan: "Cannot unsend — ensure draft reviewed before approval"
odoo_id: {odoo_id}
partner: {partner}
amount_residual: {amount_residual}
currency: {currency}
due_date: {due_date}
---
```

**For expense reimbursements:**
```yaml
---
type: plan
created: {now_iso}
status: pending_approval
objective: "Approve expense reimbursement for {employee}"
action_summary: "Reimburse {amount} {currency} for {expense_name}"
requires_approval: true
sensitivity: medium
source_file: "accounting-expense-{slug}.md"
risk_assessment: "Financial outflow; verify documentation attached"
rollback_plan: "Reject instead if documentation insufficient"
---
```

After creating the plan file, move it to `vault/Pending_Approval/` and log to
`vault/Logs/audit/`.

### 5. Daily Accounting Snapshot

**Triggers:** Scheduled daily run, "update accounting snapshot", "refresh financial data"

**Steps:**
1. Get financial summary via MCP
2. Write `vault/Accounting/snapshot-{YYYY-MM-DD}.md` (overwrite today's file)
3. Update Dashboard.md Financial Snapshot section with latest totals
4. Log to `vault/Logs/actions/`

**Snapshot file format:**
```markdown
---
title: Financial Snapshot
date: 2026-02-20
generated_by: accounting-analyst
source: vault/Needs_Action/
---

# Financial Snapshot — 2026-02-20

{output of get_financial_summary}
```

## HITL Constraints

Per constitution §IV, these actions **always** require human approval:

| Action | Why |
|--------|-----|
| Send payment reminder email to customer | External communication |
| Process expense reimbursement payment | Financial outflow |
| Any payment > $0 (no auto-approve) | Constitution §IV |
| Bulk reminders (> 5 recipients) | Rate limit + risk |

**NEVER auto-approve** any accounting action. Always route through
`vault/Pending_Approval/`.

## Error Handling

1. If `get_financial_summary` returns empty: prompt user to run
   `uv run python backend/watchers/odoo_watcher.py --once`
2. If an accounting file has missing `due_date`: treat as low priority, log warning
3. If currency is missing: default to "USD", flag in output
4. Log all errors to `vault/Logs/errors/`

## Examples

### Example 1: Daily Financial Check

**User:** "What's the financial situation?"

**Steps:**
1. Call `get_financial_summary()`
2. Present formatted table
3. Write snapshot to `vault/Accounting/snapshot-2026-02-20.md`

**Response:**
```
## Financial Summary — 2026-02-20

### Outstanding Invoices (1)
**Total Outstanding (USD):** 3,500.00

| Priority | Invoice | Customer | Amount Due | Due Date | Status |
|----------|---------|----------|------------|----------|--------|
| high | INV/2026/0001 | Acme Corp | 3,500.00 USD | 2026-02-15 | ⚠ 5d overdue |

### Pending Expenses (1)
**Total Pending (USD):** 850.00

Snapshot saved to vault/Accounting/snapshot-2026-02-20.md
```

### Example 2: Flag and Plan Reminder

**User:** "Flag overdue invoices and draft a reminder for Acme Corp"

**Steps:**
1. Call `flag_overdue_payments(min_days_overdue=1)`
2. Identify `INV/2026/0001` as 5 days overdue
3. Create plan file: `vault/Plans/accounting-invoice-reminder-acme-corp-20260220T120000.md`
4. Move to `vault/Pending_Approval/`
5. Log to `vault/Logs/audit/`

**Response:**
```
Overdue invoice found: INV/2026/0001 — Acme Corp — $3,500.00 (5 days overdue)

Created payment reminder plan: accounting-invoice-reminder-acme-corp-20260220T120000.md
Moved to vault/Pending_Approval/ — awaiting your approval.

Review and approve to send the reminder email via the Email MCP server.
```

### Example 3: Expense Approval

**User:** "Approve Jane's travel expense"

**Steps:**
1. Find `accounting-expense-travel-q1-conference-*.md` in Needs_Action/
2. Show expense details (Jane Doe, $850, Q1 Conference)
3. Create approval plan: `vault/Plans/accounting-expense-reimburse-jane-doe-*.md`
4. Move to `vault/Pending_Approval/`

**Response:**
```
Expense found: Travel - Q1 Conference
Employee: Jane Doe
Amount: $850.00 USD
Date: 2026-02-10

Created reimbursement plan and moved to vault/Pending_Approval/.
Once approved, the Finance MCP server can process the reimbursement.
```

## Constraints

- **NEVER** directly send payment reminders — always route through HITL
- **NEVER** modify Odoo records — read-only access (watcher layer only)
- **ALWAYS** log to `vault/Logs/actions/` after every operation
- **ALWAYS** update `vault/Accounting/` snapshot when presenting summaries
- **MAXIMUM** 20 items in any single summary table (paginate if more)
- **ONLY** process files with `type: accounting` in frontmatter
