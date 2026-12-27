#!/usr/bin/env python3
"""M7 collector. Python 3.9+, standard library only; atomic last-good snapshots."""
import argparse
import base64
import hashlib
import hmac
import shutil
import subprocess
import unicodedata
import calendar
import json
import math
import os
from pathlib import Path
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode, urlsplit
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


LEAGUES = (("champions league", "CHAMPIONS LEAGUE"), ("europa league", "EUROPA LEAGUE"),
           ("conference league", "CONFERENCE LEAGUE"), ("premier league", "PREMIER LEAGUE"),
           ("laliga", "LA LIGA"), ("la liga", "LA LIGA"), ("serie a", "SERIE A"), ("bundesliga", "BUNDESLIGA"),
           ("ligue 1", "LIGUE 1"), ("copa del rey", "COPA DEL REY"), ("fa cup", "FA CUP"), ("carabao", "EFL CUP"),
           ("efl cup", "EFL CUP"), ("league cup", "EFL CUP"), ("dfb-pokal", "DFB-POKAL"), ("dfb pokal", "DFB-POKAL"),
           ("coppa italia", "COPPA ITALIA"), ("supercopa", "SUPERCOPA"), ("supercoppa", "SUPERCOPPA"),
           ("club world cup", "CLUB WORLD CUP"), ("formula 1", "FORMULA 1"), ("grand prix", "FORMULA 1"),
           ("friendly", "FRIENDLY"), ("kbo", "KBO"), ("v-league", "V-LEAGUE"), ("nba", "NBA"))


def detect_league(event, source):
    """Competition from the event's own text (summary, then the start of its description), else the feed default."""
    for text in (first(event, "SUMMARY"), first(event, "CATEGORIES"), first(event, "DESCRIPTION")[:240]):
        low = unescape(text).lower()
        for key, label in LEAGUES:
            if key in low:
                return label
    return source.get("league") or source.get("name", "")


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
                       "calendar": source["name"], "league": detect_league(event, source),
                       "color": source.get("color", "#a797ee")})
    return result


# Competitions without a subscribable calendar: ESPN's public scoreboard, one request per month.
SPORTS_LEAGUES = ({"name": "ACL ELITE", "espn": "soccer/afc.champions", "color": "#4f7fd9"},
                  {"name": "ACL TWO", "espn": "soccer/afc.cup", "color": "#d99a3d"})


def league_events(league, now, end, timeout):
    if not re.fullmatch(r"[a-z]+/[a-z0-9.]+", league["espn"]):
        raise ValueError("리그 코드 오류")
    rows = {}
    for month in sorted({d.astimezone(timezone.utc).strftime("%Y%m") for d in (now, end)}):
        url = f"https://site.api.espn.com/apis/site/v2/sports/{league['espn']}/scoreboard?dates={month}"
        for event in json.loads(fetch_text(url, timeout)).get("events", []):
            start = datetime.fromisoformat(event["date"].replace("Z", "+00:00")).astimezone(KST)
            status = event.get("status", {}).get("type", {}).get("name", "")
            if not now <= start < end or status in ("STATUS_POSTPONED", "STATUS_CANCELED"):
                continue
            match = event["competitions"][0]
            sides = {c.get("homeAway"): c["team"] for c in match["competitors"]}
            names = {k: str(sides[k].get("displayName", "")).strip()[:60] for k in ("home", "away")}
            rows[event["id"]] = {
                "id": f"espn-{event['id']}", "title": f"{names['home']} vs {names['away']}",
                "location": str((match.get("venue") or {}).get("fullName") or ""),
                "start": start.isoformat(), "end": (start + timedelta(hours=2)).isoformat(), "all_day": False,
                "calendar": league["name"], "league": league["name"], "color": league["color"],
                "badges": {names[k]: sides[k]["logo"] for k in names
                           if str(sides[k].get("logo", "")).startswith("https://a.espncdn.com/")}}
    return list(rows.values())


# Followed Korean clubs (keys of KOREAN_CLUBS); config "korean_clubs" overrides, [] turns this off.
MY_KOREAN_CLUBS = ("Kiwoom Heroes", "Doosan Bears", "FC Seoul", "Suwon Samsung Bluewings")


def months_between(now, end):
    return sorted({(d.year, d.month) for d in (now, end)})


def korean_match(feed, league, color, home, away, start, place, now, end, clubs):
    """One fixture row if a followed club plays inside the window, else None."""
    sides = [CLUB_ALIASES.get(n, n) for n in (home, away)]
    if not now <= start < end or not set(sides) & set(clubs):
        return None
    names = [KOREAN_CLUBS[c].split("|")[0] if c in KOREAN_CLUBS else c for c in sides]
    return {"id": f"{feed}-{start:%Y%m%d%H%M}-{'-'.join(names)}", "title": " vs ".join(names), "location": place,
            "start": start.isoformat(), "end": (start + timedelta(hours=3 if feed == "KBO" else 2)).isoformat(),
            "all_day": False, "calendar": feed, "league": league, "color": color}


