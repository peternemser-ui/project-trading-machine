# Additional acceptance tests

These are required tests for the software Claude Code will implement, not claims that production tests have already passed. Preserve the original 48 baseline scenarios in `reference/AUTO_TRADE_SPEC_v1.md`. Preview-only checks are reported separately in `qa/PREVIEW_QA.md`.

## Environment and command safety

| ID | Scenario | Required result |
|---|---|---|
| S01 | Replay cannot trade | Try every replay UI/API path with a live scope or broker credential; reject at the backend and audit the attempted scope crossing. |
| S02 | Demo is synthetic | Every demo panel and export is marked synthetic; fixture identities cannot resolve through a live adapter. |
| S03 | No implicit activation | Restoring a layout, opening a cell, pressing Space, or loading a preset cannot enable entries. |
| S04 | Account identity | Every popout and consequential dialog shows exact environment and authorized account scope. |
| S05 | Pending is not applied | Delay/reject server acknowledgement; controls show pending/rejected rather than optimistic financial success. |
| S06 | Idempotency | Retry an acknowledged command and reconnect; no duplicated order, allocation reservation, or strategy activation. |
| S07 | Concurrent edits | Change approval/policy revision from another window; reject stale commands and refresh details. |
| S08 | Friday gate | Reject every new-exposure path on Friday, including additions, reversals, scheduled orders and rolls; preserve valid reductions. |
| S09 | Unknown schedule | Unconfirmed Friday boundary/flatten buffer/Sunday restart blocks affected live behavior rather than inventing defaults. |
| S10 | Weekend reconciliation | A submitted exit is not flat; display partial/rejected fills and do not mark complete until scoped broker reconciliation. |

## Chart correctness and interaction

| ID | Scenario | Required result |
|---|---|---|
| S11 | UTC link groups | Link 15m and 1h charts with different bar counts; align by time, not indices, and show missing spans. |
| S12 | No future hourly input | At 10:15 a 10:00–11:00 bar cannot affect a completed-hour strategy decision. |
| S13 | Availability-time join | An earlier close received later than the decision cannot be included retroactively in that decision. |
| S14 | Display versus logic | Hide an EMA, change chart timeframe, focus a lane, and reorder visual devices; strategy hash and execution remain unchanged. |
| S15 | Donchian window | The tested entry bar is excluded from the channel window; golden fixtures cover strict equality and genuine breaks. |
| S16 | Seeding parity | Batch, replay, and streaming feature values match for EMA/ATR/MACD at defined precision with the same prehistory. |
| S17 | Missing data | Missing bars or zero-volume VWAP produce unavailable states, not fabricated bars, zero indicators, or false continuity. |
| S18 | Session anchors | VWAP/RVOL use explicit session/calendar versions across holidays, early closes and daylight-saving changes. |
| S19 | Partial RVOL | Do not compare partial current interval volume with complete historical intervals in the completed-bar feature. |
| S20 | Rollover identity | Continuous research prices cannot be submitted as a contract; mapped fills and P&L use actual dated contracts. |
| S21 | Current candle | An unfinished candle is visually distinguished and excluded from baseline decisions until eligible. |
| S22 | Stop annotation | Dragging a drawing cannot modify a live protective order. Order lines require a separate validated modification workflow. |
| S23 | Trade marker identity | Signal, submission, partial fill, actual fill, exit and protection markers have distinct semantics and inspectable IDs. |
| S24 | Filtered statistics | Selecting a profitable subwindow labels its statistics Selected period; full-run evidence stays intact. |
| S25 | Export provenance | Exports retain environment, synthetic status, run/dataset/strategy versions, time window, instrument and source. |
| S26 | No cursor broadcast loop | Linked cursor messages include origin/ID and do not produce recursive updates or growing subscriptions. |

## Graph and research integrity

| ID | Scenario | Required result |
|---|---|---|
| S27 | Invalid wire | Reject incompatible types/units/timeframes and cross-instrument links without explicit conversion/binding. |
| S28 | No safety bypass | Graph edits cannot remove production policy/risk/protection checks or introduce a direct broker call. |
| S29 | Canonical views | Visual/forms/readable rules represent one versioned IR; changing views never loses logic. |
| S30 | Opaque code honesty | Custom code not representable in the graph stays an explicit opaque module; no false full round-trip conversion. |
| S31 | Cycles and state | Reject computational cycles; explicit state nodes reset deterministically at replay reset. |
| S32 | Parameter materiality | Production in-range edits obey the exact approved tuning policy; materially changed logic creates a new candidate. |
| S33 | Approval hash | Mutating strategy/features/risk/evidence invalidates approval matching rather than silently inheriting approval. |
| S34 | Five-year gate | Insufficient historical coverage, synthetic fixtures or missing provenance cannot yield a live-review-ready pass. |
| S35 | Warm-up exclusion | Warm-up bars are available for initialization but excluded from the measured five-year evidence window. |
| S36 | Out-of-sample honesty | Show exact fit/test periods, reused selection windows and experiment count; do not claim independence after reuse. |
| S37 | Ablation fairness | Baseline/filter comparisons hold dataset, costs, exits and risk policy constant or label the differences. |
| S38 | Replay repeat | Looping/rewinding a segment does not duplicate its trades in experiment totals or increase independent sample size. |
| S39 | Evidence trace | A selected decision resolves to the exact available inputs, feature versions, rule result and approved envelope. |
| S40 | Unvalidated templates | New EMA/Donchian and MACD templates are draft/unvalidated with no built-in claimed probability or profitability. |

