#!/usr/bin/env python3
"""Local static allowlist, refresh and calendar-connect API; no external dependencies."""
import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import time
from urllib.parse import unquote, urlsplit
import fetch_data
from fetch_data import BASE, config, save_config

KINDS = {"personal": "personal_calendars", "sports": "sports_calendars"}
refresh_lock = threading.Lock()
config_lock = threading.Lock()
last_refresh = {"at": 0.0, "result": None}


def refresh_now(only=None, force=False):
    """Run the collector in-process. Calls within 15 s share the last result (button mashing)."""
    with refresh_lock:
        if not force and time.monotonic() - last_refresh["at"] < 15 and last_refresh["result"]:
            return dict(last_refresh["result"], reused=True)
        ok = fetch_data.collect(config(), only=only)
        last_refresh.update(at=time.monotonic(), result={"ok": ok})
        return {"ok": ok}


def calendar_list(cfg):
    rows = []
    for kind, key in KINDS.items():
        for index, source in enumerate(cfg.get(key, [])):
            url = source.get("url", "").strip()
            host = urlsplit(url.replace("webcal://", "https://", 1)).hostname if url else ""
            rows.append({"kind": kind, "index": index, "name": source.get("name", ""),
                         "color": source.get("color", "#a797ee"), "host": host or "", "configured": bool(url)})
    return rows


def calendar_change(payload):
    if not isinstance(payload, dict):
        raise ValueError("JSON 객체가 필요합니다")
    kind, action = payload.get("kind"), payload.get("action")
    if kind not in KINDS or action not in ("add", "remove"):
        raise ValueError("kind/action 오류")
    with config_lock:
        cfg = config()
        key = KINDS[kind]
        rows = list(cfg.get(key, []))
        if action == "remove":
            index = payload.get("index")
            if type(index) is not int or not 0 <= index < len(rows):
                raise ValueError("잘못된 index")
            rows.pop(index)
            name, info = None, None
        else:
            url = str(payload.get("url", "")).strip()
            name = str(payload.get("name", "")).strip()[:40] or ("SPORTS" if kind == "sports" else "Personal")
            color = payload.get("color") if isinstance(payload.get("color"), str) else "#a797ee"
            if not __import__("re").fullmatch(r"#[0-9a-fA-F]{6}", color):
                color = "#a797ee"
            if not __import__("re").match(r"^(webcal|https)://", url, flags=2) or len(url) > 2048:
                raise ValueError("webcal:// 또는 https:// 주소가 필요합니다")
            # Validate before saving: must download and parse as a calendar.
            try:
                info = fetch_data.calendar_summary(fetch_data.download(url, cfg.get("request_timeout", 12)))
            except Exception:
                raise LookupError("주소에서 캘린더(.ics)를 읽지 못했습니다. 공개 캘린더 링크인지 확인하세요") from None
            if not str(payload.get("name", "")).strip() and info["title"]:
                name = info["title"][:40]
            # Replace an unconfigured placeholder with the same name, else append.
            slot = next((i for i, r in enumerate(rows) if r.get("name") == name and not r.get("url")), None)
            entry = {"name": name, "url": url, "color": color}
            if slot is None:
                rows.append(entry)
            else:
                rows[slot] = entry
        cfg[key] = rows
        save_config(cfg)
    result = refresh_now(force=True)
    return {"ok": True, "collected": result.get("ok"), "calendars": calendar_list(config()), "added": name, "info": info}


class Handler(BaseHTTPRequestHandler):
    server_version = "M7Local/1.0"

    def log_message(self, fmt, *args):
        # Avoid URLs and payloads in logs (calendar links / credentials).
        pass

    def allowed(self):
        host = self.headers.get("Host", "")
        if host not in self.server.allowed_hosts:
            self.json_response(403, {"error": "허용되지 않은 Host"})
            return False
        origin = self.headers.get("Origin")
        if origin and origin != "http://" + host:
            self.json_response(403, {"error": "다른 출처의 요청은 허용되지 않습니다"})
            return False
        return True

    def respond(self, status, body, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def json_response(self, status, value):
        self.respond(status, json.dumps(value, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.allowed():
            return
        path = unquote(urlsplit(self.path).path)
        if path == "/api/health":
            self.json_response(200, {"service": "m7-dashboard", "ok": True})
            return
        if path == "/api/calendars":
            try:
                self.json_response(200, {"calendars": calendar_list(config())})
            except Exception:
                self.json_response(503, {"error": "설정 파일을 읽을 수 없습니다"})
            return
        relative = "index.html" if path == "/" else path.lstrip("/")
        permitted = relative in ("index.html", "data.json", "fetch_status.json", "exhibitions.json", "team_logos.json")
        target = (BASE / relative).resolve()
        for folder in ("logos", "thumbs"):
            if relative.startswith(folder + "/") and target.suffix.lower() in (".svg", ".png", ".jpg", ".jpeg", ".webp"):
                permitted = (BASE / folder).resolve() in target.parents
        # Resolved symlinks must remain within the intended directory.
        if not permitted or target != (BASE / relative).absolute() or BASE not in target.parents or not target.is_file():
            self.json_response(404, {"error": "파일 없음"})
            return
        try:
            self.respond(200, target.read_bytes(), (mimetypes.guess_type(str(target))[0] or "application/octet-stream") + ("; charset=utf-8" if target.suffix in (".html", ".json", ".svg") else ""))
        except OSError:
            self.json_response(503, {"error": "파일 읽기 오류"})

    def read_json_body(self, limit=8192):
        if self.headers.get("X-M7-Request") != "1" or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            raise PermissionError
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= limit or self.headers.get("Transfer-Encoding"):
            raise ValueError("요청 크기 오류")
        self.connection.settimeout(10)
        return json.loads(self.rfile.read(length))

    def do_POST(self):
        if not self.allowed():
            return
        path = urlsplit(self.path).path
        if path not in ("/api/refresh", "/api/calendars"):
            self.json_response(404, {"error": "API 없음"})
            return
        try:
            payload = self.read_json_body()
            if path == "/api/refresh":
                only = {"weather"} if isinstance(payload, dict) and payload.get("scope") == "weather" else None
                self.json_response(200, refresh_now(only))
            else:
                self.json_response(200, calendar_change(payload))
        except PermissionError:
            self.json_response(403, {"error": "JSON 및 요청 헤더 필요"})
        except LookupError as exc:
            self.json_response(422, {"error": str(exc)})
        except (ValueError, UnicodeError) as exc:
            msg = str(exc) if path == "/api/calendars" and str(exc) else "요청 형식을 확인하세요"
            self.json_response(400, {"error": msg})
        except Exception:
            self.json_response(503, {"error": "설정 또는 연결 오류"})


def make_server(cfg):
    settings = cfg.get("server", {})
    host, port = settings.get("host", "127.0.0.1"), int(settings.get("port", 8000))
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    actual_port = server.server_address[1]
    server.allowed_hosts = {"127.0.0.1:" + str(actual_port), "localhost:" + str(actual_port), host + ":" + str(actual_port)}
    server.allowed_hosts.update(settings.get("allowed_hosts", []))
    return server


if __name__ == "__main__":
    server = make_server(config())
    print("M7 server: http://%s:%s" % server.server_address, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
