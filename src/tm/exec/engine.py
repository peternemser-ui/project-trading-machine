"""The run loop. Feed -> pipeline -> broker -> ledger, one bar at a time.

This is the runtime that was missing. Everything before it could evaluate a single candidate;
this walks time forward, manages what it opened, and **writes the outcome labels back**, which
is the part that makes improvement possible at all. Without the write-back the calibration
ledger stays empty and there is nothing to learn from.

Per setup bar, in this order:

1. advance the feed one closed bar
2. let the broker manage open positions and resting orders against that bar
3. write outcome labels for anything that closed
4. compute features on the now-visible history
5. run the governance pipeline for each instrument
6. log the decision row, including every no-trade
7. submit the ticket if one survived
8. shadow-track the no-trades so over-abstention stays measurable

Steps 3 and 8 are the ones usually skipped, and they are the reason this exists.

**Everything written by this module is marked a simulation.** ``code_version`` carries a SIM
prefix and the run writes to whatever ledger root is configured, so pointing it at a scratch
directory keeps simulated decisions entirely out of the real track record.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pandas as pd

from tm.alpha.sizing import PortfolioState
from tm.alpha.sleeves import Sleeve
from tm.config import capital_envelope, ledger_root, risk_config
from tm.data.feed import Clock, Feed
from tm.data.store import Timeframe
from tm.exec.simulator import ClosedTrade, PaperBroker
from tm.features.features import InsufficientHistory, at_bar, compute_frame
from tm.governance import pipeline
from tm.instruments import Instrument
from tm.ledger import store
from tm.ledger.schemas import Action, ProcessLabel

SIM_MARKER = "SIM"


@dataclass
class FeatureCache:
    """Feature frames computed once per instrument, then read by cursor.

    The first version recomputed the whole feature frame on every bar for every instrument,
    which is O(n^2): 600 bars across 5 symbols took 63 seconds, so a run long enough to produce
    a readable calibration curve was impossible.

    Precomputing is **provably equivalent** here and not a shortcut. Features are causal -- the
    golden test asserts that a feature at bar *i* does not change when later bars are appended --
    so reading row *i* from a frame built over the whole series gives exactly the value the
    incremental path would have produced. A live feed will need genuine incremental computation,
    but the equivalence is what makes the simulation a fair test of the live logic rather than
    a different calculation wearing its name.
    """

    setup: pd.DataFrame
    context: pd.DataFrame
    setup_tf: Timeframe
    context_tf: Timeframe
    #: The raw OHLCV bars. Shadow tracking walks a hypothetical ticket forward against highs
    #: and lows, which the feature frame does not carry.
    bars: pd.DataFrame = field(default_factory=pd.DataFrame)

    #: Index of the latest CLOSED context bar for each setup row, precomputed once.
    _ctx_index: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        # The latest context bar whose window has CLOSED by each setup bar's close. The first
        # version selected by open time (ctx_ts <= setup_ts), which hands the decision the
        # context bar still forming around it — and since the context frame is precomputed over
        # the full series, that bar already contains up to one whole context window of the
        # future. A 1h decision against a 1d context saw the rest of its own day. Lookahead,
        # found while implementing the studio package's S12 acceptance test.
        from tm.data.store import closed_context_indices

        self._ctx_index = closed_context_indices(
            self.context["ts"], self.context_tf, self.setup["ts"], self.setup_tf
        ).tolist()

    def context_index(self, i: int) -> int:
        return self._ctx_index[i] if 0 <= i < len(self._ctx_index) else -1

    def feature_values(self, i: int) -> dict[str, float]:
        """Numeric features at setup row *i*, for falsifier adjudication."""
        if not 0 <= i < len(self.setup):
            return {}
        row = self.setup.iloc[i]
        out: dict[str, float] = {}
        for k, v in row.items():
            if k == "ts":
                continue
            if isinstance(v, str):
                continue
            out[str(k)] = float(v)
        return out


@dataclass
class RunState:
    """Live counters, written to disk each bar so the dashboard can read them."""

    run_id: str
    started_utc: str
    mode: str
    source: str
    synthetic: bool
    playbook: str
    symbols: list[str]
    speed: str
    bars_processed: int = 0
    decisions: int = 0
    trades: int = 0
    no_trades: int = 0
    gate_blocked: int = 0
    closed_trades: int = 0
    halted: bool = False
    halt_reason: str = ""
    finished: bool = False
    last_bar_utc: str = ""
    broker: dict[str, Any] = field(default_factory=dict)
    recent: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id, "started_utc": self.started_utc, "mode": self.mode,
            "source": self.source, "synthetic": self.synthetic, "playbook": self.playbook,
            "symbols": self.symbols, "speed": self.speed,
            "bars_processed": self.bars_processed, "decisions": self.decisions,
            "trades": self.trades, "no_trades": self.no_trades,
            "gate_blocked": self.gate_blocked, "closed_trades": self.closed_trades,
            "halted": self.halted, "halt_reason": self.halt_reason,
            "finished": self.finished, "last_bar_utc": self.last_bar_utc,
            "broker": self.broker, "recent": self.recent[-40:],
        }


def state_path() -> Any:
    p = ledger_root() / "state"
    p.mkdir(parents=True, exist_ok=True)
    return p / "run.json"


@dataclass
class Engine:
    """One simulation run over one or more instruments sharing a playbook."""

    sleeve: Sleeve
    instruments: dict[str, Instrument]
    feeds: dict[str, Feed]
    broker: PaperBroker
    clock: Clock
    simulate_specs: bool = True
    #: Written into every decision row so a simulated decision can never be mistaken for a real
    #: one, even if the ledger is later merged by accident.
    mode: str = "simulation"
    max_bars: int = 0
    log_no_trades: bool = True
    verbose: bool = False

    state: RunState = field(init=False)
    _halt: bool = field(init=False, default=False)
    _by_decision: dict[str, dict[str, Any]] = field(init=False, default_factory=dict)
    _cache: dict[str, FeatureCache] = field(init=False, default_factory=dict)
    _pending_decision_id: dict[str, str] = field(init=False, default_factory=dict)
    #: Outcome labels buffered and flushed in one rewrite. Writing each one individually
    #: rewrites the whole decisions CSV per trade, which is O(N^2) over a run.
    _label_buffer: dict[str, dict[str, Any]] = field(init=False, default_factory=dict)

    def __post_init__(self) -> None:
        first = next(iter(self.feeds.values()))
        self.state = RunState(
            run_id=f"sim-{datetime.now(UTC):%Y%m%dT%H%M%S}",
            started_utc=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            mode=self.mode,
            source=first.source,
            synthetic=any(f.synthetic for f in self.feeds.values()),
            playbook=self.sleeve.name,
            symbols=sorted(self.instruments),
            speed=self.clock.describe(),
        )
        store.ensure_all()
        self._build_cache()

    def _build_cache(self) -> None:
        """Compute every feature frame once, over each feed's full series."""
        setup_tf = Timeframe(self.sleeve.setup_tf)
        ctx_tf = Timeframe(self.sleeve.context_tf)
        for sym, feed in self.feeds.items():
            inst = self.instruments[sym]
            full = getattr(feed, "_bars", None)
            if full is None:
                raise RuntimeError(
                    f"{type(feed).__name__} does not expose a full series, so features cannot "
                    f"be precomputed. A streaming feed needs incremental feature computation, "
                    f"which is not written yet."
                )
            from tm.data.store import resample

            self._cache[sym] = FeatureCache(
                setup=compute_frame(full, inst, setup_tf),
                context=compute_frame(resample(full, ctx_tf), inst, ctx_tf),
                setup_tf=setup_tf,
                context_tf=ctx_tf,
                bars=full.reset_index(drop=True),
            )

    # -- the loop ---------------------------------------------------------

    def run(self) -> RunState:
        setup_tf = Timeframe(self.sleeve.setup_tf)
        ctx_tf = Timeframe(self.sleeve.context_tf)
        bars = 0

        while not self._halt:
            if self.max_bars and bars >= self.max_bars:
                break
            if all(f.exhausted for f in self.feeds.values()):
                break

            advanced = False
            for sym, feed in self.feeds.items():
                if feed.advance():
                    advanced = True
            if not advanced:
                break

            bars += 1
            self.state.bars_processed = bars

            for sym, feed in self.feeds.items():
                inst = self.instruments[sym]
                bar = feed.last()
                if bar is None:
                    continue
                now = feed.now()
                self.state.last_bar_utc = now.strftime("%Y-%m-%dT%H:%M:%SZ")

                # 2-3. manage positions, then label what closed. The feature values go
                # with the bar so the falsifier is adjudicated from features, not from price.
                cur = getattr(feed, "_i", -1)
                feats = self._cache[sym].feature_values(cur)
                for trade in self.broker.on_bar(inst, bar, now, feats):
                    self._write_outcome(trade)
                    self.state.closed_trades += 1

                # 4-8. decide
                try:
                    self._decide(inst, feed, setup_tf, ctx_tf, now)
                except InsufficientHistory:
                    continue

            self._check_breakers()
            self.state.broker = self.broker.summary()
            self._persist()
            self.clock.wait()

        # Close anything still open so no trade goes unscored.
        prices = {
            s: (f.last().close if f.last() else 0.0) for s, f in self.feeds.items()
        }
        last_now = max((f.now() for f in self.feeds.values()), default=datetime.now(UTC))
        for trade in self.broker.flatten_all(self.instruments, prices, last_now):
            self._write_outcome(trade)
            self.state.closed_trades += 1

        self.state.finished = True
        self.state.broker = self.broker.summary()
        self._persist()
        return self.state

    def _decide(
        self,
        inst: Instrument,
        feed: Feed,
        setup_tf: Timeframe,
        ctx_tf: Timeframe,
        now: datetime,
    ) -> None:
        # Already in a position or with a resting order: no new decision for this instrument.
        if inst.symbol in self.broker.positions or inst.symbol in self.broker.working:
            return

        cache = self._cache[inst.symbol]
        i = getattr(feed, "_i", -1)
        ci = cache.context_index(i)
        if i < 320 or ci < 260:
            return

        s_fs = at_bar(cache.setup, inst, setup_tf, i)
        c_fs = at_bar(cache.context, inst, ctx_tf, ci)

        reg = self.instruments
        pf = PortfolioState(
            equity=self.broker.current_equity,
            open_risk=self.broker.open_risk,
            cluster_risk=self.broker.cluster_risk(reg),
            n_positions=len(self.broker.positions),
            cluster_positions=self.broker.cluster_positions(reg),
            deployed_margin=self.broker.deployed_margin(reg),
            deployed_crypto_notional=self.broker.deployed_crypto_notional(reg),
            free_margin=self.broker.current_equity * capital_envelope().deployment_cap_pct,
        )

        trace = pipeline.run(
            sleeve=self.sleeve, instrument=inst, context=c_fs, setup=s_fs, trigger=s_fs,
            portfolio=pf, now=now, simulate=self.simulate_specs,
        )

        # 6. log the row, no-trades included
        if trace.action is Action.TRADE or self.log_no_trades:
            row = dict(trace.row)
            row["code_version"] = f"{SIM_MARKER}:{store.code_version()}"
            row["tier"] = row.get("tier") or "FAST"
            store.append_row("decisions.csv", row)
            self.state.decisions += 1
            self._by_decision[trace.decision_id] = {
                "symbol": inst.symbol,
                "side": trace.signal.side if trace.signal else None,
                "entry": trace.signal.entry if trace.signal else None,
                "stop": trace.signal.stop if trace.signal else None,
                "target": trace.signal.target if trace.signal else None,
                "bar_ts": s_fs.bar_ts,
            }

        if trace.action is Action.TRADE:
            self.state.trades += 1
            assert trace.ticket is not None
            sig = trace.signal
            self.broker.submit(
                trace.ticket, inst,
                trail_atr=sig.trail_atr if sig else None,
                trail_activate_r=sig.trail_activate_r if sig else 0.0,
                falsifier=sig.falsifier if sig else None,
                decision_id=trace.decision_id,
            )
            # The broker is deliberately ignorant of decisions; the engine owns the mapping so
            # the outcome label lands on the right row when the order fills.
            self._pending_decision_id[inst.symbol] = trace.decision_id
            self._note(trace, now, inst)
        elif trace.action is Action.GATE_BLOCKED:
            self.state.gate_blocked += 1
            self._note(trace, now, inst)
        else:
            self.state.no_trades += 1
            self._note(trace, now, inst)

    def _note(self, trace, now: datetime, inst: Instrument) -> None:
        st = trace.stopped_at
        self.state.recent.append(
            {
                "ts": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "decision_id": trace.decision_id,
                "symbol": inst.symbol,
                "action": trace.action.value,
                "probability": trace.probability,
                "stopped_at": st.order if st else None,
                "stage": st.title if st else "reached the end",
                "headline": st.headline if st else (
                    trace.stages[-1].headline if trace.stages else ""
                ),
                "gates": trace.gate_names(),
            }
        )
        if self.verbose:
            print(f"  {now:%Y-%m-%d %H:%M}Z {inst.symbol:5s} {trace.action.value:13s} {trace.explain()[:96]}")

    # -- labels -----------------------------------------------------------

    def _write_outcome(self, trade: ClosedTrade) -> None:
        """Fill the outcome and process labels for a closed trade.

        The **process label comes from the falsifier, not from the P&L.** A trade can lose money
        while its thesis was confirmed (stopped by noise inside a correct read) and can win while
        its thesis was refuted (saved by luck after the falsifier fired). Deriving the process
        label from the result would collapse Module 8's two channels into one and destroy the
        only low-noise signal the system has.
        """
        did = trade.decision_id
        if not did:
            return
        if trade.falsifier_unmeasurable and not trade.falsifier_fired:
            # The observable was not computable over the horizon. Not a hit and not a miss:
            # excluded from calibration and visible as excluded, rather than silently scored
            # as confirmed, which would flatter every reliability curve.
            label = ProcessLabel.UNADJUDICABLE
        else:
                label = ProcessLabel.REFUTED if trade.falsifier_fired else ProcessLabel.CONFIRMED
        # Buffered, flushed once at the end of the run. Writing each label immediately rewrites
        # the entire decisions CSV, so a thousand trades means a thousand full rewrites.
        self._label_buffer[did] = {
            "process_label": label,
            "falsifier_outcome": "fired" if trade.falsifier_fired else "not_fired",
            "falsifier_resolved_utc": trade.exit_ts,
            "outcome_r": round(trade.r_multiple, 4),
            "outcome_mae_r": round(trade.mae_r, 4),
            "outcome_mfe_r": round(trade.mfe_r, 4),
            "slippage_vs_model_ticks": round(trade.slippage_ticks, 3),
        }

    def shadow_track(self, horizon_bars: int = 24) -> int:
        """Fill the counterfactual label for logged no-trades.

        Every abstention was logged with its hypothetical ticket. This walks each one forward
        over the bars that followed and records what it would have done. Without this channel
        over-abstention is invisible, and a system that abstains on everything looks flawless
        (pitfall P-025).
        """
        filled = 0
        for did, meta in self._by_decision.items():
            if meta.get("side") is None or meta.get("entry") is None:
                continue
            sym = meta["symbol"]
            feed = self.feeds.get(sym)
            inst = self.instruments.get(sym)
            if feed is None or inst is None:
                continue
            frame = self._cache[sym].bars
            after = frame[frame["ts"] > meta["bar_ts"]].head(horizon_bars)
            if after.empty:
                continue

            entry, stop, target = meta["entry"], meta["stop"], meta["target"]
            if entry is None or stop is None:
                continue
            long = meta["side"] == "long"
            risk = abs(entry - stop)
            if risk <= 0:
                continue

            r = 0.0
            for _, b in after.iterrows():
                lo, hi = float(b["low"]), float(b["high"])
                if (lo <= stop) if long else (hi >= stop):
                    r = -1.0
                    break
                if target is not None and ((hi >= target) if long else (lo <= target)):
                    r = abs(target - entry) / risk
                    break
            else:
                last = float(after["close"].iloc[-1])
                r = ((last - entry) if long else (entry - last)) / risk

            self._label_buffer.setdefault(did, {}).update(
                {
                    "counterfactual_r": round(r, 4),
                    "counterfactual_resolved_utc": pd.Timestamp(
                        after["ts"].iloc[-1]
                    ).to_pydatetime(),
                }
            )
            filled += 1
        return filled

    def flush_labels(self) -> int:
        """Write every buffered label in one rewrite. Call once, at the end of a run."""
        if not self._label_buffer:
            return 0
        n = store.fill_labels_bulk(self._label_buffer)
        self._label_buffer.clear()
        return n

    # -- safety -----------------------------------------------------------

    def _check_breakers(self) -> None:
        """The circuit breakers, armed in simulation exactly as they would be live.

        A simulation that ignores its own breakers is not testing the system that would trade.
        """
        cb = risk_config()["circuit_breakers"]
        eq0 = self.broker.equity
        loss_pct = -min(0.0, self.broker.realised_pnl) / eq0 if eq0 else 0.0

        if loss_pct >= float(cb["monthly_loss_pct"]):
            self._stop(f"monthly loss limit reached: {loss_pct:.2%}")
        elif self.broker.drawdown() <= -float(cb["monthly_loss_pct"]):
            self._stop(f"drawdown breaker: {self.broker.drawdown():.2%}")
        else:
            losses = 0
            for t in reversed(self.broker.closed):
                if t.won:
                    break
                losses += 1
            if losses >= int(cb["consecutive_losses"]):
                self._stop(f"{losses} consecutive losses")

    def _stop(self, reason: str) -> None:
        self._halt = True
        self.state.halted = True
        self.state.halt_reason = reason
        if self.verbose:
            print(f"  HALTED: {reason}")

    def _persist(self) -> None:
        try:
            state_path().write_text(
                json.dumps(self.state.to_dict(), indent=2, default=str), encoding="utf-8"
            )
        except OSError:
            pass


