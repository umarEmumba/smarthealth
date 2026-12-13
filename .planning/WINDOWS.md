---
schema_version: 1
open_count: 0
waived_count: 0
fixed_count: 1
total_count: 1
last_updated: 2026-12-13T18:46:02.365Z
---

# Broken Windows Ledger

> Cross-phase defect register. With `workflow.windows_enforce` enabled, `/gsd-ship` blocks while `open_count > 0`.
> Waive with `gsd-tools windows waive <id> "<reason>"` (reason required).
> Mark fixed with `gsd-tools windows fixed <id>`.

| id | phase | kind | file | line | description | status | reason | recorded_at | resolved_at |
|----|-------|------|------|------|-------------|--------|--------|-------------|-------------|
| 1 | 07 | unrun-verify | .planning/phases/07-index-freshness/07-PURGE.json |  | 07-08: gateway search 200 smoke not run; admin token route (insert_admin_user) denied by permission system | fixed |  | 2026-12-13T18:16:29.196Z | 2026-12-13T18:46:02.365Z |

````json
[
  {
    "id": 1,
    "kind": "unrun-verify",
    "phase": "07",
    "file": ".planning/phases/07-index-freshness/07-PURGE.json",
    "line": null,
    "description": "07-08: gateway search 200 smoke not run; admin token route (insert_admin_user) denied by permission system",
    "status": "fixed",
    "reason": "",
    "recorded_at": "2026-12-13T18:16:29.196Z",
    "resolved_at": "2026-12-13T18:46:02.365Z",
    "milestone": "v2.0"
  }
]
````
