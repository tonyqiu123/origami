#!/usr/bin/env python3
"""Run the shells of the pool in Icarus Verilog against the device models and checkers.

    run.py [NAME ...]       needs iverilog, cocotb 2 and fetch.py run first

Without a name it runs every shell that has a test in shell_sim.py. Prints one line for each. A core with `variants` in its entry
is built and run once for each set of parameters.
SHORT=1 in the environment asks for the short form of a bench that has one, so far can_node, and REST=1 for what that leaves out. They are for the
chip, where both together take 20 minutes.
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


def cases(core):
    """[(what to print, environment of the bench, parameters of the core)]"""
    if "variants" in core:
        return [(" ".join(f"{k}={v}" for k, v in p.items()), {"VARIANT": str(n)}, p) for n, p in enumerate(core["variants"])]
    if "read" in core["pins"]:
        return [(f"READ={n}", {"READ": str(n)}, {}) for n in (0, 1)]
    return [("", {}, {})]


def run(core, extra, parameters, build, sources=()):
    """Build and simulate. `sources` replaces the files of the core. Returns the result file of cocotb and the log."""
    from cocotb_tools.runner import get_runner
    name = core["name"]
    build.mkdir(parents=True, exist_ok=True)
    args = [str(s) for s in sources] or fetch.compile_args(core)
    runner = get_runner("icarus")
    log = build / "run.log"
    runner.build(sources=[a for a in args if not a.startswith("-I")], includes=[a[2:] for a in args if a.startswith("-I")],
                 hdl_toplevel=name, build_dir=build, build_args=["-g2012"], defines=DEFINES.get(name, {}), parameters=parameters,
                 timescale=("1ns", "1ps"), always=True, log_file=log)
    results = runner.test(hdl_toplevel=name, test_module="shell_sim", test_dir=fetch.work_dir(core) or HERE, build_dir=build, log_file=build / "test.log",
                          results_xml=str(build / "results.xml"), extra_env={"CORE": name, "PYTHONPATH": str(HERE), **extra})
    return Path(results).read_text(), (build / "test.log").read_text()


def judge(core, extra, parameters, build, sources=()):
    """(passed, one line about it)"""
    try:
        xml, log = run(core, extra, parameters, build, sources)
    except (Exception, SystemExit) as err:
        return False, f"{type(err).__name__} {err}"
    if "<failure" in xml or "<error" in xml:
        why = re.findall(r"(?:AssertionError|Error|Contention)[^\n]*(?:\n[^\n]*){0,3}", log)
        return False, why[-1] if why else "see the log"
    if "<testcase" not in xml:
        return False, "no test ran"
    return True, " ".join(re.findall(r"((?:measured|SCL runs).*)", log))


def main():
    tested = re.findall(r'^    "(\w+)": lambda', (HERE / "shell_sim.py").read_text(), re.M)
    names = sys.argv[1:] or tested
    if len(names) > 1:          # one process each, so that one bad core cannot stop the rest
        return max(subprocess.call([sys.executable, __file__, name]) for name in names)
    core = next(c for c in fetch.load_all() if c["name"] == names[0])
    bad = 0
    for what, extra, parameters in cases(core):
        folder = "_".join([names[0], *re.findall(r"\w+", what)])
        passed, text = judge(core, extra, parameters, fetch.BUILD / "sim" / folder)
        bad += not passed
        print(f"{'ok   ' if passed else 'FAIL '} {names[0]} {what}{' ' if passed else ': '}{text}", flush=True)
    return int(bad > 0)


if __name__ == "__main__":
    os.environ.setdefault("COCOTB_ANSI_OUTPUT", "0")
    sys.exit(main())
