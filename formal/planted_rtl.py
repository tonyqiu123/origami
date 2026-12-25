"""Can the check of the sheet's fetch fail? Changes one line of src/sheet.v at a time, in a copy, and runs the check on it.

  python formal/planted_rtl.py        needs yosys, yosys-smtbmc and bitwuzla

Every change must be rejected, and the unchanged file must pass.
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), 'src')
WORK = os.path.join(os.path.dirname(HERE), 'build', 'planted_rtl')
FAULTS = [
    ('a tick during a pass is forgotten', 'pend  <= ~start & ~follow & (pend | tick);', 'pend  <= 1\'b0;'),
    ('a waiting tick starts two passes', 'pend  <= ~start & ~follow & (pend | tick);', 'pend  <= ~follow & (pend | tick);'),
    ('a tick of a follower waits until it stops following', 'pend  <= ~start & ~follow & (pend | tick);', 'pend  <= ~start & (pend | tick);'),
    ('late is never set', 'late  <= (late & ~clear) | (((tick & ~follow) | start) & ~idle);', 'late  <= 1\'b0;'),
    ('late is lost if the host clears it in the same clock', 'late  <= (late & ~clear) | (((tick & ~follow) | start) & ~idle);', 'late  <= ~clear & (late | (((tick & ~follow) | start) & ~idle));'),
    ('the host cannot clear late', '(late & ~clear)', 'late'),
    ('a follower is late by its own ticks', '((tick & ~follow) | start)', '(tick | start)'),
    ('a pass goes on after the end mark', 'wire         idle   = ~act | ending;', 'wire         idle   = ~act;'),
    ('the end mark in the fetch misses one bit', "wire         ending = act & (mem_q[22:15] == 8'hF8);", "wire         ending = act & (mem_q[22:16] == 7'h7C);"),
    ('the next page is read before the last write to it', 'assign page     = st_n[7:0];', 'assign page     = st[7:0];'),
    ('the word counter skips a word', "if (issue) pc <= mem_addr + 8'd1;", "if (issue) pc <= mem_addr + (mem_addr == 8'd77 ? 8'd2 : 8'd1);"),
    ('inputs are sampled in every word', 'if (first) begin', 'if (act) begin'),
    ('inputs are sampled one word late', 'first <= start;', 'first <= first_d; first_d <= start;'),
    ('state changes without a word', '.valid(irv)', '.valid(irv | tick)'),
    ('a follower starts by itself', 'wire         start  = follow ? peer_start : own_start;', 'wire         start  = own_start;'),
    ('a follower that is started too early does not say so', '(((tick & ~follow) | start) & ~idle)', '((tick & ~follow) & ~idle)'),
    ('a locked clock ticks in the clock of its edge', ' & ~(lock_en & pedge)', ''),
    ('the lock delay loses its high byte', 'cnt <= lock_at;', "cnt <= {8'd0, lock_at[7:0]};"),
    ('inputs are those of the clock after the tick', 'pin_s <= pin_q;', 'pin_s <= pins;'),
    ('a commit without a word', 'assign commit   = irv & cmt;', 'assign commit   = cmt;'),
]


def passes(text):
    os.makedirs(WORK, exist_ok=True)
    open(os.path.join(WORK, 'sheet.v'), 'w').write(text)
    script = f'read_verilog -sv -formal -DORIGAMI_FORMAL -I {HERE} {WORK}/sheet.v; read_verilog {SRC}/exec.v; prep -top origami_sheet; async2sync; ' \
             f'chformal -assume -early; formalff -clk2ff -ff2anyinit -hierarchy; flatten; dffunmap; write_smt2 -wires {WORK}/m.smt2'
    subprocess.run(['yosys', '-q', '-p', script], check=True, capture_output=True)
    out = [subprocess.run(['yosys-smtbmc', '-s', 'bitwuzla', '-t', '8', *more, f'{WORK}/m.smt2'], capture_output=True, text=True).stdout for more in ([], ['-i'])]
    return all('Status: PASSED' in o or 'Status: passed' in o for o in out)


def main():
    good = open(os.path.join(SRC, 'sheet.v')).read()
    wrong = 0 if passes(good) else 1
    print(f'{"ok   " if not wrong else "WRONG"} the sheet as it is: {"rejected" if wrong else "passes"}', flush=True)
    for what, old, new in FAULTS:
        assert good.count(old) == 1, old
        text = good.replace(old, new)
        if 'first_d' in new: text = text.replace('    reg          first; ', '    reg          first_d = 0; reg first; ')
        bad = passes(text)
        wrong += bad
        print(f'{"WRONG" if bad else "ok   "} {what}: {"passes" if bad else "rejected"}', flush=True)
    return wrong


if __name__ == '__main__': sys.exit(1 if main() else 0)
