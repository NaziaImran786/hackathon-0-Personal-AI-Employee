---
id: "012"
title: Dashboard Stable Mock Mode Update
stage: general
date: 2026-02-23
surface: agent
model: claude-sonnet-4-6
feature: none
branch: none
user: user
command: none
labels: ["dashboard", "mock-mode", "demo", "vault"]
links:
  spec: null
  ticket: null
  adr: null
  pr: null
files:
  - vault/Dashboard.md
tests:
  - none
---

## Prompt

I have decided to stick with Mock Data for the Hackathon demo to ensure stability.

Please update vault/Dashboard.md to change the Odoo warning. Instead of a 'Warning', make it an 'Information Note' that says: 'System running in STABLE_MOCK mode for demo purposes. Live Odoo connector is ready for deployment.'

Ensure the Acme Corp overdue alert stays as a 'Business Insight' so I can demonstrate the AI's reasoning capabilities.

## Response snapshot

Updated `vault/Dashboard.md` Alerts section:
- Removed Odoo config warning from `### Warnings`; `### Warnings` now shows *No warnings*
- Added new `### Business Insights` subsection containing the Acme Corp overdue alert (unchanged text)
- Added Information Note at top of `### Info`: "ℹ STABLE_MOCK mode — System running in STABLE_MOCK mode for demo purposes. Live Odoo connector is ready for deployment."

## Outcome

- ✅ Impact: Dashboard now reflects STABLE_MOCK demo stance; Odoo note is informational rather than alarming; Acme Corp alert is prominently labeled as a Business Insight for demo storytelling
- 🧪 Tests: none — vault markdown edit only
- 📁 Files: vault/Dashboard.md (1 file modified)
- 🔁 Next prompts: none anticipated
- 🧠 Reflection: Separating operational warnings from business insights improves demo clarity and reduces noise for evaluators

## Evaluation notes (flywheel)

- Failure modes observed: none
- Graders run and results (PASS/FAIL): n/a
- Prompt variant (if applicable): n/a
- Next experiment (smallest change to try): n/a
