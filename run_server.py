"""Windowless Windows task entry point with persistent startup/error logging."""
from __future__ import annotations

import os
import sys
import traceback
from datetime import datetime
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parent
    os.chdir(root)
    log_dir = root / 'data' / 'logs'
    log_dir.mkdir(parents=True, exist_ok=True)
    # pythonw has no console streams. Set these before importing Streamlit.
    with (log_dir / 'server.log').open('a', encoding='utf-8', buffering=1) as log:
        sys.stdout = sys.stderr = log
        print(f'\n[{datetime.now().isoformat(timespec="seconds")}] Starting EchoMind; PID {os.getpid()}')
        try:
            import uvicorn
            from api import app
            uvicorn.run(app, host='127.0.0.1', port=5173)
        except SystemExit as error:
            print(f'EchoMind exited: {error.code}')
            return error.code if isinstance(error.code, int) else int(error.code is not None)
        except Exception:
            traceback.print_exc()
            return 1
        finally:
            sys.stdout = sys.__stdout__
            sys.stderr = sys.__stderr__
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
