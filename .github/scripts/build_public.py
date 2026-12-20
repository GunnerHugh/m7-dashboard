"""Build the public GitHub Pages site with real data.

Runs in GitHub Actions. Sports calendar addresses come from the SPORTS_CALENDARS repository
secret (JSON list) and are written only to a temporary config.json that is never published.
The personal calendar is intentionally left out of the public site.
"""
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

example = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
cfg = {k: example[k] for k in ("weather_locations", "request_timeout", "calendar_timezone") if k in example}
cfg.update({
    "refresh_seconds": 1800,
    "weather_refresh_seconds": 1800,
    "personal_calendars": [],
    "sports_calendars": json.loads(os.environ.get("SPORTS_CALENDARS") or "[]"),
    "exhibition_source": "seoul",
    "seoul_api_key": os.environ.get("SEOUL_API_KEY") or "sample",
    "smartthings_token": "",
    "home_devices": [],
})
(ROOT / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")

import fetch_data  # noqa: E402  (reads config.json from ROOT)

ok = fetch_data.collect(fetch_data.config())
print("collect ok:", ok, flush=True)
try:
    logos = fetch_data.update_team_logos(fetch_data.previous_snapshot(), limit=12)
    print("logos:", len(logos), flush=True)
except Exception as exc:  # logos are optional
    print("logos skipped:", type(exc).__name__, flush=True)

site = ROOT / "_site"
shutil.rmtree(site, ignore_errors=True)
site.mkdir()
for name in ("index.html", "data.json", "fetch_status.json", "exhibitions.json", "team_logos.json"):
    if (ROOT / name).exists():
        shutil.copy2(ROOT / name, site / name)
for folder in ("logos", "thumbs"):
    if (ROOT / folder).is_dir():
        shutil.copytree(ROOT / folder, site / folder, ignore=shutil.ignore_patterns("*.tmp", "*.md"))
(site / ".nojekyll").write_text("")
leaked = [p for p in site.rglob("*") if p.name == "config.json"]
assert not leaked, "config.json must never be published"
if not (site / "data.json").exists():
    sys.exit("no data.json: keeping the previous deployment")
