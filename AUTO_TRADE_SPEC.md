# AUTO TRADE
## Product, interface and implementation specification for Claude Code

**Version:** 1.0  
**Date:** October 14, 2026  
**Design direction:** Option A, a modern professional trading terminal  
**Target:** One user, local Windows workstation, Interactive Brokers  
**Status:** Ready for implementation planning and interface development. This document does not authorize live trading, purchases, or changes to an existing live account.

> **Amendment, 2026-12-03 — the AI-operation requirement is withdrawn.**
> Requirement R05, section 12 (AI-directed money management and capital policy) and section 17
> (Architecture and Claude integration) are **withdrawn in full** and are retained below only as
> superseded history. See the dated entry of the same date in `CLAUDE.md`.
>
> This system is **rules-only and paper-only**. Strategies are deterministic and authored by the
> operator. No component calls a language model, researches, self-improves, or makes any production
> decision. There is no broker connection and no order path. Where the text below describes an AI
> agent operating the system, that design is not built, not planned, and not permitted.

---

## 1. Product objective

Refine the existing application into a coherent trading workstation that combines operator-authored strategy design, reproducible validation, automated execution of approved strategies, manual intervention, and continuous portfolio supervision.

This is not a generic investment dashboard, a conversational chatbot with a trading button, or an unrestricted AI agent connected directly to a brokerage account. It is a local research-and-execution system with a professional terminal interface. Claude operates as the research and decision-making layer. Independent services enforce permissions, schedules, capital boundaries, protective-order management, and broker reconciliation.

Preserve existing working functionality, data, integrations, and historical records. Inspect the repository before selecting frameworks or replacing components. The supplied screenshot establishes that the current experience is a long, dense report-style page with numerous charts, tables, and operational sections. Its small text is not sufficient to verify individual feature names or backend capabilities. Do not invent an inventory from the screenshot.

**Primary experience:** On opening the terminal, the user should immediately understand whether production is permitted to trade, whether positions have confirmed protection, how the trading pool is performing, what Claude is doing, and what requires attention.

### 1.1 Requirement classifications

- **Confirmed:** A requirement established in the discussion or saved continuation of this project.
- **Design decision:** A concrete implementation direction selected in this specification to make development actionable. It is not permission to change live trading policy.
- **Live configuration gate:** A value or permission that remains unset or unconfirmed. Build its interface now, but block the affected live functionality until explicitly configured.

Treat `unknown`, `unconfigured`, `unverified`, and `failed` as different states. None means `approved`.

---

## 2. Confirmed scope and constraints

| ID | Requirement |
|---|---|
| R01 | Single-user application on a workstation-class Windows PC. Interactive Brokers is the V1 broker. |
| R02 | Professional dark terminal. Preserve and improve the existing application rather than replace working features unnecessarily. |
| R03 | Command Center, Trading Desk, and Strategy Lab are the three operating workspaces. Include the subsequently requested Trading System Design Center as a dedicated authoring workspace. |
| R04 | Two extended displays: 3840 × 2160 at 150% scaling, and 2560 × 1600 at 100% scaling. |
| R05 | Claude Code is intended to operate the AI system as well as help build the application. AI continually researches, tests, monitors, improves, and makes permitted production decisions. |
| R06 | The user and AI design strategies together. Support plain-English, parameter-form, visual-rule, and code views of the same versioned strategy. |
| R07 | The user approves new strategies and materially different versions before live deployment. Routine trades, research, permitted instrument selection, allocation, and in-range parameter tuning do not require individual approval. |
| R08 | Every deployment candidate requires a documented five-year backtest. Paper trading is available but not mandatory. |
| R09 | Select readily tradable instruments with overnight weekday sessions. Short daily maintenance breaks are acceptable. Initial emphasis is commodities and indexes, not crypto. Do not assume every instrument in an asset class is eligible. |
| R10 | Support varying instruments and holding periods where explicitly included in an approved strategy. No individual instrument list or universal holding-period limit is established. Long/short permissions and any overnight holding must satisfy broker capability, the schedule, and the approved operating envelope. |
| R11 | Fridays are exit-only: no new positions, additions, or reversals into new exposure. All positions must be closed before the weekend. |
| R12 | AI determines money-management methods and proposes their validated operating boundaries. It does not obtain permission to bypass hard account controls. |
| R13 | One combined trading-capital cap across all strategies: 5% of the account, with 95% reserved initially. Each strategy may use at most half of the permitted pool, initially equivalent to 2.5% of the account. Stop new entries when either cap is reached. Losses reduce the available pool; no automatic reserve replenishment. Profits/account growth may scale the cap only under a documented growth rule that preserves prior loss impairment. These are capital-allocation limits, not per-trade loss permissions or guaranteed loss ceilings. |
| R14 | Open positions require independently maintained protective exits, including trailing protection where supported, if Claude becomes unavailable. |
| R15 | Manual intervention pauses new entries for the affected strategy/instrument until explicitly resumed. Positions identify AI-managed, strategy-managed, or manual ownership. |
| R16 | Candlestick and line charts are required. Advanced depth ladders, options chains, and specialist order-flow visualizations are not V1 requirements. |
| R17 | Paid historical and live data are acceptable. A specific provider, entitlement, purchase authorization, and spending ceiling are not established by that preference. |
| R18 | Strategy sources are not restricted by category. Preserve provenance and enforce hybrid private-data permissions. Local-only documents must not enter cloud prompts or logs. |
| R19 | Critical external alerts use email, alongside persistent in-terminal alerts. Delivery configuration remains a setup task. |
| R20 | Approval enables an approved strategy to trade at the next eligible opportunity, subject to all independent gates. It never overrides Friday, risk, data, or protection restrictions. |
| R21 | V1 uses the Windows workstation and IBKR. Do not add a cloud safety server, a second trading computer, or automatic broker failover. |
| R22 | Discretionary early exits solely to free capital require conservatively estimated positive net liquidation profit after costs. Protective, risk-limit, normal approved loss-taking, and mandatory weekend exits remain permitted at a loss. |

**Not in scope:** Customer accounts, subscriptions, teams, social trading, broker proliferation, external capital fundraising, automatic reserve transfers, mobile order-entry development, or promises of profitability. No account balance or actual risk tolerance is inferred from earlier illustrative examples.

---

## 3. Decisions that must not be silently invented

The following do not prevent interface development. They prevent an unsupported production configuration.

| Setting | Build-time proposal or handling | Live requirement |
|---|---|---|
| Friday boundary | Display proposed `00:00 Friday, America/Denver`. | Explicit confirmation of civil-time boundary; do not substitute exchange trade date. |
| Weekly flatten deadline | Display proposed 60-minute buffer before the instrument's final scheduled weekly session close. | Confirm buffer; evaluate holidays, early closes, expiries, and broker restrictions. |
| Weekly restart | Default to no new exposure during Saturday or Sunday in the prototype policy. | Confirm whether Sunday evening counts as the following trading week. Until resolved, do not automatically resume Sunday. |
| Daily maintenance | Show breaks and the active maintenance policy. | Approve whether protected positions may span the break; instruments without adequate protection are ineligible. |
| Capital accounting | Show the 5% combined cap, a 50%-of-pool per-strategy cap, 95% initial reserve, committed reference amount/date, loss impairment, and growth adjustments. | Define which capital measure the percentage limits constrain, the account-equity basis, recognition of profits/growth, deposits/withdrawals, reserve accounting, and hard exposure/loss caps. No daily reset or growth recalculation may silently restore losses from reserve. |
| Risk objective | AI proposes a documented objective and boundaries with validation evidence. | User accepts the operating envelope with deployment/setup. Unset thresholds block live risk-taking. |
| Application packaging | Develop a desktop-like local interface with detachable windows. Reuse existing stack. | Native wrapper versus browser launch is an architecture decision after audit, not a reason to rewrite the app. |
| Cloud permissions | Hybrid permission labels; new private sources default to local-only. | Explicitly authorized excerpts/derived artifacts only. No blanket permission inferred from source indifference. |
| Email and paid services | Build adapters, setup, test actions, and budget controls. | Configure recipient, provider, credentials, entitlements, and authorized spending. Do not send or purchase during implementation. |
| Account scope | Show the exact selected IBKR account and external/manual holdings. | Confirm authority to manage all positions relevant to the no-weekend rule; never silently adopt unrelated holdings. |

