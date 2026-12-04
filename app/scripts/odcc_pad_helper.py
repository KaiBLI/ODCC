#!/usr/bin/env python3
import json
import re
import subprocess
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse

HOST = "127.0.0.1"
PORT = 8092

def run(*args):
    try:
        p = subprocess.run(
            list(args),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=5
        )
        return p.returncode, p.stdout.strip()
    except subprocess.TimeoutExpired:
        return 124, "timeout"

def status_map():
    rc, out = run("/usr/bin/supervisorctl", "status")
    result = {}

    for line in out.splitlines():
        m = re.match(r'^(\S+)\s+(\S+)\s*(.*)$', line)
        if m:
            result[m.group(1)] = {
                "state": m.group(2),
                "detail": m.group(3)
            }

    return {"ok": rc == 0, "programs": result}

class Handler(BaseHTTPRequestHandler):
    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        try:
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        if urlparse(self.path).path == "/status":
            return self.send_json(status_map())
        self.send_error(404)

    def do_POST(self):
        p = urlparse(self.path).path
        m = re.fullmatch(r"/restart/pad/(\d+)", p)

        if m:
            name = f"odcc-padenc-radio{int(m.group(1))}"
            rc, out = run("/usr/bin/supervisorctl", "restart", name)
            return self.send_json(
                {"ok": rc == 0, "result": out},
                200 if rc == 0 else 500
            )

        self.send_error(404)

    def log_message(self, fmt, *args):
        pass

ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
