"""Read-only dashboard served on loopback; no external web assets."""
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from urllib.parse import parse_qs, urlsplit


def make_handler(store):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parts = urlsplit(self.path)
            if parts.path == '/':
                self.send_content(200, 'text/html; charset=utf-8', files('apipulse').joinpath('dashboard.html').read_bytes())
            elif parts.path == '/api/summary':
                try:
                    hours = int(parse_qs(parts.query).get('hours', ['24'])[0])
                    if not 1 <= hours <= 168:
                        raise ValueError
                except ValueError:
                    self.send_content(400, 'application/json', b'{"error":"hours must be 1 to 168"}')
                    return
                since = time.time() - hours * 3600
                payload = {'summary': store.summary(since), 'incidents': store.incidents(since)}
                self.send_content(200, 'application/json', json.dumps(payload).encode())
            else:
                self.send_content(404, 'text/plain', b'Not found')

        def send_content(self, status, content_type, body):
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

    return Handler


def serve(store, port):
    with ThreadingHTTPServer(('127.0.0.1', port), make_handler(store)) as server:
        print(f'Dashboard: http://127.0.0.1:{server.server_port}', flush=True)
        server.serve_forever()