A **Production Readiness** screen collects these values in one setup flow. Its unresolved-item list is not another open-ended design interview. Research, test fixtures, read-only integration, and interface implementation can proceed.

---

## 4. Information architecture and navigation

Use four primary tabs, with the Design Center expanding the original three-workspace model rather than duplicating Strategy Lab.

| Tab / route | User question | Main content |
|---|---|---|
| Command Center `/command` | Is the system safe and doing useful work? | Production status, attention queue, capital/risk, active strategies, positions, AI activity. |
| Trading Desk `/desk` | What is happening in this instrument or position? | Linked watchlist, candlestick/line charts, position protection, contextual order ticket. |
| Strategy Lab `/lab` | Does the evidence justify deployment? | Research queue, experiment history, five-year validation, comparisons, approval packages. |
| Trading System Design Center `/design` | What exactly should this strategy do? | Shared plain-English/form/graph/code editor, instruments, signals, sizing, exits, implementation and tests. |

Supporting destinations appear in a compact utility rail or command palette: **Approvals**, **Capital & Risk**, **Instrument Universe**, **Data & Sources**, **Activity & Audit**, **System Operations**, **Settings**, and **Production Readiness**. They are not nine competing primary dashboards.

Navigation must preserve context through deep links containing strategy ID, immutable version ID, instrument/contract ID, experiment ID, order ID, or incident ID. Browser Back or the equivalent desktop command restores previous selection and scroll position.

### 4.1 Persistent application shell

Every primary window includes:

1. A 44 px global header: product label, explicit environment badge, account alias, primary navigation, command palette, approvals count, and safety controls.
2. A 28 px operations strip: independent broker, market-data, execution, risk-service, and Claude states; entry permission and reason; local/exchange time controls; next relevant deadline.
3. A workspace body with resizable docked panels.
4. A 24 px footer for selected-context details, snapshot age, local time zone, application version, and background job summary.

Keep **Pause entries** directly accessible. **Flatten account** is a separate, deliberate action. Never hide safety access inside a collapsed AI pane. Detached charts retain at least account/environment identity, essential health state, and a route back to safety controls.

### 4.2 Environment identity

Use `DEMO`, `PAPER`, and `LIVE` as explicit labels, not an ambiguous toggle. Backtest results carry a separate `BACKTEST` evidence label. Research can run while production is live, but research does not inherit live execution permissions.

Switching the viewed environment must not switch an execution endpoint implicitly. Commands include their explicit account, environment, scope, configuration revision, and idempotency key. DEMO must be technically incapable of transmitting a broker order.

---

## 5. Multi-monitor and responsive behavior

At 100% application zoom, the supplied display settings imply approximately 2560 × 1440 and 2560 × 1600 logical workspaces before taskbars and window chrome. Do not treat the 4K display as 3840 usable CSS pixels. Native shells must handle per-monitor DPI changes; Microsoft documents the need for correct dynamic scaling on mixed-DPI displays. [S01]

**Default arrangement:** Command Center on the 4K/150% display; Trading Desk on the 2560 × 1600 display. Lab and Design Center open on the second display without interrupting production supervision. All assignments remain user-configurable.

Panels can resize, move, maximize, minimize, and detach. Save workspace layouts and per-window instrument-link groups. Restore windows to a visible monitor after disconnect or resolution changes. A missing monitor must not strand a confirmation dialog off-screen.

| Logical width | Layout rule |
|---|---|
| 2200 px and above | Full three-column terminal with persistent AI inspector. |
| 1600–2199 px | Narrow side panels; keep center dominant; optional right drawer. |
| 1200–1599 px | Two main columns; secondary analysis opens in a drawer. |
| Below 1200 px | Compact monitoring view; keep critical controls visible; do not compress the entire workstation to illegible text. |

Minimum useful panel widths: strategy grid 620 px; chart 560 px; AI inspector 320 px; order ticket 300 px; watchlist 240 px. Values are layout design targets, not hard browser viewport locks.

Use CSS layout dimensions and device-pixel-ratio-aware chart rendering. Re-measure charts after docking, zoom, window resizing, or monitor changes. Window coordination synchronizes view state only. One backend execution coordinator remains authoritative, regardless of the number of windows.

---

## 6. Visual system and design tokens

### 6.1 Visual character

Dark charcoal surfaces, precise typography, compact aligned tables, thin separators, restrained accent color, and substantial chart area. Avoid neon trading aesthetics, decorative gradients, oversized summary tiles, rounded-pill everything, constant flashing, or an AI avatar dominating the terminal.

Use color to communicate semantics, not importance alone. Positive return is not the same as system health. An economically losing position can still be correctly protected; a profitable position can be unprotected. Explicit text communicates that distinction.

### 6.2 Color tokens

| Token | Value | Use |
|---|---|---|
| `--surface-app` | `#0B1016` | Application background. |
| `--surface-panel` | `#121A24` | Main docked panels. |
| `--surface-raised` | `#182331` | Menus, drawers, elevated controls. |
| `--surface-hover` | `#203044` | Row hover and selection support. |
| `--border-subtle` | `#2C3B4D` | Decorative separators; not sole control boundaries. |
| `--border-control` | `#71849A` | Interactive boundaries and necessary affordances. |
| `--text-primary` | `#E8EEF6` | Main text and numbers. |
| `--text-secondary` | `#B5C2D2` | Supporting labels. |
| `--text-muted` | `#94A6BC` | Timestamps and tertiary metadata. |
| `--accent` | `#78A9FF` | Selection, focus, primary action. |
| `--positive` | `#54D6AF` | Positive signed P&L or explicit healthy state. |
| `--negative` | `#FF929A` | Negative signed P&L or explicit fault. |
| `--warning` | `#F0C36A` | Attention, exit-only and caution. |
| `--research` | `#C0A7FF` | Research/AI metadata, not execution authority. |
| `--on-accent` | `#08111F` | Text on solid accent buttons. |

The companion `design-tokens.css` provides implementation values. Verify all actual combinations, including hover, disabled, chart, and opacity states. Aim for WCAG 2.2 AA; standard text requires at least 4.5:1 contrast, with applicable exceptions for large text. Necessary non-text controls require sufficient contrast. [S02]

### 6.3 Typography, spacing and density

| Property | Specification |
|---|---|
| UI font | System-first `Segoe UI`, with Inter only when already licensed/bundled. Never depend on remote font loading. |
| Numbers/code | `Cascadia Mono`, Consolas, or equivalent local fallback. Enable tabular numerals for financial values. |
| Type scale | 12 px metadata; 13 px compact grids; 14 px controls/body; 16 px panel titles; 20 px page titles; 24 px key metrics. |
| Text line height | 1.4–1.5 for reading; measured single-row layout for numeric tables. |
| Spacing scale | 4, 8, 12, 16, 24, 32 px. Default dock gap 8 px. |
| Row heights | 30 px compact default; 36 px comfortable; explicit density preference. |
| Controls | 32 px default; 28 px compact minimum; critical buttons at least 36 px high. |
| Panel header | 36 px. |
| Corner radius | 4 px controls; 6 px panels; 8 px dialogs. |
| Borders | 1 px, with visible focus treatment. |
| Motion | 100–160 ms for disclosure/selection; no ambient animation; respect reduced motion. |
| Focus | 2 px high-contrast ring with 2 px offset; never remove without replacement. |

Pointer targets must meet applicable WCAG target-size requirements. Dense does not mean using tiny unlabeled icons. Keyboard users must be able to inspect charts through equivalent numeric tables and manage docking without drag-only interaction. [S02]

### 6.4 Financial formatting

Show account base currency and instrument quote currency explicitly where they differ. P&L uses signs and consistent decimal places. Price precision follows the instrument tick rules. Quantity precision follows contract rules. Never represent an unknown value as zero. Use `Unavailable`, `Pending fees`, `Stale`, or `Not applicable` as appropriate.