def kbo_events(clubs, now, end, timeout):
    """KBO's own schedule. The day cell appears only on the first game of each day."""
    rows = []
    for year, month in months_between(now, end):
        form = {"leId": 1, "srIdList": "0,1,3,4,5,7,8,9,6", "seasonId": year, "gameMonth": f"{month:02d}", "teamId": ""}
        body = fetch_text("https://www.koreabaseball.com/ws/Schedule.asmx/GetScheduleList", timeout, data=form,
                          referer="https://www.koreabaseball.com/Schedule/Schedule.aspx")
        day = None
        for row in json.loads(body)["rows"]:
            cells = [plain(c.get("Text")) for c in row["row"]]
            found = re.match(r"(\d{2})\.(\d{2})\(", cells[0])
            if found:
                day, cells = (int(found.group(1)), int(found.group(2))), cells[1:]
            clock = re.fullmatch(r"(\d{1,2}):(\d{2})", cells[0])
            teams = re.fullmatch(r"(\S+)\s+(?:\d+\s+)?vs(?:\s+\d+)?\s+(\S+)", cells[1]) if len(cells) > 2 else None
            if not (day and clock and teams) or "취소" in cells[-1] or "사정" in cells[-1]:
                continue
            start = datetime(year, *day, int(clock.group(1)), int(clock.group(2)), tzinfo=KST)
            rows.append(korean_match("KBO", "KBO", "#3f6fb5", teams.group(2), teams.group(1), start, cells[-2],
                                     now, end, clubs))               # KBO lists away first
    return [r for r in rows if r]


def kleague_events(clubs, now, end, timeout):
    """K League's own schedule, divisions 1 and 2 (a club can move between them)."""
    rows = []
    for year, month in months_between(now, end):
        for division in (1, 2):
            body = fetch_text("https://www.kleague.com/getScheduleList.do", timeout,
                              data={"leagueId": str(division), "year": str(year), "month": f"{month:02d}"}, as_json=True)
            for game in json.loads(body)["data"].get("scheduleList") or []:
                try:
                    start = datetime.strptime(f"{game['gameDate']} {game['gameTime']}", "%Y.%m.%d %H:%M").replace(tzinfo=KST)
                except (KeyError, ValueError):        # kick-off not fixed yet
                    continue
                rows.append(korean_match("K LEAGUE", f"K LEAGUE {division}", "#c8443c", game.get("homeTeamName") or "",
                                         game.get("awayTeamName") or "", start, game.get("fieldName") or "",
                                         now, end, clubs))
    return [r for r in rows if r]


def extra_feeds(cfg):
    """(name, reader(now, end, timeout)) for every competition that has no calendar to subscribe to."""
    feeds = [(lg["name"], lambda *a, lg=lg: league_events(lg, *a)) for lg in cfg.get("sports_leagues", SPORTS_LEAGUES)]
    clubs = cfg.get("korean_clubs", MY_KOREAN_CLUBS)
    if clubs:
        feeds += [("K LEAGUE", lambda *a: kleague_events(clubs, *a)), ("KBO", lambda *a: kbo_events(clubs, *a))]
    return feeds


