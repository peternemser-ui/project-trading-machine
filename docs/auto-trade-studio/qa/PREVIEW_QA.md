# Preview quality checks

Checked October 16, 2026. Scope: the offline HTML UI concept and the standalone reference TypeScript types only. No production trading software, strategy results, broker order behavior, or real Windows multi-monitor setup is certified by these checks.

## Browser checks

The checks ran in headless Chromium through Playwright. The file was loaded as in-memory HTML because this environment blocks direct `file:` navigation. The delivered preview has no external dependencies and is intended to be opened as a local HTML file in the user's browser. No external network requests were observed during the checked interactions.

**23 of 23 preview checks passed.**

- PASS: operations: render.
- PASS: desk: render.
- PASS: studio: render.
- PASS: lab: render.
- PASS: Candle/line toggle.
- PASS: Overlay toggle.
- PASS: Instrument selection.
- PASS: Replay seek.
- PASS: Replay step.
- PASS: Replay play/pause.
- PASS: Over-cap draft visible.
- PASS: Draft-only allocation preview.
- PASS: Broker failure message.
- PASS: Protection failure message.
- PASS: Node inspector.
- PASS: Visual/rules view.
- PASS: Heatmap drilldown.
- PASS: Chart data table.
- PASS: Viewport 1440×900 DPR1.
- PASS: Viewport 2560×1440 DPR1.5.
- PASS: Viewport 2560×1600 DPR1.
- PASS: No JavaScript page errors.
- PASS: No external network requests.

## Type checks

`tsc --noEmit --strict --target ES2020 CONTRACTS.ts` completed without errors. These are reference types, not runtime authorization or arithmetic implementations.

## Visual review

Screenshots were rendered for Command Center, Trading Desk, Strategy Studio, Strategy Lab, and a draft over-capacity mixer. The Command Center, Strategy Studio and Strategy Lab were visually inspected. Emulated viewport checks include 1440×900 at DPR1, 2560×1440 at DPR1.5, and 2560×1600 at DPR1. Actual Windows per-monitor transitions, native packaging, comprehensive accessibility, full chart interactions, performance under market-data load, and production integration remain implementation acceptance work.

## Known prototype limits

Prices and indicator examples derive from deterministic synthetic OHLCV. Trade/protection intervals are illustrative, not backtest or broker events. Lab curves and the heatmap are synthetic display examples, not strategy-performance measurements. Graph connections are a visual reference; no compiler or drag-to-connect logic runs. Replay steps through a fixture only. Allocation sliders only stage a local draft. The preview does not implement full docking or persisted external windows. Full requirements are in the build instructions.

The 68 additional software acceptance scenarios and the original 48 scenarios are specifications for the builder. They were not all executed here.
