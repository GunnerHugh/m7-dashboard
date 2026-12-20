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

def personal_sources():
    """PERSONAL_CALENDARS secret: a JSON list like config.json's, or plain URLs (one per line)."""
    raw = (os.environ.get("PERSONAL_CALENDARS") or "").strip()
    if not raw or not os.environ.get("CALENDAR_PASSWORD"):
        return []          # never publish personal events without encryption
    if raw.startswith("["):
        return json.loads(raw)
    colors = ["#f5a524", "#2f9be8", "#34c77b", "#e05a7d"]
    return [{"name": "내 일정" if i == 0 else f"내 일정 {i + 1}", "url": u.strip(), "color": colors[i % 4]}
            for i, u in enumerate(raw.splitlines()) if u.strip()]


example = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
cfg = {k: example[k] for k in ("weather_locations", "request_timeout", "calendar_timezone") if k in example}
cfg.update({
    "refresh_seconds": 1800,
    "weather_refresh_seconds": 1800,
    "personal_calendars": personal_sources(),
    "sports_calendars": json.loads(os.environ.get("SPORTS_CALENDARS") or "[]"),
    "exhibition_source": "seoul",
    "seoul_api_key": os.environ.get("SEOUL_API_KEY") or "sample",
})
(ROOT / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")

import fetch_data  # noqa: E402  (reads config.json from ROOT)

ok = fetch_data.collect(fetch_data.config())
print("collect ok:", ok, flush=True)

# Seal personal events before anything is cached or published.
data_path = ROOT / "data.json"
if data_path.exists():
    snapshot = json.loads(data_path.read_text(encoding="utf-8"))
    calendar = snapshot.get("calendar") or {}
    password = os.environ.get("CALENDAR_PASSWORD") or ""
    events = calendar.get("events") or []
    fresh = any(src.get("ok") for src in calendar.get("sources", []))
    if password and cfg["personal_calendars"] and not fresh and calendar.get("locked"):
        print("personal feed failed: keeping the previous sealed events", flush=True)
    elif password and cfg["personal_calendars"]:
        calendar["locked"] = fetch_data.seal({"events": events}, password)
        print("personal events sealed:", len(events), flush=True)
    else:
        calendar.pop("locked", None)
    calendar["events"] = []
    calendar["sources"] = [{"name": s.get("name", ""), "ok": s.get("ok", False)} for s in calendar.get("sources", [])]
    snapshot["calendar"] = calendar
    fetch_data.atomic_json(data_path, snapshot)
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
