"""Optional loopback tests against the native MicroSimulator session."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from examples.export_repressilator import export_repressilator
from examples.notebooks.microsimulator_viewer import open_viewer, start_viewer

FIXTURE = Path(__file__).resolve().parents[2] / "spec/oscillators/examples/single-cell"
MICROSIMULATOR_PYTHON = os.environ.get("MICROSIMULATOR_PYTHON")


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
        self.assertEqual(initial["time_s"], 0)
        self.assertEqual(len(initial["counts"]), 6)
        advanced = json.loads(self.read("step", origin=self.origin))
        self.assertEqual(advanced["time_s"], 5)
        self.assertEqual(advanced["steps"], 320)
        self.assertNotEqual(advanced["counts"], initial["counts"])
        self.assertEqual(json.loads(self.read("state")), advanced)
        self.assertEqual(json.loads(self.read("reset", origin=self.origin)), initial)
        self.viewer.close()
        self.assertEqual(self.viewer.process.returncode, 0)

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
