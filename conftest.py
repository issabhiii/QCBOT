"""Pytest bootstrap: ensure the project root is importable as ``backend``."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Fast test defaults — enterprise QC matrix/lighthouse off in unit tests
os.environ.setdefault("QA_ENABLE_LIGHTHOUSE", "false")
os.environ.setdefault("QA_DEVICES", "desktop")
os.environ.setdefault("QA_BROWSERS", "chromium")
os.environ.setdefault("QA_REPORT_MODE", "high_trust")
os.environ.setdefault("QA_GROUP_BROKEN_ASSETS", "true")
os.environ.setdefault("QA_MAX_CONTENT_FINDINGS", "10")
os.environ.setdefault("QA_ENABLE_VISUAL_SUGGESTIONS", "false")