def fetch_calendars(cfg, key, now, previous=None):
    """Per-source isolation: a failing feed keeps its last good events, others still refresh."""
    events, sources = [], []
    sports = key == "sports_calendars"
    end = now + timedelta(days=14 if sports else 186)
    # Personal: from the first day of last month, so the month grid can step back one month.
    prev_month = (now.replace(day=1) - timedelta(days=1)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    old_events = (previous or {}).get("events", []) if isinstance(previous, dict) else []
    for source in cfg.get(key, []):
        url = source.get("url", "").strip()
        row = {"name": source["name"], "configured": bool(url), "league": source.get("league", "")}
        sources.append(row)
        if not url:
            continue
        skipped = []
        try:
            parsed = parse_ics(download(url, cfg.get("request_timeout", 12)), source, now, end,
                               cfg.get("calendar_timezone", "Asia/Seoul"), now if sports else prev_month,
                               strict=False, skipped=skipped)
        except Exception as exc:
            # Never record exception text: it may contain the private ICS URL.
            row.update(ok=False, error=type(exc).__name__)
            events.extend(e for e in old_events if e.get("calendar") == source["name"])
            continue
        row.update(ok=True, skipped=len(skipped))
        events.extend(e for e in parsed if not sports or now <= datetime.fromisoformat(e["start"]) < end)
    for name, reader in extra_feeds(cfg) if sports else ():
        row = {"name": name, "configured": True, "league": name, "ok": True}
        sources.append(row)
        try:
            events.extend(reader(now, end, cfg.get("request_timeout", 12)))
        except Exception as exc:
            row.update(ok=False, error=type(exc).__name__)
            events.extend(e for e in old_events if e.get("calendar") == name)
    return {"events": sorted(events, key=lambda e: e["start"]), "sources": sources,
            "synced": any(s.get("ok") for s in sources)}


HOLIDAY_ICS = "https://calendar.google.com/calendar/ical/ko.south_korea%23holiday%40group.v.calendar.google.com/public/basic.ics"


def fetch_holidays(cfg, now):
    """Korean public holidays (incl. substitute holidays) from Google's public holiday calendar.
    Only days whose description starts with 공휴일 count; 기념일 (observances) are left out."""
    text = download(cfg.get("holiday_calendar_url") or HOLIDAY_ICS, cfg.get("request_timeout", 12))
    rows = {}
    for event in properties(text):
        start = first(event, "DTSTART")[:8]
        if not re.fullmatch(r"\d{8}", start) or abs(int(start[:4]) - now.year) > 1:
            continue
        if not unescape(first(event, "DESCRIPTION")).strip().startswith("공휴일"):
            continue
        name = unescape(first(event, "SUMMARY")).strip()
        name = re.sub(r"^쉬는 날\s*(.+)$", r"대체공휴일(\1)", name)
        key = f"{start[:4]}-{start[4:6]}-{start[6:]}"
        rows[key] = rows[key] + " · " + name if key in rows and name not in rows[key] else name
    if not rows:
        raise ValueError("공휴일 없음")
    return [{"date": k, "name": v} for k, v in sorted(rows.items())]


EXHIBITION_API = "http://openapi.seoul.go.kr:8088/{key}/json/culturalEventInfo/1/{count}/{code}/"
THUMBS = "thumbs"


def local_exhibitions():
    rows = read_json(BASE / "exhibitions.json")
    if not isinstance(rows, list):
        raise ValueError("전시 목록 형식 오류")
    for row in rows:
        datetime.strptime(row["end"], "%Y-%m-%d")
        if not row.get("title") or not row.get("museum"):
            raise ValueError("전시 필수값 누락")
    return rows


def cache_thumbnail(url, timeout=12):
    """Store a small local copy (CSP allows only same-origin images). sips is a macOS built-in."""
    if not url or not re.match(r"^https?://", url) or not shutil.which("sips"):
        return ""      # the public site (Linux build) shows the remote poster instead
    name = hashlib.sha1(url.encode()).hexdigest()[:16] + ".jpg"
    folder = BASE / THUMBS
    folder.mkdir(exist_ok=True)
    target = folder / name
    if not target.exists():
        request = Request(url, headers={"User-Agent": BROWSER_UA})
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES or not raw[:3] in (b"\xff\xd8\xff", b"\x89PN", b"GIF", b"RIF"):
            return ""
        temp = target.with_suffix(".tmp")
        temp.write_bytes(raw)
        try:
            subprocess.run(["sips", "-s", "format", "jpeg", "-Z", "180", str(temp), "--out", str(target)],
                           check=True, capture_output=True, timeout=20)
            temp.unlink()
        except (OSError, subprocess.SubprocessError):
            os.replace(temp, target)
    return THUMBS + "/" + name


# ── Exhibitions: museum & gallery sites (no API key) + Seoul Open Data + manual list ─────────
# Each venue has its own small reader. A venue whose site fails keeps its last good rows, and
# sites are read at most every exhibition_refresh_seconds (default 6 h) to stay polite.
BROWSER_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36 M7Dashboard/1.2"
EXHIBITION_HOSTS = ("culture.seoul.go.kr", "www.mmca.go.kr", "www.museum.go.kr", "www.leeumhoam.org",
                    "sehwamuseum.org", "www.kukjegallery.com", "www.centrepompidou-hanwha.kr",
                    "image-apma.amorepacific.com", "www.p-city.com", "cdn.imweb.me")
MONTHS = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"), 1)}


def fetch_text(url, timeout=12, data=None, accept="*/*", referer="", as_json=False):
    headers = {"User-Agent": BROWSER_UA, "Accept": accept, "Accept-Language": "ko-KR,ko;q=0.9"}
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        headers["X-Requested-With"] = "XMLHttpRequest"
        data = json.dumps(data).encode() if as_json else urlencode(data).encode()
    if as_json:
        headers["Content-Type"] = "application/json; charset=UTF-8"
    if referer:
        headers["Referer"] = referer
    with urlopen(Request(url, data=data, headers=headers), timeout=timeout) as r:
        return r.read(MAX_BYTES).decode("utf-8", "replace")


def plain(fragment):
    import html as _html
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", fragment or ""))).strip()


def parse_period(text):
    """'2026-12-18~2027-03-31', '2026. 8. 13. – 12. 27.', '2026년 11월 24일 ~ 2027년 1월 9일',
    'November 19, 2026 – January 31, 2027' → (start, end) dates, or None."""
    t = plain(text).lower()
    found = []
    for m in re.finditer(r"(20\d\d)\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})|(?<![\d.])(\d{1,2})\s*[.\-/월]\s*(\d{1,2})(?![\d])"
                         r"|([a-z]{3,9})\.?\s+(\d{1,2}),?\s+(20\d\d)", t):
        if m.group(1):
            found.append((int(m.group(1)), int(m.group(2)), int(m.group(3))))
        elif m.group(6) and m.group(6)[:3] in {k[:3] for k in MONTHS}:
            month = next(v for k, v in MONTHS.items() if k.startswith(m.group(6)[:3]))
            found.append((int(m.group(8)), month, int(m.group(7))))
        elif m.group(4) and found:
            found.append((None, int(m.group(4)), int(m.group(5))))
        if len(found) == 2:
            break
    if len(found) < 2 or found[0][0] is None:
        return None
    try:
        start = datetime(found[0][0], found[0][1], found[0][2]).date()
        y = found[1][0] or start.year
        end = datetime(y, found[1][1], found[1][2]).date()
        if found[1][0] is None and end < start:
            end = end.replace(year=end.year + 1)
    except ValueError:
        return None
    return (start, end) if end >= start else None


def venue_mmca(timeout):
    rows = []
    for page in (1, 2, 3):
        body = json.loads(fetch_text("https://www.mmca.go.kr/exhibitions/AjaxExhibitionList.do", timeout,
                                     {"exhFlag": 1, "searchExhPlaCd": "", "searchExhCd": "", "sort": 1, "pageIndex": page}))
        for x in body.get("exhibitionsList") or []:
            rows.append({"title": x.get("exhTitle"), "museum": "국립현대미술관 " + str(x.get("exhPlaNm") or "").strip(),
                         "start": x.get("exhStDt"), "end": x.get("exhEdDt"),
                         "img": "https://www.mmca.go.kr" + x["exhThumbImg"] if str(x.get("exhThumbImg") or "").startswith("/") else "",
                         "link": "https://www.mmca.go.kr/exhibitions/exhibitionsDetail.do?exhId=" + quote(str(x.get("exhId") or ""))})
        info = body.get("paginationInfo") or {}
        if page >= int(info.get("totalPageCount") or 1):
            break
    return rows


def venue_nmk(timeout):
    base = "https://www.museum.go.kr"
    page = fetch_text(base + "/MUSEUM/contents/M0202010000.do", timeout)
    rows = []
    for li in re.findall(r"<li>\s*<div class=\"img-box\">(.*?)</li>\s*(?=<li>|</ul>)", page, re.S):
        title = re.search(r"<strong>([^<]+)</strong>", li)
        period = re.search(r"기간</strong>\s*<p>([^<]+)</p>", li)
        img = re.search(r'<img src="(/afile/previewThumbnail/[^"]+)"', li)
        link = re.search(r'href="(\?[^"]*exhiSpThemId=\d+[^"]*)"', li)
        if title and period:
            p = parse_period(period.group(1))
            if p:
                rows.append({"title": plain(title.group(1)), "museum": "국립중앙박물관", "start": p[0].isoformat(), "end": p[1].isoformat(),
                             "img": base + img.group(1).replace("&amp;", "&") if img else "",
                             "link": base + "/MUSEUM/contents/M0202010000.do" + link.group(1).replace("&amp;", "&") if link else ""})
    return rows


def venue_leeumhoam(site, found, museum):
    def read(timeout):
        body = json.loads(fetch_text(f"https://www.leeumhoam.org/{site}/exhibition/list?" +
                                     urlencode({"state": 1, "found": found, "limit": 16, "page": 1}), timeout, accept="application/json"))
        return [{"title": x.get("title"), "museum": museum, "start": x.get("startDate"), "end": x.get("endDate"),
                 "img": "https://www.leeumhoam.org/upload/exhibition/" + quote(str(x["image"])) if x.get("image") else "",
                 "link": f"https://www.leeumhoam.org/{site}/exhibition/{x.get('exhibitionSeq')}"} for x in body.get("list") or []]
    return read


def venue_sehwa(timeout):
    page = fetch_text("https://sehwamuseum.org/exhibitions/current-upcoming/", timeout)
    rows = []
    for item in re.split(r'<div class="[^"]*exhibition-loop-item', page)[1:]:
        title = re.search(r"<h2[^>]*>(.*?)</h2>", item, re.S)
        period = re.search(r"<p class=\"gb-headline[^\"]*\"[^>]*>(.*?)</p>", item, re.S)
        link = re.search(r'href="(https://sehwamuseum\.org/exhibition/[^"]+)"', item)
        img = re.search(r'<img[^>]+src="(https://sehwamuseum\.org/wp-content/uploads/[^"]+)"', item)
        p = parse_period(period.group(1)) if period else None
        if title and p:
            rows.append({"title": plain(title.group(1)), "museum": "세화미술관", "start": p[0].isoformat(), "end": p[1].isoformat(),
                         "img": img.group(1) if img else "", "link": link.group(1) if link else ""})
    return rows


def venue_kukje(timeout):
    base = "https://www.kukjegallery.com"
    page = fetch_text(base + "/exhibitions", timeout)
    rows = []
    for item in re.split(r'<div class="page-main-list__item">', page)[1:]:
        link = re.search(r'href="(/exhibitions/view\?seq=\d+)"', item)
        img = re.search(r'<img class="page-main-list-figure__image" src="([^"]+)"', item)
        area = plain(" ".join(re.findall(r'page-main-list-area__title">(.*?)</span>', item, re.S)))
        artists = [plain(a) for a in re.findall(r'page-main-list-artist__name-text">(.*?)</span>', item, re.S)]
        show = plain("".join(re.findall(r'page-main-list-artist__exhibition-text">(.*?)</span>', item, re.S)))
        period = re.search(r'page-main-list-time">(.*?)</span>', item, re.S)
        p = parse_period(period.group(1)) if period else None
        if not p or not (artists or show):
            continue
        who = ", ".join(artists[:2]) + (" 외" if len(artists) > 2 else "")
        title = f"{who}: {show}" if who and show else (show or who)
        city = {"seoul": "서울", "busan": "부산"}.get(area.split(" ")[0].lower(), area.split(" ")[0]) if area else ""
        rows.append({"title": title, "museum": "국제갤러리" + (" " + city if city else ""),
                     "start": p[0].isoformat(), "end": p[1].isoformat(),
                     "img": base + img.group(1) if img and img.group(1).startswith("/") else "", "link": base + link.group(1) if link else ""})
    return rows


def venue_pompidou(timeout):
    base = "https://www.centrepompidou-hanwha.kr"
    page = fetch_text(base + "/exhibition/list", timeout)
    rows = []
    for item in re.split(r'<a href="(?=/exhibition/detail\?seq=)', page)[1:]:
        head, _, rest = item.partition(">")
        if "exhibition-list__item" not in head:          # current list only, not the closed archive
            continue
        body = rest[:rest.find("</a>")]
        parts = [x for x in (plain(x) for x in re.split(r"<[^>]+>", body)) if x]
        idx = next((i for i, x in enumerate(parts) if parse_period(x)), None)
        if idx is None or idx == 0:
            continue
        title, p = parts[idx - 1], parse_period(parts[idx])
        if title.startswith("통합권"):                    # combined ticket, not a show
            continue
        img = re.search(r'(?:src|srcset)="(/upload/exhibition/[^" ]+)', body)
        rows.append({"title": title, "museum": "퐁피두센터 한화", "start": p[0].isoformat(), "end": p[1].isoformat(),
                     "img": base + img.group(1) if img else "", "link": base + head.split('"')[0].replace("&amp;", "&")})
    return rows


def venue_apma(timeout):
    """APMA lists articles tagged '[Exhibition] topic'; one article per exhibition gives its dates."""
    base = "https://apma.amorepacific.com"
    page = fetch_text(base + "/contents/exhibition/index.do", timeout)
    groups = {}
    for item in re.findall(r'<li class="photoLst">\s*<a href="(/contents/exhibition/\d+/view\.do)">(.*?)</a>', page, re.S):
        name = re.match(r"\[([^\]]+)\]", plain(re.search(r"<strong>(.*?)</strong>", item[1], re.S).group(1)) if "<strong>" in item[1] else "")
        img = re.search(r'data-src="(https://image-apma\.amorepacific\.com/[^"]+)"', item[1])
        if name and name.group(1).strip().lower() not in groups:
            groups[name.group(1).strip().lower()] = (name.group(1).strip(), base + item[0], img.group(1) if img else "")
    rows = []
    for title, link, img in list(groups.values())[:5]:
        p = parse_period(re.sub(r"\([^)]*\)", " ", plain(fetch_text(link, timeout))))
        if p:
            rows.append({"title": title, "museum": "아모레퍼시픽미술관", "start": p[0].isoformat(), "end": p[1].isoformat(),
                         "img": img, "link": link})
    return rows


def venue_paradise(timeout):
    """Paradise City's Art Space page links the current show(s); dates and title are on the linked page."""
    base = "https://www.p-city.com"
    page = fetch_text(base + "/front/artSpace/overview", timeout)
    rows = []
    for seq in list(dict.fromkeys(re.findall(r"/front/event/eventView\?P_SEQ=(\d+)", page)))[:4]:
        link = f"{base}/front/event/eventView?P_SEQ={seq}&P_CTNT_TY=imageTy"
        body = fetch_text(link, timeout)
        body = body[max(0, body.find("newviewBox")):]
        title = plain((re.search(r"<h2[^>]*>(.*?)</h2>", body, re.S) or ["", ""])[1])
        dates = plain((re.search(r"DATES</strong>\s*<p[^>]*>(.*?)(?:<br|</p>)", body, re.S) or ["", ""])[1])
        p = parse_period(re.sub(r"(?<!\d)(\d\d)\s*년", r"20\1년", dates))     # '26년 9월 1일' → '2026년 9월 1일'
        img = re.search(r'src="(?:https://www\.p-city\.com)?(/upload_file/[^"]+)"', body)
        if title and p:
            rows.append({"title": title, "museum": "파라다이스시티 아트스페이스", "start": p[0].isoformat(),
                         "end": p[1].isoformat(), "img": base + img.group(1) if img else "", "link": link})
    return rows


def venue_myart(timeout):
    """마이아트뮤지엄 원그로브점: /7 is the current show page, /17 the upcoming one. Each text block starts with the
    title, then an English title, then '전시기간: …'; the poster is the image widget before it."""
    base, rows = "https://www.mamuone.com", {}
    for path in ("/7", "/17"):
        page = fetch_text(base + path, timeout)
        chunks = page.split('class="text-table')
        for before, chunk in zip(chunks, chunks[1:]):
            # words are split across inline tags ('장자</strong><strong>크'), so join them without spaces
            lines = [plain(re.sub(r"<[^>]+>", "", b)) for b in re.split(r"</(?:p|h\d|div)>", chunk)]
            lines = [x for x in lines if x and not x.startswith(">")] or [""]
            period = next((x for x in lines[:8] if re.match(r"전시\s*기간", x)), "")
            p, title = parse_period(period), re.sub(r'^[^>]*">\s*', "", lines[0])
            if not p or not title or title.startswith("전시"):
                continue
            imgs = re.findall(r'<img id="img_w[^>]*src="(https://cdn\.imweb\.me/thumbnail/[^"]+)"', before)
            rows.setdefault((p, re.sub(r"\s", "", title)), {
                "title": title, "museum": "마이아트뮤지엄 원그로브점", "start": p[0].isoformat(), "end": p[1].isoformat(),
                "img": imgs[-1] if imgs else "", "link": base + path})
    return list(rows.values())


def venue_seoul(cfg):
    """Seoul Open Data Plaza (culturalEventInfo, 전시/미술). The 'sample' key returns at most 5 rows."""
    def read(timeout):
        key = str(cfg.get("seoul_api_key") or "sample").strip()
        url = EXHIBITION_API.format(key=quote(key, safe=""), count=5 if key == "sample" else 300, code=quote("전시/미술", safe=""))
        with urlopen(Request(url, headers={"User-Agent": "M7Dashboard/1.2"}), timeout=timeout) as r:
            body = json.loads(r.read(MAX_BYTES).decode("utf-8"))
        rows = []
        for row in body.get("culturalEventInfo", {}).get("row", []):
            raw_title = re.sub(r"\s+", " ", str(row.get("TITLE", ""))).strip()
            bracket = re.match(r"^\[([^\]]+)\]\s*(.*)$", raw_title)
            rows.append({"title": (bracket.group(2) if bracket else raw_title).strip() or raw_title,
                         "museum": ((bracket.group(1) if bracket else "") or str(row.get("PLACE", "")).strip())[:40],
                         "start": str(row.get("STRTDATE", ""))[:10], "end": str(row.get("END_DATE", ""))[:10],
                         "img": row.get("MAIN_IMG", ""), "link": row.get("ORG_LINK", "") or "", "min_days": 6})
        return rows
    return read


def venue_manual(timeout):
    """exhibitions_manual.json: venues with no readable list (e.g. 더현대 ALT.1). Same fields as a row."""
    rows = read_json(BASE / "exhibitions_manual.json") if (BASE / "exhibitions_manual.json").exists() else []
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


VENUES = (("mmca", "국립현대미술관", venue_mmca), ("nmk", "국립중앙박물관", venue_nmk),
          ("leeum", "리움미술관", venue_leeumhoam("leeum", "LM", "리움미술관")),
          ("hoam", "호암미술관", venue_leeumhoam("hoam", "HM", "호암미술관")),
          ("sehwa", "세화미술관", venue_sehwa), ("kukje", "국제갤러리", venue_kukje),
          ("pompidou", "퐁피두센터 한화", venue_pompidou), ("apma", "아모레퍼시픽미술관", venue_apma),
          ("paradise", "파라다이스시티", venue_paradise),
          ("myart", "마이아트뮤지엄", venue_myart))


def fetch_exhibitions(cfg, now, previous=None, force=False):
    """Rows running now (or opening within a week) from every venue, closing soonest first.
    Returns {"rows": [...], "sources": [...], "fetched_at": iso}. previous is the last such dict."""
    previous = previous if isinstance(previous, dict) else {}
    timeout = cfg.get("request_timeout", 12)
    every = max(900, int(cfg.get("exhibition_refresh_seconds", 21600)))
    last = previous.get("fetched_at")
    enabled = cfg.get("exhibition_venues")
    wanted = {v[0] for v in VENUES if not isinstance(enabled, list) or v[0] in enabled}
    known = {x.get("id") for x in previous.get("sources") or []}
    if not force and last and previous.get("rows") and wanted <= known:      # a newly added venue → read now
        try:
            if (now - datetime.fromisoformat(last)).total_seconds() < every:
                return previous
        except ValueError:
            pass
    venues = [v for v in VENUES if not isinstance(enabled, list) or v[0] in enabled]
    if cfg.get("exhibition_source", "seoul") == "seoul":
        venues.append(("seoul", "서울 열린데이터광장", venue_seoul(cfg)))
    venues.append(("manual", "직접 입력", venue_manual))
    old_rows = previous.get("rows") or []
    today = now.date()
    rows, sources = [], []
    for vid, name, reader in venues:
        try:
            got, ok = reader(timeout), True
        except Exception:
            got, ok = [r for r in old_rows if r.get("venue") == vid], False   # keep this venue's last good rows
        kept = 0
        for r in got:
            try:
                start = datetime.strptime(str(r.get("start"))[:10], "%Y-%m-%d").date()
                end = datetime.strptime(str(r.get("end"))[:10], "%Y-%m-%d").date()
            except ValueError:
                continue
            # Skip ended, far-off, one-day programs and permanent displays (over ~18 months).
            if end < today or start > today + timedelta(days=7) or not int(r.get("min_days", 0)) <= (end - start).days <= 540:
                continue
            title = re.sub(r"\s+", " ", str(r.get("title") or "")).strip()
            if not title:
                continue
            rows.append({"venue": vid, "title": title[:80], "museum": str(r.get("museum") or name).strip()[:40],
                         "start": start.isoformat(), "end": end.isoformat(), "img_url": str(r.get("img") or r.get("img_url") or r.get("image_url") or ""),
                         "link": str(r.get("link") or "") if re.match(r"^https://", str(r.get("link") or "")) else "", "sample": False})
            kept += 1
        if vid != "manual" or kept:
            sources.append({"id": vid, "name": name, "ok": ok, "count": kept})
    seen, unique = set(), []
    for r in sorted(rows, key=lambda r: (r["end"], r["museum"])):
        k = re.sub(r"\W", "", r["title"].lower())
        if k not in seen:
            seen.add(k)
            unique.append(r)
    limit = max(4, int(cfg.get("exhibition_limit", 40)))
    palettes = ["violet", "blue", "peach", "green"]
    result = []
    for i, row in enumerate(unique[:limit]):
        remote = row.pop("img_url")
        # Remote poster for the public site; only known museum hosts over https.
        host = urlsplit(remote).hostname or ""
        row["image_url"] = remote if remote.startswith("https://") and host in EXHIBITION_HOSTS and re.match(r"^[\w./?=&%:~+-]+$", remote) else ""
        try:
            row["image"] = cache_thumbnail(remote, timeout)
        except Exception:
            row["image"] = ""
        row["palette"] = palettes[i % 4]
        row["source"] = next((n for v, n, _ in venues if v == row["venue"]), "")
        result.append(row)
    if not result:
        if old_rows:
            return previous
        return {"rows": local_exhibitions(), "sources": sources, "fetched_at": now.isoformat()}
    return {"rows": result, "sources": sources, "fetched_at": now.isoformat()}


# ── Calendar summary & sealing (personal events on the public site) ──────
def calendar_summary(text, now=None):
    """What a feed contains: its own name, total events, upcoming (60 days) and the last event date."""
    now = now or datetime.now(KST)
    unfolded = re.sub(r"\r?\n[ \t]", "", text)
    name = re.search(r"^X-WR-CALNAME[^:]*:(.*)$", unfolded, flags=re.M)
    events = properties(text)
    starts = sorted(first(e, "DTSTART")[:8] for e in events if first(e, "DTSTART"))
    upcoming = parse_ics(text, {"name": "check"}, now, now + timedelta(days=60), window_start=now, strict=False)
    last = starts[-1] if starts else ""
    return {"title": unescape(name.group(1)).strip()[:60] if name else "", "events": len(events),
            "upcoming": len(upcoming), "last": f"{last[:4]}-{last[4:6]}-{last[6:8]}" if last else ""}


SEAL_ITERATIONS = 210_000


def _keystream_xor(key, nonce, data):
    out = bytearray(len(data))
    for block in range(0, len(data), 32):
        pad = hmac.new(key, nonce + (block // 32).to_bytes(4, "big"), hashlib.sha256).digest()
        for i, byte in enumerate(data[block:block + 32]):
            out[block + i] = byte ^ pad[i]
    return bytes(out)


def seal(value, password, iterations=SEAL_ITERATIONS):
    """Encrypt-then-MAC with stdlib only: PBKDF2-SHA256 → HMAC-SHA256 counter keystream + HMAC tag.
    The browser reverses it with WebCrypto (see unseal() in index.html)."""
    salt, nonce = os.urandom(16), os.urandom(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, dklen=64)
    plain = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    cipher = _keystream_xor(key[:32], nonce, plain)
    tag = hmac.new(key[32:], nonce + cipher, hashlib.sha256).digest()
    b64 = lambda raw: base64.b64encode(raw).decode("ascii")
    return {"v": 1, "iter": iterations, "salt": b64(salt), "nonce": b64(nonce), "ct": b64(cipher), "tag": b64(tag)}


def unseal(blob, password):
    raw = {k: base64.b64decode(blob[k]) for k in ("salt", "nonce", "ct", "tag")}
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), raw["salt"], blob["iter"], dklen=64)
    if not hmac.compare_digest(hmac.new(key[32:], raw["nonce"] + raw["ct"], hashlib.sha256).digest(), raw["tag"]):
        raise ValueError("비밀번호가 맞지 않습니다")
    return json.loads(_keystream_xor(key[:32], raw["nonce"], raw["ct"]).decode("utf-8"))


# ── Team logos (TheSportsDB, free key 123) ───────────────────────────────
LOGO_INDEX = "team_logos.json"


# Korean clubs: database name → names used by Korean/English calendars. Logos are collected in advance.
KOREAN_CLUBS = {
    # K LEAGUE
    "Ulsan HD": "울산 HD|울산 HD FC|울산|울산 현대|Ulsan HD FC|Ulsan Hyundai",
    "Pohang Steelers": "포항 스틸러스|포항",
    "Jeonbuk Hyundai Motors": "전북 현대 모터스|전북 현대|전북|Jeonbuk Motors|Jeonbuk Hyundai Motors FC",
    "FC Seoul": "FC 서울|FC서울|서울",
    "Daejeon Hana Citizen": "대전 하나 시티즌|대전하나시티즌|대전|Daejeon Hana Citizen FC|Daejeon Citizen",
    "Gangwon FC": "강원 FC|강원FC|강원",
    "Gwangju FC": "광주 FC|광주FC|광주",
    "Incheon United": "인천 유나이티드|인천|Incheon United FC",
    "Jeju SK": "제주 SK FC|제주 SK|제주SK|제주|제주 유나이티드|Jeju SK FC|Jeju United",
    "Gimcheon Sangmu": "김천 상무|김천상무|김천|Gimcheon Sangmu FC",
    "FC Anyang": "FC 안양|FC안양|안양",
    "Bucheon FC 1995": "부천 FC 1995|부천 FC|부천FC|부천|부천FC1995",
    "Daegu FC": "대구 FC|대구FC|대구",
    "Suwon Samsung Bluewings": "수원 삼성 블루윙즈|수원 삼성|수원삼성|수원|Suwon Bluewings",
    "Suwon FC": "수원 FC|수원FC",
    "Seongnam FC": "성남 FC|성남FC|성남",
    "Busan IPark": "부산 아이파크|부산|Busan I'Park",
    "Jeonnam Dragons": "전남 드래곤즈|전남",
    "Seoul E Land": "서울 이랜드 FC|서울 이랜드|서울이랜드|서울E|Seoul E-Land|Seoul E-Land FC",
    "Gyeongnam FC": "경남 FC|경남FC|경남",
    "Chungnam Asan": "충남 아산 FC|충남 아산|충남아산|Chungnam Asan FC",
    "Ansan Greeners": "안산 그리너스 FC|안산 그리너스|안산|Ansan Greeners FC",
    "Gimpo FC": "김포 FC|김포FC|김포",
    "Cheonan City": "천안 시티 FC|천안시티FC|천안|Cheonan City FC",
    "Chungbuk Cheongju": "충북 청주 FC|충북청주FC|충북 청주|충북청주|Chungbuk Cheongju FC",
    "Hwaseong FC": "화성 FC|화성FC|화성",
    "Yongin FC": "용인 FC|용인FC|용인",
    "Paju Frontier": "파주 프런티어|파주 프런티어 FC|파주|Paju Frontier FC|Paju Citizen",
    "Gimhae FC": "김해 FC|김해FC|김해|Gimhae City|Gimhae FC 2008",
    # KBO
    "Kia Tigers": "KIA 타이거즈|기아 타이거즈|KIA|기아|KIA Tigers",
    "Samsung Lions": "삼성 라이온즈|삼성",
    "LG Twins": "LG 트윈스|LG",
    "Doosan Bears": "두산 베어스|두산",
    "KT Wiz": "KT 위즈|kt 위즈|KT|kt|kt wiz|KT wiz",
    "SSG Landers": "SSG 랜더스|SSG",
    "Lotte Giants": "롯데 자이언츠|롯데",
    "Hanwha Eagles": "한화 이글스|한화",
    "NC Dinos": "NC 다이노스|NC",
    "Kiwoom Heroes": "키움 히어로즈|키움",
}
CLUB_ALIASES = {alias: club for club, names in KOREAN_CLUBS.items() for alias in names.split("|")}


def norm_team(name):
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def clean_match_title(title):
    title = re.sub(r"^[^\w]+", "", title)
    title = re.sub(r"\s*\[[^\]]*\]", "", title)
    title = re.sub(r"\s*\((?:time\s*)?tbc\)|\s+TBC$", "", title, flags=re.I)
    return title.strip()


def match_teams(title):
    parts = re.split(r"\s+(?:vs\.?|v\.?|@|[-–|])\s+", clean_match_title(title), flags=re.I)
    return [p.strip() for p in parts[:2]] if len(parts) >= 2 else []


def logo_variants(name):
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    short = re.sub(r"\b(FC|CF|AFC|SC|AC|RC|RCD|CD|SSC|SS|AS|US)\b\.?", "", ascii_name).replace(" de ", " ")
    short = re.sub(r"\s+", " ", short).strip()
    out = []
    for v in (name, ascii_name, short, short.replace(" and ", " & ")):
        if v and v not in out:
            out.append(v)
    return out


def lookup_badge(name, timeout=10):
    """Return a badge URL only for an exact (normalised) team-name match."""
    wanted = {norm_team(v) for v in logo_variants(name)} - {""}    # Korean-only names normalise to ""
    for variant in logo_variants(name):
        url = "https://www.thesportsdb.com/api/v1/json/123/searchteams.php?t=" + quote(variant)
        with urlopen(Request(url, headers={"User-Agent": "M7Dashboard/1.1"}), timeout=timeout) as r:
            teams = json.loads(r.read(MAX_BYTES).decode("utf-8")).get("teams") or []
        time.sleep(2.2)  # free tier: 30 requests/minute
        for team in teams:
            names = [team.get("strTeam") or ""] + str(team.get("strTeamAlternate") or "").split(",")
            if team.get("strBadge") and any(norm_team(n) in wanted for n in names if n.strip()):
                return team["strBadge"]
    return ""


def update_team_logos(data, limit=8, timeout=10):
    """Download transparent PNG badges for teams in upcoming fixtures. A team the database really lacks is
    retried daily; a network or rate-limit error is never recorded, so the next run simply tries again."""
    path = BASE / LOGO_INDEX
    try:
        index = read_json(path)
    except (OSError, ValueError):
        index = {}
    teams, badges = [], {}
    for event in (data.get("sports") or {}).get("events", []):
        badges.update({k: v for k, v in (event.get("badges") or {}).items()
                       if str(v).startswith("https://a.espncdn.com/")})
        if event.get("league") == "FORMULA 1":
            continue
        for team in match_teams(event.get("title", "")):
            team = CLUB_ALIASES.get(team, team)
            if team not in teams and team.upper() not in ("TBD", "TBC"):
                teams.append(team)
    teams += [club for club in KOREAN_CLUBS if club not in teams]     # after the fixtures, which show first
    done, changed = 0, False
    for team in teams:
        entry = index.get(team) or {}
        if entry.get("file") and (BASE / entry["file"]).exists():
            continue
        if entry.get("none") and time.time() - entry["none"] < 86400:
            continue
        if done >= limit:
            break
        done += 1
        try:
            badge = badges.get(team) or lookup_badge(team, timeout)
            if not badge:
                index[team] = {"none": time.time()}
            else:
                (BASE / "logos").mkdir(exist_ok=True)
                rel = "logos/t-" + hashlib.sha1(team.encode()).hexdigest()[:12] + ".png"
                with urlopen(Request(badge if team in badges else badge + "/small", headers={"User-Agent": "M7Dashboard/1.1"}), timeout=timeout) as r:
                    raw = r.read(MAX_BYTES + 1)
                if raw[:4] != b"\x89PNG" or len(raw) > MAX_BYTES:
                    raise ValueError("PNG 아님")
                (BASE / rel).write_bytes(raw)
                index[team] = {"file": rel}
        except Exception as exc:
            print(f"logo retry later: {team} ({type(exc).__name__} {getattr(exc, 'code', '')})", flush=True)
            if getattr(exc, "code", None) == 429:   # rate limited: the rest would fail too
                break
            continue
        changed = True
    for alias, club in CLUB_ALIASES.items():
        entry = index.get(club) or {}
        if entry.get("file") and index.get(alias) != entry:
            index[alias], changed = dict(entry), True
    if changed or not path.exists():
        atomic_json(path, index)
    return {k: v["file"] for k, v in index.items() if v.get("file")}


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
    if isinstance(previous.get("exhibition_feed"), dict):       # rows live once, under "exhibitions"
        previous["exhibition_feed"] = dict(previous["exhibition_feed"], rows=previous.get("exhibitions") or [])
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
             ("exhibitions", lambda: fetch_exhibitions(cfg, now, previous.get("exhibition_feed"), force=bool(only and "exhibitions" in only))),
             ("holidays", lambda: fetch_holidays(cfg, now)))
    for name, step in steps:
        if only and name.split("_")[0] not in only:
            key = "exhibition_feed" if name == "exhibitions" else name
            if key in previous:
                sections[name] = previous[key]
            continue
        try:
            sections[name] = step()
            if name in ("calendar", "sports") and any(s.get("ok") is False for s in sections[name].get("sources", [])):
                failed.append(name)
        except Exception:
            # Never log exception text: upstream errors may contain a private ICS URL.
            failed.append(name.split("_")[0])
            key = "exhibition_feed" if name == "exhibitions" else name
            if key in previous:
                sections[name] = previous[key]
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
                "exhibitions": (sections.get("exhibitions") or {}).get("rows", []) if isinstance(sections.get("exhibitions"), dict) else sections.get("exhibitions", []),
                "exhibition_feed": {k: v for k, v in sections["exhibitions"].items() if k != "rows"} if isinstance(sections.get("exhibitions"), dict) else None, "holidays": sections.get("holidays", []),
                "failed_sections": failed}
        atomic_json(BASE / "data.json", data)
        print("수집 완료" if not failed else "부분 수집 (이전 캐시 유지: " + status["stage"] + ")",
              ("[" + ", ".join(sorted(only)) + "만]") if only else "", now.isoformat(), flush=True)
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
                try:
                    update_team_logos(previous_snapshot(), timeout=cfg.get("request_timeout", 12))
                except Exception as exc:
                    print("로고 갱신 건너뜀:", type(exc).__name__, flush=True)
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