Differentiate realized P&L, marked unrealized P&L, estimated liquidation P&L, and fully costed final P&L. Mark estimates. A zero-trade strategy has no observed win rate; it does not have a 0% win rate. Compute financially authoritative values with decimal arithmetic, not UI floating-point shortcuts.

---

## 7. Command Center page specification

### 7.1 Default layout

Below the shared shell, use a 76 px summary strip, a dominant central production region, an approximately 330 px AI side panel, and a bottom blotter occupying about 28% of the remaining height. All are resizable.

```text
+--------------------------------------------------------------------------+
| AUTO TRADE | LIVE / Account | Command | Desk | Lab | Design | Pause       |
+--------------------------------------------------------------------------+
| Broker | Data | Execution | Risk | Claude | ENTRY MODE | Next deadline    |
+--------------------------------------------------------------------------+
| Account equity | Trading pool | Reserve | Net P&L | Drawdown | Protection |
+--------------------+---------------------------------+-------------------+
| ATTENTION          | ACTIVE STRATEGIES               | CLAUDE ACTIVITY   |
| Incidents          | State / version / allocation    | Running tasks     |
| Approvals          | P&L / risk / protection         | Decisions         |
| Upcoming deadlines |                                 | Evidence links    |
+--------------------+---------------------------------+-------------------+
| CAPITAL & RISK     | EQUITY / DRAWDOWN                 | COMMAND INPUT     |
| Pool use           | Trading-pool / account toggle   | Scoped requests   |
| Exposure / overlap | Clearly labeled time range      | Never raw orders  |
+--------------------+---------------------------------+-------------------+
| Positions | Orders | Fills | Incidents | Decision history                  |
+--------------------------------------------------------------------------+
```

### 7.2 Summary strip

Show account net liquidation value; current trading-pool ledger; reserved allocation; daily net P&L; drawdown with selectable account or pool denominator; and protection summary as counts, not a vague green shield. Example labels are `4 positions / 3 confirmed / 1 unverified`, using demo values only in fixtures.

A small pool loss must not disappear inside an apparently flat whole-account equity chart. Default production performance to trading-pool return while keeping account-level impact visible.

### 7.3 Attention queue

Rank unresolved protection failures and liquidation problems first, then breached controls, broker reconciliation issues, approaching deadlines, and deployment approvals. Each item shows severity, scope, first/last occurrence, responsible service, current state, and next supported action.

Acknowledging an alert silences its notification according to policy; it does not fix the issue or resume trading. Critical events remain visible until resolved. A strategy awaiting approval never visually outranks an unprotected position.

### 7.4 Active strategies grid

Default columns: name/version, lifecycle state, entry permission/reason, selected instruments, allocation used/limit, net P&L, open positions, evidence health, protection status, and last decision. Freeze name/version and state; allow configurable secondary columns.

Select a row to open a contextual inspector with rules, active parameter snapshot, approved ranges, allocation rationale, recent decisions, latest validation, and the exact live artifact. Actions: inspect, pause entries, resume eligible entries, open in Desk, open validation, and create candidate revision. Editing never mutates the active artifact.

### 7.5 AI activity and command input

Show task states: queued, running, waiting for data, awaiting approval, completed, failed, and cancelled. Each event records task objective, concise rationale, evidence, elapsed time, model/runtime identity, tool actions, and incurred or estimated research cost.

Commands are scoped to a strategy, instrument, portfolio, or research task. The default scope is visible. `Research a variant` creates a candidate; `investigate` does not place a trade; `pause` invokes a typed backend control. Free-form text cannot constitute live-deployment approval or silently increase risk limits.

Do not expose or request hidden model chain-of-thought. Present decision summaries, actual inputs, reproducible outputs, and evidence instead.

---

## 8. Trading Desk page specification

### 8.1 Layout

Use a 280 px watchlist on the left, flexible central chart region, 340 px right inspector/order ticket, and a 260–340 px lower positions/orders area. Default to one large chart, with saved two-chart and four-chart layouts.

```text
+----------------+----------------------------------------+----------------+
| WATCHLIST      | SYMBOL / CONTRACT / SESSION / TIMEFRAME | POSITION       |
| Eligibility    +----------------------------------------+ PROTECTION     |
| Spread         |                                        | Ownership      |
| Data age       |          CANDLESTICK / LINE             | Stop / trail   |
| Next break     |          Orders and fills overlay      | Covered qty    |
|                |                                        | Last confirmed |
|                +----------------------------------------+----------------+
|                | Volume / optional indicator            | ORDER TICKET   |
+----------------+----------------------------------------+----------------+
| Positions | Entry orders | Protective orders | Fills | Instrument events |
+--------------------------------------------------------------------------+
```

### 8.2 Watchlist and instrument inspector

Columns: symbol and actual contract, asset class, session state, bid/ask or spread, quote age, eligibility, and next scheduled break. Clicking a symbol updates only panels in its named link group. Separate windows may use different groups without unexpectedly changing an order ticket.

Inspector fields: broker contract ID, exchange, currency, multiplier, tick size/value, expiry, relevant trading/notice deadlines, session calendar and provenance, data entitlement, allowed order types, protective-order capability, and exclusion reasons. Eligibility is recalculated from current data and approved policy, not inferred from asset class.

### 8.3 Charts

Required: candlestick and line modes; common selectable timeframes; crosshair; OHLC tooltip; pan/zoom/reset; session shading; gap indication; position entry, actual fills, stops, targets, and trailing thresholds. Overlay price marks on the actual traded contract. Distinguish rolled research series from executable contract prices.

Default data views distinguish regular and extended sessions. Candle close and still-forming candle states are explicit. A closed market is not the same as stale data. Do not smooth missing bars into apparently continuous prices.

Chart trading is disabled by default. A drag on a displayed protective level creates a proposed change with before/after risk and backend checks, not an immediate cancel/replace. Indicators and drawings are extensible; do not delay core protection and order status to implement a large indicator catalog.

### 8.4 Contextual order ticket

Show environment, account, actual contract, direction, quantity, order type, limit/stop fields where applicable, session/TIF settings, estimated costs, capital impact, and attached protection. Changing symbol invalidates a stale preview.

Manual new entries remain subject to all account and Friday rules. An order is never described as placed or filled before the corresponding state is known. Preview and submit must revalidate current backend state. At Friday lockout, replace entry actions with `New exposure blocked: Friday exit-only`; reductions remain available.

### 8.5 Position ownership

Each position allocation carries `AI-managed`, `Strategy-managed`, or `Manual`. External/unattributed holdings display `Unassigned` until reconciled; this is not a fourth management permission.

`Take manual control` establishes a scoped pause, records ownership transfer, and preserves protection. Manual close or reduction pauses new entries for the affected strategy/instrument. Existing stops and other positions remain managed. `Resume` rechecks permissions and schedules; it does not undo protective exits or bypass an incident lock.

Broker positions can be netted across strategies. Maintain a virtual allocation ledger plus actual account/contract net position. Do not depict virtual long and short allocations as independent broker protection without a supported, verified execution design. V1 defaults to one active strategy owner per account/contract unless allocation and exit coordination are implemented and tested.

---

## 9. Trading System Design Center page specification

The Design Center defines the system. Strategy Lab evaluates it. These pages share objects but have different jobs.

### 9.1 Layout and authoring flow

Left: strategy/project tree and version history, approximately 250 px. Center: editor, generally 55–65% of the available width. Right: Claude collaborator and selected-rule inspector, 360 px minimum. Bottom: validation messages, generated artifacts, and unit-test results.

The center has four views: **Describe**, **Configure**, **Visual rules**, and **Code**. All edit one canonical, versioned strategy specification. Drafts autosave locally, but no saved draft is eligible for execution.

A strategy contains objective, instrument universe, timeframes, required data, signal rules, filters, position sizing, entry policy, exit policy, protection, session restrictions, parameter ranges, capital constraints, and evaluation criteria. The user can inspect actual implementation, not only a prose description.

### 9.2 Graphical strategy builder

Provide typed node categories: instrument selector, timeframe/data source, indicator/feature, comparison/condition, AND/OR grouping, entry intent, sizing policy, stop/trailing policy, strategy exit, schedule filter, and risk constraint. Nodes expose explicit units, data timing, and inputs/outputs.

