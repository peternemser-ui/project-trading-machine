# Research sources and attribution

Reviewed October 16, 2026. Official product/manual/API sources only. The design is original; no vendor assets are redistributed. Software versions/APIs/licenses must be rechecked at implementation time. Each note identifies a supported capability, not an endorsement of trading profitability.

## DAW design references

**[D1] Ableton Live 12 manual: Arrangement View.** Linear timeline, overview navigation, vertically arranged tracks, linked editing/navigation, and mixer access inform the arrangement view. Borrow navigation and hierarchy, not editing of recorded market facts.  
`https://www.ableton.com/en/manual/arrangement-view/`

**[D2] Ableton Live 12 manual: Session View.** Grid-based organization provides an alternate view to a fixed timeline. Our strategy matrix is for inspection/research, not immediate live launching.  
`https://www.ableton.com/en/manual/session-view/`

**[D3] Image-Line: FL Studio Mixer Functions; FL Studio 2026 product release.** Compact mixer strips, meters, flexible layout, grouped routing and contextual inspection inform the capital/risk view. Audio mute, solo, arming, and bypass behavior is intentionally not transferred to finance.  
`https://www.image-line.com/fl-studio-learning/fl-studio-online-manual/html/mixer.htm`  
`https://www.image-line.com/fl-studio/release/2026`

**[D4] Bitwig: The Grid.** Modular nodes, visible routing, and selected-module input/output inspection inform the Strategy Studio. Unlike Bitwig's permissive signal model, our trading graph enforces types, units, availability times, and external safety gates.  
`https://www.bitwig.com/the-grid/`

**[D5] Apple Logic Pro: Live Loops overview.** A grid view connected to track structure informs the strategy/session matrix and alternate layout. Logic Pro is a design reference, not a proposed Windows dependency.  
`https://support.apple.com/guide/logicpro/live-loops-overview-lgcpf46ffc88/mac`

## Implementation references

**[T1] Dockview documentation: introduction and popout windows.** Docking, tabbed groups, layout serialization, and same-origin popout lifecycle. Validate support in the actual desktop/browser host.  
`https://dockview.dev/docs/overview/introduction/`  
`https://dockview.dev/docs/core/groups/popoutGroups/`

**[T2] TradingView Lightweight Charts: getting started and panes.** Multiple chart instances, indicator panes, and required attribution. The library is a renderer, not a market-data subscription or trading engine.  
`https://tradingview.github.io/lightweight-charts/docs`  
`https://tradingview.github.io/lightweight-charts/tutorials/how_to/panes`  
`https://github.com/tradingview/lightweight-charts/blob/master/README.md`

**[T3] React Flow: custom nodes, handles, and connection validation.** Supports custom node content, identifiable connection ports, and UI connection checks. Backend type/permission validation remains mandatory.  
`https://reactflow.dev/learn/customization/custom-nodes`  
`https://reactflow.dev/learn/customization/handles`  
`https://reactflow.dev/examples/interaction/validation`

**[T4] Apache ECharts: datasets and visual mapping.** Shared datasets/configuration and visual mapping support the research visualizations.  
`https://echarts.apache.org/handbook/en/concepts/dataset/`  
`https://echarts.apache.org/handbook/en/concepts/visual-map/`

**[T5] Interactive Brokers: TWS API trailing stop and trailing-stop-limit documentation.** Trailing offsets can be absolute or percentage; stop-limit and market-triggering behavior differ. Verify instrument/route/session support, outside-workstation execution location, trigger behavior, and replacement semantics before integrating. A stop is not a guaranteed loss cap.  
`https://www.interactivebrokers.com/docs/general/order-types/trailing-stop/tws-api-trailing-stop`  
`https://www.interactivebrokers.com/docs/general/order-types/trailing-stop-limit`

## Internal baseline

**[B1] AUTO_TRADE_SPEC.md v1.0, October 14, 2026.** Read from the supplied attachment in this conversation; an exact copy is included in `reference/AUTO_TRADE_SPEC_v1.md`. This carries the existing user requirements, open live-configuration gates, capital policy, and 48 baseline acceptance tests. The new visual-workflow addendum does not replace those safeguards.

## Scope of claims

No real account data was read to create this package. No repository was provided or modified. No strategy backtests, broker capability tests, real orders, live deployment, paid subscriptions, external notifications, or cloud document ingestion were performed. The HTML preview is synthetic UI code only. Library choices are conditional recommendations, not installations. Original vendor screenshots were examined for inspiration but are not bundled.
