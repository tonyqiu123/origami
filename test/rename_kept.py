"""Give the registers in a kept program file their names from the source, and print the names of the registers of other cores."""
import json,os,sys
W=os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path[:0]=[W,W+'/programs']
from build import cores,sources
from origami.front import Design
for n in sys.argv[1:]:
    core=cores()[n]; top,files=sources(core)
    d=Design(files,top,core['parameters'],bool(core.get('clock_pin')))
    print('NAMES',n,[(r,len(b)) for r,b in d.regs.items()])
    p=f'{W}/programs/{n}.json'
    if not os.path.exists(p): continue
    j=json.load(open(p)); new=list(d.regs); old=list(j['registers']); assert len(new)==len(old),(new,old)
    for a,b in zip(old,new):
        assert a==b or a.startswith('$'),(a,b); assert len(j['registers'][a])==len(d.regs[b])
        if a!=b: print(f'RENAME {n} {a} {b}')
    j['registers']={b:j['registers'][a] for a,b in zip(old,new)}
    json.dump(j,open(p,'w'),indent=1)
