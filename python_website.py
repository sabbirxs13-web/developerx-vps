"""DeveloperX sample Python website — Run korle log-e URL asbe, notun browser tab-e khulbe."""
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = 8000

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = f"""<html><head><title>DeveloperX Python Website</title>
        <style>body{{font-family:sans-serif;background:#0b1120;color:#e2e8f0;padding:40px}}h1{{color:#38bdf8}}</style></head>
        <body><h1>Python Website OK</h1><p>DeveloperX theke run hoyeche. Path: {self.path}</p></body></html>""".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, fmt, *args):
        print("HTTP", fmt % args, flush=True)

print(f"Python website running at http://localhost:{PORT}/", flush=True)
print("PYTHON_WEBSITE_READY", flush=True)
HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
