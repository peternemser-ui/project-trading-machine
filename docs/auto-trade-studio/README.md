# AUTO TRADE STUDIO / Claude Code build package

A chart-first, music-workstation-inspired upgrade to the existing AUTO TRADE specification.

## Use it

Extract this package into your repository at `docs/auto-trade-studio/`. Open `AUTO_TRADE_STUDIO_PREVIEW.html` locally in Edge or Chrome to inspect the visual direction. Then copy the contents of `PASTE_INTO_CLAUDE_CODE.txt` into Claude Code running in your existing repository.

The instruction is to audit, preserve, and implement incrementally. It is not permission to place trades, change real accounts, purchase data, or send private material to cloud AI.

## Files

| File | Purpose |
|---|---|
| `BUILD_INSTRUCTIONS.html` | Browser-readable version of the complete build instructions. |
| `CLAUDE_CODE_BUILD_INSTRUCTIONS.md` | Detailed layouts, interaction rules, chart/indicator contracts, research templates, architecture, and priorities. |
| `PASTE_INTO_CLAUDE_CODE.txt` | Initial handoff prompt pointing Claude at the package. |
| `AUTO_TRADE_STUDIO_PREVIEW.html` | Self-contained, offline, synthetic UI preview. No external libraries, broker connection, or order submission. |
| `UI_TOKENS.css` | Proposed color, typography, spacing, density, focus, and motion tokens. |
| `CONTRACTS.ts` | Reference TypeScript models for scope, chart selection, indicators, approvals, staged commands, and events. Not a running backend. |
| `ACCEPTANCE_TESTS.md` | Additional DAW-workflow/chart/safety tests alongside the baseline suite. |
| `SOURCES.md` | Official design/implementation references and limits of what was performed. |
| `reference/AUTO_TRADE_SPEC_v1.md` | Exact preserved original specification, including capital rules and open settings. |
| `qa/` | Preview checks and screenshots, not production certification. |
| `manifest.json` | File hashes and package identity. |

## Preview scope

The preview demonstrates navigation among four workspaces; chart-style/overlay selection; synthetic instrument/strategy selection; chart inspection; a replay cursor; layout changes; a node inspector; a draft-only allocation mixer; and failure-state examples. All prices, markers, states, and research charts are illustrative. It does not compute or validate strategy performance. The production builder must implement the full charting, graph compilation, backtesting, docking, accessibility, and broker workflows in the instructions.

## Preserved safety boundaries

The original confirmed rules remain in force. Live operation is locked until actual setup, approval, account identity, strategy validation, capital accounting, schedules, and instrument-specific protection capability are resolved. The new visual concepts must not mutate those rules.
