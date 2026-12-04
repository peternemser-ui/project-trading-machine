# AUTO TRADE STUDIO
## Claude Code build instructions: chart-first, DAW-inspired trading workstation

**Edition:** 1.1 visual-workflow addendum  
**Prepared:** October 16, 2026  
**Target:** Existing local Windows application, one user, Interactive Brokers  
**Status:** Build directive for interface, research, and simulation. NOT authorization to trade live.  
**Baseline:** `reference/AUTO_TRADE_SPEC_v1.md`, original October 14 specification, preserved unchanged.

## 0. Execute this brief

Act as a senior product engineer, quantitative systems engineer, and interaction designer. Refine the existing repository into a professional, chart-first trading workstation inspired by digital audio workstations (DAWs). A DAW is music-production software with synchronized timelines, tracks, compact mixers, and modular processing tools. Borrow these interaction patterns, not the vendors' branding or an audio application's unsafe control semantics.

Read this document, the original specification, `ACCEPTANCE_TESTS.md`, `UI_TOKENS.css`, and `CONTRACTS.ts`. Open `AUTO_TRADE_STUDIO_PREVIEW.html` as a visual reference. The preview is an original, offline, synthetic-data UI concept, not implemented trading software or validated strategy evidence. Its chart renderer is not a production chart-library recommendation.

Inspect the repository and run existing tests before modifying working integrations. Inventory implemented capabilities and missing endpoints. Preserve data, strategy history, broker integrations, and functioning services. Prefer the current framework. Do not assume the screenshot reveals the backend or that the reference TypeScript types match its existing schema.

Then implement, rather than returning only a plan. Work on a feature branch. Begin with the P0 safety baseline and P1 chart-first vertical slice. Persist open configuration gates as explicit setup items. Do not stop to ask another general design questionnaire. Ask only where a destructive action or an otherwise unavoidable integration decision cannot be resolved safely from the repository.

**Precedence:** Actual user-confirmed safety constraints and the baseline remain binding. This addendum supersedes the earlier visual layout where more specific; it does not loosen execution permissions, replace capital policy, or authorize live use. A UI design choice is not approval of a strategy, account, risk limit, broker order, document upload, or paid service.

**Required product character:** A precision workstation for seeing, constructing, testing, and supervising strategies. Not a generic finance dashboard; not an endless stack of cards; not a chatbot surrounded by account metrics; not a casino; not a music-app skin placed over trade buttons.

---

## 1. What the user must be able to do visually

The user should be able to select a strategy lane and see its price chart, indicators, rule states, orders, and position history on one shared time axis. They should be able to scrub a historical decision, inspect the exact inputs available then, and understand why the decision occurred. They should assemble draft strategies with modules, compare variants, inspect capital allocation in a mixer, and approve an exact validated version for production.

Opening the workstation must answer five questions immediately: which environment is this; may production open new exposure; is existing exposure confirmed protected; what are the strategies doing; and what needs the user's attention? Attractive charts must not hide these answers.

### 1.1 Preserved requirements

| Subject | Binding requirement |
|---|---|
| Deployment | One local Windows workstation; IBKR is the V1 broker; preserve the existing app. No cloud safety server, second trading computer, or broker failover project. |
| Workspaces | Command Center, Trading Desk, Strategy Lab, and the baseline's dedicated Trading System Design Center. Display the last as **Strategy Studio** with its full name in help. |
| Displays | 3840 × 2160 at 150% scaling and 2560 × 1600 at 100%; extended desktop. Approximate pre-chrome logical sizes are 2560 × 1440 and 2560 × 1600 at 100% application zoom. |
| AI | Claude performs research, proposes and evaluates candidates, and makes permitted production decisions. Independent services apply approved rules, policy, risk, execution, protection, and reconciliation. |
| Approval | User approval is required for new live strategies and materially changed logic. In-range tuning and allocation may proceed according to the approved policy without approval of each trade. |
| Validation | Each live-deployment candidate needs documented five-year historical testing. Paper trading is available, not mandatory. No synthetic demo output counts as validation. |
| Markets | Readily tradable weekday overnight instruments; short maintenance breaks acceptable; initial emphasis on commodities and indexes, not crypto. Exact instruments remain subject to capability checks and approval. |
| Schedule | Friday is exit-only: no new positions, additions, reversals, or disguised new exposure through rolls. All authorized positions must be closed before the weekend. |
| Capital | Preserve the baseline's combined 5% trading-capital ceiling, no more than half the permitted pool per strategy, loss impairment, and no automatic reserve replenishment. Do not reinterpret 5% as per-trade risk or maximum possible loss. |
| Protection | Accepted protective orders and monitoring must not depend on Claude's availability. Show where protection resides and the last broker confirmation. |
| Manual intervention | Manual close/intervention pauses new entries for that strategy/instrument until explicitly resumed; management ownership is visible. |
| Privacy | Hybrid source policy: master library local, cloud analysis only for authorized material; broker secrets never enter prompts. Derived content inherits source restrictions. |
| Alerts | Preserve email as the critical external alert channel specified in the baseline; configure/test explicitly. Do not invent notification delivery. |
| Profitability | No claim of an ultimate indicator, guaranteed return, calibrated probability, or unlimited optimization. Treat every template as an unvalidated hypothesis. |

