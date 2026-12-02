"""Open a MicroSimulator Run in a local viewer."""

import json
import os
import secrets
import shutil
import subprocess
import sys
import webbrowser
from dataclasses import dataclass
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryFile
from threading import Thread

MICROSIMULATOR_ROOT = Path(__file__).resolve().parents[3] / "MicroSimulator"


def _stop(process: subprocess.Popen) -> None:
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


@dataclass
class Viewer:
    url: str
    process: subprocess.Popen[str]

    def _repr_html_(self) -> str:
        return f'<a href="{escape(self.url, quote=True)}" target="_blank" rel="noopener">Open MicroSimulator viewer</a>'

    def close(self) -> None:
        """Stop this viewer and release its native MicroSimulator session."""
        if self.process.stdin is not None:
            self.process.stdin.close()
        _stop(self.process)
        if self.process.stdout is not None:
            self.process.stdout.close()


@dataclass
class DesktopViewer:
    run_path: Path
    process: subprocess.Popen

    def _repr_html_(self) -> str:
        return (
            "<p>In MicroSimulator, choose <strong>Open a document</strong> "
            "and select this Run. Then press <strong>Play</strong>.</p>"
            f"<p><code>{escape(str(self.run_path))}</code></p>"
        )

    def close(self) -> None:
        """Close the desktop instance started by this notebook."""
        if self.process.poll() is None:
            self.process.terminate()
        _stop(self.process)


def _desktop_executable() -> Path:
    configured = os.environ.get("MICROSIMULATOR_APP")
    if configured:
        candidates = [Path(configured).expanduser().absolute()]
    else:
        targets = [
            MICROSIMULATOR_ROOT / "target" / name for name in ("release", "debug")
        ]
        candidates = [
            *(target / "bundle/macos/MicroSimulator.app" for target in targets),
            *(target / "MicroSimulator" for target in targets),
            Path("/Applications/MicroSimulator.app"),
            Path.home() / "Applications/MicroSimulator.app",
        ]
    for candidate in candidates:
        if candidate.suffix == ".app":
            candidate /= "Contents/MacOS/MicroSimulator"
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    raise RuntimeError(
        "MicroSimulator desktop executable not found. Set MICROSIMULATOR_APP "
        "to the installed executable or .app bundle."
    )


def open_desktop_viewer(run_path: Path) -> DesktopViewer:
    """Start a dedicated desktop window and identify the document to open."""
    run_path = run_path.resolve(strict=True)
    executable = _desktop_executable()
    with TemporaryFile(mode="w+t", encoding="utf-8") as errors:
        process = subprocess.Popen(
            [str(executable)],
            cwd=executable.parent,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=errors,
        )
        try:
            process.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            return DesktopViewer(run_path, process)
        errors.seek(0)
        raise RuntimeError(
            f"MicroSimulator desktop exited during startup. {errors.read().strip()}"
        )


