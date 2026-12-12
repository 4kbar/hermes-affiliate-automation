"""Hermes Agent MCP launcher: read-only Hermes Affiliate tools over stdio.

Register once (Hermes starts this script as a subprocess; no network port):

    hermes mcp add hermes_affiliate ^
      --command D:\\Hermes\\hermes-affiliate-automation\\.venv\\Scripts\\python.exe ^
      --args D:\\Hermes\\hermes-affiliate-automation\\scripts\\hermes_mcp_server.py

The launcher works from any working directory: it switches to the project root
(where .env, control/ and logs/ live) and always uses hermes_affiliate_staging.
Nothing may be printed to stdout here: stdout carries the MCP protocol.
See spec/SPEC-hermes-mcp-v1.md.
"""

import os
import sys
from pathlib import Path

PROJECT_ROOT = str(Path(__file__).resolve().parents[1])

os.chdir(PROJECT_ROOT)  # .env and logs/ are resolved from the project root
sys.path.insert(0, PROJECT_ROOT)
os.environ["DB_NAME"] = "hermes_affiliate_staging"  # before any settings are loaded

from src.affiliate_automation.agent_tools.server import main  # noqa: E402

raise SystemExit(main())
