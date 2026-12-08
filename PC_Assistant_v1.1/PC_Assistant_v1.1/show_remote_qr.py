"""
Open / print the phone-remote QR.
Run while assistant is up, or standalone (starts remote server briefly).

  python show_remote_qr.py
"""

from __future__ import annotations

import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> int:
    try:
        from config import ASSISTANT_NAME
    except Exception:
        ASSISTANT_NAME = "PC Assistant"

    from remote.remote_server import get_remote_server

    server = get_remote_server(assistant_name=ASSISTANT_NAME)
    url = server.start()
    path = server.save_qr_file()
    print()
    print("Phone Remote URL:")
    print(" ", url)
    print()
    if path:
        print("QR saved:", path)
        try:
            webbrowser.open(path.as_uri())
        except Exception:
            pass
    print()
    print(server.make_qr_ascii())
    print()
    print("Phone e QR scan koro (same Wi-Fi). Ctrl+C to stop this helper.")
    try:
        while server.is_running:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
