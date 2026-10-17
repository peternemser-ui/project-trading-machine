"""Fetch REAL, free market data into the local bar store (data/bars/).

    python tools/fetch_free_data.py                 # crypto (deep) + futures proxies (shallow)
    python tools/fetch_free_data.py --crypto-only
    python tools/fetch_free_data.py --days 365      # shorter crypto history, faster

Two sources, both free, public and keyless:

* **Coinbase Exchange public candles** (crypto spot BTC-USD / ETH-USD). Years of genuine
  15m and 1h history, 300 candles per request, politely throttled. This is the deep series:
  it can actually feed a 15m strategy with multi-year real data.
* **Yahoo Finance chart API** (futures front contracts ES=F, RTY=F, CL=F, 6E=F, 6A=F, GC=F,
  NQ=F, SI=F). Yahoo caps intraday history: roughly 60 days of 15m and 730 days of 1h.
  Real, but shallow — enough to exercise the machinery on real prices, nowhere near the
  five years promotion requires.

Proxy mapping is price-faithful on purpose: a micro contract tracks the same price as its big
sibling (MES vs ES) or its underlier (MET micro-ether vs ETH), so price-derived features are
exact; contract multipliers come from the instrument registry, never from the data. The mapping
is still a modelling choice, so every written series gets a `<tf>.meta.json` sidecar naming the
vendor, the vendor symbol and the proxy note — and the dashboard shows it.

Honesty constraints this tool keeps:
- Writes go through ``store.write_bars`` and its integrity checks; dirty series are refused.
- Nothing here touches data/holdout/ (P-014: the holdout is fetched once, by a separate
  deliberate act, never by the convenience tool).
- Free intraday data does not carry availability timestamps; everything written here is
  history for research, not promotion evidence by itself.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tm.data.store import Timeframe, append_bars, bar_path  # noqa: E402
from tm import instruments as I  # noqa: E402

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) freedonia-local-research/1.0"}

#: Coinbase product -> the registry symbols its prices stand in for.
CRYPTO_PROXIES: dict[str, tuple[str, ...]] = {
    "BTC-USD": ("BTC", "MBT", "BTI"),
    "ETH-USD": ("ETH", "MET", "ETI"),
}

#: Yahoo symbol -> the micro-contract registry symbol priced off the same index/underlying.
YAHOO_PROXIES: dict[str, str] = {
    "ES=F": "MES", "RTY=F": "M2K", "CL=F": "MCL", "6E=F": "M6E",
    "6A=F": "M6A", "GC=F": "MGC", "NQ=F": "MNQ", "SI=F": "SIL",
}

TFS = (Timeframe.M15, Timeframe.H1)


def _get_json(url: str, *, retries: int = 3) -> object:
    last: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"failed after {retries} attempts: {url} ({last})")


def _write_meta(symbol: str, tf: Timeframe, meta: dict) -> None:
    p = bar_path(symbol, tf).with_suffix(".meta.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(meta, indent=2, sort_keys=True), encoding="utf-8")


def _store(df: pd.DataFrame, symbols: tuple[str, ...], tf: Timeframe, meta: dict) -> None:
    reg = I.registry()
    for sym in symbols:
        if sym not in reg:
            print(f"    {sym}: not in the instrument registry, skipped")
            continue
        path = append_bars(sym, tf, df)
        _write_meta(sym, tf, {**meta, "stored_as": sym})
        stored = pd.read_parquet(path)
        print(f"    {sym} {tf.value}: {len(stored):,} bars "
              f"({stored['ts'].iloc[0]} .. {stored['ts'].iloc[-1]})")


# ---------------------------------------------------------------------------
# Coinbase Exchange: deep crypto history, 300 candles per request.
# ---------------------------------------------------------------------------


def fetch_coinbase(product: str, tf: Timeframe, days: int) -> pd.DataFrame:
    gran = tf.minutes * 60
    end = datetime.now(UTC).replace(second=0, microsecond=0)
    start = end - timedelta(days=days)
    window = timedelta(seconds=gran * 300)
    rows: list[list[float]] = []
    cursor = end
    n_req = 0
    while cursor > start:
        lo = max(start, cursor - window)
        url = (f"https://api.exchange.coinbase.com/products/{product}/candles"
               f"?granularity={gran}&start={lo.strftime('%Y-%m-%dT%H:%M:%SZ')}"
               f"&end={cursor.strftime('%Y-%m-%dT%H:%M:%SZ')}")
        batch = _get_json(url)
        if isinstance(batch, list):
            rows.extend(batch)  # [time, low, high, open, close, volume], newest first
        cursor = lo
        n_req += 1
        if n_req % 40 == 0:
            print(f"    ... {n_req} requests, {len(rows):,} candles so far")
        time.sleep(0.3)  # public rate limit is ~10 req/s; stay far under it
    if not rows:
        raise RuntimeError(f"Coinbase returned no candles for {product} {tf.value}")
    df = pd.DataFrame(rows, columns=["t", "low", "high", "open", "close", "volume"])
    df["ts"] = pd.to_datetime(df["t"], unit="s", utc=True)  # bucket START: left-labelled
    return df.loc[:, ["ts", "open", "high", "low", "close", "volume"]]


# ---------------------------------------------------------------------------
# Yahoo chart API: shallow real futures prices (front contract).
# ---------------------------------------------------------------------------


def fetch_yahoo(yahoo_symbol: str, tf: Timeframe) -> pd.DataFrame:
    interval, rng = ("15m", "60d") if tf is Timeframe.M15 else ("60m", "730d")
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.request.quote(yahoo_symbol)}?interval={interval}&range={rng}")
    data = _get_json(url)
    result = (data or {}).get("chart", {}).get("result") or []
    if not result:
        err = (data or {}).get("chart", {}).get("error")
        raise RuntimeError(f"Yahoo returned no data for {yahoo_symbol}: {err}")
    r0 = result[0]
    ts = r0.get("timestamp") or []
    quote = (r0.get("indicators", {}).get("quote") or [{}])[0]
    df = pd.DataFrame(
        {
            "ts": pd.to_datetime(ts, unit="s", utc=True),
            "open": quote.get("open"),
            "high": quote.get("high"),
            "low": quote.get("low"),
            "close": quote.get("close"),
            "volume": quote.get("volume"),
        }
    )
    df = df.dropna(subset=["open", "high", "low", "close"])
    df["volume"] = df["volume"].fillna(0.0)
    # Yahoo sometimes emits a trailing in-progress bucket; left-labelled bars make it
    # indistinguishable from a completed one at the boundary, so drop the newest bar outright.
    if len(df) > 1:
        df = df.iloc[:-1]
    return df.reset_index(drop=True)


# ---------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--days", type=int, default=1100,
                    help="crypto history depth in days (default 1100, about 3 years)")
    ap.add_argument("--crypto-only", action="store_true", help="skip the Yahoo futures proxies")
    ap.add_argument("--futures-only", action="store_true", help="skip the Coinbase crypto fetch")
    a = ap.parse_args()

    fetched = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    if not a.futures_only:
        print("Coinbase Exchange public candles (real crypto spot, deep history)")
        for product, symbols in CRYPTO_PROXIES.items():
            for tf in TFS:
                # 15m at full depth is thousands of requests for little research gain; cap it.
                days = min(a.days, 450) if tf is Timeframe.M15 else a.days
                print(f"  {product} {tf.value}, {days} days ...")
                df = fetch_coinbase(product, tf, days)
                _store(df, symbols, tf, {
                    "source": f"coinbase-exchange:{product}",
                    "vendor": "Coinbase Exchange public market data (free, keyless)",
                    "proxy_note": f"spot {product} prices standing in for {', '.join(symbols)}",
                    "fetched_utc": fetched,
                    "availability_basis": "DECLARED_ASSUMPTION (history fetch; no per-bar receipt times)",
                })

    if not a.crypto_only:
        print("Yahoo Finance chart API (real futures prices, shallow intraday history)")
        for ysym, sym in YAHOO_PROXIES.items():
            for tf in TFS:
                try:
                    df = fetch_yahoo(ysym, tf)
                except RuntimeError as e:
                    print(f"    {ysym} {tf.value}: SKIPPED ({e})")
                    continue
                _store(df, (sym,), tf, {
                    "source": f"yahoo-chart:{ysym}",
                    "vendor": "Yahoo Finance chart API (free, keyless; ~60d of 15m, ~730d of 1h)",
                    "proxy_note": f"front contract {ysym} prices standing in for {sym}",
                    "fetched_utc": fetched,
                    "availability_basis": "DECLARED_ASSUMPTION (history fetch; no per-bar receipt times)",
                })
                time.sleep(0.5)

    print()
    print("Done. Charts, scans and the Trading Desk use stored real bars automatically;")
    print("anything without stored bars keeps using labelled synthetic data.")
    print("This history is research data. It is not, by itself, promotion evidence.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
