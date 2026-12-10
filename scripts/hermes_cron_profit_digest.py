"""Launcher for a Hermes cron job (no-agent mode).

Copy this file into the Hermes scripts directory (%LOCALAPPDATA%\\hermes\\scripts\\)
and create the job with the project's interpreter, for example:

    hermes cron create "0 8 * * *" --no-agent --script hermes_cron_profit_digest.py ^
      --interpreter D:\\Hermes\\hermes-affiliate-automation\\.venv\\Scripts\\python.exe ^
      --deliver telegram --name "hermes-profit-digest"

Set PROJECT_ROOT below if the project lives elsewhere. Add "--alerts-only" to
ARGS to stay silent unless a product should stop or is losing money.
"""

import os
import sys

PROJECT_ROOT = r"D:\Hermes\hermes-affiliate-automation"
ARGS = ["--days", "7"]

os.chdir(PROJECT_ROOT)  # .env and logs/ are resolved from the project root
sys.path.insert(0, PROJECT_ROOT)

from src.affiliate_automation.agent_tools.daily_digest import main  # noqa: E402

raise SystemExit(main(ARGS))
