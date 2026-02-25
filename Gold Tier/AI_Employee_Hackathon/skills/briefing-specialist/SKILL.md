---
name: briefing-specialist
version: 1.0.0
description: >
  Synthesizes raw system data into a polished executive Daily Briefing.
  Reads the auto-generated template from vault/Briefings/ and enriches it
  with narrative commentary, priority recommendations, and strategic context
  drawn from vault/Business_Goals.md and the current vault state.
dependencies:
  - vault-manager
  - accounting-analyst
  - social-media-specialist
  - briefing_watcher (Perception — generates the raw template)
permissions:
  read:
    - vault/Briefings/
    - vault/Needs_Action/
    - vault/Logs/
    - vault/Business_Goals.md
    - vault/Social_Media/posts_archive.md
    - vault/Pending_Approval/
  write:
    - vault/Briefings/  # only to enrich existing briefing files
sensitivity: low
hitl_required: false
rate_limit: 1 briefing/day
---

## Architecture Role

```
PERCEPTION                    REASONING                     DISPLAY
briefing_watcher     ──►   briefing-specialist   ──►   vault/Briefings/
(template + data)           (this skill)               YYYY-MM-DD-Briefing.md
                                                         + Dashboard.md update
```

**This skill operates in the REASONING layer.** It reads the machine-generated
briefing template from `vault/Briefings/` and adds:
- Executive narrative summaries (not just counts)
- Strategic recommendations aligned with Q1 2026 KPIs
- Priority callouts and suggested next actions
- KPI progress commentary from `vault/Business_Goals.md`

---

## Trigger Conditions

Activate when:
1. A new `YYYY-MM-DD-Briefing.md` appears in `vault/Briefings/` (auto-trigger)
2. Human explicitly requests "generate today's briefing" or "CEO briefing"
3. Dashboard shows `pending_briefing: true` in its frontmatter

---

## Operations

### Operation 1 — Read and Enrich Briefing Template

**Input:** `vault/Briefings/YYYY-MM-DD-Briefing.md` (machine-generated)

**Steps:**

1. Read the briefing file and parse all sections.
2. For each section, add a 2–4 sentence **executive narrative** below the data table.
3. For `⚠ Urgent Actions`, reorder items by business impact (overdue invoices first, then by amount).
4. For `💰 Financial Summary`, add payment recommendations if invoices are overdue > 7 days.
5. For `📱 Social Presence`, suggest topics for new posts based on recent business activity.
6. For `🎯 Q1 2026 Goal Progress`, add a status commentary for each defined KPI.
7. Update the `health_status` frontmatter field if enrichment reveals a worse status.

**Narrative Guidelines:**

| Section | Tone | Length |
|---------|------|--------|
| 📈 Business Health | Direct, factual | 2–3 sentences |
| 📧 Communications | Action-oriented | 1–2 sentences |
| 💰 Financial Summary | Professional, precise | 3–4 sentences |
| 📱 Social Presence | Encouraging | 1–2 sentences |
| ⚠ Urgent Actions | Urgent, specific | 1 sentence per item |
| 🎯 Goal Progress | Strategic | 2–3 sentences |

---

### Operation 2 — Generate from Scratch (if no template)

If no briefing template exists for today:

1. Call `gather_briefing_data()` mentally by reading the vault directly:
   - Check `vault/Logs/actions/YYYY-MM-DD.json` for activity counts
   - Scan `vault/Needs_Action/` for pending items by priority
   - Read `vault/Logs/processed_odoo.json` for financial data
   - Check `vault/Social_Media/posts_archive.md` for posts
   - Read `vault/Business_Goals.md` for KPIs

2. Write the complete enriched briefing to `vault/Briefings/YYYY-MM-DD-Briefing.md`
   following the Required Structure below.

---

### Operation 3 — KPI Progress Commentary

For each Key Result in `vault/Business_Goals.md`:

```
Decision Tree:
  Current >= Target          → "✅ On track — [metric] achieved"
  Current >= 75% of Target   → "🟡 On track — [X]% to goal, [Y] remaining"
  Current >= 50% of Target   → "🟠 At risk — acceleration needed"
  Current < 50% of Target    → "🔴 Off track — requires attention"
  Current == empty/unknown   → "⏳ Not yet measured"
```

---

### Operation 4 — Update Dashboard

After enriching the briefing:

1. Open `vault/Dashboard.md`
2. Find or create the `## Daily Briefings` section
3. Update the table with the new briefing link (max 5 rows shown)
4. Update `Last manual refresh` timestamp in the footer

---

## Required Briefing Structure

Every enriched briefing MUST contain these sections in this order:

```markdown
---
title: Daily Briefing — YYYY-MM-DD
date: YYYY-MM-DD
generated_at: ISO-timestamp
type: briefing
health_status: ✅ All Clear | 🟡 Action Required | ⚠ Needs Attention | ⚠ Errors Detected
high_priority_count: N
total_pending: N
pending_approvals: N
enriched_by: briefing-specialist
enriched_at: ISO-timestamp  # added by this skill
---

# Daily Briefing — YYYY-MM-DD

> Generated: ... | Health: ... | Pending Approvals: N

---

## 📈 Business Health
[data table]
[2–3 sentence narrative]

---

## 📧 Communications
[data table]
[1–2 sentence narrative]

---

## 💰 Financial Summary
[data table + invoice/expense tables]
[3–4 sentence narrative with recommendations]

---

## 📱 Social Presence
[data table]
[1–2 sentence narrative + suggested topics]

---

## ⚠ Urgent Actions
[prioritized action table, 1 sentence per item]
[if none: "✅ No high-priority items. All clear."]

---

## 🎯 Q1 2026 Goal Progress
[KPI table with status commentary]

---

## 📋 Today's Activity Log
[activity table]

---

*Briefing generated by briefing_watcher. Enriched by briefing-specialist skill.*
```

---

## Example Narrative Additions

**📈 Business Health narrative (example):**
> The AI Employee system is operating normally with 6 successful actions recorded today. One high-priority invoice requires immediate attention — see Urgent Actions below. No system errors were detected. Recommend reviewing the overdue invoice before end of day.

**💰 Financial Summary narrative (example):**
> INV/2026/0001 from Acme Corp ($3,500 USD) is now 5 days overdue. Recommend sending a payment reminder today via the accounting-analyst skill. The Q1 Conference expense ($850 USD) has been submitted and is awaiting approval — no action needed unless reimbursement is time-sensitive. Total financial exposure: $4,350 USD.

**⚠ Urgent Actions narrative (example):**
> INV/2026/0001 — Run `flag_overdue_payments` MCP tool and draft a payment reminder email to Acme Corp accounts payable using the accounting-analyst skill.

---

## HITL Constraints

| Action | HITL Required | Reason |
|--------|---------------|--------|
| Reading vault data | No | Read-only |
| Writing enriched briefing | No | Internal document only |
| Sending briefing by email | **YES** | External communication |
| Taking action based on briefing | **YES** | Per action type constraints |

> ⚠ The briefing itself does not authorize any actions. Each action referenced
> in the `⚠ Urgent Actions` section must go through its own HITL workflow.

---

## Constraints

- NEVER fabricate metrics — only use data from vault files
- NEVER mark a KPI as achieved without actual data confirming it
- NEVER send the briefing externally without HITL approval
- ALWAYS read `vault/Business_Goals.md` to provide goal-context commentary
- ALWAYS add `enriched_by: briefing-specialist` and `enriched_at` to frontmatter when enriching
- If `vault/Business_Goals.md` has placeholder text (e.g., "[Your vision here]"), note in the briefing that goals need to be defined
