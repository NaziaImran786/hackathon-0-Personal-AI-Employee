---
id: 009
title: Social Media Manager Module
stage: green
date: 2026-02-20
surface: agent
model: claude-sonnet-4-6
feature: social-media-manager
branch: 001-email-mcp-server
user: user
command: null
labels: ["social-media","watcher","mcp","hitl","skill","gold-tier","perception","action"]
links:
  spec: null
  ticket: null
  adr: null
  pr: null
files:
  - backend/watchers/social_media_watcher.py
  - skills/social-media-specialist/SKILL.md
  - backend/mcp_servers/social_media_server.py
  - config/mcp.json
tests:
  - "uv run python backend/watchers/social_media_watcher.py --once (first run: 1 file created in Needs_Action/)"
  - "uv run python backend/watchers/social_media_watcher.py --once (second run: 0 files — dedup OK)"
  - "_read_social_files smoke test — returns 1 social_update item from Needs_Action/"
  - "_count_posts_today smoke test — returns {} for missing archive"
  - "_is_expired smoke test — returns False for no expires field"
---

## Prompt

Audit complete and Odoo module is verified. Now, let's implement the Social Media Manager module for the Gold Tier. Please follow these steps: Perception Layer (Action File Trigger): Create a script backend/watchers/social_media_watcher.py that monitors vault/Inbox/ for files with the tag type: social-update. Reasoning Layer (Skill): Create a new skill directory skills/social-media-specialist/ with a SKILL.md. This skill should: Take a raw business update. Generate 3 platform-specific drafts (LinkedIn, Twitter/X, Instagram). Follow the HITL (Human-in-the-Loop) protocol: Create a plan in vault/Pending_Approval/ with action_summary, risk_assessment, and rollback_plan. Action Layer (MCP Server): Create backend/mcp_servers/social_media_server.py using FastMCP. It should have a tool publish_to_platforms that: Checks if the status is 'Approved' in the vault. (For now) Logs the final content to vault/Social_Media/posts_archive.md as a mock publication step. Integration: Add the social-media-server to config/mcp.json

## Response snapshot

**Implementation completed — full Perception → Reasoning → Action pipeline:**

**PERCEPTION — `backend/watchers/social_media_watcher.py`:**
- Polls `vault/Inbox/` every 60s (configurable via `SOCIAL_CHECK_INTERVAL`) for `.md` files with `type: social-update` in frontmatter
- Creates `type: social_update` action files in `vault/Needs_Action/` with full frontmatter (platforms list, content_type, priority, source_file link) and body containing the raw business update text
- Deduplication via `vault/Logs/processed_social_inbox.json` using `inbox_{stem}` keys; pruned after 7 days
- Supports `--once`, `--dry-run`, `--vault`, `--interval` CLI flags
- Bug found and fixed: `extract_frontmatter()` returns `(dict, str)` tuple — must unpack, not call `.get()` on raw return value

**REASONING — `skills/social-media-specialist/SKILL.md`:**
- Defines 4 operations: Draft Social Posts, Create HITL Plan File, Sensitivity Classification, Daily Snapshot
- Platform format rules table: LinkedIn 150–300 words professional, Twitter/X ≤280 chars, Instagram 100–200 words visual/emoji
- Decision tree for tone based on `content_type`
- Required HITL plan frontmatter: `action_summary`, `risk_assessment`, `rollback_plan`, `expires` (48h TTL), `sensitivity`
- Required body sections: Draft Posts (per platform), Review Checklist, Approval Instructions
- HITL constraints table: publication always requires approval; draft generation does not
- Rate limit enforcement: 5 posts/platform/day

**ACTION — `backend/mcp_servers/social_media_server.py`:**
- FastMCP with `app_lifespan` AppContext (vault paths, published_today counter)
- `publish_to_platforms(platform_filter="", dry_run=False)` — reads `vault/Approved/` for `status: approved` files, extracts per-platform drafts, checks rate limits, appends rows to `vault/Social_Media/posts_archive.md` (mock)
- `get_social_drafts(include_expired=False)` — lists `vault/Pending_Approval/` social plans with expiry status
- `_is_expired()` respects plan `expires` field (48h TTL)
- `_extract_platform_draft()` parses `### LinkedIn`, `### Twitter/X`, `### Instagram` sections from plan body
- Same `extract_frontmatter()` tuple-unpack fix applied here

**config/mcp.json:**
- Updated existing `"social"` placeholder entry: points to `backend.mcp_servers.social_media_server`, `enabled: true`, capabilities: `publish_to_platforms`, `get_social_drafts`

**End-to-end test:**
1. Created `vault/Inbox/q1-2026-results-announcement.md` (type: social-update, 3 platforms, announcement)
2. `--once` run → created `vault/Needs_Action/social-update-q1-2026-record-results-20260220T182248.md`
3. Second `--once` run → "No new social-update files found" (dedup working)
4. `_read_social_files` parsed the Needs_Action file correctly

## Outcome

- ✅ Impact: Full Social Media Manager module implemented — 3 new files created, config updated, dedup verified
- 🧪 Tests: watcher --once, dedup second run, MCP helper smoke tests — all PASS
- 📁 Files: social_media_watcher.py, social-media-specialist/SKILL.md, social_media_server.py, config/mcp.json
- 🔁 Next prompts: Test publish_to_platforms by creating an approved plan in vault/Approved/; integrate social watcher with orchestrator; add real platform API credentials (LinkedIn OAuth, Twitter API v2) in config/.env
- 🧠 Reflection: `extract_frontmatter()` returns a tuple `(dict, str)` — this must be unpacked. All new files that call it need `fm, body = extract_frontmatter(content)`. Previous MCP servers (accounting_server.py) used it correctly; this is a pattern to enforce in code review.

## Evaluation notes (flywheel)

- Failure modes observed: `extract_frontmatter()` tuple not unpacked — `AttributeError: 'tuple' object has no attribute 'get'`; fixed in both watcher and server
- Graders run and results (PASS/FAIL): watcher --once PASS, dedup PASS, MCP helper smoke tests PASS
- Prompt variant (if applicable): n/a
- Next experiment (smallest change to try): create a sample `vault/Approved/` plan file and smoke-test `publish_to_platforms` to verify posts_archive.md creation
