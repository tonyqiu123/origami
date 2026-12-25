#!/usr/bin/env python3
"""Run the tests of the whole chip in Icarus Verilog, through its 24 pins only.

    run.py [TEST ...]       needs iverilog and cocotb 2

The names are those of the tests in chip_sim.py. Without one it runs all. SEED=n in the environment changes every random choice, and LONG=n makes
the random programs n times as long. RTL=folder takes the sources from there and not from src/.
The list of sources comes from info.yaml. A source whose modules are all in the memory model is only a stand-in for it and is left out.
"""
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
MODEL = sorted((REPO / "test" / "sram_model").glob("*.v"))


def modules(path):
    return set(re.findall(r"^\s*module\s+(\w+)", path.read_text(), re.M))


def sources(folder):
    """The files of the chip that are compiled, from the list in info.yaml."""
    text = (REPO / "info.yaml").read_text()
    names = re.findall(r'^\s+- "([\w./]+\.s?v)"', text[text.index("source_files:"):], re.M)
    memory = set().union(*map(modules, MODEL))
    return [folder / name for name in names if not modules(folder / name) or modules(folder / name) - memory]


def build(folder, where):
    from cocotb_tools.runner import get_runner
    runner = get_runner("icarus")
    where.mkdir(parents=True, exist_ok=True)
    # Without FUNCTIONAL the model of the memory takes its inputs through timing checks, and what these do depends on the version of the simulator.
    runner.build(sources=[*sources(folder), *MODEL, HERE / "board.v"], hdl_toplevel="board", build_dir=where, build_args=["-g2012"], defines={"FUNCTIONAL": 1},
                 timescale=("1ps", "1ps"), always=True, log_file=where / "build.log")
    return runner


def run(runner, where, tests=(), extra=None):
    """Returns {test: None if it passed, or its first line about the failure}."""
    results = runner.test(hdl_toplevel="board", test_module="chip_sim", test_dir=HERE, build_dir=where, testcase=list(tests) or None,
                          log_file=where / "test.log", results_xml=str(where / "results.xml"),
                          extra_env={"PYTHONPATH": f"{HERE}{os.pathsep}{REPO}", **(extra or {})})
    found = {}
    for case in re.findall(r"<testcase .*?(?:/>|</testcase>)", Path(results).read_text(), re.S):
        name = re.search(r' name="([^"]+)"', case)[1]
        found[name] = None if "<failure" not in case and "<error" not in case else "failed"
    return found


def main():
    os.environ.setdefault("COCOTB_ANSI_OUTPUT", "0")
    folder = Path(os.environ.get("RTL", REPO / "src"))
    where = Path(os.environ.get("BUILD", HERE / "build"))
    runner = build(folder, where)
    try:
        found = run(runner, where, sys.argv[1:])
    except SystemExit:
        found = {}
    log = (where / "test.log").read_text()
    for name, text in re.findall(r"running chip_sim\.(\w+)(.*?)(?=running chip_sim|\Z)", log, re.S):
        for line in re.findall(r"(?:measured|\w*Error:)[^\n]*", text):
            print(f"{name}: {line[:900]}")
    print("\n".join(f"{'ok   ' if why is None else 'FAIL '} {name}" for name, why in found.items()) or "no test ran")
    return int(not found or any(found.values()))


if __name__ == "__main__":
    sys.exit(main())
