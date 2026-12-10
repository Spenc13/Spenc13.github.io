# Coaching library

Small, approved units the live coach pulls from during calls. **One fact or one
response per file.** Only units with `status: approved` are used.

This folder stays on your computer (it's gitignored, since it holds company
material). Only this README and `_examples/` are in the repo.

## A unit

```markdown
---
id: obj-price-too-expensive-01
type: objection_response
verticals: [roofing, remodeling, pool]
stages: [discovery, presenting]
triggers: ["too expensive", "can't afford", "what does it cost", "price"]
status: approved
source_file: offer-reference.md
version: 1
---
Totally fair. Most owners say that before they see the math. One extra roof a
month at your margin covers the plan several times over, so the real question is
whether it brings in that one job. Want me to show you how we'd track that?
```

| Field | What to put |
|---|---|
| `id` | Unique, lowercase with dashes. A prefix helps: `fact-`, `obj-`, `talk-`, `q-`, `proof-`, `policy-`. |
| `type` | `fact`, `objection_response`, `talk_track`, `question`, `proof`, or `policy` |
| `verticals` | Any of `roofing`, `remodeling`, `pool`, or `[all]` |
| `stages` | Any of `discovery`, `presenting`, `confirming`, or `[all]` |
| `triggers` | Words or phrases the prospect might say that should pull this unit up |
| `status` | `draft` (not used), `approved` (used), `retired` (not used, kept for history) |
| `source_file` | Where the content came from (the doc name, or "leadership" / "Rev Ops") |
| `version` | Start at 1. Bump it when you change an approved unit. |

Keep units short (under ~150 words). Facts must be exact: prices, terms, and
guarantees exactly as leadership approved them.

## Workflow

1. **Write or draft units.** Copy one from `_examples/`, or draft them from a document:
   `python tools/draft_units.py prompts/offer-reference.md` writes draft units to `library/drafts/`.
2. **Review and approve.** Open the **Library** tab in the app, read each draft,
   edit the file if needed, and click **Approve**. (Or change `status: draft` to
   `status: approved` in the file.)
3. **Rebuild the index.** The Library tab rebuilds it when you approve. From a
   terminal: `python tools/build_index.py`. The app also rebuilds it on start if a
   unit changed.

## How the coach uses it

At each card, the coach searches with the prospect's last finished turn and your
two lines before it. It keeps only units for the current **stage** and **vertical**
(roofing / remodeling / pool, detected from the call or set in the header), boosts
units whose **triggers** were said, ranks by similarity, and uses the **top 4**.
Each card lists the unit IDs it used (also saved in the call's `coaching.jsonl`).

If nothing matches well and the moment needs a fact (price, terms, guarantee,
results, a feature), the coach tells you to **confirm with leadership** instead of
guessing. Once at least one unit is approved, facts come only from the library;
until then the coach keeps using `prompts/offer-reference.md`.
