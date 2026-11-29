import json
import uuid
import hmac
import psycopg
import os
import urllib.request
import urllib.error
import re


def telegram_test(message='Auto Income SK: тестове сповіщення. Реальні заявки ще не активовані.'):
    raw = os.environ.get('TELEGRAM_BOT_TOKEN', '').strip()
    matches = re.findall(r'(?<![\w-])\d{5,16}:[A-Za-z0-9_-]{30,80}(?![\w-])', raw)
    if len(matches) != 1:
        print('Telegram test: invalid token format', flush=True)
        return
    token = matches[0]
    chat = os.environ.get('TELEGRAM_CHAT_ID')
    if not token or not chat:
        return
    try:
        payload = json.dumps({'chat_id': chat, 'text': message}).encode()
        req = urllib.request.Request('https://api.telegram.org/bot' + token + '/sendMessage', data=payload, headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=8) as response:
            ok = bool(json.load(response).get('ok'))
            print('Telegram test:', 'ok' if ok else 'failed', flush=True)
            return ok
    except urllib.error.HTTPError as exc:
        print('Telegram test: HTTP status', exc.code, flush=True)
    except Exception as exc:
        print('Telegram test: error type', type(exc).__name__, flush=True)
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

PAGE = Path(__file__).with_name("index.html")
SERVICES = {"Sadrokartón", "Obklady a dlažby", "Rekonštrukcia", "Iné"}
AREAS = {"Ružinov", "Nové Mesto", "Petržalka", "Staré Mesto", "Iná lokalita"}

def validate(data):
    if not isinstance(data, dict):
        return False
    description = data.get("description")
    return (isinstance(data.get("service"), str)
            and data["service"] in SERVICES
            and isinstance(data.get("area"), str)
            and data["area"] in AREAS
            and isinstance(description, str)
            and 0 < len(description.strip()) <= 1500)

def store_test(data):
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("Database unavailable")
    with psycopg.connect(url, connect_timeout=5) as conn:
        with conn.cursor() as cur:
            cur.execute("CREATE TABLE IF NOT EXISTS test_leads (id uuid PRIMARY KEY, created_at timestamptz DEFAULT now(), service text NOT NULL, area text NOT NULL)")
            cur.execute("DELETE FROM test_leads WHERE created_at < now() - interval '7 days'")
            ident = uuid.uuid4()
            cur.execute("INSERT INTO test_leads (id, service, area) VALUES (%s, %s, %s)", (ident, data["service"], data["area"]))
    return str(ident)

class Handler(BaseHTTPRequestHandler):
    def send(self, status, body, content_type="application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if urlsplit(self.path).path in ("/", "/index.html", ""):
            self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif urlsplit(self.path).path == "/health":
            self.send(200, b'{"status":"ok","lead_storage":false}')
        elif urlsplit(self.path).path == "/health/db":
            try:
                with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as conn:
                    conn.execute("SELECT 1")
                self.send(200, b'{"database":"ok"}')
            except (psycopg.Error, KeyError):
                self.send(503, b'{"database":"unavailable"}')
        else:
            self.send(404, b'{"error":"not_found"}')

    def do_POST(self):
        if self.path not in ("/api/validate", "/api/test-lead"):
            self.send(404, b'{"error":"not_found"}')
            return
        try:
            if self.headers.get_content_type() != "application/json":
                raise ValueError()
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 12000:
                raise ValueError()
            data = json.loads(self.rfile.read(size))
            if not validate(data):
                raise ValueError()
        except (ValueError, UnicodeError):
            self.send(400, b'{"error":"invalid_request"}')
            return
        if self.path == "/api/test-lead":
            secret = os.environ.get("ADMIN_TOKEN", "")
            supplied = self.headers.get("Authorization", "")
            if not secret or not hmac.compare_digest(supplied.encode(), ("Bearer " + secret).encode()):
                self.send(403, b'{"error":"forbidden"}')
                return
            if data.get("description") != "TEST":
                self.send(400, b'{"error":"test_only"}')
                return
            try:
                ident = store_test(data)
            except (psycopg.Error, RuntimeError):
                self.send(503, b'{"error":"database_unavailable"}')
                return
            self.send(201, json.dumps({"test": True, "id": ident, "telegram_delivered": bool(telegram_test("Auto Income SK: TEST " + ident + " | " + data["service"] + " | " + data["area"]))}).encode())
            return
        self.send(200, b'{"valid":true,"stored":false}')

if __name__ == "__main__":
    if os.environ.get("TELEGRAM_STARTUP_TEST") == "1":
        telegram_test()
    if os.environ.get("LEAD_SELF_TEST") == "1":
        try:
            ident = store_test({"service": "Sadrokartón", "area": "Ružinov"})
            print("Lead self-test: database ok", flush=True)
            print("Lead self-test: telegram", bool(telegram_test("Auto Income SK: TEST — перевірка бази даних та доставки заявки. " + ident)), flush=True)
        except Exception as exc:
            print("Lead self-test: failed", type(exc).__name__, flush=True)
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8000"))), Handler).serve_forever()
