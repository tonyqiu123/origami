import glob, os, re, sys
for f in glob.glob(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'build', 'proof', sys.argv[1], 'program.log')):
    t = open(f).read()
    print(t[-9000:])
