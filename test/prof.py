"""Where does the compiler spend its time? python test/prof.py NAME"""
import cProfile, os, pstats, sys
W = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path[:0] = [W, W + '/programs']
from build import cores, sources, options
from origami.build import build
import json
n = sys.argv[1]; core = cores()[n]; top, files = sources(core)
how = options(core, json.load(open(W + '/programs/settings.json')).get(n, {})); how.pop('virtual_clock_hz', 0)
p = cProfile.Profile(); p.enable()
build(files, top, params=core['parameters'], do_prove=False, **how)
p.disable(); pstats.Stats(p).sort_stats('cumulative').print_stats(45)
