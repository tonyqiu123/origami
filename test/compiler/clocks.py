"""Does a design with clocks of its own do in one pass what its source does in one clock?

    python test/compiler/clocks.py                needs Icarus Verilog

clocks.v has dividers, ripple counters, gated clocks, latches and resets that a design makes itself. For each of them source.py simulates the source next
to the netlist that the compiler starts from (origami/clocks.py makes it), and the program is compiled and proved. Five designs must be refused, one of them for its memory. Two more have
nothing to do with clocks: always_one has a register with a bit that is always 1, which once started as 0. shift_or_sample has a register that either shifts
or changes in one bit only, and the compiler once shifted it in both cases.
Then the two older and simpler ways are switched off for three open cores that they can treat. For two the result must be the same, proved for every state and
input. The third has a divider, and there the older way keeps the clock twice, so that one is simulated.
At last clocks.py is changed in three places, one at a time. The simulation must reject each change.
"""
import concurrent.futures as cf
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [ROOT, HERE]
import reader                                                                         # noqa: E402
import source                                                                         # noqa: E402
from build import cores, sources                                                      # noqa: E402  programs/build.py
from origami import clocks, front                                                     # noqa: E402
from origami.build import build                                                       # noqa: E402

FILES = [os.path.join(HERE, 'clocks.v')]
GOOD = ['divided', 'ripple', 'gated', 'latches', 'resets', 'loads', 'selected', 'falling', 'slow_reset', 'latch_only', 'short_reset', 'self_reset', 'divides', 'divides_slowly', 'always_one', 'shift_or_sample']
SLOW = {'divides', 'divides_slowly'}      # Verilog divides with 32 bits, so their netlists are large
REFUSED = {'both_edges': 'both edges', 'clk_as_signal': 'as a signal', 'gated_clk': 'out of clk', 'circle': 'circle', 'large_memory': '65536 bits'}
SIMPLE = ['ir_remote_matthewpoh', 'i2c_slave_alexforencich']
DIVIDER = 'i2s_top_rx_matejgomboc'
# what is changed in clocks.py, and the design whose simulation has to notice it
D = "now.all(c['connections']['D'])"
STEP = f"forced(c, now, pick(fired.get(n, '0'), now.all(c['connections']['Q']), {D}))"
PLANTED = [('a register on a divided clock sees what was there before the clock', STEP, STEP.replace(D, D.replace('now', 'Now({})')), 'divided'),
           ('only two rounds', "        now = nxt\n    else", "        now = nxt\n        if _: break\n    else", 'ripple'),
           ('no reset within a clock', STEP, STEP[len('forced(c, now, '):-1], 'resets')]


def program(top):
    """A short search: the program has to be right here, and not short."""
    try: r, _, proof = build(FILES, top, abc=top in SLOW, shrinks=0, tries=10, log=lambda *_: None); return proof['proved'], f'{r.n} words, proved'
    except Exception as e: return False, f'{type(e).__name__}: {str(e)[-600:]}' + ''.join(open(f).read()[-2000:] for f in re.findall(r'see (\S+\.log)', str(e)))


def main():
    wrong = 0

    def say(ok, what, text):
        nonlocal wrong
        wrong += not ok; print(f'{"ok   " if ok else "WRONG"} {what}: {text}', flush=True)
    for top in GOOD:
        try:
            long = 2000 if top in SLOW else 20000; ok, text = source.same('clocks_' + top, top, FILES, {}, long)
            say(ok and int(re.match(r'\d+', text)[0]) > 75 * long, f'{top}, simulation', text)
        except Exception as e: say(False, top, f'{type(e).__name__}: {str(e)[-600:]}')
    for top, why in REFUSED.items():
        try: front.Design(FILES, top); say(False, f'{top}, refused', 'accepted')
        except front.SourceError as e: say(why in str(e), f'{top}, refused', str(e))

    pool = cores(); simple = front.prep_script

    def always(files, top, params=None, edges=False, clock_pin=False): return simple(files, top, params, 'settle' if edges else False, clock_pin)
    for n in SIMPLE:
        top, files = sources(pool[n]); args = files, top, pool[n]['parameters'], 'clock_pin' in pool[n]
        try:
            a = front.Design(*args); front.prep_script = always; b = front.Design(*args)
            for d in (a, b): d.called = {name: q for q, name in d.pretty.items() if not name[0].startswith('$')}; d.behind = {}
            ok, text, _ = reader.prove(a, b); say(ok, f'{n}, both ways', text)
        except Exception as e: say(False, f'{n}, both ways', f'{type(e).__name__}: {str(e)[-600:]}')
        finally: front.prep_script = simple

    top, files = sources(pool[DIVIDER]); front.prep_script = always
    try: ok, text = source.same('clocks_' + top, top, files, pool[DIVIDER]['parameters'], 20000); say(ok, f'{DIVIDER}, the new way', text)
    finally: front.prep_script = simple

    text = open(clocks.__file__).read(); right = clocks.settle
    for what, old, new, top in PLANTED:
        assert text.count(old) == 1, old
        spoiled = {'__name__': 'spoiled'}; exec(compile(text.replace(old, new), 'spoiled', 'exec'), spoiled)
        spoiled['ClockError'] = clocks.ClockError; clocks.settle = spoiled['settle']
        try: ok, out = source.same('clocks_spoiled_' + top, top, FILES, {}, 20000)
        except front.SourceError as e: ok, out = None, f'refused, {e}'
        finally: clocks.settle = right
        say(ok is False, f'{top}, {what}', f'{"rejected" if ok is False else "NOT REJECTED"}, {out}')
    with cf.ProcessPoolExecutor() as pool:
        for top, (ok, text) in zip(GOOD, pool.map(program, GOOD)): say(ok, f'{top}, program', text)
    sys.exit(bool(wrong))


if __name__ == '__main__': main()
