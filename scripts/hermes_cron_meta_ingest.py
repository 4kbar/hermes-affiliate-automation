"""Hermes cron launcher: meta-ingest. Ingestion Meta ke staging (MENULIS staging); diam bila berhasil.

Tahap: pilot — daftarkan hanya setelah pilot dimulai dan dengan persetujuan terpisah.

Copy this file into the Hermes scripts directory (%LOCALAPPDATA%\\hermes\\scripts\\)
and create the job with the project's interpreter:

    hermes cron create "0 7,13,19 * * *" --no-agent --script hermes_cron_meta_ingest.py ^
      --interpreter D:\\Hermes\\hermes-affiliate-automation\\.venv\\Scripts\\python.exe ^
      --deliver telegram --no-wrap-response --name "hermes-meta-ingest"

Use --deliver local instead of telegram to keep output on this computer only
(visible in `hermes cron runs`). The job always uses hermes_affiliate_staging.
See docs/PILOT_RUNBOOK.md, section "Jadwal cron".
"""

import os
import sys

PROJECT_ROOT = r"D:\Hermes\hermes-affiliate-automation"
JOB = "meta-ingest"

os.chdir(PROJECT_ROOT)  # .env and logs/ are resolved from the project root
sys.path.insert(0, PROJECT_ROOT)
os.environ["DB_NAME"] = "hermes_affiliate_staging"  # before any settings are loaded

from src.affiliate_automation.agent_tools.cron_jobs import main  # noqa: E402

raise SystemExit(main([JOB]))
