"""K35 desktop launcher.

Starts the local K35 backend (FastAPI + SQLite) on 127.0.0.1, opens the UI in the
default browser and shows a small control window (Open K35, Open data folder,
Stop K35). Packaged as the windowed ``K35.exe`` by ``packaging/k35.spec``.

Command line (also useful for IT / scripted installs):
  K35.exe                     start, open browser, show control window
  K35.exe --port 9000         listen on a specific port
  K35.exe --data-dir D:\\K35   keep data somewhere other than %%LOCALAPPDATA%%\\K35\\data
  K35.exe --no-browser        do not open the browser automatically
  K35.exe --headless          run without the control window (stop from Task Manager)
  K35.exe --version / --help
"""
from __future__ import annotations

import argparse
import ctypes
import http.client
import json
import logging
import logging.handlers
import os
import socket
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

DEFAULT_PORT = 8135
PORT_SPAN = 20
MUTEX_NAME = "Local\\K35OrchestratorSingleton"
MUTEX_ALREADY_EXISTS = 183

FROZEN = bool(getattr(sys, "frozen", False))
HOME_DIR = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "K35"
LOG_DIR = HOME_DIR / "logs"
LOG_FILE = LOG_DIR / "k35.log"
RUNTIME_FILE = HOME_DIR / "runtime.json"

log = logging.getLogger("k35.launcher")


# ---------------------------------------------------------------------------
# Small Windows helpers
# ---------------------------------------------------------------------------

def _message_box(text: str, title: str = "K35", error: bool = False) -> None:
    try:
        flags = 0x10 if error else 0x40  # MB_ICONERROR / MB_ICONINFORMATION
        ctypes.windll.user32.MessageBoxW(None, str(text), title, flags | 0x40000)
    except Exception:
        pass


def _setup_logging() -> None:
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=2_000_000, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root = logging.getLogger()
        root.setLevel(logging.INFO)
        root.addHandler(handler)
    except Exception:
        pass
    # In the windowed build sys.stdout / sys.stderr are None. Point them at the log
    # so nothing in uvicorn / FastAPI / Tk can fail on a missing stream.
    if sys.stdout is None or sys.stderr is None:
        try:
            stream = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
        except Exception:
            stream = open(os.devnull, "w", encoding="utf-8")
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream


def _acquire_mutex() -> tuple[object, bool]:
    """Return (handle, already_running). Handle must be kept alive by the caller."""
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = k32.CreateMutexW(None, False, MUTEX_NAME)
        if not handle:
            return None, False
        return handle, ctypes.get_last_error() == MUTEX_ALREADY_EXISTS
    except Exception:
        return None, False


def _release_mutex(handle: object) -> None:
    try:
        if handle:
            ctypes.WinDLL("kernel32").CloseHandle(handle)
    except Exception:
        pass


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _pick_port(preferred: int = 0) -> int:
    if preferred:
        return preferred
    for port in range(DEFAULT_PORT, DEFAULT_PORT + PORT_SPAN):
        if _port_free(port):
            return port
    raise RuntimeError("No free local port found between %d and %d." % (DEFAULT_PORT, DEFAULT_PORT + PORT_SPAN - 1))


def _health_ok(port: int) -> bool:
    """Direct localhost HTTP check (no system proxy involved)."""
    try:
        conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=1.5)
        try:
            conn.request("GET", "/api/health")
            resp = conn.getresponse()
            body = resp.read()
            return resp.status == 200 and json.loads(body).get("service") == "K35"
        finally:
            conn.close()
    except Exception:
        return False


