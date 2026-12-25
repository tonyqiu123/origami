import sys, json, os, time
R=os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path[:0]=[R,R+'/programs']
from build import sources
from origami.front import Design
from origami.compile import Problem
from origami.split import compile_split, check_split
pool={c['name']:c for c in json.load(open(R+'/cores/pool.json'))['cores']}
n=sys.argv[1]; kw=dict(x.split('=') for x in sys.argv[2:]); kw={k:int(v) for k,v in kw.items()}
top,files=sources(pool[n]); t=time.time()
d=Design(files,top,None,False); p=Problem(d)
hz=pool[n].get('virtual_clock_hz')
r=compile_split(p,verbose=True,**kw)
print(n,'two sheets:',r.n,'words, allowed',hz and 60_000_000//hz,f'{time.time()-t:.0f} s')
check_split(r); print('random check passes')
