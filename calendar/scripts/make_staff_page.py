#!/usr/bin/env python3
"""Write calendar/staff.html (the staff calendar's sign-in page) from scripts/staff.src.html.

    python3 -I scripts/make_staff_page.py          (run inside calendar/)

The page holds no calendar data and no password: it is the sign-in, the Admin panel and the code that draws what
staff-vault.json holds once a password opens it. Its one script is pinned by hash in the page's content security
policy, so nothing else can run on the page; this step works that hash out. Change the page in staff.src.html,
then run this again.
"""
import base64, hashlib, os
here = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(here, 'staff.src.html'), encoding='utf-8').read()
assert src.count('<script>') == 1 and src.count('</script>') == 1 and src.count('__CSP_HASH__') == 1
a, b = src.index('<script>') + len('<script>'), src.index('</script>')
digest = 'sha256-' + base64.b64encode(hashlib.sha256(src[a:b].encode('utf-8')).digest()).decode('ascii')
out = os.path.join(os.path.dirname(here), 'staff.html')
open(out, 'w', encoding='utf-8', newline='\n').write(src.replace('__CSP_HASH__', digest))
print('wrote', out, len(src), 'bytes | script', digest)