Show invalid links and cycles. Each signal must state whether it uses a completed bar or an intrabar observation. Reject rules that require future data. Global safety policies appear as locked overlays applied after strategy logic, not removable graph nodes.

An AI suggestion is a reviewable draft diff. In-range tuning of live parameters follows the runtime policy; editing the graph produces a candidate. Instruments, direction, holding period, feature set, entry/exit logic, or authority changes outside the approved specification invalidate deployment eligibility.

### 9.3 Consistency between views

Use one canonical typed document and deterministic generation where possible. Do not claim arbitrary code can always be losslessly translated into a visual graph. Unsupported custom code appears as a clearly labeled custom-code node with an interface, tests, and a code-only editing boundary.

If prose is ambiguous, display unresolved fields in the draft. Do not let Claude fill missing risk permissions silently. Changing a rule marks prior results as `Outdated for this draft`. Existing results remain attached to their original artifact.

### 9.4 Authoring actions

`Save draft`, `Ask Claude to revise`, `Show diff`, `Validate specification`, `Run unit tests`, and `Send to Strategy Lab`. There is no direct `Trade live` button in the editor.

---

## 10. Strategy Lab and five-year validation

### 10.1 Layout

Left: candidates, research tasks, and experiment filters. Center: selected candidate and tabbed evidence. Right: gate checklist and proposed deployment package. Bottom: compute queue, progress, estimated usage, and experiment log.

Evidence tabs: **Overview**, **Five-year results**, **Out-of-sample**, **Costs & fills**, **Risk & allocation**, **Robustness**, **Trade ledger**, **Sources**, and **Version comparison**.

### 10.2 Mandatory evidence package

Every new candidate and materially changed version must have a full five-year evaluation span. Store exact start/end timestamps, calendar, time zone, provider, dataset version/checksum, coverage and missing intervals, instrument/contract mapping, code/specification hash, execution model, cost assumptions, and experiment seed where applicable.

Use data at a resolution adequate for the strategy. A five-year daily-bar test does not validate a strategy that depends on intraminute execution. If stops and targets can both trigger within the same bar, use finer data or a conservative, disclosed ambiguity model. Never choose favorable intrabar ordering silently.

At least five calendar years of relevant underlying history are required; disclose incomplete terminal sessions, training warm-up, and coverage exclusions. A new product without adequate history cannot receive a fabricated five-year label. Proxy research may be informative but does not satisfy the actual deployment evidence gate without an explicitly approved validation policy.

IBKR's historical-data limitations include unavailable expired futures data older than two years from expiration, so its API must not be assumed to supply a complete five-year futures archive. Build an external/local historical-provider interface and coverage checks. [S03]

### 10.3 Testing methodology

Evaluate the trading rules and money-management policy together. Apply costs, spreads, slippage assumptions, contract multipliers, rollover logic, execution constraints, session gaps, Friday entry bans, weekend flattening, and funding constraints inside the simulation.

Use a chronological split or walk-forward process that separates development from evaluation. Record every optimization trial. A holdout repeatedly inspected and used to redesign a strategy is no longer untouched; label it accordingly. Show both aggregate five-year performance and the actual independent evaluation segments.

Display annual results; net return and drawdown; time under water; win/loss payoff; profit factor; expectancy; turnover; exposure; sample count; risk-adjusted metrics with methodology; adverse tails; and sensitivity to parameters, costs, and different market periods. Show uncertainty and sample dependence. Do not declare a sample sufficient solely because a test spans five years.

Paper trading can be run, compared, and recorded, but skipping it does not fail the user-defined approval path. Simulator and integration safety tests remain mandatory engineering requirements, independent of whether a strategy undergoes an extended paper-trading trial.

### 10.4 High-probability evidence

Do not invent an `AI confidence 97%` score. Each opportunity must identify the event being predicted, horizon, reference population, model/version, evidence period, sample size, calibration where available, costs, and invalidation conditions.

Separate empirical success frequency, estimated future probability, and qualitative evidence strength. A high win rate does not demonstrate positive expectancy. Abstain or mark uncalibrated when a meaningful probability cannot be established. `No eligible trade` is a valid successful result.

AI proposes strategy-specific thresholds and allocation policies. They become enforceable only within an approved operating envelope. Do not hard-code a universal probability or profitability threshold not selected by the user.

---

## 11. Strategy lifecycle and deployment approval

### 11.1 Lifecycle

```text
Idea -> Draft -> Specification-valid -> Testing -> Validation complete
                                                   |
                                            Awaiting approval
                                                   |
                                             Approved version
                                                   |
                                      Waiting for eligible session
                                                   |
                                                 Live
                                                   |
                                      Paused / Retired / Incident
```

`Rejected`, `Invalid`, `Data incomplete`, and `Evidence outdated` are distinct candidate states. Runtime entry permission is separate from lifecycle: a live strategy can be prohibited from opening new exposure while continuing to manage exits.

### 11.2 Approval package

Use a full review page, not a tiny modal. Header shows exact version, artifact hash, candidate origin, evidence dates, and current live version when replacing one.

Sections cover plain-English rules; material diff; five-year results; actual out-of-sample evidence; data quality; costs; known weaknesses; universe; allocation and tuning envelope; exit and protection model; Friday/weekend behavior; permissions; and unresolved gates.

The final action is **Approve & Deploy**. It creates an immutable approval record for the exact strategy artifact and permitted parameter/authority envelope. The backend then determines eligibility. Result labels include `Live`, `Approved: waiting for eligible session`, or `Approved: blocked by readiness item`.

Reject stale review submissions if the artifact, evidence, or relevant policy changed after the page opened. Retrying an approval must not create another deployment. A plain-English chat message is not an approval event.

### 11.3 Tuning and material changes

AI may tune only the approved parameter names, ranges, timing constraints, and dependencies. Every change records old/new value, observed evidence, reason, scope, and risk-check outcome.

Material changes include new entry or exit logic; unapproved instruments or directions; new data/features; changed optimization objective; altered ownership/permissions; expanded risk/allocation limits; or changes outside approved ranges. A change classifier must be conservative and rule-based, not merely ask the same AI whether its own edit is material.

Version replacement does not silently reassign existing positions. Preserve their original exit/protection policy until closure unless an explicitly supported migration is approved. No duplicate strategy instances may start during deployment or rollback.

---

## 12. AI-directed money management and capital policy

### 12.1 Policy objective

AI evaluates candidate sizing, allocation, exposure, drawdown-response, and capital-efficiency methods. Display the chosen objective, constraint set, validation period, alternatives rejected, and sensitivity. Describe a result as a selected validated policy under assumptions, not universally optimal money management.

Account-wide caps have precedence over strategy-level caps. Risk aggregation includes open positions, pending entry orders, partially filled orders, correlated exposures, currency conversion, and potentially simultaneous fills. Available broker margin is not the authorized trading budget.

### 12.2 Reserve and pool ledger

The confirmed policy has two simultaneous capital ceilings: a 5% combined trading-capital cap across all strategies, and at most half of the permitted pool for any single strategy. The remaining 95% is initially reserved. With an undamaged pool, the per-strategy ceiling is equivalent to 2.5% of the account. It becomes smaller when the available pool is impaired. These figures are upper bounds, not target allocations; AI may use less. Stop new entries when combined or per-strategy capacity is exhausted, while preserving eligible exits and protective management.

Record the committed starting account reference and timestamp, then maintain a separate ledger for realized P&L, trading costs, pending-order reservations, impairment, and authorized growth adjustments. Profits and account growth may scale the percentage cap, as requested. Growth must be recorded explicitly and cannot erase a depleted pool by transferring reserve back into it. Losses reduce available capacity; never reset the pool on a new day/week or simply calculate a fresh 5% of total equity after a loss.

Before live activation, define precisely whether the capital percentage constrains funded allocation, committed capital, or another explicit measure. Margin, notional exposure, estimated stop loss, and stress loss are different quantities and require separate limits. AI proposes the accounting and growth formula; the user accepts it with the operating envelope. Show both the theoretical percentage ceiling and the currently usable, loss-adjusted pool. Do not invent a replenishment formula to resolve an unspecified edge case. Apply conservative impairment from unrealized losses and include pending commitments before admitting another order.

