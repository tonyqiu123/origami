#!/usr/bin/env python3
"""Does a blind fault that all tests of the chip missed change anything at all?

    harmless.py NUMBER...           numbers of checkers/chip/mutate.py, needs yosys and yosys-abc

The chip with the fault takes the place of the layout's netlist in netlist.py. That proves, for every state and every input at once, that each
register gets the same next value and the same value in reset, and that each output and each pin of a memory is the same. If all of that holds, both
chips behave the same for ever, and no test could have seen the fault.

If it does not hold, the fault makes a difference in some state. The chip may never reach that state, so this is only a question. The places are
printed, and somebody has to answer it. An undefined value of the chip with the fault counts as 0.
"""
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "checkers" / "chip")]
import mutate                                                                                    # noqa: E402
import netlist                                                                                   # noqa: E402


def main():
    with tempfile.TemporaryDirectory() as folder:
        rtl = netlist.read_rtl(folder)
        for number in sys.argv[1:]:
            src = Path(folder) / number / "src"
            what = mutate.plant(int(number), src)
            try:
                ok, text = netlist.prove(rtl, netlist.read_rtl(folder, str(src), "setundef -zero"), folder)
            except SystemExit as e:                 # Yosys makes no circuit of it, or one with something that nothing drives
                print(f"NO PROOF {number}: {what}: {str(e).strip().splitlines()[-1][:200]}", flush=True)
                continue
            text = text.split("\nin one state ")[-1].split("\n")[0] if not ok else "every register, output and memory pin is proved the same"
            print(f"{'harmless' if ok else 'DIFFERS '} {number}: {what}: {text}", flush=True)


if __name__ == "__main__":
    main()
