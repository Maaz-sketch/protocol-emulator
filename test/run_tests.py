"""Runs the RTL tests without 'make' (for Windows). Put this file in the test folder."""
from pathlib import Path

from cocotb_tools.runner import get_runner

here = Path(__file__).resolve().parent
runner = get_runner("icarus")
runner.build(
    sources=[here.parent / "src" / "project.v", here / "tb.v"],
    hdl_toplevel="tb",
    build_dir=here / "sim_build" / "windows",
    always=True,
)
runner.test(hdl_toplevel="tb", test_module="test", test_dir=here,
            build_dir=here / "sim_build" / "windows")
