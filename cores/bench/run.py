#!/usr/bin/env python3
"""Run the shells of the pool in Icarus Verilog against the device models and checkers.

    run.py [NAME ...]       needs iverilog, cocotb 2 and fetch.py run first

Without a name it runs every shell that has a test in shell_sim.py. Prints one line for each.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import fetch    # noqa: E402

# Switches of the cores themselves, for simulation only. SIM_FAST makes a wait of 1 ms, 12001 clocks, 80 clocks long.
DEFINES = {"usb_hid_host_min_nand2mario": {"SIM_FAST": 1}}


def run(core, extra):
    from cocotb_tools.runner import get_runner
    name = core["name"]
    build = fetch.BUILD / "sim" / name
    build.mkdir(parents=True, exist_ok=True)
    args = fetch.compile_args(core)
    runner = get_runner("icarus")
    log = build / "run.log"
    runner.build(sources=[a for a in args if not a.startswith("-I")], includes=[a[2:] for a in args if a.startswith("-I")],
                 hdl_toplevel=name, build_dir=build, build_args=["-g2012"], defines=DEFINES.get(name, {}),
                 timescale=("1ns", "1ps"), always=True, log_file=log)
    results = runner.test(hdl_toplevel=name, test_module="shell_sim", test_dir=fetch.work_dir(core) or HERE, build_dir=build, log_file=build / "test.log",
                          results_xml=str(build / "results.xml"), extra_env={"CORE": name, "PYTHONPATH": str(HERE), **extra})
    return Path(results).read_text()


def main():
    tested = re.findall(r'^    "(\w+)": lambda', (HERE / "shell_sim.py").read_text(), re.M)
    names = sys.argv[1:] or tested
    if len(names) > 1:          # one process each, so that one bad core cannot stop the rest
        return max(subprocess.call([sys.executable, __file__, name]) for name in names)
    core = next(c for c in fetch.load_pool() if c["name"] == names[0])
    for extra in ([{"READ": "0"}, {"READ": "1"}] if "read" in core["pins"] else [{}]):
        what = " ".join([names[0], *(f"{k}={v}" for k, v in extra.items())])
        try:
            xml = run(core, extra)
        except (Exception, SystemExit) as err:
            print(f"FAIL  {what}: {type(err).__name__} {err}", flush=True)
            return 1
        log = (fetch.BUILD / "sim" / names[0] / "test.log").read_text()
        notes = re.findall(r"((?:measured|SCL runs).*)", log)
        if "<failure" in xml or "<error" in xml:
            why = re.findall(r"(?:AssertionError|Error|Contention)[^\n]*(?:\n[^\n]*){0,3}", log)
            print(f"FAIL  {what}: {why[-1] if why else 'see the log'}", flush=True)
            return 1
        print(f"ok    {what} {' '.join(notes)}", flush=True)
    return 0


if __name__ == "__main__":
    os.environ.setdefault("COCOTB_ANSI_OUTPUT", "0")
    sys.exit(main())
