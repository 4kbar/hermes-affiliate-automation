"""Start the Hermes local UI against hermes_affiliate_staging and open the browser.

    .venv\\Scripts\\python.exe scripts\\hermes_ui.py [--port 8765] [--no-browser]

The server listens on 127.0.0.1 only. Stop it with Ctrl+C.
See spec/SPEC-local-ui-v1.md.
"""

import os
import sys
from pathlib import Path

PROJECT_ROOT = str(Path(__file__).resolve().parents[1])

os.chdir(PROJECT_ROOT)  # .env, control/ and logs/ are resolved from the project root
sys.path.insert(0, PROJECT_ROOT)
os.environ["DB_NAME"] = "hermes_affiliate_staging"  # before any settings are loaded

from src.affiliate_automation.ui.__main__ import main  # noqa: E402

raise SystemExit(main(sys.argv[1:]))