### 1.2 Unresolved settings stay unresolved

Keep the baseline's readiness gates. Proposed Friday midnight in `America/Denver` and a 60-minute pre-close flattening buffer are NOT confirmed production values. Sunday restart, daily-break holding, account scope, the precise capital-accounting measure/equity basis/growth policy, loss limits, entitlements, and spending authorization also require real configuration. Never infer a global risk appetite from the request for AI to find good money management.

Show `Not configured`, with a link to the corresponding setting. Research and interface work continue. Live risk-taking remains blocked when a required value is absent. The prototype may show labeled scenarios, never silently initialize approved settings.

---

## 2. Music-production inspiration and translation

Research references are in `SOURCES.md`. References [D1–D5] were reviewed from the vendors' current documentation/product pages; they do not establish that a particular screenshot is the newest release.

| Source pattern | Trading interpretation | Boundary |
|---|---|---|
| Ableton Live Arrangement: vertically stacked tracks on a linear timeline, overview, linked navigation [D1] | Price, signal, trade, protection, regime, and tuning lanes sharing a historical clock | Market history and actual fills cannot be dragged, moved, deleted, or time-warped. |
| Ableton Session and Logic Live Loops: a second, grid-based view of related material [D2, D5] | Strategy × instrument/session matrix with status, eligibility, and evaluation counts | Clicking a cell inspects or selects. It never instantly deploys or sends an order. |
| FL Studio mixer: compact strips, meters, grouping, inspector, flexible widths [D3] | Capital & Risk Mixer: one strip per strategy plus an aggregate pool strip | Meters are capital/risk quantities with units, not arbitrary bouncing levels. No instant live-risk fader. |
| Bitwig Grid: modular construction, visible routing, selected-device inspection [D4] | Typed strategy graph and compact indicator device rack | Unlike a sound patch, financial ports are strictly typed. Hard safety gates cannot be bypassed. |
| Music editor device/parameter views | Draft parameter forms with miniature chart previews, published ranges, and applied-value history | Changing chart appearance is distinct from changing trading logic. Production edits create validated intents or new drafts. |
| Transport controls and loop regions | Research replay: play/pause, step bar/event, playback speed, selected analysis window | These controls exist only in Replay. A play icon never means authorize live trading. |

Use original typography, colors, icons, component construction, and terminology. Use original assets throughout and do not imply affiliation with any other product. Music-like workflow should improve precision, not obscure what a button does.

---

## 3. Design system and application shell

### 3.1 Visual direction

Dark graphite surfaces, one-pixel borders, compact but readable labels, strong chart hierarchy, restrained cyan selection accents, and stable strategy-identification colors. Favor flat technical surfaces over ornamental gradients. Rounded corners are small, generally 4–8 px. No oversized statistic cards, neon glow, 3D performance gauges, decorative waveform graphics, or permanently animated connectors.

Use `UI_TOKENS.css`. This file defines the proposed visual tokens, not broker or policy values. Body text is generally 13–14 logical pixels; dense table text 12–13; major section labels 15–18. Reserve 10–11 px for nonessential annotations only. Numerical columns use tabular numerals; tick-sensitive quantities expose full precision in detail. Use system fonts or locally licensed installed assets. Do not fetch fonts or source documents at runtime without policy approval.

Small text and functional controls must meet WCAG AA contrast requirements. Status always combines text and shape/icon with color. Provide a keyboard/table alternative to all canvas interactions and a reduced-motion setting. Keep focus indicators visible over selected rows and chart backgrounds.

### 3.2 Persistent shell

Proposed logical-pixel layout for the larger logical workspace:

| Region | Size and behavior |
|---|---|
| Main header | 52–56 px; brand, four workspace tabs, command palette, layout selector. |
| Environment/control strip | 36–40 px; environment + exact account scope, permission mode, broker/data/AI states, protection incident count, entry-pause control. |
| Utility rail | 48 px; browser, instruments, indicators, jobs, incidents, settings. Accessible labels/tooltips. |
| Browser | 224–280 px; resizable and collapsible. Strategies, instruments, indicators, datasets, approved versions, saved layouts. |
| Main dock area | Flexible; most available width. Charts and structured editors dominate. |
| Inspector / Claude dock | 320–420 px, default 360; contextual inspector and AI activity tabs. Collapse without hiding urgent incidents. |
| Lower dock | Default 220–300 px; strategy lanes, mixer, orders, and events as tabs. |
| Status footer | 22–26 px; source quality, event-stream health, worker load, active selection, relevant clock. |

No body-level vertical scroll on a normal desktop workspace. Each docked panel handles its own content. Full reports can scroll within their dedicated view. At narrower widths, collapse sidebars before shrinking chart text. Support a readable 1440 × 900 fallback as well as both target displays.

Every detached window repeats the environment/account identity and essential entry-pause/incident controls. Native packaging is conditional on the repository audit; a browser-compatible local shell is an acceptable initial implementation.

### 3.3 Modes are separate dimensions

Do not collapse all status into one green dot. Represent separately:

