"""Offline integration/regression tests; no external services or packages."""
import copy
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import fetch_data as f
import server as s

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=f.KST)
SOURCE = {"name": "Personal", "color": "#a797ee"}


def ics(*events):
    return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" + "".join(
        "BEGIN:VEVENT\r\n" + e.replace("\n", "\r\n") + "\r\nEND:VEVENT\r\n" for e in events) + "END:VCALENDAR\r\n"


def parse(text):
    return f.parse_ics(text, SOURCE, NOW, NOW + timedelta(days=62))


class CalendarTests(unittest.TestCase):
    def test_utc_and_fold_escape(self):
        rows = parse(ics("UID:1\nDTSTART:20261220T010000Z\nSUMMARY:Hello\\,\n  world\\nnext"))
        self.assertEqual(rows[0]["start"], "2026-12-20T10:00:00+09:00")
        self.assertEqual(rows[0]["title"], "Hello, world\nnext")

    def test_allday_exclusive_end(self):
        rows = parse(ics("UID:1\nDTSTART;VALUE=DATE:20261220\nDTEND;VALUE=DATE:20261223\nSUMMARY:Trip"))
        self.assertTrue(rows[0]["all_day"])
        self.assertEqual(rows[0]["end"], "2026-12-23T00:00:00+09:00")

    def test_duration(self):
        rows = parse(ics("UID:game\nDTSTART:20261220T010000Z\nDURATION:PT2H30M"))
        self.assertEqual(rows[0]["end"], "2026-12-20T12:30:00+09:00")
        with self.assertRaises(ValueError):
            parse(ics("UID:game\nDTSTART:20261220T010000Z\nDURATION:-PT2H"))

    def test_weekly_exdate_and_override_cancel(self):
        rows = parse(ics(
            "UID:r\nDTSTART;TZID=Asia/Seoul:20261214T100000\nRRULE:FREQ=WEEKLY;BYDAY=MO,WE;COUNT=5\nEXDATE;TZID=Asia/Seoul:20261216T100000\nSUMMARY:Routine",
            "UID:r\nRECURRENCE-ID;TZID=Asia/Seoul:20261221T100000\nDTSTART;TZID=Asia/Seoul:20261222T120000\nSUMMARY:Moved",
            "UID:r\nRECURRENCE-ID;TZID=Asia/Seoul:20261223T100000\nSTATUS:CANCELLED"))
        self.assertEqual([e["start"][:10] for e in rows], ["2026-12-14", "2026-12-22", "2026-12-28"])
        self.assertEqual(rows[1]["title"], "Moved")

    def test_sequence_latest(self):
        rows = parse(ics("UID:a\nSEQUENCE:2\nDTSTART:20261221T000000Z\nSUMMARY:New", "UID:a\nSEQUENCE:1\nDTSTART:20261220T000000Z\nSUMMARY:Old"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "New")

    def test_monthly_skips_impossible_days(self):
        rows = parse(ics("UID:r\nDTSTART:20261031T010000Z\nRRULE:FREQ=MONTHLY;COUNT=4"))
        self.assertEqual([e["start"][:10] for e in rows], ["2026-12-31", "2027-01-31"])

    def test_rdate_and_until(self):
        rows = parse(ics("UID:r\nDTSTART:20261220T010000Z\nRRULE:FREQ=DAILY;UNTIL=20261222T010000Z\nRDATE:20261224T010000Z\nEXDATE:20261221T010000Z"))
        self.assertEqual([e["start"][:10] for e in rows], ["2026-12-20", "2026-12-22", "2026-12-24"])

    def test_invalid_feed_rejected(self):
        with self.assertRaises(ValueError):
            parse("<html>Sign in</html>")

    def test_unsupported_recurrence_rejected(self):
        with self.assertRaises(ValueError):
            parse(ics("UID:r\nDTSTART:20261220T010000Z\nRRULE:FREQ=MONTHLY;BYDAY=-1SU"))

    def test_collector_skips_only_unsupported_event(self):
        skipped = []
        feed = ics("UID:r\nDTSTART:20261220T010000Z\nRRULE:FREQ=MONTHLY;BYDAY=-1SU",
                   "UID:ok\nSUMMARY:kept\nDTSTART:20261221T010000Z", "SUMMARY:no uid\nDTSTART:20261221T010000Z")
        rows = f.parse_ics(feed, SOURCE, NOW, NOW + timedelta(days=62), strict=False, skipped=skipped)
        self.assertEqual([r["title"] for r in rows], ["kept"])
        self.assertEqual(len(skipped), 2)

    def test_sports_14_day_window(self):
        cfg = {"sports_calendars": [{"name": "NBA", "url": "https://example.test/feed"}]}
        feed = ics("UID:old\nDTSTART:20261220T005900Z", "UID:now\nDTSTART:20261220T010000Z", "UID:edge\nDTSTART:20270103T010000Z")
        with patch.object(f, "download", return_value=feed):
            rows = f.fetch_calendars(cfg, "sports_calendars", NOW)["events"]
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["id"].startswith("now@"))

    def test_timezone_dst_when_system_database_available(self):
        try:
            f.tz_for("America/New_York")
        except Exception:
            self.skipTest("Host has no IANA tzdata; macOS target includes it")
        rows = parse(ics("UID:ny\nDTSTART;TZID=America/New_York:20261220T200000"))
        self.assertEqual(rows[0]["start"], "2026-12-21T10:00:00+09:00")


