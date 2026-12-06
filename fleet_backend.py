"""Select the C++ kernels when installed. A checkout can run the Python reference."""
import os

mode = os.environ.get("FLEET_BACKEND", "auto")
if mode not in {"auto", "python", "cpp"}:
    raise ValueError("FLEET_BACKEND must be auto, python or cpp")
kernels = None
if mode != "python":
    try:
        import _fleet_kernels as kernels
    except ModuleNotFoundError as exc:
        if mode == "cpp" or exc.name != "_fleet_kernels":
            raise