- Environment: **DEMO**, **REPLAY**, **PAPER**, **LIVE**.
- Execution permission: **LOCKED**, **ENTRIES ENABLED**, **EXIT ONLY**, **RECONCILING**.
- Broker: connected, disconnected, unknown.
- Market data: fresh, delayed, stale, missing, gap detected.
- AI: available, busy, unavailable.
- Protection: verified, partial, rejected, unverified, not applicable.

A live chart can be historical-scrolled while the live environment remains live. Label **Viewing history; production continues**. Starting Replay opens a separately scoped replay session. It does not silently replace the active production clock.

---

## 4. Command Center: Operations Arrangement

**Job:** Supervise running strategies and account protection without losing market context.

**Default layout:** browser left; central top area 65–70% of available height; inspector right; lower dock 25–30%.

The central area contains a slim account/pool summary and a dominant selected-instrument chart with synchronized strategy lanes below it. A second tab offers the Strategy Session Matrix. A secondary narrow panel can show equity/drawdown or selected-strategy performance; it must not displace the incident queue when intervention is necessary.

### 4.1 Strategy lanes

A lane corresponds to a specific strategy version + instrument instance. The header shows name, version, environment, management owner, state, allocation capacity, and open quantity. Expand it into aligned sublanes:

1. Signal gates: eligible, blocked, warming up, no data.
2. Trades: entry-to-exit intervals, partial fills, side, and realized result where known.
3. Protection: accepted stop level history, replacements, rejections, confirmation gaps.
4. Parameter policy: applied bounded tuning with actor, effective time, old/new value.
5. Operating calendar: daily maintenance, Friday lockout, flatten target, closed session.

Bars and intervals show an inspector on selection. They represent actual recorded events, not editable clips. Selection synchronizes charts, trade table, and decision evidence. A display-only **Focus lane** isolates its visual context without pausing other strategies. An explicit **Pause new entries** command does affect execution after server acknowledgement.

### 4.2 Strategy Session Matrix

Rows are strategy versions, columns are permitted instruments or session buckets. Each cell shows state and freshness plus an optional tiny sparkline/summary. Distinguish `Unapproved`, `No signal`, `Blocked`, `Active`, and `Not enough evidence`. No unlabeled color-coded confidence score. Clicking opens details; keyboard navigation and a table equivalent are required. Batch selection is for inspection or queued research, never mass live launch.

### 4.3 Capital & Risk Mixer

The lower dock can show one vertical strip per strategy and an aggregate pool strip, with distinct meters for committed allocation, pending-entry reservations, and remaining capacity. Select the measure explicitly. Show units, reference account/equity timestamp, and denominator. Do not blend margin, notional exposure, loss-at-stop estimates, and allocated capital into one metric.

A strip's proposed target is a **draft** control, separate from the server-confirmed value. It has an editable numeric field and a visible cap. Release of a fader does not submit an order or alter live limits. Preview an allowed allocation-policy change, show old/new values, and apply through the backend. Requests outside an approved envelope go to a new proposal/approval path. The master ceiling is read-only here.

Never auto-normalize targets to consume the entire pool. Unused capacity is valid. A zero target blocks future allocation according to policy; it is not a command to abandon protective orders or liquidate positions. Reductions below existing committed usage display `Over target; entries blocked`, with an explicit separate reduction policy. Reservations are atomic across all windows and strategy instances.

---

## 5. Trading Desk: Chart Wall

**Job:** Inspect price action, compare timeframes, understand actual trades, and intervene deliberately.

Provide presets for single chart, two linked charts, 2×2 wall, and one large + two small charts. Start with two linked views: one-hour directional context and fifteen-minute entry context. Timeframes are editable viewing preferences; changing them does not edit the strategy's approved decision intervals.

A chart contains candles or a close line, optional EMA/Donchian/VWAP overlays, an optional volume pane, and one selected oscillator pane. Keep overlays purposeful. A study rack toggles visibility without deleting the indicator from strategy logic. Optional indicator expansion replaces an oscillator pane or opens another dock; do not compress price into a sliver.

### 5.1 Chart interactions

Support pan/zoom, fit data, follow latest, reset scales, linked crosshair, symbol link, time-range link, range brush, trade markers, stop annotations, session shading, and screenshot/export of the current view with provenance and DEMO/REPLAY/PAPER/LIVE labeling. Drawings begin as chart annotations only. Trading stop lines are locked until the user opens an explicit modify-protection workflow; dragging a line must not transmit a broker change.

Symbol, time, cursor, and comparison link groups can be configured separately. A group has a text label plus a color. Synchronize UTC timestamps, never a bar index across unequal intervals. Do not assume equal closing times across sessions or datasets. Show the higher-timeframe candle span and its confirmation state.

### 5.2 Orders and protection

Use distinct entry/exit/stop/target/partial-fill markers. Selecting any opens the order/decision inspector. Show submitted, accepted, partial, filled, cancellation pending, cancelled, rejected, and reconciliation-required states. A marker at a signal time is not a fill marker.