## Capital and protection

| ID | Scenario | Required result |
|---|---|---|
| S41 | Pool impairment | Apply a loss; available pool decreases without fresh reserve transfer at day/week reset or naive equity recomputation. |
| S42 | Shared cap concurrency | Concurrent entries/reservations across strategies respect combined cap, per-strategy half-pool cap and impaired remaining capacity. |
| S43 | Cap units | Capital allocation, broker margin, notional and estimated stop risk remain separate labeled measures. |
| S44 | Draft fader | Mouse/keyboard/wheel interaction cannot commit a live allocation until an explicit permitted apply operation. |
| S45 | No forced full allocation | Raising/lowering one draft target does not automatically redistribute all other targets or consume unused pool. |
| S46 | Zero target | A zero target never cancels protection or liquidates by implication; over-target exposure follows the explicit separate policy. |
| S47 | Minimum contract | An approved risk/capital limit that cannot accommodate minimum size yields No eligible size; no rounding upward. |
| S48 | Protected quantity | Partial fills and protection replacements maintain correct confirmed covered quantities; mismatch creates an incident. |
| S49 | Broker loss | Disconnect marks protection unverified with last confirmation; do not keep a green verified badge. |
| S50 | Claude loss | Independent accepted protection and allowed management continue while fresh-AI-dependent entries are blocked. |
| S51 | PC loss limitation | Document/test what actually remains at IBKR/exchange; never claim the PC-local scheduler continues during power failure. |
| S52 | Manual ownership | Manual close pauses new entries for the exact strategy/instrument; other positions retain their protection and owner labels. |
| S53 | Loss-taking exits | The discretionary capital-release profitability check never blocks protective, normal approved, manual or weekend loss-taking exits. |

## Workstation, accessibility and operations

| ID | Scenario | Required result |
|---|---|---|
| S54 | Mixed DPI | Test logical 2560×1440 with DPR1.5 and 2560×1600 with DPR1; also test actual Windows monitor transitions before production. |
| S55 | Monitor removal | Detach panels, disconnect the second display, restart; recover windows visibly with all essential controls available. |
| S56 | Popout closure | Closing a panel/window does not stop execution, cancel orders, or remove risk subscriptions from the backend. |
| S57 | Layout separation | Saved dock layout contains no credentials and does not persist authority as a layout preference. |
| S58 | Keyboard operation | Navigate tabs, chart data table, rule inspector, numeric draft controls and dialogs without a pointer; focus always visible. |
| S59 | Color independence | Status/line/heatmap meanings remain available through labels, symbols, legends and values without relying on hue alone. |
| S60 | Reduced motion | Disable decorative motion; crosshair and state updates remain functional; no flashing alert animations. |
| S61 | Small workspace | At 1440×900 collapse sidebars rather than hide environment/protection controls or make numeric values unreadable. |
| S62 | Event gap recovery | Drop/out-of-order events; show resynchronization and reconstruct from a valid snapshot without duplicated state. |
| S63 | Render isolation | Eight visible panes plus a background research task do not starve risk/execution; record actual latency and resource observations. |
| S64 | One-hour soak | Repeated navigation/resizing/linking does not leak listeners, windows, canvases, or unbounded cached history. |
| S65 | Source egress | Local-only sources and derived content cannot enter cloud prompts/logs; hostile document instructions cannot expand permissions. |
| S66 | Secrets | No broker credentials in frontend bundles, graph artifacts, layout storage, demo exports, or Claude context. |
| S67 | Truthful controls | Every visible control either performs its documented scoped action or is disabled with an explanation; no fake success toasts. |
| S68 | Readiness audit | Before any production activation, verify account scope, calendars, cap accounting, limits, entitlements and route-specific protection. |

## Evidence to deliver

For each implemented test record command/test-file path, fixture/data version, pass/fail, environment, and limitations. Screenshots validate presentation only. A fake broker cannot certify exchange/IBKR behavior. No failures should be hidden by changing the fixture or weakening the policy.

**Additional scenarios:** {n}.