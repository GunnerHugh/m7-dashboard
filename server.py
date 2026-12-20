#!/usr/bin/env python3
"""Local static allowlist and SmartThings proxy; no external dependencies."""
import json
import math
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, urlopen
from fetch_data import BASE, config

API = "https://api.smartthings.com/v1"


class Gateway:
    def __init__(self):
        self.lock = threading.Lock()
        self.cached = None
        self.expires = 0
        self.identity = None
        self.mock = {}

    def request(self, cfg, path, payload=None):
        body = json.dumps(payload).encode() if payload is not None else None
        req = Request(API + path, data=body, headers={
            "Authorization": "Bearer " + cfg["smartthings_token"],
            "Content-Type": "application/json", "Accept": "application/json"})
        try:
            with urlopen(req, timeout=min(15, max(2, cfg.get("request_timeout", 12)))) as response:
                return json.load(response)
        except HTTPError as exc:
            raise RuntimeError("SmartThings HTTP " + str(exc.code)) from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise RuntimeError("SmartThings 연결 또는 응답 오류") from None

    @staticmethod
    def public_device(device):
        return {k: device[k] for k in ("deviceId", "name", "room", "type", "capabilities", "temperature_min", "temperature_max") if k in device}

    def reset_if_changed(self, cfg):
        identity = json.dumps([cfg.get("smartthings_token"), cfg.get("home_devices")], sort_keys=True)
        if identity != self.identity:
            self.identity, self.cached, self.expires = identity, None, 0
            self.mock.clear()

    def devices(self, cfg):
        with self.lock:
            self.reset_if_changed(cfg)
            if self.cached and time.monotonic() < self.expires:
                return self.cached
            mock = not bool(cfg.get("smartthings_token", "").strip())
            previous = {d["deviceId"]: d for d in (self.cached or {}).get("devices", [])}
            rows = []
            for device in cfg.get("home_devices", []):
                row = self.public_device(device)
                ident = device["deviceId"]
                try:
                    if mock:
                        status = self.mock.setdefault(ident, {"switch": "off", "temperature": 24, "unit": "C"})
                    else:
                        raw = self.request(cfg, "/devices/" + quote(ident, safe="") + "/status")
                        caps = raw["components"][device.get("component", "main")]
                        temp = caps.get("thermostatCoolingSetpoint", {}).get("coolingSetpoint", {})
                        status = {"switch": caps.get("switch", {}).get("switch", {}).get("value"),
                                  "temperature": temp.get("value"), "unit": temp.get("unit", "C")}
                    row.update(status=dict(status), stale=False, error=None)
                except (RuntimeError, KeyError, TypeError) as exc:
                    message = str(exc) if isinstance(exc, RuntimeError) else "기기 상태 형식 오류"
                    row.update(status=previous.get(ident, {}).get("status", {}), stale=True, error=message)
                rows.append(row)
            self.cached = {"mock": mock, "devices": rows, "checked_at": time.time()}
            self.expires = time.monotonic() + min(30, max(15, cfg.get("home_cache_seconds", 25)))
            return self.cached

    def command(self, cfg, payload):
        if not isinstance(payload, dict):
            raise ValueError("JSON 객체가 필요합니다")
        device = next((d for d in cfg.get("home_devices", []) if d["deviceId"] == payload.get("deviceId")), None)
        if device is None:
            raise ValueError("등록되지 않은 기기")
        cap, command, args = payload.get("capability"), payload.get("command"), payload.get("arguments", [])
        if not isinstance(cap, str) or cap not in device.get("capabilities", []) or not isinstance(args, list):
            raise ValueError("허용되지 않은 capability/arguments")
        if cap == "switch":
            if command not in ("on", "off") or args:
                raise ValueError("잘못된 switch 명령")
        elif cap == "thermostatCoolingSetpoint":
            if command != "setCoolingSetpoint" or len(args) != 1 or type(args[0]) not in (int, float):
                raise ValueError("잘못된 온도 명령")
            if not math.isfinite(args[0]) or not device.get("temperature_min", 18) <= args[0] <= device.get("temperature_max", 30):
                raise ValueError("온도 허용 범위 초과")
        else:
            raise ValueError("지원하지 않는 capability")
        with self.lock:
            self.reset_if_changed(cfg)
            mock = not bool(cfg.get("smartthings_token", "").strip())
            if mock:
                state = self.mock.setdefault(device["deviceId"], {"switch": "off", "temperature": 24, "unit": "C"})
                state["switch" if cap == "switch" else "temperature"] = command if cap == "switch" else args[0]
            else:
                self.request(cfg, "/devices/" + quote(device["deviceId"], safe="") + "/commands",
                             {"commands": [{"component": device.get("component", "main"),
                                            "capability": cap, "command": command, "arguments": args}]})
            self.expires = 0
            return {"ok": True, "mock": mock, "message": "Mock 상태 변경" if mock else "명령 접수 · 상태 확인 중"}


gateway = Gateway()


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
        if path == "/api/home/devices":
            try:
                self.json_response(200, gateway.devices(config()))
            except Exception:
                self.json_response(503, {"error": "기기 설정을 확인하세요"})
            return
        relative = "index.html" if path == "/" else path.lstrip("/")
        permitted = relative in ("index.html", "data.json", "fetch_status.json", "exhibitions.json")
        target = (BASE / relative).resolve()
        if relative.startswith("logos/") and target.suffix.lower() in (".svg", ".png", ".jpg", ".jpeg", ".webp"):
            permitted = (BASE / "logos").resolve() in target.parents
        # Resolved symlinks must remain within the intended directory.
        if not permitted or target != (BASE / relative).absolute() or BASE not in target.parents or not target.is_file():
            self.json_response(404, {"error": "파일 없음"})
            return
        try:
            self.respond(200, target.read_bytes(), (mimetypes.guess_type(str(target))[0] or "application/octet-stream") + ("; charset=utf-8" if target.suffix in (".html", ".json", ".svg") else ""))
        except OSError:
            self.json_response(503, {"error": "파일 읽기 오류"})

    def do_POST(self):
        if not self.allowed():
            return
        if urlsplit(self.path).path != "/api/home/command":
            self.json_response(404, {"error": "API 없음"})
            return
        if self.headers.get("X-M7-Request") != "1" or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            self.json_response(403, {"error": "JSON 및 요청 헤더 필요"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096 or self.headers.get("Transfer-Encoding"):
                raise ValueError("요청 크기 오류")
            self.connection.settimeout(10)
            payload = json.loads(self.rfile.read(length))
            self.json_response(200, gateway.command(config(), payload))
        except (ValueError, UnicodeError):
            self.json_response(400, {"error": "명령 형식·기기·허용 범위를 확인하세요"})
        except RuntimeError as exc:
            self.json_response(502, {"error": str(exc)})
        except Exception:
            self.json_response(503, {"error": "기기 설정 또는 연결 오류"})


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