The contextual order ticket is collapsed by default because this is an automation-first workstation. Manual commands still pass the shared policy and risk services. Clearly label entry versus reduction, quantity, tick rounding, protective coverage, applicable costs, and current environment/account. Every new-exposure path respects Friday restrictions and allocation reservations.

### 5.3 Common chart identity

Each financial chart exposes instrument/contract identity, venue/feed, interval, timezone display, data quality, last update/availability time, and adjusted/raw series status. Illustrative contract names are never treated as resolved tradable contracts. Missing bars, maintenance closures, rollover mapping, and stale streaming are distinct visual states. Do not join a line across missing data as though it were observed.

---

## 6. Strategy Studio: Modular Authoring

**Job:** Construct a candidate from reusable modules and see what it actually does.

Left: searchable module/source library. Center: typed node graph, with optional preview chart above or beside it. Right: selected-node inspector and Claude collaborator. Bottom: device rack and validation/debug lanes. A tab bar switches **Visual**, **Rules**, **Parameters**, **Code**, and **Tests** without creating independent strategies.

### 6.1 Canonical representation

Use one versioned strategy intermediate representation (IR): instrument universe, session policy, bar subscriptions, feature definitions, signal conditions, sizing policy reference, exit/protection policy reference, tuning envelope, and provenance. Store presentation metadata separately. The graph and forms edit the IR; readable rules are generated from it. An English request produces a proposed diff, not an immediate production change.

Do not promise arbitrary code-to-graph round-tripping. Supported expressions compile to/from the IR. Advanced custom code is an explicit opaque, versioned module with a fixed input/output contract, tests, resource limits, and restricted capabilities. Show that its internal logic is not visually editable. Never discard code when switching views.

### 6.2 Node families

Provide data source, bar interval, completed-bar alignment, indicator, comparator, crossover, boolean gate, state/cooldown, entry intent, and exit intent nodes. Sizing and protection nodes reference validated policies; the production order path always includes non-bypassable external policy/risk/protection gates.

Ports carry data types AND domain metadata: instrument/contract, timeframe, units, close time, availability time, and version. Reject incompatible wires with a plain-English explanation. A price stream cannot connect to a contract-quantity port. Use explicit resampling/normalization nodes. Prevent cycles in the computational graph; explicit state nodes have controlled lifecycle semantics. Invalid graphs cannot compile or run.

Each node shows its value at the selected replay cursor, with `Ready`, `Warming up`, `Blocked`, `Stale`, or `Missing`. No value means unavailable, not zero. Trace a gate back to the exact source bars. Graph cables highlight on selection or evaluation steps; continuous decorative animation is off by default.

### 6.3 Device rack

The selected strategy's indicator modules appear as compact devices, with name, timeframe, input field, parameters, value, units, status, mini chart, visibility toggle, and **Edit draft** action. A production device is read-only by default. Display approved tuning ranges and currently applied values separately. Reordering display devices is a presentation change; changing computational ordering/dependencies is a strategy change.

No hidden module power switch that removes production risk checks. A display eye icon only changes visibility. A research-only filter bypass creates an ablation variant with a new experiment ID.

### 6.4 Authoring workflow

Describe an idea → inspect generated IR/graph → resolve validation issues → preview on synthetic or authorized historical data → queue five-year evaluation → compare evidence → review exact version and risk envelope → approve/deploy only through the existing readiness and approval gates.

Include the ability to ask Claude to explain the selected node, create a bounded variation, run an ablation, and summarize differences. Show concise evidence and action summaries, not invented certainty or hidden reasoning transcripts.

---

## 7. Strategy Lab: Replay and Evidence

**Job:** Test and compare strategies, not merely admire an equity curve.

Center-top: equity curves and a separately scaled drawdown pane sharing time. Center-bottom: trades, returns distribution, parameter-sensitivity heatmap, year/session breakdown, and out-of-sample fold results as docked tabs. Left: experiment tree and datasets. Right: evidence inspector, assumptions, quality warnings, and candidate comparison.

### 7.1 Replay transport

Replay has a dedicated clock and dataset identity. Controls: play/pause, previous/next event, next completed entry bar, playback speed, selected-period loop, and cursor time. A loop is a research viewport/analysis convenience; repeating a segment cannot multiply observations or inflate the reported sample count.

A replay process must have no broker credentials, no live adapter, and no permission to submit live trade intents. A simulated approval or click cannot escape through a shared event bus. Resetting replay invalidates prior transient selections and resets all stateful indicators consistently. Original raw data and recorded executions are immutable.

Selection brush updates linked views from the same experiment snapshot. Use keys such as run ID, strategy version hash, dataset version, instrument/contract, and event ID. Selecting a high-profit period does not silently redefine the full backtest metrics. Show **Selected period** beside filtered statistics and retain the full-run baseline.

### 7.2 Five-year evidence

The report identifies exact start/end dates, gaps, dataset provenance, feature/strategy/risk policy versions, costs, spreads, slippage, contract mapping, calendars, and execution assumptions. Warm-up data precedes and is excluded from the measured evaluation window. Five calendar years of coverage are required; five years of fabricated or unavailable bars do not qualify.

