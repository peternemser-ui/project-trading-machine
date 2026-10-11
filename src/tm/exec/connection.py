"""IBKR connection state and the admin surface. Phase 4 groundwork.

``ib_async`` is not installed and no connection has ever been made, so this module is honest
about being a **configuration and readiness layer** rather than a working client. It answers:

* what is configured, and is the configuration coherent;
* what is reachable right now (a plain socket probe, which needs no broker library);
* what must be true before an order could be sent, with each precondition named.

The socket probe matters more than it looks. The commonest Phase 4 failure is not a bad API
call, it is Gateway not running, or running with the API disabled, or listening on the live port
when you meant paper. A probe distinguishes those three before any library is involved.

**Paper and live are separate ports and the distinction is load-bearing.** 7497/4002 are paper,
7496/4001 are live. Defaulting to paper is deliberate: a config typo should fail safe toward the
account with no money in it.
"""

from __future__ import annotations

import socket
from dataclasses import dataclass, field
from datetime import UTC, datetime, time
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml

from tm.config import ledger_root, project_root

CONFIG_NAME = "config/connection.yml"


class Mode(StrEnum):
    PAPER = "paper"
    LIVE = "live"


class Gateway(StrEnum):
    TWS = "tws"
    IB_GATEWAY = "ib_gateway"


#: The four standard IBKR API ports. Getting these the wrong way round is how a "paper" order
#: reaches a funded account.
STANDARD_PORTS: dict[tuple[Gateway, Mode], int] = {
    (Gateway.TWS, Mode.PAPER): 7497,
    (Gateway.TWS, Mode.LIVE): 7496,
    (Gateway.IB_GATEWAY, Mode.PAPER): 4002,
    (Gateway.IB_GATEWAY, Mode.LIVE): 4001,
}

LIVE_PORTS: frozenset[int] = frozenset({7496, 4001})


@dataclass(frozen=True, slots=True)
class ConnectionConfig:
    host: str = "127.0.0.1"
    port: int = 7497
    client_id: int = 17
    mode: Mode = Mode.PAPER
    gateway: Gateway = Gateway.TWS
    account: str = ""
    readonly: bool = True
    timeout_sec: float = 8.0
    #: IBKR resets nightly and Gateway needs a daily restart. The engine must treat its own
    #: broker vanishing as an expected event, not an outage (doctrine section 4).
    nightly_reset_start_et: str = "23:45"
    nightly_reset_end_et: str = "00:45"
    use_ibc: bool = False

    def inferred_mode(self) -> Mode:
        """What the PORT says, regardless of what the config claims.

        The port is the authority: IBKR routes on the port, not on a YAML field.
        """
        return Mode.LIVE if self.port in LIVE_PORTS else Mode.PAPER

    def standard_port(self) -> int:
        return STANDARD_PORTS[(self.gateway, self.mode)]


@dataclass(frozen=True, slots=True)
class Precondition:
    """One thing that must be true before an order could be sent."""

    key: str
    label: str
    satisfied: bool
    detail: str
    blocking: bool = True


@dataclass(frozen=True, slots=True)
class ConnectionStatus:
    config: ConnectionConfig
    config_exists: bool
    socket_open: bool
    probe_detail: str
    ib_async_installed: bool
    in_nightly_reset: bool
    warnings: tuple[str, ...] = field(default=())
    preconditions: tuple[Precondition, ...] = field(default=())

    @property
    def ready_to_connect(self) -> bool:
        return self.socket_open and self.ib_async_installed and not self.config_warnings_block

    @property
    def config_warnings_block(self) -> bool:
        return any("MISMATCH" in w or "LIVE" in w for w in self.warnings)

    @property
    def can_transmit(self) -> bool:
        return all(p.satisfied for p in self.preconditions if p.blocking)

    def headline(self) -> str:
        if not self.ib_async_installed:
            return "ib_async is not installed; no connection is possible yet"
        if self.in_nightly_reset:
            return "inside the IBKR nightly reset window; a disconnect here is expected"
        if not self.socket_open:
            return f"nothing listening on {self.config.host}:{self.config.port}"
        return f"socket open on {self.config.host}:{self.config.port} ({self.config.inferred_mode().value})"


def config_path() -> Path:
    return project_root() / CONFIG_NAME


def load_config() -> tuple[ConnectionConfig, bool]:
    """Load the connection config. Returns ``(config, exists)``."""
    p = config_path()
    if not p.exists():
        return ConnectionConfig(), False
    raw: dict[str, Any] = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    ib = raw.get("ibkr", raw)
    return (
        ConnectionConfig(
            host=str(ib.get("host", "127.0.0.1")),
            port=int(ib.get("port", 7497)),
            client_id=int(ib.get("client_id", 17)),
            mode=Mode(str(ib.get("mode", "paper"))),
            gateway=Gateway(str(ib.get("gateway", "tws"))),
            account=str(ib.get("account", "") or ""),
            readonly=bool(ib.get("readonly", True)),
            timeout_sec=float(ib.get("timeout_sec", 8.0)),
            nightly_reset_start_et=str(ib.get("nightly_reset_start_et", "23:45")),
            nightly_reset_end_et=str(ib.get("nightly_reset_end_et", "00:45")),
            use_ibc=bool(ib.get("use_ibc", False)),
        ),
        True,
    )