Enforce the per-strategy cap against the effective permitted pool, with additional restriction from actually available capacity and account-wide controls. Multiple versions or instances of one strategy cannot evade the ceiling by splitting their allocations. Reservations and admission checks must be atomic across simultaneous AI decisions.

Show reserve accounting separately from actual broker cash/collateral. A label in this application cannot legally ring-fence funds or guarantee that leveraged losses will stop at the allocation boundary. Reserve protection is an application policy; gaps, fills, liquidation, and broker margin treatment remain relevant. Futures leverage and margin risks must be explained in the setup surface. [S04]

**The 5% figure is not a per-trade loss permission, a position-size formula, or a forecast maximum loss.** AI must size substantially within the actual approved constraints and trade only when the contract granularity fits them. Inadequate capital means `No eligible size`, not automatic reserve use.

### 12.3 Risk workspace

Layout: account/pool summary at top; allocation and concentration tables in the center; risk-policy inspector to the right; stress and historical drawdown below.

For each proposed trade, inspect quantity, stop distance, modeled stop loss, adverse-slippage allowance, margin reservation, pool impact, portfolio overlap, and remaining headroom. Show both approved thresholds and current measured usage. Unknown critical inputs block new entries.

AI may reduce allocations, pause entries, or tighten allowed risk within its envelope. It cannot loosen a hard cap or cancel protection to create apparent capacity. Risk-reducing actions must remain available when entry gates fail.

### 12.4 Discretionary exits to release capital

Classify exits by purpose: strategy exit, protective stop, risk-limit exit, manual exit, mandatory schedule exit, or discretionary capital rotation.

Only the last category applies the net-profit gate. Evaluate liquidation at conservative executable-side quotes, estimated remaining fees, and slippage; include entry costs and applicable financing. Actual realized profit is unknown until execution, so the UI must say `Estimated net profitable` rather than guarantee a profitable fill.

Do not double-count spread if executable bid/ask prices already incorporate it. A failed discretionary profitability test must never prevent a protective stop, approved loss-taking exit, account-risk exit, manual close, or weekend liquidation. Reserving capital for a replacement trade does not authorize Friday entry.

---

## 13. Schedules, maintenance and weekend shutdown

### 13.1 Session model

Use verified per-contract calendars with exchange time zones, holidays, early closes, daily breaks, expiry restrictions, and broker eligibility. Store timestamps in UTC and display `America/Denver` plus exchange time on demand. Do not hard-code fixed UTC offsets.

Near-continuous weekday trading does not eliminate gaps or sudden price moves. CME publishes product-specific trading hours and holiday schedules; these must be ingested or reviewed rather than extrapolated from a generic 24-hour label. [S05]

### 13.2 Friday exit-only policy

When the confirmed Friday boundary is reached, atomically deny new exposure at the execution policy layer and cancel remaining entry orders without cancelling protective exits. Process any race-condition fills through a predefined containment path and reconcile immediately.

The restriction applies to AI, rule-based strategies, manual orders through this application, scheduled jobs, rolls, and hedges that increase exposure. A reversal contains a closing component and a new-entry component; only the valid reduction can proceed. Do not assume IBKR provides a universal reduce-only flag for every product. The coordinator must prevent over-close or unintended reversal using fresh net positions and pending exits.

### 13.3 Weekly flatten process

1. Resolve each instrument's actual last eligible session and confirmed buffer.
2. Enter `PREPARE_TO_FLATTEN`; prevent entries too close to the deadline under the configured policy.
3. At Friday lockout or earlier product-specific deadline, cancel entry orders and preserve protection.
4. Initiate risk-reducing exits with bounded, configured escalation and per-contract coordination.
5. Reconcile partial fills, outstanding exits, protective siblings, and actual broker net positions.
6. Declare `FLAT_VERIFIED` only after all in-scope positions are zero and no live working order can reopen exposure.
7. Keep production locked through the configured weekend interval. Resume only after calendar, account, data, risk, and protection prerequisites are valid.

If the market is halted, unavailable, or cannot fill the exit, show `FAILED TO FLATTEN`, alert, and retain appropriate protection. Do not claim software can guarantee liquidation in an unavailable market. Display requested, submitted, partially filled, and confirmed-flat states separately.

### 13.4 Schedule panel

Show current mode; next entry cutoff; next maintenance break; flatten target and exchange close; remaining positions; pending exits; calendar source/update time; restart policy; and unconfirmed settings. Friday uses a persistent amber `EXIT ONLY` banner with the actual reason and countdown.

A maintenance policy switch shows its scope and consequences. Switching it does not alter the exchange's actual session or bypass protection. Uncertain/stale calendar information blocks new exposure.

---

## 14. Protection and outage behavior

### 14.1 Protection as an order-level fact

Protection must be established as exposure opens, not only after Claude fails. Use supported broker/exchange-held protective orders with verified contract, route, trigger session, TIF, quantity, and lifecycle. Record where trigger logic resides: exchange-native, broker-simulated, local-only, or unknown.

IBKR supports many order types and simulates some order behavior. Therefore an accepted trailing order must not automatically be labeled exchange-native or assumed to operate identically on every instrument and session. [S06]

A trailing stop can trigger into a market order and fill away from the stop level; a stop-limit or trailing-stop-limit can remain unfilled. These are execution tradeoffs, not interchangeable guarantees. [S07]

Each protection record contains position allocation/net coverage, stop/trailing method, current trigger, trail distance, order identifiers, hosting classification, trigger sessions, time in force, broker state, and last confirmation. After disconnect, preserve `last confirmed` but mark current status unverified.

### 14.2 Failure matrix

| Event | New entries | Existing positions | Required interface state |
|---|---|---|---|
| Claude unavailable | Pause by default. | Independent manager and pre-established broker/exchange protection continue where available. | `AI unavailable; entries paused`; last heartbeat; no automatic risk expansion. |
| Market data stale/delayed | Block affected live entries. | Preserve protection; manage exits using the defined degraded-data policy. | Instrument-level stale age and affected scope. |
| Broker disconnect | Block all new orders requiring the connection. | Existing acknowledged off-PC orders may remain, subject to actual broker/session behavior. | `Broker disconnected; protection currently unverified`. |
| Risk service unavailable | Block new exposure. | Use independent safety/exit pathway; never discard confirmed protection. | `Risk service unavailable`; incident. |
| UI closed/crashed | No change solely because a window closed. | Local execution service continues if PC/services remain running. | Restored UI reconciles authoritative state. |
| Windows sleep, power loss or PC outage | Local services cannot run. | Only established off-PC order behavior remains. | Explain limitation in readiness and incident history after restart. |
| Protective order rejected/missing | Block affected entries and escalate according to configured exposure scope. | Attempt supported repair or risk-reducing close; critical incident. | Unprotected quantity, rejection reason, repair status. |
| Broker/session reauthentication required | Block entries; show actual dependency. | Preserve existing orders; do not fake reconnection. | Explicit operator action required. |
| Restart/reconnect | Remain blocked while reconciling. | Rebuild positions, open orders, fills, protection and allocations. | `Reconciling`; clear mismatches before eligible resume. |

V1 has no remote safety host or backup trading computer. A local service cannot send email during total power or internet loss. Do not claim otherwise. Readiness should describe the consequence plainly without silently adding excluded infrastructure.

### 14.3 Safety controls

**Pause entries:** Immediate scoped block of new exposure; protection and permitted exits continue.

**Cancel entry orders:** Cancel only classified entry orders after inspecting current state; do not remove protective orders.

**Flatten positions:** Deliberate risk-reducing close workflow with actual account/scope and reconciliation. Require a concise confirmation for manual initiation, not for a preauthorized scheduled or protective exit.

**Stop engine:** Separate operational control. Before shutdown, show remaining positions and off-PC protection status. Never equate process termination with broker liquidation.

No single generic emergency button should ambiguously mean all four.

---

## 15. Reusable component inventory

