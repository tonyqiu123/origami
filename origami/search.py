"""Looks for a program that is short enough, with fixed steps that are the same for every design. `python -m origami build --search` and programs/sweep.py use it.

  1. one sheet, 4 seeds, both table mappers
  2. one sheet, split into pages by each register of 2 to 5 bits, or by a clock that the design makes itself, then the two best of these registers with 4 seeds and both table mappers
  3. the best page register of step 2, and the CRC operation for each register of 5 to 16 bits
  4. two sheets, 4 seeds, both table mappers
  5. two sheets, split into pages as in step 2

It stops at the first step with a program that is fast enough, and proves that one, or if that fails the next best, up to four. The best one is the shortest.
If every pass has to show its pins in the same word, because the host counts on that time, it is the one that shows them first.
"""
import collections
import re
import concurrent.futures as cf
import time

from .build import build, total
from .front import Design


def attempt(files, top, config):
    try: r = build(files, top, do_prove=False, log=lambda *_: None, **config)[0]
    except Exception as e: return config, None, None, f'{type(e).__name__}: {str(e).strip()[-160:]}', 0
    return config, r.n, total(r), '', r.s.commit if config.get('level') and hasattr(r, 's') else 0


def common(errors):
    """The error that came most often, if the numbers in it do not count, and of those the one with the smallest numbers. That a register cannot be the page, or
    that the CRC operation is of no use, is no reason why the core does not fit."""
    kinds = collections.defaultdict(list); errors = list(errors)
    for e in [e for e in errors if 'cannot be the page' not in e and 'CRC operation cannot' not in e] or errors: kinds[re.sub(r'\d+', '#', e)].append(([int(x) for x in re.findall(r'\d+', e)], e))
    return min(max(kinds.values(), key=len))[1]


OURS = ('CompileError', 'SourceError', 'ValueError')     # errors about the design. Any other one is a fault of the compiler


class Search:
    """known: options of build() that hold for every try. allowed: the most words in a pass, or None."""

    def __init__(self, files, top, known, allowed, log=lambda *_: None):
        self.files, self.top, self.known, self.allowed, self.log = files, top, known, allowed, log
        self.tries, self.why, self.step, self.best, self.not_proved, self.made, self.regs = [], '', 0, None, [], None, None
        try: d = Design(files, top, known.get('params'), bool(known.get('clock_pin'))); self.regs, self.ticks = d.regs, d.ticks
        except Exception as e: self.why = f'{type(e).__name__}: {str(e).strip()[-300:]}'

    def run(self, configs, minutes):
        """Tries them side by side, one for each processor, until the time is up."""
        end = time.time() + 60 * minutes
        pool = cf.ProcessPoolExecutor()
        jobs = [pool.submit(attempt, self.files, self.top, {**self.known, **c}) for c in configs]
        try:
            for j in cf.as_completed(jobs, timeout=max(1, end - time.time())): self.tries.append(j.result())
        except cf.TimeoutError: self.why = 'time ran out'
        for p in list(getattr(pool, '_processes', {}).values()): p.kill()
        pool.shutdown(wait=False, cancel_futures=True)

    def short(self, n): return self.allowed is None or n <= self.allowed
    def good(self): return sorted((t for t in self.tries if t[1]), key=lambda t: (0 if self.short(t[1]) else t[1], t[4], t[1], t[2]))
    def faults(self): return sorted({t[3] for t in self.tries if t[3] and t[3].split(':')[0] not in OURS})
    def fits(self): return any(self.short(t[1]) for t in self.good()[:1])
    def pages(self): return [n for n, b in self.regs.items() if 2 <= len(b) <= 5 or n in self.ticks]

    def ladder(self, minutes=40):
        """The steps above, each with so many minutes."""
        both = [{'seed': s, 'abc': a} for s in range(1, 5) for a in (False, True)]
        paged = lambda: next((t[0]['page'] for t in self.good() if 'page' in t[0]), None)

        def again(sheets):
            """The two best page registers, with all that was not tried for them."""
            names = list(dict.fromkeys(t[0]['page'] for t in self.good() if 'page' in t[0] and t[0].get('sheets', 1) == sheets))[:2]
            todo = [(c, n) for c in both[1:] for n in names] or [(both[1], n) for n in self.pages()]      # no program at all: the other mapper for each register
            return [{'page': n, **c, **({'sheets': 2} if sheets == 2 else {})} for c, n in todo]
        steps = [('one sheet', [lambda: both]),
                 ('one sheet, in pages', [lambda: [{'page': n, 'seed': 1, 'abc': False} for n in self.pages()], lambda: again(1)]),
                 ('one sheet, with the CRC operation', [lambda: [{**({'page': paged()} if paged() else {}), 'crc': n, 'seed': 1, 'abc': False} for n, b in self.regs.items() if 5 <= len(b) <= 16]]),
                 ('two sheets', [lambda: [{'sheets': 2, **c} for c in both]]),
                 ('two sheets, in pages', [lambda: [{'sheets': 2, 'page': n, 'seed': 1, 'abc': False} for n in self.pages()], lambda: again(2)])]
        for self.step, (name, parts) in enumerate(steps, 1):
            end = time.time() + 60 * minutes
            for part in parts:
                if not self.fits() and time.time() < end: self.run(part(), (end - time.time()) / 60)
            g = self.good()
            self.log(f'{self.top}: step {self.step} of 5, {name}: ' + (f'{g[0][1]} words a pass, {self.allowed or "any number"} allowed' if g else 'no program'))
            if self.fits(): break

    def prove(self):
        """Compiles the best one again, with its proof, and leaves (r, d, proof) in `made`."""
        for x in self.faults(): self.log(f'{self.top}: FAULT of the compiler, please report it. A try ended with {x}')
        if not self.good():
            late = self.why == 'time ran out'
            last = [t for t in self.tries if t[0].get('sheets') == 2] or self.tries       # the reason why two sheets are not enough says more
            if last and (late or not self.why): self.why = common(t[3] for t in last) + ', and for other tries time ran out' * late
            self.why = self.why or 'nothing to try'
            return
        quick = self.fits()
        for config, n, words, _, _ in self.good()[:4]:
            if self.best and quick and self.allowed and n > self.allowed: break
            self.best = {'config': config, 'words_a_pass': n, 'words': words, 'fits': quick}
            try:
                made = build(self.files, self.top, do_prove=True, log=lambda *_: None, **config)
                if made[2] and made[0].n == n: self.made, self.why = made, ''; return
            except Exception as e:
                self.why = f'proof: {type(e).__name__}: {str(e).strip()[-200:]}'
                self.not_proved.append([config, self.why])
