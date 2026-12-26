import os,sys,json,re
sys.path[:0]=['.','test/compiler']
import reader
from origami import front,pads
F=pads.with_pad([os.path.abspath('test/compiler/pads.v')])
seen=[]
real=pads.arrows
def spy(t):
    out=real(t); seen.append(out); return out
pads.arrows=spy
for top in ('open_drain','two_drivers','z_register'):
    a=reader.read(F,top,{},False,False); b=reader.read(F,top,{},False,True)
    for k,t in enumerate(seen[-2:]):
        print('=====',top,'slang' if k else 'yosys')
        on=False
        for l in t.splitlines():
            if l.startswith('module '): on=('_core' in l or top in l) and not 'pad ' in l; 
            if on and 'attribute' not in l and 'parameter' not in l: print(l)
