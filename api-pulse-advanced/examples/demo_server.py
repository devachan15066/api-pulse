"""A local, deterministic endpoint for experimentation; no external traffic."""
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/slow':
            time.sleep(0.6)
        status = {'/health': 200, '/slow': 200, '/unavailable': 503}.get(self.path, 404)
        self.send_response(status)
        self.end_headers()
        self.wfile.write(b'demo')


if __name__ == '__main__':
    with ThreadingHTTPServer(('127.0.0.1', 8091), Handler) as server:
        print('Demo endpoints at http://127.0.0.1:8091', flush=True)
        server.serve_forever()