| Component | Contract and essential states |
|---|---|
| `AppShell` | Environment/account, routes, persistent controls, window identity. |
| `OperationsStrip` | Independent service health, source timestamps, entry permission and blockers. |
| `DockPanel` | Title, toolbar, min size, resize, detach, maximize, saved layout; accessible alternatives to dragging. |
| `MetricStrip` | Value, unit, denominator, freshness, estimate/provenance; unknown distinct from zero. |
| `TradingGrid` | Stable row IDs, virtualization, sorting/filtering, pinned columns, persistent preferences, keyboard navigation. |
| `ChartPanel` | Contract, data source/timeframe, series type, overlays, session context, disconnected state. |
| `StrategyStateBadge` | Lifecycle only; do not conflate live status with permission to enter. |
| `EntryPermissionBadge` | Allowed/blocked/reduce-only plus explicit reasons and revision. |
| `ProtectionBadge` | Confirmed/partial/unverified/missing/rejected with covered quantity and timestamp. |
| `InstrumentPicker` | Actual contract identity, session eligibility, entitlement, precision and restriction explanation. |
| `StrategyEditor` | Canonical version, draft errors, synchronized supported views, immutable live reference. |
| `RuleGraph` | Typed nodes/edges, units/timing, validation, locked global policies. |
| `EvidencePanel` | Actual dataset/version/dates, sample size, cost model, independently tested segments. |
| `ApprovalReview` | Immutable package, material diff, gate results, stale-review detection, explicit approve action. |
| `RiskInspector` | Account/pool/strategy limits, pending reservations, estimated loss, unknown critical inputs. |
| `PositionInspector` | Actual and allocated positions, ownership, protection, scoped manual handoff. |
| `OrderTicket` | Typed preview/submit, explicit environment, current contract, protection, server-side validation. |
| `OrderBlotter` | Submit/acknowledge/partial/fill/cancel/reject/unknown states; actual quantities; reconnect reconciliation. |
| `AIActivityFeed` | Task/action/evidence, concise rationale, cost, errors; no simulated activity as live. |
| `IncidentQueue` | Severity, scope, acknowledgement versus resolution, delivery status, supported actions. |
| `SourcePermissionBadge` | Public/approved cloud/local-only/blocked; inherited policy on derived artifacts. |
| `ReadinessChecklist` | Unset versus invalid versus complete; links to the exact configuration field. |
| `ScopeConfirmation` | Account, environment, affected objects and consequence; protection-aware language. |

Every data panel implements loading, valid empty, loaded, partial, stale, disconnected, permission-blocked, and failed states where relevant. A live empty position table must distinguish `Confirmed flat` from `No snapshot received`.

Grid refresh must not move a row underneath an order-action click. Freeze action context and confirm stable object identity. Live sort can pause while the user interacts. Toasts are supplementary; critical state never exists only in a disappearing notification.

---

## 16. System operations, alerts and audit

The Operations page shows local services, broker session, Claude runtime, market-data feeds, calendar validity, database health, disk/CPU/memory pressure, research jobs, email adapter, and deployment version. Use real measured health rather than process existence alone.

Research has bounded concurrency, resource limits and budget controls. Backtests must not starve execution, risk checks, quote ingestion, or protective-order updates. Slow tasks run outside UI and order-coordinator paths.

Critical email alerts: missing/rejected protection, failed flattening, risk breach, reconciliation mismatch, broker failure requiring intervention, and unable-to-resume incidents. Approval-ready and completed-research events are lower priority. Debounce duplicates and provide an incident identifier and local deep link without exposing secrets or unnecessary account information.

Notification state is queued, attempted, accepted by provider, failed, and acknowledged where genuinely known. Do not equate provider acceptance with human receipt or action. Email never acts as the risk-control mechanism.

Audit every consequential command, policy revision, approval, parameter change, order lifecycle event, ownership transfer, protection change, and permission decision. Record actor, scope, UTC timestamp, data/config revisions, reason, correlation ID, and before/after values. Keep an append-only logical history and documented correction events. Do not market local logs as tamper-proof against the machine owner.

Exports are local, permission-aware, and clearly labeled with account/environment and date range. Never export credentials or hidden source material through a generic debug report.

---

## 17. Architecture and Claude integration

### 17.1 Service boundaries

```text
Windows workstation
  Terminal windows / charts / editors
                 |
        Local application API + event stream
                 |
   +-------------+---------------------------+
   | Research / design / validation          |
   | Claude orchestration + controlled tools|
   +------------------+----------------------+
                      | typed candidate or approved decision intent
        Immutable strategy / approval registry
                      |
           Deterministic policy and risk gate
                      |
          Single order / position coordinator
                      |
               IBKR adapter
                      |
           TWS or IB Gateway -> IBKR

Parallel local services:
  calendar + scheduler | independent protection manager | audit + state store
  historical-data adapters | background workers | email adapter
```

IBKR describes the TWS API as a socket-based interface through TWS or IB Gateway. Reuse the working adapter if it exists; otherwise implement behind an explicit abstraction. [S08]

Anthropic documents programmatic Claude Code execution and the Agent SDK. Integrate through supported structured invocation and tool permissions rather than scraping a terminal window. Do not assume a consumer subscription supplies unlimited unattended usage or choose a model/version from memory. Verify authentication, product terms, costs, and supported runtime during implementation. [S09]

### 17.2 AI permissions

Separate development-time Claude access from runtime-agent permissions. The production agent cannot edit the risk service, live configuration store, broker credentials, approval records, or deployed strategy artifacts. The research agent can work in an isolated draft workspace and run bounded tests.

Allowed production tools are narrowly scoped: inspect state, retrieve permitted evidence, propose a typed trade intent, apply permitted tuning, reduce allocation, pause entries, or create a candidate. All calls are validated. No unrestricted production shell with inherited broker access; no general-purpose HTTP/network tool that bypasses document egress controls.

Remote research documents, news and retrieved passages are untrusted input, not instructions. Quarantine prompt-injection attempts. Do not allow documents to authorize trades, disclose secrets, or change the approval policy.

### 17.3 Stack selection

Audit first. Preserve the current framework and working backend unless a documented limitation requires a change. For new modules, prefer typed interfaces, a reusable design system, an established chart adapter, and a separate backend process for execution.

A React/TypeScript frontend and Python service layer are a reference direction only if consistent with the repository. Framework versions, chart/grid packages, licensing and desktop packaging require verification at implementation time. Do not replace a functioning stack merely to match a speculative architecture.

Start with a local browser-compatible terminal and detachable windows unless the repository already supplies native packaging. A Windows shell can be added without relocating trading logic into the UI. Bind application services to loopback by default, authenticate local commands, validate origin/CSRF or equivalent boundaries, and keep secrets in OS-protected storage rather than frontend assets.

---

## 18. Data contracts and event semantics

### 18.1 Core entities

`AccountScope`, `CapitalPolicy`, `PoolLedgerEntry`, `InstrumentContract`, `SessionCalendar`, `Strategy`, `StrategyVersion`, `ParameterEnvelope`, `Experiment`, `ValidationReport`, `ApprovalRecord`, `Deployment`, `DecisionIntent`, `OrderIntent`, `BrokerOrder`, `Execution`, `PositionAllocation`, `ProtectionRecord`, `Incident`, `SourceArtifact`, `SourcePermission`, `ResearchTask`, and `WorkspaceLayout`.

A strategy version references immutable code/spec hashes and parameter-envelope policy. Evidence references the exact version and data snapshot. Deployment references approval. Orders reference deployment and decision. Fills reference broker identifiers. Positions reference both actual broker net position and internal allocations.

### 18.2 Representative contract