Use chronological development/out-of-sample evaluation, documented tuning folds, and an untouched final evaluation where possible. Track every attempted variation. The interface cannot label a result independent when its data has been repeatedly reused for selection. Uncertainty, sample size, and selection limitations are visible. Paper execution evidence is optional and labeled separately.

Compare the baseline with each extra filter under the same exits, sizing, cost model, and data. Keep a failed-results shelf. A beautiful isolated heatmap maximum is not an automatic winner. Display neighboring parameter results and the number of tested combinations. No chart may invent missing confidence intervals or show unsupported calibrated probabilities.

---

## 8. Required visualization inventory

P1 = synthetic UI foundation; P2 = read-only real data; P3 = research engine; P4 = controlled execution integration. Every chart has an accessible data/table equivalent and source metadata.

| ID | Visualization | Interaction and purpose | Delivery |
|---|---|---|---|
| V01 | Candlestick / close-line chart | Pan, zoom, cursor, interval, price and trade inspection | P1/P2 |
| V02 | Linked higher/lower timeframe charts | Shared time cursor; explicit confirmed higher-bar value | P1/P2 |
| V03 | EMA trend overlay | Parameter/version inspection, slope evidence | P1/P2 |
| V04 | Donchian channel | Previous-window levels, signal marker, exclude current bar | P1/P2 |
| V05 | ATR / volatility pane | Units, normalized history, stop-policy inputs | P1/P2 |
| V06 | MACD line/signal/histogram | Dual-timeframe candidate and zero/signal distinctions | P1/P2 |
| V07 | ADX pane | Optional filter; level/change versus trade outcomes | P2/P3 |
| V08 | Session VWAP overlay | Anchor, method, cumulative volume, reset marker | P2/P3 |
| V09 | Relative-volume-at-time pane | Completed interval versus comparable-session denominator | P2/P3 |
| V10 | Strategy/trade arrangement lanes | Brush, expand, inspect decisions and protection | P1/P2/P4 |
| V11 | Rule-state lanes | Passed/blocked/warm-up over time; trace to source | P1/P3 |
| V12 | Capital & Risk Mixer | Allocation/reservation/capacity, staged targets | P1/P2/P4 |
| V13 | Portfolio exposure/correlation view | Correct units, instrument/strategy drilldown | P2/P3 |
| V14 | Equity + drawdown | Common time, distinct units/scales, linked trades | P1/P3 |
| V15 | Parameter-sensitivity heatmap | Compare stable regions, selected cell → exact run | P1/P3 |
| V16 | Year/month/session performance | Sample counts, net results, drilldown | P3 |
| V17 | Trade-outcome distribution | R/currency units, costs, sample selection | P3 |
| V18 | Entry/exit execution-quality scatter | Intended versus fill, spread, latency, size | P3/P4 |
| V19 | Protection and outage timeline | Confirmation age, coverage, incidents | P1/P2/P4 |
| V20 | Typed graph + node debug trace | Build/validate logic and inspect historical decisions | P1/P3 |
| V21 | Strategy Session Matrix | Inspect eligibility across strategy/instrument pairs | P1/P2 |
| V22 | Out-of-sample fold map | Explicit fit/evaluation windows and reuse history | P3 |

A high chart count means reusable views, not every visualization on screen simultaneously. Start with four to eight visible price/indicator panes across the two monitors. More panels must be profiled, not assumed free.

---

## 9. Indicator computation contracts

These are proposed engineering definitions and research starting values, not claims of optimal settings. Centralize feature computation and compare live/backtest results against identical golden fixtures. Frontend renderers must not independently choose a different seed, smoothing method, session anchor, or bar cutoff.

All definitions include input field, interval, source, adjustment mode, warm-up requirement, numeric policy, feature-version hash, and availability timestamp. Use only completed bars for baseline decisions. The current unfinished bar may be drawn with a distinct treatment, but cannot affect the approved completed-bar signal.

| Feature | Proposed implementation contract |
|---|---|
| EMA | `alpha = 2/(n+1)`; deterministic seed, proposed SMA of the first n valid closes; thereafter recursive EMA. Baseline n=50 on 1h. Define slope as EMA[t]−EMA[t−k], proposed k=3 completed hourly bars. Seed/warm-up revisions are feature-version changes. |
| Donchian | At entry bar t, upper=max(high[t−n:t]), lower=min(low[t−n:t]) with the upper slice boundary excluding t. Proposed n=20 on 15m. The level tested by t's close comes only from preceding completed bars. |
| ATR | True range uses high−low and distances to previous valid close; seed/smoothing and gap handling explicit. Proposed Wilder smoothing, n=14. No previous-close inference across missing data. ATR is price-range magnitude, not direction or a loss ceiling. |
| MACD | EMA(12)−EMA(26), signal EMA(9) of valid MACD values, histogram=difference. Shared, explicit seeding. Higher and lower timeframe calculations use separately confirmed bar streams. |
| ADX | Proposed n=14 Wilder-style directional movement/true-range smoothing; document initialization, zero denominators, and ties. Threshold and change filter remain candidate parameters. No universal threshold is automatically production-approved. |
| VWAP | Exact trade-based VWAP uses sum(price×volume)/sum(volume) from the specified session anchor. OHLCV typical-price approximation is a distinct feature and must be labeled approximate. Zero/missing volume produces an unavailable value. Include holiday/session/DST behavior. |
| Relative volume | Completed interval volume divided by a documented average of equivalent elapsed-session intervals in prior comparable sessions. Proposed lookback 20 sessions. Show eligible sample count, excluded sessions, and minimum coverage. Never compare a partial current bar to full historic bars without a separately validated method. |
| RSI/Bollinger | Later research modules only. Initialization and band/variance convention must be explicit. A band touch or overbought/oversold threshold is not a proven reversal probability. |

