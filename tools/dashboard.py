"""Launch the operator dashboard. Localhost only, token-gated.

    python tools/dashboard.py
    python tools/dashboard.py --ledger ./demo        # view the synthetic demo dataset
    python tools/dashboard.py --port 8899 --no-open

Prints a URL containing a session token generated fresh for this process. Restarting invalidates
any previous link. The server binds ``127.0.0.1`` and rejects any request whose client address is
not a loopback address, so nothing else on the network can reach it, and no data leaves the
machine.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument(
        "--ledger",
        type=str,
        default=None,
        help="directory holding the ledger CSVs (sets TM_LEDGER_ROOT)",
    )
    ap.add_argument("--no-open", action="store_true", help="do not open a browser")
    ap.add_argument("--snapshot", type=str, default=None, help="write state JSON and exit")
    a = ap.parse_args()

    if a.ledger:
        os.environ["TM_LEDGER_ROOT"] = str(Path(a.ledger).resolve())

    import uvicorn

    from tm.config import ledger_root
    from tm.dashboard.app import SESSION_TOKEN, app, write_state_snapshot
    from tm.ledger import store

    if a.snapshot:
        p = write_state_snapshot(Path(a.snapshot))
        print(f"state written to {p}")
        return 0

    n = store.count_rows("decisions.csv")
    gate_on = os.environ.get("FREEDONIA_REQUIRE_LOGIN", "") == "1"
    url = f"http://127.0.0.1:{a.port}/?t={SESSION_TOKEN}" if gate_on \
        else f"http://127.0.0.1:{a.port}/"

    print()
    # ASCII on purpose: the Windows console codepage mangles anything fancier.
    print("  FREEDONIA - trading machine dashboard")
    print(f"  ledger    {ledger_root()}")
    print(f"  decisions {n}")
    if n == 0:
        print()
        print("  The ledger is empty, so most panels will say so rather than render blank frames.")
        print("  To see the dashboard working on synthetic data:")
        print("      TM_LEDGER_ROOT=./demo python tools/make_demo_data.py")
        print("      python tools/dashboard.py --ledger ./demo")
    print()
    if gate_on:
        print("  Open this URL. It contains a one-time session token for this process only:")
        print()
        print(f"      {url}")
        print()
        print(f"  Or open http://127.0.0.1:{a.port}/ and sign in with this session key:")
        print()
        print(f"      {SESSION_TOKEN}")
        print()
        print("  (Set the FREEDONIA_PASSWORD environment variable to also accept a passphrase")
        print("   of your own at the sign-in screen.)")
    else:
        print("  Open:")
        print()
        print(f"      {url}")
        print()
        print("  Sign-in gate is OFF (operator decision). To restore it:")
        print("      setx FREEDONIA_REQUIRE_LOGIN 1   (then restart from a fresh terminal)")
    print()
    print("  Bound to 127.0.0.1. Nothing else on your network can reach it, and no data")
    print("  leaves this machine. Ctrl+C to stop.")
    print()

    if not a.no_open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    _watch_supervising_shell()
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning", access_log=False)
    return 0


def _watch_supervising_shell() -> None:
    """Exit when the native shell that spawned us dies, however it dies.

    The Tauri shell (src-tauri) kills our process tree on a graceful window close, but a
    force-killed shell (Task Manager "End task", taskkill /F) never runs its exit handler.
    When TM_SHELL_PID is set we hold a SYNCHRONIZE handle on that process and exit the moment
    it signals, so no token-bearing loopback service outlives its window either way.
    """
    pid = os.environ.get("TM_SHELL_PID")
    if not pid or sys.platform != "win32":
        return
    import ctypes

    SYNCHRONIZE = 0x0010_0000
    INFINITE = 0xFFFF_FFFF
    handle = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, int(pid))
    if not handle:
        return  # shell already gone or inaccessible; nothing to watch

    def _wait() -> None:
        ctypes.windll.kernel32.WaitForSingleObject(handle, INFINITE)
        os._exit(0)

    threading.Thread(target=_wait, daemon=True, name="shell-watchdog").start()


if __name__ == "__main__":
    raise SystemExit(main())