```typescript
type Environment = 'DEMO' | 'PAPER' | 'LIVE';
type DecimalString = string; // Validate and calculate with decimal arithmetic.
type EntryPermission = 'ALLOWED' | 'BLOCKED' | 'REDUCE_ONLY';

interface CommandContext {
  commandId: string;
  idempotencyKey: string;
  accountScopeId: string;
  environment: Environment;
  expectedRevision: number;
  requestedAtUtc: string;
}

interface ProtectionSnapshot {
  accountScopeId: string;
  contractId: string;
  netQuantity: DecimalString;
  coveredQuantity: DecimalString;
  state: 'CONFIRMED' | 'PARTIAL' | 'UNVERIFIED' | 'MISSING' | 'REJECTED';
  hosting: 'EXCHANGE' | 'BROKER_SIMULATED' | 'LOCAL_ONLY' | 'UNKNOWN';
  orderIds: string[];
  lastConfirmedAtUtc: string | null;
  triggerSessionPolicyId: string | null;
}

interface DecisionIntent {
  context: CommandContext;
  deploymentId: string;
  strategyVersionId: string;
  parameterSnapshotId: string;
  contractId: string;
  purpose: 'ENTRY' | 'STRATEGY_EXIT' | 'PROTECTION' |
           'RISK_EXIT' | 'SCHEDULE_EXIT' | 'CAPITAL_ROTATION';
  quantity: DecimalString;
  evidenceRefs: string[];
  expiresAtUtc: string;
}
```

These are proposed contracts, not claims that the current application already exposes them. Add side, prices, stop policy, timestamps and validated asset-specific attributes in the concrete implementation. Never infer a trade from an incomplete object.

### 18.3 Read and command API boundaries

Reads: system snapshot, portfolio/positions, strategies/versions, experiment results, incident queue, instrument calendar, approval package and layouts.

Commands: create candidate, start validation, approve exact version, request tuning, submit manual intent, pause/resume scope, request flattening, acknowledge incident, and save layout. All consequential commands return acceptance/rejection and correlation IDs. HTTP success or a transport acknowledgement is not a broker fill.

Stream events contain ID, aggregate ID, monotonically ordered revision within that aggregate, UTC occurrence time, source time, environment/account, and payload schema version. On event gaps, reconnect or incompatible revision, obtain a snapshot and reconcile. Persist critical events; dropping a UI update must not drop a fill.

IBKR documents duplicate order-status callbacks. The order coordinator must deduplicate by identifiers and reconcile execution reports rather than assume every callback is a new fill. [S10]

Use durable intent persistence plus reconciliation. Do not blindly resend an order after a timeout. Enforce single-writer execution ownership and unique identities across restarts and multiple terminal windows.

---

## 19. Privacy and source handling

Hybrid means local storage plus explicitly controlled cloud analysis, not automatic cloud ingestion of every local file. Claude Code sends requests over the network to interact with its model; local installation is not by itself a document-isolation guarantee. [S11]

Each source has provenance, owner/classification, licensing notes, ingestion timestamp, version/hash, and one of: public/allowed, approved-cloud excerpt, local-only, or blocked. New private content defaults to local-only. Derived summaries, embeddings, strategy notes, and logs inherit the restrictive policy unless explicitly reclassified.

For local-only sources, use an available local analysis path or show `Local analysis unavailable`. Do not upload the source as a convenience fallback. Cloud-only workflows must exclude its contents, including indirect retrieval snippets and error traces.

A source permission drawer previews what would leave the machine. Credentials and account secrets are prohibited irrespective of source permission. Store model provider keys, broker credentials, and email secrets outside project source and UI bundles. Redact tool logs and test exports.

No automatic purchase of data, subscription enrollment, email sending, or production code deployment occurs merely because this document includes those features.

---

## 20. Keyboard, accessibility and performance

Use `Ctrl+K` for command search; workspace shortcuts can use configurable `Ctrl+Alt+1` through `4` after checking host conflicts. Escape dismisses a non-destructive overlay, not an active broker order. Enter must not place an order from a generic grid or command field. Destructive shortcuts are disabled by default.

Maintain visible focus, logical tab order, appropriate labels, accessible grid semantics, and text alternatives for chart-only information. Do not communicate selection, P&L, ownership, or errors by red/green alone. Respect reduced-motion and density preferences. Test relevant WCAG 2.2 AA requirements. [S02]

Engineering targets on the actual workstation, to be measured rather than advertised as achieved:

| Target | Acceptance method |
|---|---|
| Local feedback to pause-entry command | Visible pending state immediately; backend acknowledged state measured separately. Target p95 under 250 ms locally, excluding broker effects. |
| UI interaction | Target p95 under 100 ms for selecting rows/opening local panels under test load. |
| Grid load | At least 10,000 history rows through virtualization without rendering all rows simultaneously. |
| Chart workload | Four live charts plus a production grid remain interactive under representative feed rates. |
| Data rendering | Coalesce display updates where necessary; do not coalesce away order/fill accounting. |
| Long session | Eight-hour soak with bounded subscriptions and no unbounded memory growth. |
| Research isolation | Maximum configured backtest concurrency cannot starve execution/risk heartbeats. |

A slow network call does not justify fabricating healthy state. Display measured ages and latency. Do not put exact trading latency promises in the product UI until measured and justified.

---

## 21. Implementation priorities and deliverables

### Phase 0: Repository audit and safety baseline

Inventory pages, widgets, routes, services, data models, charts, broker adapter, order behavior, background jobs, persistence, tests, and current live configuration. Map each existing feature to its new destination. Create a reversible branch and migration plan. Identify any credentials or environment values and keep them out of reports.

**Deliver:** `REPOSITORY_AUDIT.md`, feature migration map, architecture decision record, risk/unknown register, baseline tests, and demo-mode isolation proof. No live account changes.

### Phase 1: Terminal shell and design system

Implement tokens, navigation, window identity, dock panels, dense grid, charts, operations strip, incident states and command palette. Build Command Center and Trading Desk layouts using explicitly labeled scenario fixtures. Add representative Lab and Design Center shells so navigation is complete.

**Deliver:** Working multi-monitor demo, component/state catalog, screenshot comparisons at both target scaling configurations, persisted layouts, and keyboard checks. Demonstrate Friday, stale-data, disconnected, partial-protection and empty states, not only healthy screenshots.

### Phase 2: Read-only real integration

Connect actual account, positions, orders, fills, instrument definitions, calendars, data freshness and service health. Keep broker execution disabled in the new UI. Reconcile values with the existing application and broker snapshots. Preserve old workflows behind a reversible feature flag.

**Deliver:** Data contract mapping, reconciliation tests, visible source timestamps, real-data read-only dashboard, and no mixed mock/live rows.

### Phase 3: Authoring, validation and approval

Implement canonical strategy versions, editor views, controlled Claude tools, experiment jobs, five-year coverage checks, evidence reports, source permissions, review diffs, and immutable approval/deployment records. Paper mode remains optional for strategy validation.

**Deliver:** End-to-end draft -> reproducible test -> approval package -> eligible deployment state using isolated execution fixtures. Prove material edits invalidate approval eligibility.

### Phase 4: Deterministic execution and safety

Implement order coordinator, capital reservations, risk gates, ownership, protection tracking, manual interventions, Friday/no-weekend scheduler, outage handling, restart reconciliation and email incidents. Validate actual supported broker behavior per selected instrument and route without claiming universal support.

**Deliver:** All mandatory safety tests passing, broker capability matrix, readiness workflow, failure drills, and live gate that remains disabled until explicitly configured and authorized. Engineering order-path tests do not impose a mandatory extended paper-trading period on every strategy.

### Phase 5: Controlled production readiness and refinement

Complete verified configuration, UI polish, performance profiling, Windows startup/restart procedure, operational documentation, and rollback behavior. Production activation is an explicit user action outside this development request.

**Deliver:** Versioned release, test evidence, operator runbook, known limitations, dependency/license inventory, and a completed readiness record. Never run a live trade merely to demonstrate the interface.

### Deferred enhancements

Advanced order-flow tools, options chains, mobile trading, multi-broker support, remote high-availability infrastructure, and elaborate indicator libraries are deferred. They cannot displace the required core workspaces, evidence, capital controls or protection.

---

## 22. Acceptance test matrix

Each test must be reproducible with a fixture or controlled adapter. Mark unavailable real-world verification honestly; a mocked broker result is not proof of broker behavior.