def _microsimulator_python() -> Path:
    configured = os.environ.get("MICROSIMULATOR_PYTHON")
    python_bin = Path("Scripts/python.exe" if os.name == "nt" else "bin/python")
    candidates = [
        Path(sys.executable),
        MICROSIMULATOR_ROOT / ".venv" / python_bin,
    ]
    if cli := shutil.which("microsimulator"):
        candidates.append(Path(cli).parent / python_bin.name)
    if configured:
        candidates.insert(0, Path(configured).expanduser().absolute())

    for candidate in dict.fromkeys(candidates):
        if not candidate.is_file():
            continue
        try:
            probe = subprocess.run(
                [
                    str(candidate),
                    "-c",
                    "from microsimulator import Session, read_document",
                ],
                capture_output=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if probe.returncode == 0:
            return candidate
    raise RuntimeError(
        "MicroSimulator's Python engine could not be loaded. "
        "Install MicroSimulator in the notebook environment or sync the "
        "MicroSimulator checkout beside FENIX, then rerun this cell."
    )


def open_viewer(run_path: Path, *, backend: str = "browser") -> Viewer | DesktopViewer:
    """Open a paused Run in the browser or start the installed desktop app."""
    if backend == "desktop":
        return open_desktop_viewer(run_path)
    if backend != "browser":
        raise ValueError("backend must be 'browser' or 'desktop'")
    viewer = start_viewer(run_path, microsimulator_python=_microsimulator_python())
    try:
        webbrowser.open(viewer.url)
    except webbrowser.Error:
        # The link remains available in the notebook output.
        pass
    return viewer


def start_viewer(run_path: Path, *, microsimulator_python: Path) -> Viewer:
    """Return after the native session is ready and the loopback socket is bound."""
    with TemporaryFile(mode="w+t", encoding="utf-8") as errors:
        process = subprocess.Popen(
            [
                str(microsimulator_python.expanduser().absolute()),
                str(Path(__file__).resolve()),
                str(run_path.resolve(strict=True)),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=errors,
            text=True,
        )
        ready: Queue[str] = Queue()
        assert process.stdout is not None
        Thread(target=lambda: ready.put(process.stdout.readline()), daemon=True).start()
        try:
            url = ready.get(timeout=15).strip()
            if url.startswith("http://127.0.0.1:"):
                return Viewer(url, process)
        except Empty as exc:
            Viewer("", process).close()
            raise RuntimeError(
                "MicroSimulator viewer did not start within 15 seconds"
            ) from exc
        except BaseException:
            Viewer("", process).close()
            raise
        Viewer("", process).close()
        errors.seek(0)
        raise RuntimeError(
            f"Could not start the MicroSimulator viewer.\n{errors.read().strip()}"
        )


def serve(run_path: Path) -> None:
    # Import the native engine in its own installed Python environment.
    import microsimulator as ms

    document = ms.read_document(run_path)
    session = ms.Session(document)
    model = document["spec"]["model"]
    model_spec = model["spec"]
    title = model_spec.get("title") or model.get("metadata", {}).get(
        "name", "MicroSimulator"
    )
    time_unit = model_spec.get("units", {}).get("time", "s")
    extension = model_spec.get("extensions", {}).get("FENIX_p10_export")
    page = Path(__file__).with_suffix(".html").read_bytes()
    prefix = f"/{secrets.token_urlsafe(24)}"
    batch_steps = max(1, round((5 if extension else 0.2) / session.time_step))

    def state() -> bytes:
        header, _ = session.frame()
        frame = json.loads(header)["scene"]["frame"]
        cells = frame["cells"]
        counts = None
        if extension and len(cells) == 1:
            levels = dict(
                zip(
                    frame["channel_metadata"]["species"],
                    cells[0]["species"],
                    strict=True,
                )
            )
            counts = {
                name: extension["conversion_volume_um3"] * levels[name]
                for name in extension["state_to_species"].values()
            }
        return json.dumps(
            {
                "title": title,
                "time": session.time,
                "time_unit": time_unit,
                "batch_time": batch_steps * session.time_step,
                "steps": session.completed_steps,
                "finished": session.stop_reached,
                "cells": [
                    {
                        key: cell[key]
                        for key in (
                            "id",
                            "parent_id",
                            "position",
                            "direction",
                            "length",
                            "radius",
                        )
                    }
                    for cell in cells
                ],
                "counts": counts,
            },
            allow_nan=False,
        ).encode()

    # Validate the initial frame before returning a viewer URL.
    state()

    class Handler(BaseHTTPRequestHandler):
        def setup(self) -> None:
            self.request.settimeout(3)
            super().setup()

        def log_message(self, *_args: object) -> None:
            pass

        def respond(self, content: bytes, content_type: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self) -> None:
            if self.headers.get("Host") != host:
                self.send_error(403)
            elif self.path == f"{prefix}/":
                self.respond(page, "text/html; charset=utf-8")
            elif self.path == f"{prefix}/state":
                self.respond(state(), "application/json")
            else:
                self.send_error(404)

        def do_POST(self) -> None:
            if self.headers.get("Host") != host or self.headers.get("Origin") != origin:
                self.send_error(403)
                return
            if self.path == f"{prefix}/close":
                self.respond(b"", "text/plain", status=204)
                Thread(target=server.shutdown, daemon=True).start()
                return
            if self.path not in (f"{prefix}/step", f"{prefix}/reset"):
                self.send_error(404)
                return
            try:
                if self.path.endswith("/reset"):
                    session.reset()
                elif not session.stop_reached:
                    session.step(batch_steps)
                self.respond(state(), "application/json")
            except ms.SessionError as exc:
                self.respond(
                    json.dumps({"error": str(exc)}).encode(),
                    "application/json",
                    status=422,
                )

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        host = f"127.0.0.1:{server.server_port}"
        origin = f"http://{host}"

        # EOF arrives on explicit close or when the notebook kernel exits.
        def watch_notebook() -> None:
            # This thread may still be waiting when the browser closes first.
            # Use the descriptor without holding a buffered I/O lock at exit.
            while os.read(sys.stdin.fileno(), 1):
                pass
            server.shutdown()

        Thread(target=watch_notebook, daemon=True).start()
        print(f"{origin}{prefix}/", flush=True)
        server.serve_forever(poll_interval=0.1)


if __name__ == "__main__":
    serve(Path(sys.argv[1]))
