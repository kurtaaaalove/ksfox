#!/usr/bin/env python3
"""Package step (in the container, after `make package-*`, before the zip leaves the build tree): set the
BuildID= line of application.ini and platform.ini inside the release zip to the OFFICIAL ini values.
usage: set-ini-buildid.py <zip> <application.ini BuildID> <platform.ini BuildID>
Why: from v159 the official's binaries carry the BuildID of the start of its build, its ini files a later one (its
`mach build` regenerates buildid.h at the end without MOZ_BUILD_DATE; see ks/verify/official-buildids.py, which
reads all three from the official zip). One MOZ_BUILD_DATE cannot give both, so the build is pinned to the binaries'
value and the two ini files are set here. AppConstants.MOZ_BUILDID (inside omni.ja, same late value as platform.ini
upstream) is not touched: it keeps the compiled value (bundle-check: build path / BuildID only).
Only those two members change (`7z u`, the tool scripts/package.py builds the zip with); afterwards every other
member must still have the same name, CRC and size, and the two must carry exactly the requested BuildID.
Linux (ini at the zip root) and macOS (Camoufox.app/Contents/Resources/) layouts. Any doubt = exit 1."""
import os, re, shutil, subprocess, sys, tempfile, zipfile

zp, app, plat = sys.argv[1:4]
for v in (app, plat):
    if not re.fullmatch(r'20\d{12}', v): sys.exit(f'bad BuildID {v!r}')
zp = os.path.abspath(zp)

def members(path):
    with zipfile.ZipFile(path) as z:
        return {i.filename: (i.CRC, i.file_size, (i.external_attr >> 16) & 0o777) for i in z.infolist()}

before = members(zp)
pre = next((p for p in ('', 'Camoufox.app/Contents/Resources/')
            if p + 'application.ini' in before and p + 'platform.ini' in before), None)
if pre is None: sys.exit(f'{zp}: no application.ini + platform.ini (Linux or macOS layout)')
want = {pre + 'application.ini': app, pre + 'platform.ini': plat}
LINE = re.compile(r'^BuildID=(\d{14})(\r?)$', re.M)

tmp = tempfile.mkdtemp(prefix='ks-ini-')
try:
    with zipfile.ZipFile(zp) as z:
        for name, bid in want.items():
            text = z.read(name).decode('utf-8')
            old = LINE.findall(text)
            if len(old) != 1: sys.exit(f'{name}: expected one BuildID= line, found {len(old)}')
            new = LINE.sub(lambda m: f'BuildID={bid}{m.group(2)}', text)
            out = os.path.join(tmp, name)
            os.makedirs(os.path.dirname(out) or tmp, exist_ok=True)
            with open(out, 'w', encoding='utf-8', newline='') as f: f.write(new)
            os.chmod(out, before[name][2] or 0o644)
            print(f'{name}: BuildID {old[0][0]} -> {bid}')
    subprocess.run(['7z', 'u', zp, *want, '-mx=9'], cwd=tmp, check=True, stdout=subprocess.DEVNULL)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

after = members(zp)
bad = []
if set(after) != set(before): bad.append(f'member list changed: +{sorted(set(after) - set(before))[:5]} -{sorted(set(before) - set(after))[:5]}')
bad += [f'{n} changed' for n in before if n not in want and after.get(n) != before[n]]
with zipfile.ZipFile(zp) as z:
    for name, bid in want.items():
        got = LINE.findall(z.read(name).decode('utf-8'))
        if [g[0] for g in got] != [bid]: bad.append(f'{name}: BuildID now {got}, want {bid}')
        if after.get(name, (0, 0, -1))[2] != before[name][2]: bad.append(f'{name}: mode {after.get(name)} != {before[name]}')
if bad:
    print('\n'.join(bad[:20])); sys.exit(f'{zp}: ini BuildID step FAILED ({len(bad)})')
print(f'ini BuildIDs set ({len(after)} members, {len(after) - len(want)} unchanged)')
