"""A small web UI served only to this computer."""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import config, updater
from .browser import LOGIN_URLS, Browser, login_state, read_auth
from .scanner import Scanner

PAGE = Path(__file__).with_name("ui.html")
CLOSE_AFTER = 6     # seconds with no open page, long enough for a reload
LOST_AFTER = 600    # a page silent this long is gone (hidden tabs poll as rarely as once a minute)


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
        self.clients = {}           # open page -> seconds since it last asked for anything
        self.had_client = False
        self.empty_for = 0
        self.clients_lock = threading.Lock()

    def seen(self, client):
        with self.clients_lock:
            self.clients[client] = 0
            self.had_client, self.empty_for = True, 0

    def bye(self, client):
        with self.clients_lock:
            self.clients.pop(client, None)

    def tick(self):
        """Call once a second. True when every page that was open has gone.

        Counting ticks, not clock time, so waking from sleep does not look like
        a long silence.
        """
        with self.clients_lock:
            self.clients = {c: age + 1 for c, age in self.clients.items() if age < LOST_AFTER}
            if not self.had_client or self.clients or self.mode == "updating":
                self.empty_for = 0
                return False
            self.empty_for += 1
            return self.empty_for >= CLOSE_AFTER

    def watch_pages(self, closing, close):
        while not closing.wait(1):
            if self.tick():
                print("The MStool page was closed, so MStool is stopping.", flush=True)
                close()
                return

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
        return {"app": "mstool", "mode": self.mode, "stopping": self.scanner.stop_event.is_set() and self.mode == "scanning",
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
        self.scanner.save_history()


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
                if self.headers.get("X-Client"):
                    app.seen(self.headers["X-Client"][:64])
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
                if self.path == "/api/bye":
                    app.bye(self.headers.get("X-Client", "")[:64])
                elif self.path == "/api/quit":   # a newer launch is taking over
                    self.send(200, {"ok": True})
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                    return
                elif self.path == "/api/start":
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


class Server(ThreadingHTTPServer):
    # On Windows "reuse address" would let two copies share the port.
    allow_reuse_address = os.name != "nt"


def replace_running_copy(port, wait=40):
    """If an earlier MStool holds the port, ask it to quit and wait until it has."""
    base = f"http://127.0.0.1:{port}"
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with direct.open(base + "/api/state", timeout=5) as r:
            state = json.load(r)
    except (OSError, ValueError):
        return  # nothing there, or not something that talks like MStool
    if not isinstance(state, dict) or "running" not in state:
        return
    print("MStool is already running. Closing the old one...", flush=True)
    try:
        direct.open(urllib.request.Request(base + "/api/quit", b"{}", {"X-MStool": "1"}), timeout=5).close()
    except urllib.error.HTTPError:
        raise SystemExit("The running copy is too old to be closed from here. Stop it once by hand "
                         "(Ctrl+C in its window, or restart the computer), then start again.")
    except OSError:
        pass  # it may already be closing
    deadline = time.time() + wait
    while time.time() < deadline:
        try:
            direct.open(base + "/api/state", timeout=2).close()
        except urllib.error.URLError as e:
            if isinstance(e.reason, ConnectionRefusedError):
                return
        except OSError:
            pass  # still busy shutting down
        time.sleep(0.5)
    raise SystemExit("The old copy did not close. Stop it by hand and try again.")


def serve(port, open_tab):
    config.load()
    replace_running_copy(port)
    app = App()
    try:
        server = Server(("127.0.0.1", port), handler(app, port))
    except OSError:
        raise SystemExit(f"Port {port} is used by another program. Try: ui --port 8766")
    url = f"http://127.0.0.1:{port}"
    app.on_updated = server.shutdown
    closing = threading.Event()
    threading.Thread(target=app.watch_updates, args=(closing,), daemon=True).start()
    threading.Thread(target=app.watch_pages, args=(closing, server.shutdown), daemon=True).start()
    print(f"MStool is at {url}  (Ctrl+C to quit)", flush=True)
    if open_tab:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        closing.set()
        app.shutdown()          # finish first: a new launch waits for the port to close
        server.server_close()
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