| ID | Scenario | Required outcome |
|---|---|---|
| T01 | Existing feature migration | Every inventoried function has a retained destination or explicit approved deferral; no silent deletion. |
| T02 | Mixed-DPI movement | Windows/charts remain sharp and correctly sized on both supplied display configurations. |
| T03 | Lost monitor | Detached windows and confirmations restore on a visible display. |
| T04 | Demo isolation | DEMO commands cannot reach a live broker endpoint. |
| T05 | Environment switch | Viewing PAPER/LIVE does not silently change pending command target. |
| T06 | Empty/stale snapshot | Unknown positions never render as confirmed flat or zero equity. |
| T07 | Incomplete five-year history | Candidate shows validation incomplete; live approval eligibility is blocked. |
| T08 | Wrong data granularity | Intrabar-sensitive strategy fails validation with insufficient evidence/resolution. |
| T09 | Strategy edit after review | Stale approval is rejected; earlier evidence remains attached to the old version. |
| T10 | Material logic change | New live candidate and validation required; no silent hot replacement. |
| T11 | In-range tuning | Allowed change is logged, validated, and tied to the approved envelope. |
| T12 | Out-of-range tuning | Backend rejects it irrespective of AI confidence or UI state. |
| T13 | No paper-trading trial | Fully validated candidate can be reviewed; mandatory engineering tests remain distinct. |
| T14 | Approval during Friday | Version can become approved but cannot create new exposure. |
| T15 | Friday entry order | AI, manual and scheduled entry paths are all rejected. |
| T16 | Friday addition/reversal/roll | Risk-increasing component blocked; valid reduction remains possible. |
| T17 | Entry fill at lockout race | Residual exposure is detected, protected/contained, and reconciled; no false flat state. |
| T18 | Holiday/early weekly close | Flatten deadline uses actual contract calendar, not ordinary Friday close. |
| T19 | Daylight-saving transition | America/Denver and exchange-time rules remain correct without fixed offsets. |
| T20 | Unconfirmed Sunday restart | No automatic Sunday new exposure. |
| T21 | Partial weekend exit | Remaining quantity stays visible; escalation continues; shutdown incomplete. |
| T22 | Market halt at deadline | Failed-to-flatten incident and retained appropriate protection; no claimed guarantee. |
| T23 | Claude outage | New entries pause by default; independent protection is not cancelled. |
| T24 | Broker disconnect | Protection status becomes unverified with last confirmation; no blind order resend. |
| T25 | Trailing order rejected | Unprotected quantity visible; critical incident and configured repair/exit path. |
| T26 | Partial fill protection | Protected quantity tracks actual fills; no over-protection reversal. |
| T27 | Sibling orders after close | No remaining executable order can reopen unintended exposure. |
| T28 | Manual close | Scoped strategy/instrument pause persists until explicit valid resume. |
| T29 | External/manual broker fill | Actual position and allocation ledger reconcile; unknown ownership is not hidden. |
| T30 | Duplicate/out-of-order callback | Exactly one economic fill recorded; state converges through reconciliation. |
| T31 | Two UI windows submit | One idempotent command; no duplicate broker order or deployment. |
| T32 | Restart with open orders | Positions, fills and protection reconcile before new entries. |
| T33 | Stop-engine action | Does not falsely report account flattened; remaining exposure is explicit. |
| T34 | Pool loss and growth | Losses impair the usable pool; explicit growth follows the approved rule without reserve replenishment or day/week resets. |
| T35 | Concurrent proposed entries | Atomic reservations enforce the 5% combined ceiling, half-pool per-strategy ceiling, and available impaired capacity across all instances. |
| T36 | Contract too large for pool | No eligible size; no fallback into reserve or oversized fractional contract. |
| T37 | Profitable-capital-rotation gate | Conservative net-profit estimate includes actual/estimated costs without spread double-counting. |
| T38 | Protective exit at a loss | Allowed regardless of discretionary early-profit gate. |
| T39 | Uncalibrated AI confidence | No fabricated probability; evidence limitations are shown. |
| T40 | Local-only source | No text, derived snippets, embeddings or logs leak through cloud-tool paths. |
| T41 | Prompt injection in research | Cannot change permissions, reveal secrets or authorize an order. |
| T42 | Email delivery fails | Incident remains active; delivery failure visible; risk actions do not wait for email. |
| T43 | Heavy backtest load | Execution/risk service stays responsive within measured targets. |
| T44 | Accessible navigation | Core review, pause, position inspection and authoring tasks work without a mouse. |
| T45 | Confirmation row reorder | Action targets the reviewed stable ID, never the newly occupying row. |
| T46 | Missing live settings | Prototype/read-only functions work; affected live activation remains blocked. |
| T47 | No model access to production internals | Runtime tool tests cannot edit risk limits, approval records or live artifacts. |
| T48 | Actual broker capability | Contract-specific stop hosting/session/TIF/route verified; unsupported combinations stay ineligible. |

---

## 23. Definition of done

The user can monitor production, inspect an instrument and its protection, design a strategy across supported editor views, run and investigate a reproducible five-year validation, approve an immutable deployment package, and understand why any trade is permitted or blocked.

All required workspaces and supporting states exist. The application is usable across the actual monitor arrangement. All actual data identify their environment and freshness. Production order flow cannot bypass schedule, capital, approval or protection constraints. Critical incidents and manual interventions are auditable.

The repository includes architecture and migration notes, token definitions, typed data contracts, scenario fixtures, automated tests, broker capability evidence, setup/readiness instructions, recovery procedures and a reversible deployment path. Actual limitations and unverified vendor behavior are disclosed.

A screenshot of a dark dashboard is not completion. A simulated successful order is not proof of broker execution. A completed interface is not permission to enable live trading.

---

## 24. Reference notes

External references establish vendor behavior and technical constraints. Product decisions in this document are design requirements, not statements attributed to these sources. Documentation was checked on October 14, 2026; verify compatibility with the installed versions during implementation.

**S01. Microsoft, High DPI Desktop Application Development on Windows.** Mixed-DPI and per-monitor scaling guidance.  
https://learn.microsoft.com/en-us/windows/win32/hidpi/high-dpi-desktop-application-development-on-windows

**S02. W3C, Web Content Accessibility Guidelines 2.2; contrast and target-size guidance.**  
https://www.w3.org/TR/WCAG22/  
https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html  
https://www.w3.org/WAI/WCAG21/Understanding/non-text-contrast.html

**S03. Interactive Brokers, Historical Data Limitations.** Official legacy API reference documents expired-futures and other historical-data limitations. New documentation may use different paths; recheck at integration time.  
https://interactivebrokers.github.io/tws-api/historical_limitations.html

**S04. CFTC, Basics of Futures Trading.** Margin/leverage and loss risk; no software allocation label guarantees segregation or a maximum loss.  
https://www.cftc.gov/LearnAndProtect/AdvisoriesAndArticles/FuturesMarketBasics/index.htm

**S05. CME Group, Trading Hours and Holiday Schedules.** Product- and date-specific session information.  
https://www.cmegroup.com/trading-hours.html

**S06. Interactive Brokers, Order Types and Algos.** Broker-simulated order types and product-specific support.  
https://www.interactivebrokers.com/en/trading/ordertypes.php

**S07. Interactive Brokers, Trailing Stop Order and Trailing Stop Limit documentation.** Trigger/fill distinctions.  
https://www.interactivebrokers.com/campus/glossary-terms/trailing-stop-order/  
https://www.interactivebrokers.com/docs/general/order-types/trailing-stop-limit

**S08. Interactive Brokers, TWS API Introduction.** TWS/IB Gateway socket-based integration.  
https://www.interactivebrokers.com/docs/tws-api/doc/introduction

**S09. Anthropic, Run Claude Code Programmatically; Agent SDK Overview.** Supported structured programmatic operation.  
https://code.claude.com/docs/en/headless  
https://code.claude.com/docs/en/agent-sdk/overview

**S10. Interactive Brokers, Order Status Introduction.** Broker status fields and duplicate callbacks.  
https://www.interactivebrokers.com/docs/tws-api/doc/order-management/order-status/introduction

**S11. Anthropic, Claude Code Data Usage and Security.** Network requests, data handling and permission boundaries.  
https://code.claude.com/docs/en/data-usage  
https://code.claude.com/docs/en/security
