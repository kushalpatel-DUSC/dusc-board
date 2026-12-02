#!/usr/bin/env python3
"""Rebuild program-dashboard/index.html (the sign-in page) from shell.src.html.

    python3 -I make_shell.py            reuses the d3 already inside index.html
    python3 -I make_shell.py d3.min.js  takes d3 v7 from a file

The sign-in page holds no dashboard content and no password. build.py is left as it is, because the weekly task
checks build.py before it runs it: change this page here, not there. After `build.py init`, run this once more,
since init writes the older page that is kept inside build.py.
"""
import os, sys
here = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(here, 'shell.src.html'), encoding='utf-8').read()
out = os.path.join(here, 'index.html')
if len(sys.argv) > 1:
    d3 = open(sys.argv[1], encoding='utf-8').read()
else:
    old = open(out, encoding='utf-8').read()
    a = old.index('<script>') + len('<script>'); b = old.index('</script>\n<script>\n(() => {', a)
    d3 = old[a:b]
assert src.count('__D3__') == 1 and '</script' not in d3.lower() and 'd3' in d3[:400]
open(out, 'w', encoding='utf-8').write(src.replace('__D3__', d3))
print('wrote', out, len(src) + len(d3), 'bytes')
