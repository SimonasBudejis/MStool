"""A small web UI served only to this computer."""
import json
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import config, updater
from .browser import LOGIN_URLS, Browser, login_state, read_auth
from .scanner import Scanner

PAGE = Path(__file__).with_name("ui.html")


class App:
    """Either scanning, signing in, or idle: both need the same browser profile."""

    def __init__(self):
        self.scanner = Scanner()
        self.lock = threading.Lock()
        self.thread = None
        self.mode = "idle"      # idle | scanning | login | checking | updating
        self.login_done = threading.Event()
        self.error = ""
        self.running = updater.version()  # what this process loaded, not what is on disk
        self.update = {"state": "checking", "behind": 0, "note": ""}
        self.check_lock = threading.Lock()
        self.restart = False
        self.on_updated = lambda: None

    def check_updates(self):
        if not self.check_lock.acquire(blocking=False):
            return
        try:
            result = updater.check()
            if result["state"] == "unknown" and self.update["state"] == "available":
                result = {**self.update, "note": result["note"]}  # keep what we already found
            self.update = {**result, "checked": round(time.time())}
        finally:
            self.check_lock.release()

    def watch_updates(self, closing):
        while not closing.is_set():
            if self.mode != "updating":
                self.check_updates()
            closing.wait(updater.CHECK_EVERY)

    def apply_update(self):
        def work():
            with self.check_lock:  # no background fetch while files change
                updater.apply()
            self.restart = True
            self.on_updated()

        self._start("updating", work)

    def state(self):
        return {"mode": self.mode, "stopping": self.scanner.stop_event.is_set() and self.mode == "scanning",
                "error": self.error, "config": config.load(), **self.scanner.snapshot(),
                "running": self.running, "update": self.update, "auth": read_auth()}

    def _start(self, mode, target):
        with self.lock:
            if self.mode != "idle":
                raise ValueError(f"Busy: {self.mode}. Finish that first.")
            self.mode, self.error = mode, ""

            def work():
                try:
                    target()
                except Exception as e:
                    self.error = f"{mode} failed: {type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}"
                finally:
                    self.mode = "idle"

            self.thread = threading.Thread(target=work, daemon=True)
            self.thread.start()

    def start(self):
        cfg = config.load()
        self.scanner.stop_event.clear()
        self._start("scanning", lambda: self.scanner.run(cfg))

    def stop(self):
        self.scanner.stop_event.set()

    def save(self, settings):
        with self.lock:
            if self.mode != "idle":
                raise ValueError("Settings are locked while the tool is busy.")
            # The form does not show every setting; keep the ones it leaves out.
            merged = config.load()
            for key, value in settings.items():
                if isinstance(value, dict) and isinstance(merged.get(key), dict):
                    merged[key].update(value)
                else:
                    merged[key] = value
            config.save(merged)

    def login(self, site):
        if site not in LOGIN_URLS:
            raise ValueError("Unknown site")
        self.login_done.clear()

        def work():
            browser = Browser()
            try:
                page = browser.open().new_page()
                page.goto(LOGIN_URLS[site])
                ticks = 0
                while not self.login_done.is_set() and not page.is_closed():
                    page.wait_for_timeout(500)
                    ticks += 1
                    if site == "skinbaron" and ticks % 10 == 0:
                        login_state(page)  # show the result while the window is open
                if site == "skinbaron" and not page.is_closed():
                    login_state(page)
            finally:
                browser.close()

        self._start("login", work)

    def check_auth(self):
        def work():
            browser = Browser()
            try:
                if browser.check_login() is None:
                    raise RuntimeError("SkinBaron did not answer (it may be showing a bot check)")
            finally:
                browser.close()

        self._start("checking", work)

    def shutdown(self):
        self.stop()
        self.login_done.set()
        if self.thread:
            self.thread.join(timeout=25)


def handler(app, port):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, body, kind="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") not in hosts:
                return self.send(403, {"error": "forbidden"})
            if self.path == "/":
                return self.send(200, PAGE.read_bytes(), "text/html")
            if self.path == "/api/state":
                try:
                    return self.send(200, app.state())
                except ValueError as e:
                    return self.send(400, {"error": str(e)})
            self.send(404, {"error": "not found"})

        def do_POST(self):
            # Other websites cannot send this header here without permission, so
            # a page open in the same browser cannot control the scanner.
            if self.headers.get("Host") not in hosts or self.headers.get("X-MStool") != "1":
                return self.send(403, {"error": "forbidden"})
            try:
                size = min(int(self.headers.get("Content-Length") or 0), 100_000)
                body = json.loads(self.rfile.read(size) or b"{}")
                if self.path == "/api/start":
                    app.start()
                elif self.path == "/api/stop":
                    app.stop()
                elif self.path == "/api/config":
                    app.save(body)
                elif self.path == "/api/login":
                    app.login(body.get("site"))
                elif self.path == "/api/auth/check":
                    app.check_auth()
                elif self.path == "/api/update/check":
                    app.check_updates()
                elif self.path == "/api/update":
                    app.apply_update()
                elif self.path == "/api/login/done":
                    app.login_done.set()
                else:
                    return self.send(404, {"error": "not found"})
                self.send(200, {"ok": True})
            except ValueError as e:
                self.send(400, {"error": str(e)})

    return Handler


def serve(port, open_tab):
    config.load()
    app = App()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), handler(app, port))
    except OSError:
        raise SystemExit(f"Port {port} is in use. Is MStool already running? Otherwise try: ui --port 8766")
    url = f"http://127.0.0.1:{port}"
    app.on_updated = server.shutdown
    closing = threading.Event()
    threading.Thread(target=app.watch_updates, args=(closing,), daemon=True).start()
    print(f"MStool is at {url}  (Ctrl+C to quit)", flush=True)
    if open_tab:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        closing.set()
        server.server_close()
        app.shutdown()
    if app.restart:
        print("Updated. Restarting...", flush=True)
        # A child process loads the new code; works the same on Windows and Linux.
        child = subprocess.Popen([sys.executable, "-m", "mstool", "ui", "--port", str(port), "--no-open"],
                                 cwd=config.ROOT)
        while True:
            try:
                sys.exit(child.wait())
            except KeyboardInterrupt:
                pass  # the child got Ctrl+C too; let it close cleanly
