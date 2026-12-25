#!/usr/bin/env python3
"""Plant faults in a copy of the sources of the chip, blindly, and see whether the tests of the whole chip reject them.

    mutate.py FIRST COUNT           faults number FIRST to FIRST + COUNT - 1. The same number gives the same fault while the sources stay the same

Each fault changes one operator or one constant at a random place of one file. Nobody reads the code for it: the script only knows the tokens of
Verilog. A fault that does not compile is left out, and so is one with which the simulator does not come to an end, such as a loop of the source that
counts the wrong way: that is no circuit. One that passes all tests is printed as MISSED with its place: either no test can see it because it changes
nothing that SPEC.md promises, or a test is missing.
"""
import os
import random
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import run

SWAPS = {"==": ["!="], "!=": ["=="], "&&": ["||"], "||": ["&&"], "+": ["-"], "-": ["+"], "&": ["|"], "|": ["&", "^"], "^": ["|", "&"], "~": [""],
         "!": [""], ">>": ["<<"], "<<": [">>"], ">=": [">", "<"], "<": [">=", "=="], ">": ["<=", "=="]}
TOKEN = re.compile(r"""(?P<skip>//[^\n]*|/\*.*?\*/|"[^"\n]*"|`\w+|\(\*.*?\*\)|<=|===|!==|>>>|<<<)|(?P<sized>\d+\s*'s?[bdhoBDHO][0-9a-fA-F_]+)|(?P<name>[A-Za-z_$][\w$]*)
                       |(?P<number>\d+)|(?P<operator>==|!=|&&|\|\||>>|<<|>=|~&|~\||~\^|[+\-&|^~!<>])""", re.S | re.X)
TESTS = ["fractions", "lock", "interrupt", "links", "one_link_for_two", "random_programs", "clocks", "pairs", "owners", "after_reset", "while_it_runs",
         "host_speed", "a_follower_alone", "late_and_cleared", "strobes", "pins_change_hands", "reset_in_a_pass", "cut_off",
         "settings_alone", "far_ticks"]                                                                         # the quick ones first


def places(text):
    """[(offset, old token, its kind)] of everything that can be changed."""
    out = []
    for match in TOKEN.finditer(text):
        kind = match.lastgroup
        if kind in ("sized", "number") or kind == "operator" and match[0] in SWAPS:
            out.append((match.start(), match[0], kind))
    return out


def change(r, old, kind):
    if kind == "operator":
        return r.choice(SWAPS[old])
    if kind == "number":
        return str(max(0, int(old) + r.choice((-1, 1))))
    size, base, digits = re.fullmatch(r"(\d+)\s*'(s?[bdhoBDHO])([0-9a-fA-F_]+)", old).groups()
    radix = {"b": 2, "o": 8, "d": 10, "h": 16}[base[-1].lower()]
    value = int(digits.replace("_", ""), radix) ^ 1 << r.randrange(int(size))       # one bit of it
    return f"{size}'{base}" + {2: f"{value:b}", 8: f"{value:o}", 10: f"{value}", 16: f"{value:x}"}[radix]


def plant(number, folder):
    """Write the sources with fault `number` into a folder. Returns what was changed."""
    r = random.Random(number)
    files = {path.name: path.read_text() for path in run.sources(run.REPO / "src")}
    everything = [(name, *place) for name, text in files.items() for place in places(text)]
    while True:
        name, at, old, kind = r.choice(everything)
        new = change(r, old, kind)
        if new != old:
            break
    text = files[name]
    files[name] = text[:at] + new + text[at + len(old):]
    folder.mkdir(parents=True, exist_ok=True)
    for path in (run.REPO / "src").iterdir():               # headers and all others as they are
        if path.is_file():
            (folder / path.name).write_text(files.get(path.name) or path.read_text(errors="replace"))
    return f"{name}:{text.count(chr(10), 0, at) + 1}:{at - text.rfind(chr(10), 0, at)} {old} -> {new or 'nothing'}"


def watched(command, env, seconds=300, megabytes=350):
    """Run a command and end it, with all that it has started, if it needs too much. Returns its output and why it was ended, or None."""
    with tempfile.TemporaryFile("w+") as text:
        job = subprocess.Popen(command, env=env, stdout=text, stderr=subprocess.STDOUT, start_new_session=True)
        end, why = time.time() + seconds, None
        while job.poll() is None and not why:
            time.sleep(0.3)
            table = subprocess.run(["ps", "-A", "-o", "pgid=,rss="], capture_output=True, text=True).stdout.split()
            used = sum(int(rss) for group, rss in zip(table[::2], table[1::2]) if int(group) == job.pid) // 1024
            why = f"needs {used} MB" if used > megabytes else f"needs {seconds} s" if time.time() > end else None
        if why:
            os.killpg(job.pid, signal.SIGKILL)
            job.wait()
        text.seek(0)
        return text.read(), why


def judge(where):
    """The first test that rejects the sources in where/src, 'left out' with the reason, or None."""
    env = {**os.environ, "RTL": str(where / "src"), "BUILD": str(where / "build"), "COCOTB_ANSI_OUTPUT": "0"}
    for test in TESTS:
        text, why = watched([sys.executable, str(run.HERE / "run.py"), test], env)
        if why:
            return "left out", f"{test} does not come to an end, it {why}"
        if "ok    " + test not in text:
            if "FAIL  " + test not in text and "no test ran" not in text:
                return "left out", "does not compile"
            why = [line for line in text.splitlines() if "Error" in line]
            return test, why[0][len(test) + 2:][:110] if why else "stops"
    return None, ""


def main():
    first, count = int(sys.argv[1]), int(sys.argv[2])
    where = Path(os.environ.get("BUILD", run.HERE / "build")) / "faults"
    missed = rejected = 0
    for number in range(first, first + count):
        began, what = time.time(), plant(number, where / "src")
        test, why = judge(where)
        missed += test is None
        rejected += test not in (None, "left out")
        print(f"{'MISSED  ' if test is None else 'left out' if test == 'left out' else 'rejected'} {number}: {what}"
              f"{f', {test}: {why}' if test else ''} ({time.time() - began:.0f} s)", flush=True)
    print(f"{rejected} rejected, {missed} missed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
