"""Settings from the local .env file (never hardcoded, never committed)."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _get(name, default=""):
    return (os.getenv(name) or default).strip()


def _num(name, default):
    try:
        return float(_get(name, str(default)))
    except ValueError:
        return float(default)


DATAFORSEO_LOGIN = _get("DATAFORSEO_LOGIN")
DATAFORSEO_PASSWORD = _get("DATAFORSEO_PASSWORD")
PLACES_KEY = _get("GOOGLE_PLACES_API_KEY")
SERVICE_ACCOUNT_FILE = _get("GOOGLE_SERVICE_ACCOUNT_FILE")
SHEET_ID = _get("GOOGLE_SHEET_ID")

TRAFFIC_LOW_MAX = _num("TRAFFIC_LOW_MAX", 200)
TRAFFIC_MEDIUM_MAX = _num("TRAFFIC_MEDIUM_MAX", 1000)
REVIEW_MAX = int(_num("REVIEW_MAX", 150))
HIBU_TENURE_MAX_MONTHS = int(_num("HIBU_TENURE_MAX_MONTHS", 18))
MULTIPAGE_MIN_PAGES = int(_num("MULTIPAGE_MIN_PAGES", 5))
ADS_DELAY_MIN = _num("ADS_DELAY_MIN", 5)
ADS_DELAY_MAX = _num("ADS_DELAY_MAX", 10)
CHROMIUM_PATH = _get("CHROMIUM_PATH")

OUTPUT_DIR = ROOT / "output"
LOG_DIR = ROOT / "logs"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


def launch_kwargs():
    kw = {"headless": True}
    if CHROMIUM_PATH:
        kw["executable_path"] = CHROMIUM_PATH
        kw["args"] = ["--no-sandbox"]
    return kw
