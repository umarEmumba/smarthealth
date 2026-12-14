---
phase: 10-assistant-core-and-streaming
source: 10-REVIEW.md
total: 13
open: 13
---

# Phase 10 review disposition

Advisory ledger. Every finding starts `open`; none has been fixed or dismissed yet.

| ID | Severity | Where | Disposition |
|----|----------|-------|-------------|
| CR-01 | critical | guards.py `_EMERGENCY` misses common self-harm and emergency phrasings | open |
| WR-01 | warning | app.py admission runs before the guard, so fixed-text answers can get a 503 | open |
| WR-02 | warning | guards.py `do i have` pattern refuses booking and billing questions | open |
| WR-03 | warning | pyproject.toml comment says httpx2 is absent, but anthropic 1.17.0 requires it | open |
| WR-04 | warning | released sentences are not filtered for URLs or markdown images | open |
| WR-05 | warning | no guard against ANTHROPIC_LOG=debug logging prompts | open |
| WR-06 | warning | .env.example claims the key reaches only the assistant, but 17 services load .env | open |
| WR-07 | warning | gateway limiter fails open for the paid assistant group when Redis is down | open |
| IN-01..IN-05 | info | see 10-REVIEW.md | open |