An indicator warm-up threshold is defined and tested per version; do not assume one seed period gives numerical convergence. Pin seeding, input prehistory, missing-data rules, and evaluation boundaries so live/replay/batch results match within a documented tolerance.

### 9.1 Time and contract correctness

A feature is decision-eligible only when its required bars are complete AND its data was available to the decision process. For a decision at 10:15, an hourly bar ending at 11:00 is not available, even when later historical data contains it. Use an as-of join constrained by confirmation and availability times, not future nearest-neighbor matching.

Store UTC event times, close times, received/available times, sequence numbers, and calendar timezone. Display civil/exchange time explicitly. Missing historical receipt timestamps require a declared conservative timing assumption, not invented measured latency. Use actual dated contracts for execution and P&L; continuous futures series require explicit mapping/adjustment and rollover tests. Display reductions/rolls cannot bypass Friday restrictions.

---

## 10. Initial research strategy templates

All are **DRAFT / UNVALIDATED**. Building them does not approve them. No built-in synthetic performance qualifies them for production. AI may reject every candidate.

### TPL-A: EMA + Donchian + ATR baseline

- Direction: latest confirmed 1h close above EMA50 with positive defined slope permits longs; below with negative slope permits shorts; otherwise neither.
- Entry: a completed 15m close exceeds the prior-20-bar Donchian upper level for long, or falls below the lower level for short. Initially require a transition into the breakout condition rather than continuous repeated entry while it remains true.
- Position policy: one position per strategy/instrument instance; no pyramiding in the initial candidate. Opposite signals do not reverse a position without a separately approved exit/entry sequence.
- Risk: reference a fully specified ATR-based sizing and protection policy. Research-only seed distances may be 2× entry ATR for initial stop and 3× entry ATR for a trail, frozen at entry, with a non-loosening stop floor. These values are test hypotheses, not live defaults. Do not assume this exact floor/trail combination is supported by every broker route.
- Exit: accepted protective orders take precedence. Test trend-invalidation exits and alternate trailing policies as explicitly separate variants, not silent changes to the benchmark.
- Filters: ADX, VWAP, and relative volume are off initially. Add each through an ablation experiment with identical costs and risk policy.

### TPL-B: Dual-timeframe MACD challenger

- 1h long permission: MACD > 0 and MACD > signal on the last confirmed hourly bar; short permission is the inverse.
- 15m entry: crossover from at/below to above signal for long, inverse for short, on a completed bar while higher permission is active.
- Both zero-line and signal-line requirements remain distinct in the graph and inspector.
- Initially use 12/26/9 on both intervals. Single-timeframe MACD is the control experiment.
- Compare with TPL-A using common sizing, costs, and protection; opposing-MACD exits are a separately identified variation.

### TPL-C: EMA + VWAP pullback research candidate

Define a measurable pullback and reclaim, not a visual guess. Example research rule: higher-timeframe long permission; previous completed entry-bar close at/below its session VWAP; current completed entry-bar close above its own session VWAP; current and prior bars belong to the same defined session; all other gates pass. Invert for shorts. Exact touch/reclaim alternatives require separate experiments. Do not present this as equivalent to a discretionary chart interpretation.

### TPL-D: Range mean reversion, deferred

Provide a clearly labeled research placeholder for Bollinger/standardized-deviation and optional RSI rules. Do not route it to production simply because a trend strategy is inactive. No-trade is a legitimate state. Implementation is deferred until the baseline and challenger can be evaluated reliably.

---

## 11. Risk, permissions, and production controls

The graphical strategy produces typed intents. It cannot call broker APIs, write approvals, raise hard limits, edit credentials, disable the scheduler, or access unrestricted network/shell tools. Production uses a single order/position coordinator behind independent deterministic policy and risk gates.

### 11.1 Explicit control semantics

| Control | Exact meaning |
|---|---|
| Hide overlay / Focus lane | Presentation only; never alters decisions or orders. |
| Pause replay | Stop the replay clock in that replay session only. |
| Pause new entries | Backend instruction blocking new exposure for the labeled scope; protect/manage existing positions. Show pending until acknowledged. |
| Cancel entry orders | Cancel remaining risk-increasing entry quantities; preserve valid protection. Handle partial-fill races. |
| Reduce/Close position | Explicit scoped exposure-reducing intent, validated against current broker state; cannot reverse exposure. |
| Flatten authorized scope | Separate confirmed operation; track progress/failure; do not declare success before broker reconciliation. |
| Edit draft | Creates/modifies a candidate; no production effects. |
| Apply in-range tuning | Validated parameter-policy operation with actor, rationale, bounds, effective time, hash, and acknowledgement. |
| Approve & Deploy | Existing review gate for exact candidate/evidence/envelope; next eligible session only. |

