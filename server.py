#!/usr/bin/env python3
"""Static server for the tracker. POST /update refreshes news.json."""
import subprocess, sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).parent


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(ROOT), **k)

    def do_POST(self):
        if self.path != '/update':
            return self.send_error(404)
        ok = all(subprocess.run([sys.executable, str(ROOT / f)], timeout=240).returncode == 0 for f in ('update_news.py', 'update_learn.py'))
        self.send_response(200 if ok else 500)
        self.send_header('Content-Length', '0')
        self.end_headers()


if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', 8080), Handler).serve_forever()