def _read_runtime() -> dict | None:
    try:
        return json.loads(RUNTIME_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None


def _write_runtime(port: int, url: str, data_dir: str) -> None:
    try:
        HOME_DIR.mkdir(parents=True, exist_ok=True)
        RUNTIME_FILE.write_text(json.dumps({
            "pid": os.getpid(), "port": port, "url": url, "data_dir": data_dir,
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }), encoding="utf-8")
    except Exception:
        log.warning("could not write runtime file", exc_info=True)


def _clear_runtime() -> None:
    try:
        info = _read_runtime()
        if info and int(info.get("pid") or 0) == os.getpid():
            RUNTIME_FILE.unlink()
    except Exception:
        pass


def _existing_instance_url(wait_seconds: float) -> str | None:
    deadline = time.time() + wait_seconds
    while True:
        info = _read_runtime()
        if info:
            try:
                port = int(info.get("port") or 0)
                if port and _health_ok(port):
                    return f"http://127.0.0.1:{port}"
            except Exception:
                pass
        if time.time() >= deadline:
            return None
        time.sleep(0.35)


def _open_browser(url: str) -> None:
    try:
        webbrowser.open(url, new=2)
    except Exception:
        log.warning("could not open browser for %s", url, exc_info=True)


def _icon_path() -> Path | None:
    candidates = []
    if FROZEN:
        candidates.append(Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "assets" / "k35.ico")
    candidates.append(Path(__file__).resolve().parent / "k35.ico")
    for path in candidates:
        if path.exists():
            return path
    return None


# ---------------------------------------------------------------------------
# Server control
# ---------------------------------------------------------------------------

class LocalServer:
    """Runs the K35 FastAPI app with uvicorn inside a background thread."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.url = f"http://127.0.0.1:{port}"
        self._server = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        import uvicorn  # imported lazily so --help/--version stay instant

        from backend.app.main import app as fastapi_app

        config = uvicorn.Config(
            fastapi_app,
            host="127.0.0.1",
            port=self.port,
            loop="asyncio",
            http="h11",
            ws="none",
            lifespan="on",
            log_config=None,
            access_log=False,
            timeout_graceful_shutdown=4,
        )
        self._server = uvicorn.Server(config)
        # The control window owns shutdown (should_exit), never uvicorn's signal handlers.
        self._server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        self._thread = threading.Thread(target=self._server.run, name="k35-server", daemon=True)
        self._thread.start()

        deadline = time.time() + 45
        while time.time() < deadline:
            if self._server.started:
                break
            if not self._thread.is_alive():
                raise RuntimeError("K35 server stopped during startup. See the log for details.")
            time.sleep(0.05)
        else:
            raise RuntimeError("K35 server did not become ready within 45 seconds. See the log for details.")

        if not _health_ok(self.port):
            raise RuntimeError("K35 server started but the health check failed. See the log for details.")

    def is_alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def join(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout=timeout)

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        self.join(timeout=8)


# ---------------------------------------------------------------------------
# Control window (Tk)
# ---------------------------------------------------------------------------

def _round_rect(canvas, x1, y1, x2, y2, radius, **kwargs):
    points = [
        x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
        x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
        x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=24, **kwargs)


def _run_window(server: LocalServer, data_dir: Path) -> None:
    import tkinter as tk

    CANVAS, SURFACE, FIELD = "#f7f6f2", "#ffffff", "#faf9f6"
    INK, INK2, INK3, LINE = "#1e1d1a", "#56534c", "#858077", "#e6e3db"
    ACCENT, ACCENT_HOVER, SOFT, SOFT_HOVER = "#1f6a56", "#185544", "#f1efe9", "#e8e5de"
    mono = "Consolas"
    ui = "Segoe UI"

    root = tk.Tk()
    root.title("K35")
    root.configure(bg=CANVAS)
    root.resizable(False, False)
    icon = _icon_path()
    if icon:
        try:
            root.iconbitmap(default=str(icon))
        except Exception:
            pass

    width, height = 424, 356
    x = max(0, (root.winfo_screenwidth() - width) // 2)
    y = max(0, (root.winfo_screenheight() - height) // 3)
    root.geometry(f"{width}x{height}+{x}+{y}")

    stop_guard = {"stopping": False}

    # --- Brand header -------------------------------------------------------
    header = tk.Frame(root, bg=CANVAS)
    header.pack(fill="x", padx=24, pady=(22, 10))
    mark = tk.Canvas(header, width=40, height=40, bg=CANVAS, highlightthickness=0)
    mark.pack(side="left")
    _round_rect(mark, 1, 1, 39, 39, 11, fill=INK, outline=INK)
    mark.create_text(20, 20, text="K35", fill="#ffffff", font=(ui, 10, "bold"))
    titles = tk.Frame(header, bg=CANVAS)
    titles.pack(side="left", padx=(12, 0))
    tk.Label(titles, text="K35", bg=CANVAS, fg=INK, font=(ui, 16, "bold")).pack(anchor="w")
    tk.Label(titles, text="Agent orchestration", bg=CANVAS, fg=INK3, font=(ui, 9)).pack(anchor="w")

    # --- Status card --------------------------------------------------------
    card = tk.Frame(root, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
    card.pack(fill="x", padx=24)
    inner = tk.Frame(card, bg=SURFACE)
    inner.pack(fill="x", padx=16, pady=14)

    status_row = tk.Frame(inner, bg=SURFACE)
    status_row.pack(fill="x")
    dot = tk.Canvas(status_row, width=10, height=10, bg=SURFACE, highlightthickness=0)
    dot.pack(side="left")
    dot.create_oval(1, 1, 9, 9, fill="#1f6a56", outline="")
    status_label = tk.Label(status_row, text="Running on this PC", bg=SURFACE, fg=INK, font=(ui, 10, "bold"))
    status_label.pack(side="left", padx=(8, 0))

    url_var = tk.StringVar(value=server.url)
    url_entry = tk.Entry(inner, textvariable=url_var, state="readonly", readonlybackground=FIELD, fg=INK,
                         relief="flat", bd=0, highlightthickness=1, highlightbackground=LINE,
                         highlightcolor=LINE, font=(mono, 10), justify="center")
    url_entry.pack(fill="x", ipady=7, pady=(10, 6))

    tk.Label(inner, text="Local only. Not reachable from other devices on the network.", bg=SURFACE, fg=INK3,
             font=(ui, 8)).pack(anchor="w")

    # --- Actions ------------------------------------------------------------
    buttons = {}

    def open_browser() -> None:
        _open_browser(server.url)

    def open_data_folder() -> None:
        try:
            os.startfile(str(data_dir))  # type: ignore[attr-defined]
        except Exception:
            _message_box(f"Could not open the data folder:\n{data_dir}", error=True)

    def stop_and_close() -> None:
        if stop_guard["stopping"]:
            return
        stop_guard["stopping"] = True
        status_label.configure(text="Stopping K35...", fg=INK2)
        dot.delete("all")
        dot.create_oval(1, 1, 9, 9, fill="#858077", outline="")
        for btn in buttons.values():
            try:
                btn.configure(state="disabled")
            except Exception:
                pass
        root.update_idletasks()
        root.configure(cursor="watch")
        try:
            threading.Thread(target=server.stop, daemon=True).start()
        except Exception:
            pass
        # Poll for the server thread to finish so the window stays responsive.
        def finish_when_stopped() -> None:
            if server.is_alive() and not stop_guard.get("force"):
                root.after(120, finish_when_stopped)
                return
            try:
                server.stop()
            except Exception:
                pass
            root.destroy()

        root.after(150, finish_when_stopped)

    primary = tk.Button(root, text="Open K35", command=open_browser, bg=ACCENT, fg="#ffffff",
                        activebackground=ACCENT_HOVER, activeforeground="#ffffff", relief="flat", bd=0,
                        font=(ui, 10, "bold"), cursor="hand2", pady=9, highlightthickness=0)
    primary.pack(fill="x", padx=24, pady=(16, 8))
    buttons["primary"] = primary

    secondary = tk.Frame(root, bg=CANVAS)
    secondary.pack(fill="x", padx=24)
    secondary.grid_columnconfigure(0, weight=1, uniform="b")
    secondary.grid_columnconfigure(1, weight=1, uniform="b")

    def make_secondary(parent, text, command):
        btn = tk.Button(parent, text=text, command=command, bg=SOFT, fg=INK, activebackground=SOFT_HOVER,
                        activeforeground=INK, relief="flat", bd=0, font=(ui, 9), cursor="hand2", pady=7,
                        highlightthickness=0)
        return btn

    data_btn = make_secondary(secondary, "Open data folder", open_data_folder)
    data_btn.grid(row=0, column=0, sticky="ew", padx=(0, 4))
    stop_btn = make_secondary(secondary, "Stop K35", stop_and_close)
    stop_btn.grid(row=0, column=1, sticky="ew", padx=(4, 0))
    buttons["data"] = data_btn
    buttons["stop"] = stop_btn

    tk.Label(root, text="Closing this window stops K35. Your data and API keys stay on this PC.",
             bg=CANVAS, fg=INK3, font=(ui, 8)).pack(side="bottom", pady=(0, 16))

    root.protocol("WM_DELETE_WINDOW", stop_and_close)
    try:
        root.lift()
        root.attributes("-topmost", True)
        root.after(350, lambda: root.attributes("-topmost", False))
    except Exception:
        pass

    try:
        root.mainloop()
    finally:
        try:
            root.destroy()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="K35", add_help=False, description="K35 local agent orchestration launcher")
    parser.add_argument("--port", type=int, default=0, help=f"listen port (default: first free port from {DEFAULT_PORT})")
    # NOTE: %% escapes to a literal % under argparse's %()-style help interpolation.
    parser.add_argument("--data-dir", default="", help=r"data folder (default: %%LOCALAPPDATA%%\K35\data)")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser automatically")
    parser.add_argument("--headless", action="store_true", help="run without the control window")
    parser.add_argument("--version", action="store_true", help="show the version and exit")
    parser.add_argument("-h", "--help", action="store_true", help="show this help and exit")
    return parser


def _show_text(title: str, text: str, error: bool = False) -> None:
    # A windowed exe has no console, so surface informational text in a message box.
    if FROZEN or sys.stdout is None or not sys.stdout.isatty():
        _message_box(text, title=title, error=error)
    else:
        print(text)


def main(argv: list[str] | None = None) -> int:
    _setup_logging()

    # Parse CLI before anything else so --help / --version work instantly and
    # parser errors surface through a clean message box instead of a traceback.
    try:
        parser = build_parser()
        args = parser.parse_args(argv)
    except Exception as exc:
        log.error("command line parse failed: %s\n%s", exc, traceback.format_exc())
        _show_text("K35 - cannot start",
                   f"K35 could not parse its command line:\n\n{exc}\n\nDetails are in the log:\n{LOG_FILE}", error=True)
        return 1

    if args.help:
        try:
            _show_text("K35 - command line options", parser.format_help())
        except Exception as exc:
            log.error("could not render help: %s\n%s", exc, traceback.format_exc())
            _show_text("K35 - cannot start",
                       f"K35 could not render its help text:\n\n{exc}\n\nDetails are in the log:\n{LOG_FILE}", error=True)
        return 0
    if args.version:
        try:
            from backend.app.config import VERSION  # noqa: WPS433
        except Exception:
            VERSION = "1.0.0"
        _show_text("K35", f"K35 {VERSION}")
        return 0

    # The control window is a GUI; make it crisp on high-DPI displays.
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    data_dir = Path(args.data_dir).expanduser().resolve() if args.data_dir else (HOME_DIR / "data")
    if args.data_dir:
        os.environ["K35_AGENTS_DATA"] = str(data_dir)
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        log.error("cannot create data dir %s: %s", data_dir, exc)
        _show_text("K35 - cannot start", f"K35 could not create its data folder:\n{data_dir}\n\n{exc}", error=True)
        return 1

    mutex_handle, already_running = _acquire_mutex()
    if already_running:
        url = _existing_instance_url(12.0)
        _release_mutex(mutex_handle)
        if url:
            log.info("K35 already running at %s", url)
            if not args.no_browser:
                _open_browser(url)
            return 0
        _show_text("K35", "K35 is already running but is still starting up.\nWait a few seconds and open K35 again.")
        return 1

    server: LocalServer | None = None
    exit_code = 0
    try:
        port = _pick_port(args.port)
        server = LocalServer(port)
        log.info("starting K35 on %s with data dir %s", server.url, data_dir)
        try:
            server.start()
        except Exception as exc:
            log.error("startup failed: %s\n%s", exc, traceback.format_exc())
            _show_text("K35 - cannot start",
                       f"K35 could not start.\n\n{exc}\n\nDetails are in the log:\n{LOG_FILE}", error=True)
            return 1

        _write_runtime(port, server.url, str(data_dir))
        log.info("K35 ready at %s", server.url)
        if not args.no_browser:
            _open_browser(server.url)

        if args.headless:
            try:
                while server.is_alive():
                    time.sleep(0.5)
            except KeyboardInterrupt:
                pass
        else:
            try:
                _run_window(server, data_dir)
            except Exception:
                log.exception("control window failed; falling back to headless mode")
                while server.is_alive():
                    time.sleep(0.5)
    except Exception as exc:
        log.error("fatal: %s\n%s", exc, traceback.format_exc())
        _show_text("K35 - unexpected error", f"K35 hit an unexpected error:\n\n{exc}\n\nDetails are in the log:\n{LOG_FILE}", error=True)
        exit_code = 1
    finally:
        if server is not None:
            try:
                server.stop()
            except Exception:
                pass
        _clear_runtime()
        _release_mutex(mutex_handle)
        log.info("K35 stopped")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