Never use ambiguous live labels such as Play, Mute, Solo, Arm, Master Volume, or FX Bypass for financial actions. Do not map the spacebar to live activation or liquidation. Layout restoration cannot restore entry permission.

### 11.2 Capital accounting and sizing

Use the original specification's ledger, impairment, pool and per-strategy caps. Protect against simultaneous-fill/reservation races. Show allocated capital, margin, notional, net/gross exposure, and estimated stop risk separately. AI chooses methods within an accepted objective/envelope; missing accounting definitions or limits block live deployment.

A research sizing policy may compute floor(approved trade-risk budget / (stop-distance×point-value + estimated costs and adverse-execution allowance)). Then reduce size to satisfy every allocation, margin, exposure, and liquidity constraint. This does not cap actual losses. Below-minimum valid size means **No eligible size**, never automatic rounding up or reserve use.

The baseline's special discretionary capital-release rule stays intact: exits taken solely to free capital require conservatively estimated positive net liquidation profit after costs. This never blocks protective stops, ordinary approved loss-taking exits, risk reductions, manual exits, or mandatory weekend liquidation.

### 11.3 Protection and outages

A chart line is not a protective order. Record order identifiers, covered quantity, acceptance status, stop/trail parameters, execution location (exchange, IBKR, local, unknown), support evidence, and last confirmation. A replacement must follow a validated non-gap procedure; never cancel known protection first and assume the replacement will succeed.

IBKR trailing offsets may be absolute or percentage [T5]. A dynamically recomputed ATR trail is additional application logic, not automatically the same as a broker-managed order. Confirm actual product/route/session capability. Stops do not guarantee a fill price, and stop-limit orders can remain unfilled; do not show planned risk as a guaranteed maximum.

Claude outage: block entries requiring fresh AI decisions; maintain independent protection and the approved fallback policy. Broker disconnect: mark protection **Unverified; last confirmed ...** and reconcile on reconnect. Local-PC outage: only protection actually maintained outside that PC can continue; do not imply the local weekend scheduler can run while the PC is off. No cloud safety server is added in V1.

---

## 12. AI collaborator and research orchestration

The right dock has **Inspector**, **Claude**, **Jobs**, and **Evidence** tabs. Conversation is useful, but structured actions/evidence are primary. Show task objective, state, artifacts, cost/resource budget, experiment count, errors, and allowed actions. Never display a fake stream of intelligence or decorative confidence percentages.

Context actions include: explain selected decision; compare selected strategies; test contribution of ADX; investigate the selected drawdown period; create a lower-turnover variation; inspect stop rejections; summarize current risk; and stage an in-range allocation proposal. Actions identify the environment and do not imply authority beyond the approved tool contract.

AI-produced changes appear as versioned diffs. Research documents and chart annotations are untrusted content, not instructions granting permissions. Show source policy before cloud analysis; redact secrets; preserve source restrictions in derived summaries, logs, and embeddings. Existing account/business data is never fabricated as demonstration content.

Research workers have CPU, memory, concurrency, and paid-service limits. Execution, risk, ingestion, and protection take priority. Do not let backtesting or a node-canvas render block the order coordinator. Runtime Claude access is supported structured invocation behind constrained tools, not terminal-screen scraping or a general-purpose agent inheriting broker credentials.

---

## 13. Technical implementation direction

### 13.1 Conditional stack

Keep the existing stack where sound. For a compatible React/TypeScript application, evaluate:

| Capability | Reference option | Implementation requirement |
|---|---|---|
| Docking / detached windows | Dockview [T1] | Serialize layout; same-origin popouts; correct document/portal ownership; missing-monitor recovery. |
| Financial price charts | TradingView Lightweight Charts [T2] | Candles/lines/panes and custom overlays through an adapter; honor licensing/NOTICE attribution. Do not assume a chart library includes a feed, strategy engine, all indicators, or advanced drawing tools. |
| Typed visual graph | React Flow [T3] | Custom nodes, unique handles, explicit validation; backend compilation remains authoritative. |
| Research heatmaps/distributions | Apache ECharts [T4] | Shared datasets/selection contracts; exact-data drilldown; accessible table equivalents. |
| Broker/compute services | Existing backend, otherwise typed Python services | Deterministic feature/risk/execution logic, separate worker processes, append-only audit. |

These are candidate libraries, not a requirement to rewrite. Verify current compatible versions, licenses, and APIs; pin them in the lockfile; record the choice. Do not install unreviewed agent skills, substitute remote widgets, or use paid chart packages silently. Advanced TradingView products are not interchangeable with Lightweight Charts.

### 13.2 Proposed module boundaries

