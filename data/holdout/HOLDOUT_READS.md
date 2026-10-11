# Holdout Read Log

**Append-only.** Every read of `data/holdout/` is recorded here.

The holdout is the most recent 18 months, physically separated and read **once per playbook**, at
promotion. A second read voids it: the playbook returns to `research` and its promotion evidence
is discarded.

If this file is empty, that is the healthy state.

| # | timestamp (UTC) | playbook | symbol | timeframe | reason | code version | status |
|---|---|---|---|---|---|---|---|
| 1 | 2026-10-11T17:15:08Z | demo_trend | HTEST | 1h | promotion decision research->paper for demo_trend | unknown | first_read |
| 2 | 2026-10-11T17:15:09Z | demo_trend | HTEST | 1h | deliberate override to demonstrate the VOID path | unknown | VOID |
