import concurrent.futures as cf, os, sys, time
sys.path.insert(0, os.getcwd())
from origami import compile as C
from origami.build import build
text = open('test/compiler/crowded.v').read()
def one(a):
    bits, n, terms, old = a; f = f'build/crowd_{bits}_{n}_{terms}.v'
    s = text.replace('reg [167:0] past', f'reg [{bits - 1}:0] past').replace('past[159:0]', f'past[{bits - 9}:0]').replace('% 168', f'% {bits}').replace('past[167:160]', f'past[{bits - 1}:{bits - 8}]')
    s = s.replace('reg [3:0] n', f'reg [{n - 1}:0] n').replace('% 4]', f'% {n}]').replace('[13:0] pick', f'[{terms - 1}:0] pick').replace('j < 14', f'j < {terms}')
    os.makedirs('build', exist_ok=True); open(f, 'w').write(s)
    if old: C.deep = lambda j, r: False
    t = time.time()
    try: r, _, p = build([f], 'crowded', do_prove=not old, shrinks=1, tries=20, log=lambda *_: None); x = f'{r.n} words'
    except Exception as e: x = f'{type(e).__name__} {str(e)[-110:]}'
    return a, x, round(time.time() - t)
if __name__ == '__main__':
    todo = [(b, n, k, old) for b, n, k in ((168, 4, 14), (168, 8, 14), (168, 8, 18), (176, 2, 14), (176, 2, 18), (176, 3, 12)) for old in (True, False)]
    with cf.ProcessPoolExecutor() as pool:
        for f in cf.as_completed([pool.submit(one, a) for a in todo]):
            a, x, t = f.result(); print('WAY', *a[:3], 'first order' if a[3] else 'both', x, t, 's', flush=True)