def link_fills_to_decisions(engine: Engine) -> None:
    """Attach decision ids to positions and fills after the fact.

    The broker deliberately knows nothing about decisions -- it is a broker. The engine owns the
    mapping, applied here so the outcome labels land on the right rows.
    """
    pending = getattr(engine, "_pending_decision_id", {})
    for sym, pos in engine.broker.positions.items():
        if not pos.decision_id and sym in pending:
            pos.decision_id = pending[sym]
    for f in engine.broker.fills:
        if not f.decision_id and f.symbol in pending:
            f.decision_id = pending[f.symbol]


def write_blotter_and_ledger(engine: Engine) -> tuple[int, int]:
    """Persist orders and fills, so reconciliation has something to compare against."""
    n_orders = n_fills = 0
    for f in engine.broker.fills:
        store.append_row(
            "ledger.csv",
            {
                "fill_id": f"{f.symbol}-{f.ts:%Y%m%dT%H%M%S}-{f.role}",
                "decision_id": f.decision_id,
                "ts_fill_utc": f.ts,
                "symbol": f.symbol,
                "side": f.side,
                "quantity": f.size,
                "fill_price": f.price,
                "commission": round(f.commission, 4),
                "slippage_ticks": f.slippage_ticks,
                "reconciled": "false",
            },
        )
        n_fills += 1
    for t in engine.broker.closed:
        store.append_row(
            "blotter.csv",
            {
                "order_id": f"{t.symbol}-{t.entry_ts:%Y%m%dT%H%M%S}",
                "decision_id": t.decision_id,
                "ts_submitted_utc": t.entry_ts,
                "symbol": t.symbol,
                "side": t.side,
                "order_type": "limit",
                "quantity": t.size,
                "limit_price": t.entry_price,
                "status": f"closed:{t.reason.value}",
                "ts_final_utc": t.exit_ts,
            },
        )
        n_orders += 1
    return n_orders, n_fills
