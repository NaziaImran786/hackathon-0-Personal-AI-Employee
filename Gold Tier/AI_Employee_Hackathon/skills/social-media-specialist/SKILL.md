---
name: social-media-specialist
version: 1.0.0
description: >
  Transforms raw business updates from vault/Needs_Action/ into polished,
  platform-specific social media drafts for LinkedIn, Twitter/X, and Instagram.
  Routes all drafts through the HITL workflow (vault/Pending_Approval/) before
  any content reaches a live platform.
dependencies:
  - vault-manager
  - social_media_watcher (Perception)
  - social_media_server (Action)
permissions:
  read:
    - vault/Needs_Action/
    - vault/Approved/
  write:
    - vault/Pending_Approval/
    - vault/Plans/
sensitivity: medium
hitl_required: true
rate_limit: 5 posts/platform/day
---

## Architecture Role

```
PERCEPTION                    REASONING                        ACTION
social_media_watcher  ──►  social-media-specialist  ──►  social_media_server
vault/Needs_Action/               (this skill)            vault/Approved/ → publish
type: social_update           vault/Pending_Approval/     posts_archive.md (mock)
```

**This skill operates in the REASONING layer.** It never posts to social platforms
directly. All output goes to `vault/Pending_Approval/` for human review.

---

## Trigger Conditions

Activate when:
1. A file with `type: social_update` appears in `vault/Needs_Action/`
2. The Dashboard shows pending social tasks under Active Tasks
3. A human explicitly requests "draft social posts for [topic]"

---

## Operations

### Operation 1 — Draft Social Posts

**Input:** An action file from `vault/Needs_Action/` with `type: social_update`

**Steps:**

1. Read the action file and extract the `## Raw Business Update` body text.
2. Identify the target platforms from the `platforms` field (default: linkedin, twitter, instagram).
3. Generate one draft per platform following the format rules below.
4. Create a HITL plan file in `vault/Pending_Approval/`.

**Platform Format Rules:**

| Platform | Length | Tone | Key Requirements |
|----------|--------|------|-----------------|
| LinkedIn | 150–300 words | Professional, narrative | Paragraph form, 2–3 relevant hashtags at end, call-to-action |
| Twitter/X | ≤ 280 characters | Punchy, conversational | Max 2–3 hashtags inline or at end, optional thread indicator |
| Instagram | 100–200 words | Warm, visual-focused | Emoji-friendly, line breaks for readability, 5–10 hashtags at end |

**Decision Tree for Tone:**

```
content_type == "announcement"  →  Lead with the news, end with impact
content_type == "promotion"     →  Benefit-first, include clear CTA
content_type == "thought-leadership" → Insight-first, share perspective, invite discussion
content_type == "press-release" →  Formal tone, include key facts/figures
content_type == "general"       →  Match tone of raw update, default professional
```

---

### Operation 2 — Create HITL Plan File

After generating drafts, create a plan file in `vault/Pending_Approval/`:

**Filename:** `social-plan-{slug}-{YYYYMMDDTHHMMSS}.md`

**Required Frontmatter:**

```yaml
---
type: social_plan
id: SOCIAL_PLAN_{short_id}_{timestamp}
source_action: {source action file from Needs_Action}
status: pending_approval
action_summary: "Publish [title] to [platform list] — [content_type]"
risk_assessment: >
  Public post visible to [platform] audience. Once published, content is
  indexed and may be shared. Risk level: {low|medium|high} based on
  sensitivity of the update.
rollback_plan: >
  Delete post manually from each platform dashboard if content needs
  retraction. LinkedIn: linkedin.com/feed → … | Twitter/X: x.com → … |
  Instagram: app → profile → delete. Note: deleted posts may persist in
  caches up to 24h.
platforms: [linkedin, twitter, instagram]
sensitivity: {low|medium|high}
hitl_required: true
created: {ISO timestamp}
expires: {ISO timestamp — 48h from created, after which draft is stale}
---
```

**Required Body Sections:**

```markdown
## Draft Posts

### LinkedIn

{Full LinkedIn draft, 150–300 words, professional tone}

---

### Twitter/X

{Tweet draft, ≤280 characters}

---

### Instagram

{Instagram caption, 100–200 words, emoji-friendly, hashtags at end}

---

## Review Checklist

- [ ] Content is accurate and up-to-date
- [ ] Tone matches brand voice for each platform
- [ ] No confidential or sensitive information included
- [ ] Hashtags are relevant and not trending negatively
- [ ] Call-to-action is clear (LinkedIn/Instagram)
- [ ] Character count verified for Twitter/X (≤ 280)
- [ ] Platform-specific formatting reviewed

## Approval Instructions

To approve: Change `status: pending_approval` → `status: approved` and move
this file to `vault/Approved/`.

To reject: Change `status: pending_approval` → `status: rejected` and add
`rejection_reason: "..."` to the frontmatter.

The `publish_to_platforms` MCP tool will pick up files from `vault/Approved/`
automatically.
```