def probe(host: str, port: int, timeout: float = 1.5) -> tuple[bool, str]:
    """Is anything listening? A plain TCP connect, no broker library required.

    Distinguishes the three commonest Phase 4 failures from each other: Gateway not running
    (refused), wrong host or a firewall (timeout), and a port that is open but belongs to
    something else (open, but the handshake will fail later).
    """
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True, "a TCP connection was accepted"
    except ConnectionRefusedError:
        return False, (
            "connection refused: nothing is listening. TWS or IB Gateway is probably not "
            "running, or its API is not enabled under Settings > API > Enable ActiveX and "
            "Socket Clients"
        )
    except TimeoutError:
        return False, (
            "timed out: the host is unreachable or a firewall is dropping the connection"
        )
    except OSError as e:
        return False, f"socket error: {e}"


def _parse_hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def in_nightly_reset(cfg: ConnectionConfig, now: datetime | None = None) -> bool:
    """Whether we are inside IBKR's nightly reset window (Eastern)."""
    from zoneinfo import ZoneInfo

    et = (now or datetime.now(UTC)).astimezone(ZoneInfo("America/New_York")).time()
    start, end = _parse_hhmm(cfg.nightly_reset_start_et), _parse_hhmm(cfg.nightly_reset_end_et)
    if start <= end:
        return start <= et <= end
    return et >= start or et <= end  # window crosses midnight


def config_warnings(cfg: ConnectionConfig, exists: bool) -> list[str]:
    """Coherence checks on the configuration itself."""
    out: list[str] = []
    if not exists:
        out.append(
            f"No {CONFIG_NAME} exists. Defaults are in use: paper on port 7497, read-only."
        )

    inferred = cfg.inferred_mode()
    if inferred is not cfg.mode:
        out.append(
            f"MISMATCH: the config says mode={cfg.mode.value} but port {cfg.port} is a "
            f"{inferred.value} port. IBKR routes on the PORT, not on the config field, so this "
            f"would connect to the {inferred.value} account."
        )
    if inferred is Mode.LIVE:
        out.append(
            f"LIVE PORT: {cfg.port} connects to a funded account. Nothing in this system is "
            f"ready for that — no playbook has been validated and no spec has been verified."
        )
    expected = cfg.standard_port()
    if cfg.port != expected and cfg.port not in STANDARD_PORTS.values():
        out.append(
            f"Port {cfg.port} is not a standard IBKR port; the standard for "
            f"{cfg.gateway.value}/{cfg.mode.value} is {expected}."
        )
    if not cfg.readonly and inferred is Mode.LIVE:
        out.append("readonly is false on a live port. Order transmission would be possible.")
    if cfg.host not in ("127.0.0.1", "localhost", "::1"):
        out.append(
            f"host is {cfg.host}, not loopback. The API would be reached over the network, "
            f"which widens the attack surface considerably."
        )
    if not cfg.use_ibc:
        out.append(
            "IBC is not enabled. Gateway requires a daily restart, so an unattended 24/7 book "
            "will go offline once a day without it."
        )
    return out


#: Maximum heartbeat age before the watchdog counts as dead. Matches the crypto gate panel's
#: require_watchdog_heartbeat_sec, because the two must agree or the gate and the admin view
#: would disagree about whether a spot position is protected.
WATCHDOG_MAX_AGE_SEC = 30.0


def _watchdog_alive(heartbeat_dir: Path, now: datetime | None = None) -> bool:
    """A fresh heartbeat FILE, not merely a directory that exists.

    The first version of this check tested whether the directory was non-empty, and a .gitkeep
    placeholder made it report the watchdog as running. A false positive on a safety-critical
    precondition is worse than no check at all: it is the difference between "I know crypto spot
    is unprotected" and "I believe it is protected".
    """
    if not heartbeat_dir.is_dir():
        return False
    beats = [p for p in heartbeat_dir.glob("watchdog*.json") if p.is_file()]
    if not beats:
        return False
    newest = max(p.stat().st_mtime for p in beats)
    ref = (now or datetime.now(UTC)).timestamp()
    return (ref - newest) <= WATCHDOG_MAX_AGE_SEC


