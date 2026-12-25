"""Why does a core find no schedule? Shows what each register byte becomes and how many operations a pass has."""
import os,sys,random,time
W=os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path[:0]=[W,W+'/programs']
from build import cores,sources,options
from origami.front import Design
from origami import compile as C
for n in sys.argv[1:]:
    core=cores()[n]; top,files=sources(core); t=time.time()
    d=Design(files,top,core['parameters'],bool(core.get('clock_pin')))
    kw={k:v for k,v in options(core,{}).items() if k in('after','level')}
    if core.get('clock_pin'):
        from origami.place import ports; kw.update(ports(None,core['clock_pin']))
    p=C.Problem(d,None,**kw)
    print('CORE',n,len(p.live),'live bits',[(r,len(b)) for r,b in p.regs.items()],flush=True)
    cand=C.chunks(p); ok=C.byte_choices(p,cand,print)
    from origami.compile import links,port_bytes,Crc
    gr=links(p,cand,{**port_bytes(p),**{u.name:u.cur for u in cand if not isinstance(u,Crc)}})
    for _,l in gr:
        for u in l: print('  linked',u.name,[(op,par,len(pt)) for _,op,par,pt in u.choices],flush=True)
    ok=[u for u in ok if not any(u in us for us,_ in gr)]+[u for _,l in gr for u in l]
    for abc in (-1,1):
        for all_ in (True,False):
            try:
                need={u.name for u in ok}|{par if op=='mov' else par[0] for u in ok for _,op,par,_ in u.choices if op in('mov','bput')}
                h=cand if all_ else [u for u in cand if u.name in need]
                L=C.layout(p,h,set(),(),False); prog=C.Program(p,L,ok,abc,h,None,True)
                print('  effort',abc,'all',all_,'counts',prog.counts(),'free bits',len(L.free),'flags left',len(L.flags),f'{time.time()-t:.0f} s',flush=True)
                s=C.schedule(prog,random.Random(1),0 if not p.after else None,limit=1000,noise=1)
                print('     schedule with room for 1000 words:',s and len(s.words),flush=True)
            except Exception as e: print('  effort',abc,'all',all_,type(e).__name__,e,flush=True)