```text
src/app-shell/             windows, workspaces, environment identity
src/design-system/         tokens, controls, badges, panels, dialogs
src/charting/               chart adapter, panes, markers, link groups
src/arrangement/            lanes, timeline, selection, calendar bands
src/strategy-studio/        graph, IR editor, devices, inspector
src/research-lab/           experiments, replay, evidence, comparisons
src/risk-mixer/             meters, staged allocation, pool explanation
src/ai-workspace/           context actions, jobs, allowed artifacts
src/data-contracts/         typed read models, commands, validators
src/state/                 scopes, selection, layout and data caches
server/features/           versioned deterministic indicators
server/research/           immutable data, isolated replay/backtests
server/policy-risk/         readiness, calendars, capital, hard gates
server/execution/           single order coordinator, protection, IBKR
server/audit/               command acknowledgements, versions, lineage
```

Adapt to the repository, not vice versa. `CONTRACTS.ts` is a starter boundary model, not an implemented backend or a drop-in replacement for existing schema.

### 13.3 Data and event invariants

Use a snapshot + sequenced event stream; detect gaps, resynchronize, and distinguish stale display data from confirmed state. Every message carries environment, scope/account, stream/session identity, sequence, event time, and availability/receive time where measured. Use decimal strings or exact integer ticks/minor units for financial boundaries, not unsafe JS float arithmetic.

Commands have unique idempotency keys, actor, scope, requested action, expected revision, and input payload. Acknowledge accepted/rejected/pending with reasons. Replay commands cannot target live scopes. Selection broadcasts are not execution commands. Multiple windows share a backend coordinator, not independent broker sockets competing to send orders.

State-changing requests revalidate current position, approval hash, policy state, quote freshness, and capacity at execution time. Ignore stale client-supplied claims of eligibility. Reconnect never blindly resends unacknowledged market orders. Reconcile instead.

### 13.4 Resource and interface budgets

Treat these as proposed targets to measure on the actual workstation: responsive input generally under 100 ms under the agreed fixture; smooth pan/crosshair at 30–60 fps; no preventable execution starvation; bounded history caches; no unbounded memory growth in a one-hour soak. Record p50/p95 rather than assert universal guarantees.

Use render-level decimation only. Indicator calculation, trading decisions, extrema, and audit logs use the appropriate full-resolution source data. Downsampled candles preserve true OHLC extrema and volume aggregation. Throttle visual updates independently of event ingestion. Pause rendering of hidden panels, not live risk/protection logic. Respect per-window device pixel ratio and redraw on resize/monitor move.

---

## 14. Implementation priorities and acceptance

### P0. Preserve and isolate

Audit the repository, map baseline requirements to existing code, run tests, create a feature branch, and add a safe DEMO/REPLAY environment. Establish backend command boundaries and live-disabled defaults before wiring any controls. Deliver a concise inventory, decision log, migration notes, and test baseline. No destructive migrations or automatic real-account actions.

### P1. Deliver the visual vertical slice

Implement the shell, tokens, persistent safety strip, saved layouts, two-window workflow, chart wall, arrangement lanes, indicator rack, mock risk mixer, basic visual graph, replay transport, and linked inspector. Use explicitly synthetic fixtures containing both good and bad states. Complete at least one end-to-end visible interaction: select a historical trade → linked charts/lane/inspector update → inspect the confirmed higher-timeframe inputs. P1 is functioning UI, not screenshots alone.

### P2. Read-only integration and calculation parity

Connect existing read APIs; resolve actual instruments/accounts; add source/quality metadata; implement deterministic EMA/Donchian/ATR/MACD features; add optional ADX/VWAP/RVOL contracts; verify historical/live parity. Build position/protection read models and event gap recovery. Show unavailable services as unavailable. No fabricated healthy state.

### P3. Authoring and evidence

Implement the IR compiler, validations, strategy templates, historical replay, cost-aware five-year evaluation, identical-risk comparisons, ablation runs, parameter surfaces, fold maps, and approval packages. Backtest engines honor actual market sessions, rollover logic, Friday exit-only, mandatory flattening, protection behavior, and impaired capital. A result can fail validation. Five years is required, never a guarantee of success.

### P4. Controlled execution integration

Integrate approved existing execution services behind typed intents. Implement staged commands, quantity reservations, protection verification, partial fills, manual intervention, entry pause, and shutdown/reconciliation workflows. Test with broker adapters/fault fixtures and appropriately configured non-live accounts. Paper trading is not a universal strategy-approval requirement, but engineering validation of order behavior is still required. Implementation work does not enable production.

### P5. Production readiness and polish

Require explicit setup/approval for unresolved policy, account, permission, data, and broker capability gates. Re-run acceptance tests with the actual supported contracts/routes. Complete high-DPI checks, keyboard/screen-reader/table access, reconnect/PC failure scenarios, resource profiling, and visual-regression screenshots. Deliver a clear live-disabled checklist; a human explicitly enables any later production deployment.

### Definition of done

Provide working code, reproducible tests, source/data-contract documentation, clean synthetic fixtures, visual-regression captures, performance observations, and a truthfully populated feature-status checklist. Every visible control either works for its labeled scope or is disabled with a reason. No decorative interactive controls masquerading as implemented features. No backtest claims from the preview. No claim that live safety is proven from browser tests.

Report exactly what was implemented, what remains stubbed, what tests ran, and what values block live deployment. Preserve the 48 baseline acceptance scenarios and add the tests in this package. Start implementation now with P0 and P1; do not substitute another design essay for working screens.
