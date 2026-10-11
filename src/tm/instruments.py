"""Instrument registry.

Every tradeable thing the engine knows about, with the contract specs the sizing and rounding
code depends on. ``spec_verified`` starts at ``no`` for every row and may only be flipped by
``tools/verify_specs.py``, which compares the registry against IBKR ``reqContractDetails``.

Rule: an instrument with ``spec_verified == no`` is a hard gate (``spec_not_verified``). The
numbers in the CSV are a baseline for that comparison, not an authority. Trusting a tick value
I typed from memory is exactly the hallucination failure the whole architecture exists to catch.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache

from tm.config import project_root

REGISTRY_PATH = "config/instruments.csv"


class Session(StrEnum):
    """How much of the week an instrument is actually tradeable.

    Named explicitly because "24/7" is the requirement the operator stated and only
    ``TRUE_24_7`` actually delivers it. See doctrine section 4.
    """

    TRUE_24_7 = "true_24_7"
    NEAR_24_5 = "near_24_5"
    FX_24_5 = "fx_24_5"
    RTH_ONLY = "rth_only"


class Status(StrEnum):
    ACTIVE = "active"
    PENDING = "pending"  # in the registry but specs unconfirmed; hard-gated
    CAPPED = "capped"  # tradeable under extra restrictions (crypto spot)
    DEFERRED = "deferred"
    EXCLUDED = "excluded"


@dataclass(frozen=True, slots=True)
class Instrument:
    symbol: str
    sec_type: str
    exchange: str
    currency: str
    cluster: str
    description: str
    multiplier: float
    tick_size: float
    tick_value: float
    typical_spread_ticks: float
    commission_per_side_usd: float
    indicative_price_usd: float
    contract_month_rule: str
    session: Session
    venue_hours: str
    margin_indicative_usd: float
    min_order: float
    prefer: bool
    status: Status
    spec_verified: bool
    notes: str

    @property
    def is_crypto_spot(self) -> bool:
        return self.sec_type == "CRYPTO"

    @property
    def has_native_stops(self) -> bool:
        """Whether the broker will hold a protective order for this instrument.

        False for IBKR crypto spot, which supports only Market(IOC) and Limit. That single
        fact drives the watchdog, the 0.5x spot size multiplier and the 8% notional cap.
        """
        return not self.is_crypto_spot

    @property
    def tradeable(self) -> bool:
        """Deliberately strict: specs must be verified against the broker first."""
        return self.status in (Status.ACTIVE, Status.CAPPED) and self.spec_verified

    def round_to_tick(self, price: float, *, direction: str = "nearest") -> float:
        """Round a price to a valid tick.

        ``direction`` is ``nearest``, ``down`` or ``up``. Stops and targets must round in the
        conservative direction for their side, which the caller decides; this function only
        does what it is told, and does it exactly.
        """
        if self.tick_size <= 0:
            raise ValueError(f"{self.symbol}: tick_size must be positive, got {self.tick_size}")
        n = price / self.tick_size
        if direction == "nearest":
            # Round half away from zero, so the result never depends on float parity.
            ticks = int(n + 0.5) if n >= 0 else -int(-n + 0.5)
        elif direction == "down":
            ticks = int(n // 1)
        elif direction == "up":
            ticks = -int(-n // 1)
        else:
            raise ValueError(f"Unknown rounding direction {direction!r}")
        # Re-derive through the tick grid to kill accumulated float error, then snap to the
        # decimal precision the tick size itself implies.
        decimals = max(0, len(f"{self.tick_size:.10f}".rstrip("0").split(".")[1]))
        return round(ticks * self.tick_size, decimals)

    def round_trip_cost(self, *, notional: float | None = None) -> float:
        """Modelled all-in round-trip cost of one contract, in account currency.

        Spread is charged once (crossing in, assumed worked out via a limit on exit is NOT
        assumed — the conservative choice), plus commission both sides. Hard rule H15 requires
        edge >= 2x this number.

        Crypto spot uses the percentage model with its USD 1.75 per-order minimum, which is what
        makes small crypto orders uneconomic: a USD 200 order pays 0.875%.
        """
        if self.is_crypto_spot:
            if notional is None:
                raise ValueError(
                    f"{self.symbol}: crypto spot cost is notional-dependent; pass notional="
                )
            from tm.config import gate_config

            c = gate_config("crypto")["cost"]
            per_side = min(
                max(notional * float(c["spot_commission_pct"]), float(c["spot_commission_min_usd"])),
                notional * float(c["spot_commission_cap_pct"]),
            )
            spread_cost = self.typical_spread_ticks * self.tick_value
            return 2.0 * per_side + spread_cost
        spread_cost = self.typical_spread_ticks * self.tick_value
        return spread_cost + 2.0 * self.commission_per_side_usd

    def cost_in_ticks(self) -> float:
        """Round-trip cost in ticks.

        Reported for reference only. **Not comparable across instruments**: a tick is worth
        USD 1.25 on MES and USD 0.05 on MET, so the same tick count means wildly different
        economics. Use ``cost_pct_of_notional`` for any comparison or threshold.
        """
        if self.is_crypto_spot or self.tick_value <= 0:
            return float("nan")
        return self.round_trip_cost() / self.tick_value

    def indicative_notional(self) -> float:
        """Approximate contract notional from the indicative price. Sanity checks only."""
        if self.is_crypto_spot:
            return float("nan")
        return self.indicative_price_usd * self.multiplier

    def cost_pct_of_notional(self) -> float:
        """Modelled round-trip cost as a fraction of contract notional.

        The economically meaningful cost measure, and the one a playbook's edge must clear.
        Small-notional contracts (MET at ~USD 390, ETI at ~USD 390) are structurally expensive
        at around 0.2% round trip and therefore need a materially larger edge than MES at
        ~0.006%. That is a real design input, not a defect.
        """
        n = self.indicative_notional()
        if n != n or n <= 0:
            return float("nan")
        return self.round_trip_cost() / n

    def spec_implausible(self) -> str | None:
        """Flag registry specs that cannot be right, returning the reason or None.

        Checks cost against *notional*, not against ticks. Thresholds are deliberately loose:
        this catches transcription errors (a tick_value off by a factor of ten), not expensive
        instruments. Anything flagged here must be resolved against IBKR
        ``reqContractDetails`` before ``spec_verified`` is set.
        """
        if self.is_crypto_spot:
            return None
        if self.tick_value <= 0:
            return "tick_value is zero or negative"
        if self.tick_size <= 0:
            return "tick_size is zero or negative"
        if self.indicative_price_usd <= 0:
            return "indicative_price_usd is missing"
        # tick_value should equal tick_size * multiplier for a straightforward contract.
        implied = self.tick_size * self.multiplier
        if implied > 0 and not (0.5 <= self.tick_value / implied <= 2.0):
            return (
                f"tick_value {self.tick_value} is inconsistent with tick_size "
                f"{self.tick_size} x multiplier {self.multiplier} = {implied:.6g}"
            )
        pct = self.cost_pct_of_notional()
        if pct != pct:
            return "could not compute cost as a fraction of notional"
        if pct > 0.01:
            return (
                f"modelled round-trip cost is {pct:.2%} of notional "
                f"(USD {self.round_trip_cost():.2f} on USD {self.indicative_notional():,.0f}); "
                f"no liquid listed contract costs this much, so a spec field is likely wrong"
            )
        return None

    def risk_per_contract(self, entry: float, stop: float) -> float:
        """Currency risk of one contract between entry and stop.

        Uses tick_value rather than multiplier so that instruments whose tick is not a round
        fraction of a point (M2K at 0.10, SIL at 0.005) cannot be mis-sized.
        """
        if self.tick_size <= 0:
            raise ValueError(f"{self.symbol}: invalid tick_size")
        ticks = abs(entry - stop) / self.tick_size
        return ticks * self.tick_value


def _parse_bool(raw: str, field: str, symbol: str) -> bool:
    v = raw.strip().lower()
    if v in ("yes", "true", "1"):
        return True
    if v in ("no", "false", "0", ""):
        return False
    raise ValueError(f"{symbol}.{field}: expected yes/no, got {raw!r}")


@lru_cache(maxsize=1)
def registry() -> dict[str, Instrument]:
    """Load and cache the instrument registry, keyed by symbol."""
    path = project_root() / REGISTRY_PATH
    out: dict[str, Instrument] = {}
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            sym = row["symbol"].strip()
            if not sym or sym.startswith("#"):
                continue
            if sym in out:
                raise ValueError(f"Duplicate symbol in registry: {sym}")
            out[sym] = Instrument(
                symbol=sym,
                sec_type=row["sec_type"].strip(),
                exchange=row["exchange"].strip(),
                currency=row["currency"].strip(),
                cluster=row["cluster"].strip(),
                description=row["description"].strip(),
                multiplier=float(row["multiplier"]),
                tick_size=float(row["tick_size"]),
                tick_value=float(row["tick_value"]),
                typical_spread_ticks=float(row["typical_spread_ticks"]),
                commission_per_side_usd=float(row["commission_per_side_usd"]),
                indicative_price_usd=float(row["indicative_price_usd"]),
                contract_month_rule=row["contract_month_rule"].strip(),
                session=Session(row["session"].strip()),
                venue_hours=row["venue_hours"].strip(),
                margin_indicative_usd=float(row["margin_indicative_usd"]),
                min_order=float(row["min_order"]),
                prefer=_parse_bool(row["prefer"], "prefer", sym),
                status=Status(row["status"].strip()),
                spec_verified=_parse_bool(row["spec_verified"], "spec_verified", sym),
                notes=row["notes"].strip(),
            )
    if not out:
        raise ValueError(f"Instrument registry at {path} is empty")
    return out


def get(symbol: str) -> Instrument:
    try:
        return registry()[symbol]
    except KeyError:
        raise KeyError(
            f"{symbol!r} is not in the instrument registry. Outside the approved universe is a "
            f"hard gate (mandate/competence), not a reason to improvise."
        ) from None


def by_cluster(cluster: str) -> list[Instrument]:
    return [i for i in registry().values() if i.cluster == cluster]


def clusters() -> list[str]:
    return sorted({i.cluster for i in registry().values()})


def always_open() -> list[Instrument]:
    """Instruments genuinely tradeable 24/7. The honest answer to the 24/7 requirement."""
    return [i for i in registry().values() if i.session is Session.TRUE_24_7]