class CollectorTests(unittest.TestCase):
    def test_failure_preserves_exact_cache(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(f, "BASE", Path(folder)):
            path = Path(folder) / "data.json"
            original = b'{"previous":"cached"}\n'
            path.write_bytes(original)
            with patch.object(f, "fetch_weather", side_effect=TimeoutError("private URL must not appear")), \
                    patch.object(f, "fetch_exhibitions", return_value=[]):
                self.assertFalse(f.collect({}, NOW))
            self.assertEqual(path.read_bytes(), original)
            status = f.read_json(Path(folder) / "fetch_status.json")
            self.assertFalse(status["ok"])
            self.assertNotIn("private", json.dumps(status))

    def test_later_stage_failure_keeps_previous_section(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(f, "BASE", Path(folder)):
            path = Path(folder) / "data.json"
            old_cal = {"events": [{"title": "cached", "start": "2026-12-21T10:00:00+09:00"}], "sources": [], "synced": True}
            path.write_text(json.dumps({"version": 1, "calendar": old_cal, "weather": {"old": 1}}), encoding="utf-8")
            with patch.object(f, "fetch_weather", return_value={"fresh": 1}), \
                    patch.object(f, "fetch_calendars", side_effect=ValueError("private")), \
                    patch.object(f, "fetch_exhibitions", return_value=[]):
                self.assertFalse(f.collect({}, NOW))
            data = f.read_json(path)
            self.assertEqual(data["weather"], {"fresh": 1})          # weather still refreshed
            self.assertEqual(data["calendar"], old_cal)               # failed section kept
            status = f.read_json(Path(folder) / "fetch_status.json")
            self.assertIn("calendar", status["stage"])
            self.assertNotIn("private", json.dumps(status))

    def test_one_feed_failure_keeps_its_cached_events_only(self):
        cfg = {"personal_calendars": [{"name": "A", "url": "https://example.test/a"},
                                      {"name": "B", "url": "https://example.test/b"}]}
        previous = {"events": [{"calendar": "B", "title": "old-b", "start": "2026-12-22T10:00:00+09:00"},
                               {"calendar": "A", "title": "old-a", "start": "2026-12-22T10:00:00+09:00"}]}
        def fake(url, timeout=12):
            if url.endswith("/b"):
                raise TimeoutError("https://example.test/b")
            return ics("UID:a\nSUMMARY:new-a\nDTSTART:20261221T010000Z")
        with patch.object(f, "download", side_effect=fake):
            result = f.fetch_calendars(cfg, "personal_calendars", NOW, previous)
        self.assertEqual(sorted(e["title"] for e in result["events"]), ["new-a", "old-b"])
        self.assertTrue(result["synced"])
        self.assertNotIn("example.test", json.dumps(result["sources"]))

    def test_success_atomic_and_no_urls(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(f, "BASE", Path(folder)):
            with patch.object(f, "fetch_weather", return_value={}), patch.object(f, "fetch_calendars", return_value={}), patch.object(f, "fetch_exhibitions", return_value=[]):
                self.assertTrue(f.collect({"smartthings_token": "SECRET"}, NOW))
            result = (Path(folder) / "data.json").read_text(encoding="utf-8")
            self.assertNotIn("SECRET", result)
            self.assertFalse((Path(folder) / "data.json.tmp").exists())

    def test_weather_same_hour_and_umbrella(self):
        start = NOW.replace(day=19, hour=0)
        times = [(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:00") for i in range(72)]
        raw = {"current": {"temperature_2m": 12, "apparent_temperature": 11, "weather_code": 0, "time": "2026-12-20T10:00"},
               "hourly": {"time": times, "temperature_2m": list(range(72)), "precipitation_probability": [50]*72}}
        with patch.object(f, "download", return_value=json.dumps(raw)):
            weather = f.fetch_weather({}, NOW)
        self.assertEqual(weather["delta"], 24)
        self.assertTrue(weather["umbrella"])
        self.assertEqual(len(weather["forecast"]), 5)
        raw["hourly"]["temperature_2m"][5] = None
        with patch.object(f, "download", return_value=json.dumps(raw)), self.assertRaises(ValueError):
            f.fetch_weather({}, NOW)


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.cfg = f.read_json(f.BASE / "config.example.json")
        self.gw = s.Gateway()

    def test_mock_command_and_no_token_leak(self):
        payload = {"deviceId": "demo-light", "capability": "switch", "command": "on", "arguments": []}
        self.assertTrue(self.gw.command(self.cfg, payload)["mock"])
        result = self.gw.devices(self.cfg)
        self.assertEqual(result["devices"][0]["status"]["switch"], "on")
        self.assertNotIn("smartthings_token", json.dumps(result))

    def test_unauthorized_commands(self):
        bad = [None, [], {"deviceId": "other"}, {"deviceId": "demo-light", "capability": "lock", "command": "unlock"},
               {"deviceId": "demo-ac", "capability": "thermostatCoolingSetpoint", "command": "setCoolingSetpoint", "arguments": [100]},
               {"deviceId": "demo-light", "capability": "switch", "command": "on", "arguments": [1]}]
        for payload in bad:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.gw.command(self.cfg, payload)

    def test_cache_and_failed_live_status_not_mock(self):
        self.cfg["smartthings_token"] = "SECRET"
        response = {"components": {"main": {"switch": {"switch": {"value": "on"}}}}}
        with patch.object(self.gw, "request", return_value=response) as request:
            first = self.gw.devices(self.cfg)
            self.gw.devices(self.cfg)
            self.assertEqual(request.call_count, 4)
        self.gw.expires = 0
        with patch.object(self.gw, "request", side_effect=RuntimeError("SmartThings HTTP 401")):
            stale = self.gw.devices(self.cfg)
        self.assertFalse(stale["mock"])
        self.assertTrue(stale["devices"][0]["stale"])
        self.assertEqual(stale["devices"][0]["status"], first["devices"][0]["status"])
        self.assertNotIn("SECRET", json.dumps(stale))

    def test_proxy_body_and_cache_invalidation(self):
        self.cfg["smartthings_token"] = "SECRET"
        payload = {"deviceId": "demo-ac", "capability": "thermostatCoolingSetpoint", "command": "setCoolingSetpoint", "arguments": [23]}
        with patch.object(self.gw, "request", return_value={}) as request:
            self.gw.command(self.cfg, payload)
        self.assertEqual(request.call_args.args[1], "/devices/demo-ac/commands")
        self.assertEqual(request.call_args.args[2]["commands"][0]["arguments"], [23])
        self.assertEqual(self.gw.expires, 0)


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = f.read_json(f.BASE / "config.example.json")
        cls.cfg["server"]["port"] = 0
        cls.config_patch = patch.object(s, "config", return_value=cls.cfg)
        cls.config_patch.start()
        cls.server = s.make_server(cls.cfg)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = "http://127.0.0.1:" + str(cls.server.server_address[1])

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.config_patch.stop()

    def test_static_secrets_denied(self):
        for path in ("/config.json", "/config.example.json", "/server.py", "/logos/../config.json", "/%2e%2e/config.json", "/.run/server.log"):
            with self.subTest(path=path), self.assertRaises(HTTPError) as ctx:
                urlopen(self.url + path)
            self.assertEqual(ctx.exception.code, 404)
            ctx.exception.close()
        with urlopen(self.url + "/") as response:
            self.assertIn(b"M7 Dashboard", response.read())

    def test_host_and_origin_denied(self):
        for headers in ({"Host": "attacker.test"}, {"Origin": "https://attacker.test"}):
            with self.assertRaises(HTTPError) as ctx:
                urlopen(Request(self.url + "/api/home/devices", headers=headers))
            self.assertEqual(ctx.exception.code, 403)
            ctx.exception.close()

    def test_post_header_and_mock_roundtrip(self):
        body = json.dumps({"deviceId": "demo-light", "capability": "switch", "command": "on", "arguments": []}).encode()
        with self.assertRaises(HTTPError) as ctx:
            urlopen(Request(self.url + "/api/home/command", data=body, headers={"Content-Type": "application/json"}))
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()
        with urlopen(Request(self.url + "/api/home/command", data=body, headers={"Content-Type": "application/json", "X-M7-Request": "1"})) as response:
            self.assertTrue(json.load(response)["ok"])
        with urlopen(self.url + "/api/home/devices") as response:
            self.assertEqual(json.load(response)["devices"][0]["status"]["switch"], "on")


class CalendarApiTests(unittest.TestCase):
    """Connect/disconnect writes config.json, never echoes URLs back, and requires the JSON header."""

    def test_add_list_remove_without_url_leak(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "config.json").write_text(json.dumps({"personal_calendars": [{"name": "Personal", "url": ""}],
                                                          "smartthings_token": "SECRET"}), encoding="utf-8")
            feed = ics("UID:x\nDTSTART:20261221T010000Z")
            with patch.object(f, "BASE", base), patch.object(s, "BASE", base), \
                    patch.object(f, "download", return_value=feed), \
                    patch.object(s, "refresh_now", return_value={"ok": True}):
                result = s.calendar_change({"action": "add", "kind": "personal", "name": "Personal",
                                            "url": "webcal://p1-caldav.icloud.com/published/2/PRIVATE", "color": "#123456"})
                saved = f.read_json(base / "config.json")
                self.assertEqual(len(saved["personal_calendars"]), 1)          # placeholder replaced
                self.assertTrue(saved["personal_calendars"][0]["url"].endswith("PRIVATE"))
                self.assertEqual(saved["smartthings_token"], "SECRET")          # other settings kept
                self.assertEqual(oct((base / "config.json").stat().st_mode & 0o777), "0o600")
                self.assertNotIn("PRIVATE", json.dumps(result))
                self.assertEqual(result["calendars"][0]["host"], "p1-caldav.icloud.com")
                s.calendar_change({"action": "remove", "kind": "personal", "index": 0})
                self.assertEqual(f.read_json(base / "config.json")["personal_calendars"], [])

    def test_bad_url_and_unreadable_feed_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "config.json").write_text("{}", encoding="utf-8")
            with patch.object(f, "BASE", base), patch.object(s, "BASE", base):
                with self.assertRaises(ValueError):
                    s.calendar_change({"action": "add", "kind": "personal", "url": "file:///etc/passwd"})
                with patch.object(f, "download", return_value="<html>login</html>"), self.assertRaises(LookupError):
                    s.calendar_change({"action": "add", "kind": "sports", "url": "https://example.test/x.ics"})
            self.assertEqual(f.read_json(base / "config.json"), {})


class WeatherOnlyTests(unittest.TestCase):
    def test_weather_only_keeps_other_sections(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(f, "BASE", Path(folder)):
            old_cal = {"events": [{"title": "keep"}], "sources": [], "synced": True}
            (Path(folder) / "data.json").write_text(json.dumps({"version": 1, "calendar": old_cal}), encoding="utf-8")
            with patch.object(f, "fetch_weather", return_value={"t": 1}), \
                    patch.object(f, "fetch_calendars", side_effect=AssertionError("must not run")):
                self.assertTrue(f.collect({"weather_locations": [{"name": "A", "latitude": 1, "longitude": 2},
                                                                 {"name": "B", "latitude": 3, "longitude": 4}]}, NOW, only={"weather"}))
            data = f.read_json(Path(folder) / "data.json")
            self.assertEqual(data["calendar"], old_cal)
            self.assertEqual(len(data["weather_locations"]), 2)


class LeagueAndLogoTests(unittest.TestCase):
    def test_league_from_description_then_feed_default(self):
        src = {"name": "ATLÉTICO", "league": "LA LIGA"}
        rows = f.parse_ics(ics("UID:a\nSUMMARY:Spurs v Arsenal\nDESCRIPTION:Premier League | live\nDTSTART:20261221T010000Z",
                               "UID:b\nSUMMARY:Atlético Madrid - Rayo Vallecano\nDTSTART:20261222T010000Z",
                               "UID:c\nSUMMARY:Arsenal v Sabah\nDESCRIPTION:Arsenal Stadium\\, London  UEFA Champions League League phase\nDTSTART:20261223T010000Z"),
                           src, NOW, NOW + timedelta(days=14))
        self.assertEqual([r["league"] for r in rows], ["PREMIER LEAGUE", "LA LIGA", "CHAMPIONS LEAGUE"])

    def test_match_title_cleanup(self):
        self.assertEqual(f.match_teams("⚽️ Real Sociedad vs FC Barcelona  (Time TBC)"), ["Real Sociedad", "FC Barcelona"])
        self.assertEqual(f.match_teams(" AC Milan - Roma [Serie A] TBC"), ["AC Milan", "Roma"])
        self.assertEqual(f.match_teams("Newcastle United v Manchester City - Premier League"), ["Newcastle United", "Manchester City"])
        self.assertEqual(f.match_teams("🏁 FORMULA 1 GRAND PRIX"), [])


class ExhibitionTests(unittest.TestCase):
    def test_seoul_rows_filtered_and_cleaned(self):
        rows = [{"TITLE": "[서울시립미술관] 새 전시", "PLACE": "1층", "STRTDATE": "2026-12-18 00:00:00.0", "END_DATE": "2027-03-01 00:00:00.0", "MAIN_IMG": ""},
                {"TITLE": "하루 행사", "PLACE": "X", "STRTDATE": "2026-12-20 00:00:00.0", "END_DATE": "2026-12-20 00:00:00.0", "MAIN_IMG": ""},
                {"TITLE": "끝난 전시", "PLACE": "Y", "STRTDATE": "2026-10-01 00:00:00.0", "END_DATE": "2026-12-01 00:00:00.0", "MAIN_IMG": ""}]
        body = json.dumps({"culturalEventInfo": {"row": rows}}).encode()

        class Fake:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self, n=-1): return body
        with patch.object(f, "urlopen", return_value=Fake()):
            result = f.fetch_exhibitions({}, NOW)
        self.assertEqual([(r["title"], r["museum"], r["end"]) for r in result], [("새 전시", "서울시립미술관", "2027-03-01")])
        self.assertFalse(result[0]["sample"])


if __name__ == "__main__":
    unittest.main()