def _watchdog_detail(heartbeat_dir: Path) -> str:
    if not heartbeat_dir.is_dir():
        return "no heartbeat directory. The watchdog is not built yet (H14)."
    beats = [p for p in heartbeat_dir.glob("watchdog*.json") if p.is_file()]
    if not beats:
        return (
            "no watchdog heartbeat file. Not built yet, and required before any crypto spot "
            "position: IBKR crypto cannot hold a broker-side stop, so the watchdog is the only "
            "protection (H14)."
        )
    age = datetime.now(UTC).timestamp() - max(p.stat().st_mtime for p in beats)
    if age <= WATCHDOG_MAX_AGE_SEC:
        return f"heartbeat {age:.0f}s old"
    return (
        f"heartbeat is {age:.0f}s old, past the {WATCHDOG_MAX_AGE_SEC:.0f}s limit. Any crypto "
        f"spot position is currently unprotected."
    )


def preconditions() -> list[Precondition]:
    """Everything that must be true before an order could be transmitted.

    Deliberately exhaustive and deliberately honest: most of these are not satisfied, and the
    list is the roadmap from here to a first paper order.
    """
    from tm.alpha import sleeves
    from tm.instruments import registry
    from tm.validate import trials

    reg = registry()
    n_verified = sum(1 for i in reg.values() if i.spec_verified)
    pb_dir = project_root() / "playbooks"
    specs = sorted(p.stem for p in pb_dir.glob("*.md")) if pb_dir.exists() else []
    watchdog_state = ledger_root() / "state" / "heartbeat"

    try:
        import ib_async  # noqa: F401

        has_ib = True
    except ImportError:
        has_ib = False

    out = [
        Precondition(
            "ib_async", "ib_async installed", has_ib,
            "pip install ib_async — the maintained successor to the archived ib_insync"
            if not has_ib else "present",
        ),
        Precondition(
            "specs", "Contract specs verified", n_verified == len(reg),
            f"{n_verified} of {len(reg)} verified. Until this is done the gate panel "
            f"short-circuits on spec_not_verified and nothing reaches sizing."
            if n_verified < len(reg) else "all verified",
        ),
        Precondition(
            "playbooks", "At least one playbook spec", bool(specs),
            f"{len(specs)} spec(s): {', '.join(specs)}" if specs else "none written",
        ),
        Precondition(
            "checkers", "Five checkers present", True,
            "check_gates, check_brief, check_thesis, check_ticket, check_decision",
        ),
        Precondition(
            "validation", "A validated playbook", False,
            "No playbook has cleared DSR >= 0.95 and PBO <= 0.20 at 2x cost. "
            f"{trials.count()} trial(s) logged, no backtest run yet.",
        ),
        Precondition(
            "watchdog", "Watchdog running", _watchdog_alive(watchdog_state),
            _watchdog_detail(watchdog_state),
        ),
        Precondition(
            "backtest", "Backtest engine", False,
            "Not built. A playbook cannot be validated without one, so autonomy cannot be "
            "granted to anything.",
        ),
        Precondition(
            "reconciliation", "Blotter reconciliation", False,
            "Not built. Position state must be reconciled against the broker daily or every "
            "risk number drifts from reality (pitfall P-036).",
        ),
    ]
    _ = sleeves
    return out


def status(now: datetime | None = None) -> ConnectionStatus:
    cfg, exists = load_config()
    try:
        import ib_async  # noqa: F401

        has_ib = True
    except ImportError:
        has_ib = False

    ok, detail = probe(cfg.host, cfg.port)
    return ConnectionStatus(
        config=cfg,
        config_exists=exists,
        socket_open=ok,
        probe_detail=detail,
        ib_async_installed=has_ib,
        in_nightly_reset=in_nightly_reset(cfg, now),
        warnings=tuple(config_warnings(cfg, exists)),
        preconditions=tuple(preconditions()),
    )


DEFAULT_CONFIG_YAML = """# IBKR connection. Phase 4.
#
# The PORT decides which account you reach, not the `mode` field below -- IBKR routes on the
# port. 7497/4002 are paper; 7496/4001 are live. The mismatch check in
# src/tm/exec/connection.py compares the two and warns loudly, because a config typo here is
# the difference between a paper fill and a real one.

ibkr:
  host: 127.0.0.1        # loopback only; exposing the API to the network is a bad trade
  port: 7497             # TWS paper
  client_id: 17
  mode: paper
  gateway: tws           # tws | ib_gateway
  account: ""            # leave blank to use the connection's default account
  readonly: true         # true until a playbook has actually been validated
  timeout_sec: 8.0

  # IBKR resets nightly and Gateway needs a daily restart. A 24/7 book must treat its own
  # broker vanishing as an expected event (doctrine section 4), not as an outage.
  nightly_reset_start_et: "23:45"
  nightly_reset_end_et: "00:45"
  use_ibc: false         # IbcAlpha/IBC handles the daily restart and relogin
"""


def write_default_config() -> Path:
    """Create config/connection.yml with safe defaults if absent. Never overwrites."""
    p = config_path()
    if not p.exists():
        p.write_text(DEFAULT_CONFIG_YAML, encoding="utf-8")
    return p
