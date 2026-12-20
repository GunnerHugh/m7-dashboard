#!/usr/bin/env python3
"""M7 collector. Python 3.9+, standard library only; atomic last-good snapshots."""
import argparse
import calendar
import json
import math
import os
from pathlib import Path
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9), "KST")
MAX_BYTES = 8 * 1024 * 1024


def read_json(path):
    with open(path, encoding="utf-8-sig") as stream:
        return json.load(stream)


def config():
    return read_json(BASE / ("config.json" if (BASE / "config.json").exists() else "config.example.json"))


def save_config(cfg):
    """Write config.json atomically and keep it owner-only (it holds the token and private ICS URLs)."""
    path = BASE / "config.json"
    atomic_json(path, cfg)
    os.chmod(path, 0o600)


def atomic_json(path, value):
    temp = path.with_suffix(path.suffix + ".tmp")
    with open(temp, "w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def download(url, timeout=12):
    url = re.sub(r"^webcal://", "https://", url, flags=re.I)
    if urlsplit(url).scheme != "https":
        raise ValueError("HTTPS 또는 webcal URL이 필요합니다")
    request = Request(url, headers={"User-Agent": "M7Dashboard/1.0", "Accept": "*/*"})
    with urlopen(request, timeout=timeout) as response:
        if urlsplit(response.url).scheme != "https":
            raise ValueError("HTTPS가 아닌 리디렉션")
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("응답 크기 제한 초과")
    return raw.decode("utf-8-sig")


DEFAULT_LOCATIONS = [{"name": "구로구 개봉동", "latitude": 37.4936, "longitude": 126.8556},
                     {"name": "수원 광교", "latitude": 37.2885, "longitude": 127.0512}]


def weather_locations(cfg):
    rows = cfg.get("weather_locations")
    if isinstance(rows, list) and rows:
        return rows
    if "latitude" in cfg and "longitude" in cfg:
        return [{"name": cfg.get("location_name", "서울"), "latitude": cfg["latitude"], "longitude": cfg["longitude"]}]
    return DEFAULT_LOCATIONS


def fetch_weather(cfg, now, location=None):
    location = location or weather_locations(cfg)[0]
    query = urlencode({"latitude": location["latitude"],
                       "longitude": location["longitude"],
                       "timezone": "Asia/Seoul", "past_days": 1, "forecast_days": 2,
                       "current": "temperature_2m,apparent_temperature,weather_code",
                       "hourly": "temperature_2m,precipitation_probability,weather_code"})
    raw = json.loads(download("https://api.open-meteo.com/v1/forecast?" + query,
                              cfg.get("request_timeout", 12)))
    current, hourly = raw["current"], raw["hourly"]
    times, temps, rain = (hourly[k] for k in ("time", "temperature_2m", "precipitation_probability"))
    if not times or not (len(times) == len(temps) == len(rain)):
        raise ValueError("날씨 시계열 불완전")
    for value in [current["temperature_2m"], current["apparent_temperature"]] + temps + rain:
        if not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("날씨 값 누락")
    today = now.date().isoformat()
    yesterday = (now.date() - timedelta(days=1)).isoformat()
    codes = hourly.get("weather_code") or []
    codes = codes if len(codes) == len(times) else [None] * len(times)  # icons are optional
    rows = [{"time": t, "temperature": v, "rain": p, "code": c} for t, v, p, c in zip(times, temps, rain, codes)]
    today_rows = [r for r in rows if r["time"].startswith(today)]
    yesterday_rows = [r for r in rows if r["time"].startswith(yesterday)]
    key = now.strftime("%Y-%m-%dT%H:00")
    prev_key = (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:00")
    lookup = dict(zip(times, temps))
    if len(today_rows) != 24 or len(yesterday_rows) != 24 or key not in lookup or prev_key not in lookup:
        raise ValueError("날씨 날짜 범위 불일치")
    # Compare equivalent hourly model values, not current vs yesterday's daily mean.
    probability = max(r["rain"] for r in today_rows if int(r["time"][11:13]) >= now.hour)
    return {"temperature": current["temperature_2m"], "feels": current["apparent_temperature"],
            "code": current["weather_code"], "observed_at": current["time"],
            "delta": round(lookup[key] - lookup[prev_key], 1), "rain": probability,
            "umbrella": probability >= 40, "today": today_rows, "yesterday": yesterday_rows,
            "forecast": [r for r in today_rows if int(r["time"][11:13]) in (9, 12, 15, 18, 21)],
            "upcoming": [r for r in rows if r["time"] >= key][:24],
            "name": location.get("name", ""), "fetched_at": now.isoformat()}


def fetch_all_weather(cfg, now, previous=None):
    """Each location is isolated: a failed one keeps its previous value."""
    old = {w.get("name"): w for w in (previous or []) if isinstance(w, dict)}
    result, failed = [], []
    for location in weather_locations(cfg):
        try:
            result.append(fetch_weather(cfg, now, location))
        except Exception:
            failed.append(location.get("name", "?"))
            if location.get("name") in old:
                result.append(dict(old[location.get("name")], stale=True))
    if not result:
        raise ValueError("날씨 수집 실패")
    return result, failed


def tz_for(name):
    name = name.strip('"')
    if name in ("Asia/Seoul", "KST"):
        return KST
    if name in ("UTC", "Etc/UTC", "GMT"):
        return timezone.utc
    return ZoneInfo(name)  # macOS supplies the IANA database; unknown zones fail closed.


def ical_date(value, params, default_zone):
    if re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value, "%Y%m%d").replace(tzinfo=tz_for(default_zone)), True
    zone = timezone.utc if value.endswith("Z") else tz_for(params.get("TZID", default_zone))
    return datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S").replace(tzinfo=zone), False


def unescape(value):
    return re.sub(r"\\([nN,;\\])", lambda m: "\n" if m[1] in "nN" else m[1], value)


def ical_duration(value):
    match = re.fullmatch(r"\+?P(?:(\d+)W|(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?)", value)
    if not match or not any(match.groups()):
        raise ValueError("잘못된 DURATION")
    weeks, days, hours, minutes, seconds = (int(v or 0) for v in match.groups())
    return timedelta(weeks=weeks, days=days, hours=hours, minutes=minutes, seconds=seconds)


def properties(text):
    text = re.sub(r"\r?\n[ \t]", "", text)
    lines = text.replace("\r\n", "\n").splitlines()
    if "BEGIN:VCALENDAR" not in lines or "END:VCALENDAR" not in lines:
        raise ValueError("유효한 VCALENDAR가 아닙니다")
    events, event, nested = [], None, 0
    for line in lines:
        if line == "BEGIN:VEVENT":
            if event is not None:
                raise ValueError("중첩 VEVENT")
            event, nested = {}, 0
        elif line == "END:VEVENT":
            if event is None:
                raise ValueError("VEVENT 종료 오류")
            events.append(event)
            event = None
        elif event is not None:
            if line.startswith("BEGIN:"):
                nested += 1
            elif line.startswith("END:"):
                nested -= 1
            elif not nested and ":" in line:
                # Colons within quoted parameter values are not delimiters.
                match = re.match(r'((?:[^:"]|"[^"]*")*):(.*)$', line)
                if not match:
                    raise ValueError("ICS 속성 오류")
                head, value = match.groups()
                fields = re.split(r';(?=(?:[^"]*"[^"]*")*[^"]*$)', head)
                params = dict(x.split("=", 1) for x in fields[1:] if "=" in x)
                event.setdefault(fields[0].upper(), []).append((params, value))
    if event is not None:
        raise ValueError("잘린 VEVENT")
    return events


def first(event, key, default=""):
    return event.get(key, [({}, default)])[0][1]


def occurrence_starts(event, start, until, default_zone):
    """Bounded common RFC5545 subset; reject unsupported rules instead of guessing."""
    values = {start}
    for params, text in event.get("RDATE", []):
        for value in text.split(","):
            values.add(ical_date(value, params, default_zone)[0])
    if "RRULE" in event:
        rule = dict(x.split("=", 1) for x in first(event, "RRULE").split(";"))
        allowed = {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY", "BYMONTHDAY", "BYMONTH", "WKST"}
        if set(rule) - allowed or rule.get("FREQ") not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY"):
            raise ValueError("지원하지 않는 반복 규칙")
        days = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
        byday = rule.get("BYDAY", "").split(",") if rule.get("BYDAY") else []
        if any(x not in days for x in byday) or (byday and rule["FREQ"] in ("MONTHLY", "YEARLY")):
            raise ValueError("월/년 BYDAY 및 서수 BYDAY는 미지원")
        interval = int(rule.get("INTERVAL", 1))
        count = int(rule.get("COUNT", 100000))
        if interval < 1 or count < 1 or ("COUNT" in rule and "UNTIL" in rule):
            raise ValueError("잘못된 반복 범위")
        stop = min(until, ical_date(rule["UNTIL"], {}, default_zone)[0]) if "UNTIL" in rule else until
        months = [int(x) for x in rule.get("BYMONTH", "").split(",") if x]
        mdays = [int(x) for x in rule.get("BYMONTHDAY", "").split(",") if x]
        if any(x < 1 or x > 12 for x in months) or any(x == 0 or abs(x) > 31 for x in mdays):
            raise ValueError("잘못된 반복 날짜")
        week_start = days.index(rule.get("WKST", "MO"))
        anchor = start.date() - timedelta(days=(start.weekday() - week_start) % 7)
        cursor, found, steps = start, 1, 0
        while cursor < stop and found < count:
            cursor += timedelta(days=1)
            steps += 1
            if steps > 73050:
                raise ValueError("반복 확장 한도 초과 (200년)")
            if cursor > stop:
                break
            diff = (cursor.date() - start.date()).days
            month_diff = (cursor.year - start.year) * 12 + cursor.month - start.month
            freq = rule["FREQ"]
            match = {"DAILY": diff % interval == 0,
                     "WEEKLY": ((cursor.date() - anchor).days // 7) % interval == 0,
                     "MONTHLY": month_diff % interval == 0,
                     "YEARLY": (cursor.year - start.year) % interval == 0}[freq]
            if months and cursor.month not in months:
                match = False
            if freq == "YEARLY" and not months and cursor.month != start.month:
                match = False
            if mdays:
                last = calendar.monthrange(cursor.year, cursor.month)[1]
                if cursor.day not in [x if x > 0 else last + x + 1 for x in mdays]:
                    match = False
            elif freq in ("MONTHLY", "YEARLY") and cursor.day != start.day:
                match = False
            if byday and days[cursor.weekday()] not in byday:
                match = False
            elif freq == "WEEKLY" and not byday and cursor.weekday() != start.weekday():
                match = False
            if match:
                found += 1
                values.add(cursor)
    for params, text in event.get("EXDATE", []):
        for value in text.split(","):
            values.discard(ical_date(value, params, default_zone)[0])
    return values


def parse_ics(text, source, now, end, default_zone="Asia/Seoul", window_start=None, strict=True, skipped=None):
    """strict=True raises on any unsupported VEVENT (tests); the collector uses strict=False."""
    skipped = [] if skipped is None else skipped
    lower = window_start or now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    latest = {}
    for event in properties(text):
        try:
            if not first(event, "UID"):
                raise ValueError("UID 없는 일정")
            if "EXRULE" in event or len(event.get("RRULE", [])) > 1:
                raise ValueError("EXRULE/복수 RRULE 미지원")
            if any(p.get("RANGE") for p, _ in event.get("RECURRENCE-ID", [])):
                raise ValueError("THISANDFUTURE 예외 미지원")
            rid = None
            if "RECURRENCE-ID" in event:
                p, v = event["RECURRENCE-ID"][0]
                rid = ical_date(v, p, default_zone)[0]
            key = (first(event, "UID"), rid)
            rank = (int(first(event, "SEQUENCE", "0")), first(event, "DTSTAMP"))
        except (ValueError, KeyError) as exc:
            if strict:
                raise
            skipped.append(type(exc).__name__)
            continue
        if key not in latest or rank >= latest[key][0]:
            latest[key] = (rank, event)
    overrides = {key for key in latest if key[1] is not None}
    result = []
    for (uid, rid), (_, event) in latest.items():
        try:
            result.extend(expand_event(uid, rid, event, overrides, source, end, lower, default_zone))
        except (ValueError, KeyError) as exc:
            # One unsupported/broken VEVENT must not hide the rest of the feed.
            if strict:
                raise
            skipped.append(type(exc).__name__)
    return sorted(result, key=lambda e: e["start"])


def expand_event(uid, rid, event, overrides, source, end, lower, default_zone):
    result = []
    if first(event, "STATUS") == "CANCELLED":
        return result
    if "DTSTART" not in event:
        raise ValueError("DTSTART 없는 일정")
    params, value = event["DTSTART"][0]
    start, all_day = ical_date(value, params, default_zone)
    finish = start + (timedelta(days=1) if all_day else timedelta(0))
    if "DURATION" in event:
        if "DTEND" in event:
            raise ValueError("DTEND와 DURATION 동시 지정")
        finish = start + ical_duration(first(event, "DURATION"))
    if "DTEND" in event:
        p, v = event["DTEND"][0]
        finish = ical_date(v, p, default_zone)[0]
    duration = finish - start
    if duration < timedelta(0):
        raise ValueError("일정 종료가 시작보다 빠릅니다")
    for occurrence in occurrence_starts(event, start, end, default_zone):
        if rid is None and (uid, occurrence) in overrides:
            continue
        final = occurrence + duration
        if occurrence >= end or (final <= lower and occurrence < lower):
            continue
        result.append({"id": uid + "@" + occurrence.isoformat(),
                       "title": unescape(first(event, "SUMMARY", "제목 없음")),
                       "location": unescape(first(event, "LOCATION")),
                       "start": occurrence.astimezone(KST).isoformat(),
                       "end": final.astimezone(KST).isoformat(), "all_day": all_day,
                       "calendar": source["name"], "color": source.get("color", "#a797ee")})
    return result


def fetch_calendars(cfg, key, now, previous=None):
    """Per-source isolation: a failing feed keeps its last good events, others still refresh."""
    events, sources = [], []
    sports = key == "sports_calendars"
    end = now + timedelta(days=14 if sports else 62)
    old_events = (previous or {}).get("events", []) if isinstance(previous, dict) else []
    for source in cfg.get(key, []):
        url = source.get("url", "").strip()
        row = {"name": source["name"], "configured": bool(url)}
        sources.append(row)
        if not url:
            continue
        skipped = []
        try:
            parsed = parse_ics(download(url, cfg.get("request_timeout", 12)), source, now, end,
                               cfg.get("calendar_timezone", "Asia/Seoul"), now if sports else None,
                               strict=False, skipped=skipped)
        except Exception as exc:
            # Never record exception text: it may contain the private ICS URL.
            row.update(ok=False, error=type(exc).__name__)
            events.extend(e for e in old_events if e.get("calendar") == source["name"])
            continue
        row.update(ok=True, skipped=len(skipped))
        events.extend(e for e in parsed if not sports or now <= datetime.fromisoformat(e["start"]) < end)
    return {"events": sorted(events, key=lambda e: e["start"]), "sources": sources,
            "synced": any(s.get("ok") for s in sources)}


def fetch_exhibitions(cfg, now):
    """Replace only this adapter to integrate a future public exhibition API."""
    rows = read_json(BASE / "exhibitions.json")
    if not isinstance(rows, list):
        raise ValueError("전시 목록 형식 오류")
    for row in rows:
        datetime.strptime(row["end"], "%Y-%m-%d")
        if not row.get("title") or not row.get("museum"):
            raise ValueError("전시 필수값 누락")
    return rows


def previous_snapshot():
    try:
        value = read_json(BASE / "data.json")
        return value if isinstance(value, dict) and value.get("version") == 1 else {}
    except (OSError, ValueError):
        return {}


def collect(cfg, now=None, only=None):
    """Section-level last-good fallback. data.json is only replaced when weather is available
    (fresh or cached); any failed section keeps its previous value instead of blanking.
    only={"weather"} refreshes weather alone and carries every other section over."""
    now = now or datetime.now(KST)
    previous = previous_snapshot()
    failed = []
    sections = {}

    def weather_step():
        rows, bad = fetch_all_weather(cfg, now, previous.get("weather_locations"))
        if bad:
            failed.append("weather(" + ", ".join(bad) + ")")
        return rows

    steps = (("weather_locations", weather_step),
             ("calendar", lambda: fetch_calendars(cfg, "personal_calendars", now, previous.get("calendar"))),
             ("sports", lambda: fetch_calendars(cfg, "sports_calendars", now, previous.get("sports"))),
             ("exhibitions", lambda: fetch_exhibitions(cfg, now)))
    for name, step in steps:
        if only and name.split("_")[0] not in only:
            if name in previous:
                sections[name] = previous[name]
            continue
        try:
            sections[name] = step()
            if name in ("calendar", "sports") and any(s.get("ok") is False for s in sections[name].get("sources", [])):
                failed.append(name)
        except Exception:
            # Never log exception text: upstream errors may contain a private ICS URL.
            failed.append(name.split("_")[0])
            if name in previous:
                sections[name] = previous[name]
    status = {"ok": not failed, "attempted_at": now.isoformat()}
    if failed:
        status.update(stage=", ".join(failed), message="일부 수집 실패 · 해당 항목은 이전 캐시 유지")
    try:
        if not sections.get("weather_locations"):
            status.update(ok=False, message="날씨 수집 실패 · 기존 data.json 유지")
            print("수집 실패:", status.get("stage", "weather"), "(기존 data.json 보존)", flush=True)
            return False
        empty = {"events": [], "sources": [], "synced": False}
        data = {"version": 1, "updated_at": now.isoformat(),
                "weather_updated_at": now.isoformat() if not only or "weather" in only else previous.get("weather_updated_at"),
                "refresh_seconds": max(60, int(cfg.get("refresh_seconds", 900))),
                "weather_refresh_seconds": weather_interval(cfg),
                "weather": sections["weather_locations"][0], "weather_locations": sections["weather_locations"],
                "calendar": sections.get("calendar", empty), "sports": sections.get("sports", empty),
                "exhibitions": sections.get("exhibitions", []), "failed_sections": failed}
        atomic_json(BASE / "data.json", data)
        print("수집 완료" if not failed else "부분 수집 (이전 캐시 유지: " + status["stage"] + ")",
              "[날씨만]" if only else "", now.isoformat(), flush=True)
        return not failed
    finally:
        atomic_json(BASE / "fetch_status.json", status)


def weather_interval(cfg):
    return max(60, int(cfg.get("weather_refresh_seconds", 300)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--loop", action="store_true")
    parser.add_argument("--weather-only", action="store_true")
    args = parser.parse_args()
    last_full = 0.0
    while True:
        delay = 300
        try:
            cfg = config()
            full_every = max(60, int(cfg.get("refresh_seconds", 900)))
            delay = min(weather_interval(cfg), full_every)
            full = not args.weather_only and time.monotonic() - last_full >= full_every - 1
            ok = collect(cfg, only=None if full else {"weather"})
            if full:
                last_full = time.monotonic()
        except Exception as exc:
            print("설정/저장 오류:", type(exc).__name__, flush=True)
            ok = False
        if not args.loop:
            return 0 if ok else 1
        time.sleep(delay)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        pass
