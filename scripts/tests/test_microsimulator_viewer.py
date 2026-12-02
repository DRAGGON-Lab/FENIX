"""Optional loopback tests against the native MicroSimulator session."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from examples.export_repressilator import export_repressilator
from examples.notebooks.microsimulator_viewer import (
    _desktop_executable,
    open_viewer,
    start_viewer,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "spec/oscillators/examples/single-cell"
COLONY = ROOT / "examples/notebooks/planar_colony.run.json"
MICROSIMULATOR_PYTHON = os.environ.get("MICROSIMULATOR_PYTHON")


class TestDesktopViewer(unittest.TestCase):
    def test_configured_bundle_opens_an_owned_process(self):
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory) / "Micro Simulator.app"
            executable = app / "Contents/MacOS/MicroSimulator"
            executable.parent.mkdir(parents=True)
            executable.touch(mode=0o755)
            with (
                patch.dict(os.environ, {"MICROSIMULATOR_APP": str(app)}),
                patch(
                    "examples.notebooks.microsimulator_viewer.subprocess.Popen"
                ) as spawn,
            ):
                spawn.return_value.wait.side_effect = [
                    subprocess.TimeoutExpired(str(executable), 0.5),
                    0,
                ]
                spawn.return_value.poll.return_value = None
                viewer = open_viewer(COLONY, backend="desktop")
                self.assertEqual(spawn.call_args.args[0], [str(executable)])
                self.assertIn(str(COLONY), viewer._repr_html_())
                viewer.close()
                spawn.return_value.terminate.assert_called_once_with()

    def test_missing_configured_application_fails_explicitly(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, {"MICROSIMULATOR_APP": directory}),
            self.assertRaisesRegex(RuntimeError, "desktop executable not found"),
        ):
            _desktop_executable()

    def test_unknown_backend_fails_before_launch(self):
        with self.assertRaisesRegex(ValueError, "backend must be"):
            open_viewer(COLONY, backend="unknown")


@unittest.skipUnless(
    MICROSIMULATOR_PYTHON, "set MICROSIMULATOR_PYTHON for native viewer tests"
)
class TestMicroSimulatorViewer(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        run_path = Path(directory.name) / "repressilator.run.json"
        document = export_repressilator(
            (FIXTURE / "design.json").read_bytes(),
            (FIXTURE / "experiment.json").read_bytes(),
        )
        run_path.write_text(json.dumps(document), encoding="utf-8")
        self.run_path = run_path
        self.viewer = start_viewer(
            run_path, microsimulator_python=Path(MICROSIMULATOR_PYTHON)
        )
        self.addCleanup(self.viewer.close)
        self.origin = f"http://{urlsplit(self.viewer.url).netloc}"

    def read(self, route="", *, origin=None):
        request = Request(self.viewer.url + route)
        if origin is not None:
            request.method = "POST"
            request.add_header("Origin", origin)
        with urlopen(request, timeout=3) as response:
            return response.read()

    def test_viewer_advances_and_retains_the_native_session(self):
        self.assertEqual(urlsplit(self.viewer.url).hostname, "127.0.0.1")
        self.assertIn(b"MicroSimulator CPU", self.read())
        initial = json.loads(self.read("state"))
        self.assertEqual(initial["time"], 0)
        self.assertEqual(initial["time_unit"], "s")
        self.assertEqual(len(initial["cells"]), 1)
        self.assertEqual(len(initial["counts"]), 6)
        advanced = json.loads(self.read("step", origin=self.origin))
        self.assertEqual(advanced["time"], 5)
        self.assertEqual(advanced["steps"], 320)
        self.assertNotEqual(advanced["counts"], initial["counts"])
        self.assertEqual(json.loads(self.read("state")), advanced)
        self.assertEqual(json.loads(self.read("reset", origin=self.origin)), initial)
        self.viewer.close()
        self.assertEqual(self.viewer.process.returncode, 0)

    def test_colony_starts_paused_grows_divides_and_closes(self):
        colony = start_viewer(COLONY, microsimulator_python=Path(MICROSIMULATOR_PYTHON))
        self.addCleanup(colony.close)
        origin = f"http://{urlsplit(colony.url).netloc}"

        def request(route, method):
            with urlopen(
                Request(colony.url + route, method=method, headers={"Origin": origin}),
                timeout=3,
            ) as response:
                return response.read()

        initial = json.loads(request("state", "GET"))
        self.assertEqual(initial["steps"], 0)
        self.assertEqual(initial["time_unit"], "h")
        self.assertEqual(len(initial["cells"]), 1)
        self.assertEqual(initial, json.loads(request("state", "GET")))
        grown = json.loads(request("step", "POST"))
        self.assertGreater(grown["cells"][0]["length"], initial["cells"][0]["length"])
        for _ in range(100):
            if grown["finished"]:
                break
            grown = json.loads(request("step", "POST"))
        self.assertTrue(grown["finished"])
        self.assertEqual(len(grown["cells"]), 32)
        self.assertTrue(
            all(
                cell["position"][2] == cell["direction"][2] == 0
                for cell in grown["cells"]
            )
        )
        self.assertEqual(initial, json.loads(request("reset", "POST")))
        self.assertEqual(request("close", "POST"), b"")
        self.assertEqual(colony.process.wait(timeout=3), 0)

    def test_state_controls_require_capability_and_same_origin(self):
        with self.assertRaises(HTTPError) as denied:
            self.read("step", origin="https://example.test")
        self.assertEqual(denied.exception.code, 403)
        with self.assertRaises(HTTPError) as denied:
            urlopen(self.origin + "/state", timeout=3)
        self.assertEqual(denied.exception.code, 404)
        self.assertEqual(json.loads(self.read("state"))["steps"], 0)

    def test_open_viewer_opens_the_browser_and_returns_a_handle(self):
        with patch(
            "examples.notebooks.microsimulator_viewer.webbrowser.open"
        ) as browser:
            viewer = open_viewer(self.run_path)
            self.addCleanup(viewer.close)
            browser.assert_called_once_with(viewer.url)
            self.assertIn(viewer.url, viewer._repr_html_())
            self.assertIsNone(viewer.process.poll())