---

### Operation 3 — Sensitivity Classification

| Scenario | Sensitivity | Action |
|----------|-------------|--------|
| Revenue figures, growth metrics | high | Add explicit warning in risk_assessment |
| Product announcements | medium | Standard HITL review |
| Team achievements, culture posts | low | Standard HITL review |
| Anything mentioning individuals by name | medium+ | Add privacy note |
| Crisis communications | high | Escalate: flag in Dashboard, notify human immediately |

---

### Operation 4 — Daily Social Snapshot

When asked for a social media status summary:

1. Count files in `vault/Pending_Approval/` with `type: social_plan`
2. Count published entries in `vault/Social_Media/posts_archive.md`
3. Report platform-by-platform post count for today vs. rate limit (5/platform/day)
4. Flag any drafts approaching their `expires` timestamp (< 6 hours remaining)

---

## HITL Constraints

| Action | HITL Required | Reason |
|--------|---------------|--------|
| Draft generation (local only) | No | No external side effects |
| Moving to Pending_Approval/ | No | Still private, no publication |
| Publication to any live platform | **YES** | Irreversible public action |
| Deleting a published post | **YES** | Reputational risk |
| Editing a published post | **YES** | Platform edit history visible |

**HITL Gate:** The `publish_to_platforms` MCP tool will refuse to publish any
post that does not have `status: approved` in the `vault/Approved/` file. The
human must manually change `status: pending_approval → approved` and move the
file to `vault/Approved/`.

---

## Rate Limits

From `config/rate_limits.json`:
- LinkedIn: 5 posts/day
- Twitter/X: 5 posts/day
- Instagram: 5 posts/day

If the daily limit is reached for a platform, skip that platform for this run
and add a warning to the Dashboard alerts.

---

## Example Plan File

```markdown
---
type: social_plan
id: SOCIAL_PLAN_a3f9_20260220T180000
source_action: social-update-q1-results-20260220T175000.md
status: pending_approval
action_summary: "Publish Q1 2026 results announcement to LinkedIn, Twitter/X, Instagram"
risk_assessment: >
  Post contains revenue growth figures (40%). Ensure finance team has
  approved disclosure of these metrics before publication. Risk: medium.
rollback_plan: >
  Delete post from each platform manually if figures are incorrect or
  disclosure is premature. LinkedIn: Edit post → Delete. Twitter/X: ···
  menu → Delete. Instagram: ··· → Delete. Note: screenshots may persist.
platforms: [linkedin, twitter, instagram]
sensitivity: medium
hitl_required: true
created: 2026-02-20T18:00:00Z
expires: 2026-02-22T18:00:00Z
---

## Draft Posts

### LinkedIn

We're thrilled to share that Q1 2026 has been our strongest quarter yet. 📈

[150–300 word professional narrative here...]

#Q1Results #Growth #AIEmployee

---

### Twitter/X

🚀 Q1 2026 results are in — 40% revenue growth! Our best quarter ever.
Building something special here. Thread below 👇 #Q1Results #Milestone

---

### Instagram

Big news from our team! 🎉

[100–200 word visual-focused caption here...]

#Q1Results #Growth #Startup #AIEmployee #Milestone #Revenue #Tech #Innovation

---

## Review Checklist

- [ ] Content is accurate and up-to-date
- [ ] Finance team approved revenue disclosure
- [ ] Tone matches brand voice for each platform
- [ ] No confidential information included
- [ ] Character count verified for Twitter/X (≤ 280)

## Approval Instructions

To approve: Change `status: pending_approval` → `status: approved` and move
this file to `vault/Approved/`.
```

---

## Constraints

- NEVER post to any live platform without `status: approved` in `vault/Approved/`
- NEVER include confidential data (unreleased financials, personal data, M&A discussions) unless explicitly cleared
- NEVER exceed 5 posts per platform per day (check `vault/Social_Media/posts_archive.md`)
- ALWAYS include `action_summary`, `risk_assessment`, `rollback_plan` in plan files
- ALWAYS respect the `expires` field — flag stale drafts rather than publishing them
- ALWAYS route through `vault/Pending_Approval/` — never directly to `vault/Approved/`
