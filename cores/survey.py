#!/usr/bin/env python3
"""Measure the fetched cores: does each shell build, and what is inside?

    survey.py [--icarus] [NAME ...]     needs iverilog and yosys on the PATH, and fetch.py run first

--icarus runs only the first step, which needs a few MB of memory.

For each core: Icarus Verilog must elaborate the shell, the shell must have exactly the ports of the
contract, and Yosys counts flip-flops, clock nets with their edges, latches and memory bits after
flattening and dead logic removal. The counts are for the core inside its shell, before any mapping.
Writes cores/build/survey.json and prints a table.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import fetch

PORTS = {
    "clk": ("input", 1), "rst": ("input", 1),
    "uio_in": ("input", 8), "uio_out": ("output", 8), "uio_oe": ("output", 8),
    "ui_in": ("input", 5), "uo_out": ("output", 6),
    "in_data": ("input", 8), "in_valid": ("input", 1), "in_ready": ("output", 1),
    "out_data": ("output", 8), "out_valid": ("output", 1), "out_ready": ("input", 1),
}
TIMEOUT = 300


def run(cmd, cwd=None):
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT, cwd=cwd)
    except subprocess.TimeoutExpired:
        return 1, f"timed out after {TIMEOUT} s"
    return done.returncode, done.stdout + done.stderr


def last_error(text):
    lines = [ln for ln in text.splitlines() if "error" in ln.lower()] or text.splitlines()
    return (lines[0] if lines else "failed").replace(str(fetch.BUILD) + "/", "")[:200]


def param(cell, name):
    return int(cell["parameters"].get(name, "0"), 2)


def survey(core, icarus_only=False):
    out = {"name": core["name"]}
    if not core.get("shell"):
        return {**out, "error": "no shell"}
    args = fetch.compile_args(core)
    standard = core.get("language", "2005")
    flag = "-g2012" if standard == "sv" else "-g2005-sv"
    code, text = run(["iverilog", flag, "-t", "null", "-s", core["name"], *args], fetch.work_dir(core))
    out["icarus"] = "ok" if code == 0 else last_error(text)
    if icarus_only:
        return out

    with tempfile.TemporaryDirectory() as tmp:
        net = Path(tmp) / "net.json"
        includes = [a for a in args if a.startswith("-I")]
        files = [a for a in args if not a.startswith("-I")]
        script = (
            f"read_verilog -sv {' '.join(includes)} {' '.join(files)}\n"
            f"hierarchy -check -top {core['name']}\nproc\nflatten\nopt -full\nmemory_collect\nopt_clean -purge\n"
            f"write_json {net}\n"
        )
        path = Path(tmp) / "run.ys"
        path.write_text(script)
        code, text = run(["yosys", "-q", "-s", str(path)], fetch.work_dir(core))
        if code:
            return {**out, "error": last_error(text)}
        module = json.loads(net.read_text())["modules"][core["name"]]

    ports = {n: (p["direction"], len(p["bits"])) for n, p in module["ports"].items()}
    out["ports_ok"] = ports == PORTS
    if not out["ports_ok"]:
        out["ports_diff"] = sorted(set(ports.items()) ^ set(PORTS.items()))

    names = {}
    for name, info in module["netnames"].items():
        for bit in info["bits"]:
            if bit not in names or len(name) < len(names[bit]):
                names[bit] = name
    flops, latches, memory, clocks, resets, black = 0, 0, 0, set(), set(), set()
    for cell in module["cells"].values():
        kind = cell["type"]
        if "dff" in kind and kind.startswith("$"):
            flops += param(cell, "WIDTH")
            bit = cell["connections"]["CLK"][0]
            clocks.add(("posedge " if param(cell, "CLK_POLARITY") else "negedge ") + names.get(bit, str(bit)))
            for pin in ("ARST", "ALOAD", "SET", "CLR"):
                if pin in cell["connections"]:
                    resets.add(names.get(cell["connections"][pin][0], "?"))
        elif "latch" in kind:
            latches += param(cell, "WIDTH")
        elif kind.startswith("$mem"):
            memory += param(cell, "WIDTH") * param(cell, "SIZE")
            for port in range(param(cell, "WR_PORTS")):
                bit = cell["connections"]["WR_CLK"][port]
                clocks.add("write port " + names.get(bit, str(bit)))
        elif not kind.startswith("$"):
            black.add(kind)
    out.update(flip_flops=flops, clocks=sorted(clocks), async_resets=sorted(resets),
               latches=latches, memory_bits=memory)
    if black:
        out["black_boxes"] = sorted(black)
    return out


def main():
    names = [a for a in sys.argv[1:] if a != "--icarus"]
    icarus_only = "--icarus" in sys.argv[1:]
    pool = [c for c in fetch.load_pool() if not names or c["name"] in names]
    rows = []
    for core in pool:
        row = survey(core, icarus_only)
        rows.append(row)
        if icarus_only and "error" not in row:
            print(f"{row['name']:32} icarus={row['icarus']}", flush=True)
            continue
        if "error" in row:
            print(f"{row['name']:32} ERROR {row['error']}", flush=True)
            continue
        print(f"{row['name']:32} icarus={row['icarus']} ports={'ok' if row['ports_ok'] else row['ports_diff']} "
              f"ff={row['flip_flops']} latch={row['latches']} mem={row['memory_bits']} "
              f"clocks={row['clocks']} async={row['async_resets']} {row.get('black_boxes', '')}", flush=True)
    if icarus_only:
        return
    fetch.BUILD.mkdir(exist_ok=True)
    (fetch.BUILD / "survey.json").write_text(json.dumps(rows, indent=1) + "\n")


if __name__ == "__main__":
    main()
