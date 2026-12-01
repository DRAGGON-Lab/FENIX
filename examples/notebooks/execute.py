"""Execute example notebooks in fresh kernels and check their rendered outputs."""

import argparse
import os
import sys
from pathlib import Path

import nbformat
from jupyter_client import AsyncKernelManager
from nbclient import NotebookClient

HERE = Path(__file__).resolve().parent
NOTEBOOKS = {
    "m0_gfp_authoring": 1,
    "m0_gfp_conditions": 1,
    "single_cell_circuits": 6,
    "community_oscillators": 10,
    "repressilator_microsimulator": 2,
}


def check_outputs(notebook, minimum_figures):
    nbformat.validate(notebook)
    figures = sum(
        bool({"image/png", "image/svg+xml"} & output.get("data", {}).keys())
        for cell in notebook.cells
        if cell.cell_type == "code"
        for output in cell.outputs
    )
    if figures < minimum_figures:
        raise AssertionError(
            f"Expected at least {minimum_figures} figures, got {figures}"
        )
    for cell in notebook.cells:
        if cell.cell_type == "code" and "skip-execution" not in cell.metadata.get(
            "tags", []
        ):
            assert cell.execution_count is not None
            assert all(output.output_type != "error" for output in cell.outputs)
    return figures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write", action="store_true", help="refresh committed outputs"
    )
    parser.add_argument(
        "--notebook", action="append", choices=NOTEBOOKS, help="select by notebook stem"
    )
    args = parser.parse_args()
    os.environ.setdefault("MPLBACKEND", "module://matplotlib_inline.backend_inline")
    for name in args.notebook or NOTEBOOKS:
        minimum_figures = NOTEBOOKS[name]
        path = HERE / f"{name}.ipynb"
        notebook = nbformat.read(path, as_version=4)
        if not args.write:
            check_outputs(notebook, minimum_figures)
        manager = AsyncKernelManager(kernel_name="python3")
        manager.kernel_spec.argv = [
            sys.executable,
            "-m",
            "ipykernel_launcher",
            "-f",
            "{connection_file}",
        ]
        NotebookClient(
            notebook,
            km=manager,
            timeout=300,
            resources={"metadata": {"path": str(HERE)}},
        ).execute(cleanup_kc=True)
        figures = check_outputs(notebook, minimum_figures)
        if args.write:
            nbformat.write(notebook, path)
        print(f"PASS · {path.name} ({figures} rendered figures)")


if __name__ == "__main__":
    main()
