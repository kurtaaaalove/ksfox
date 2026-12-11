#!/usr/bin/env python3
"""Gate for a ks/main bundle against the official release (both unpacked).
usage: bundle-check.py <officialDir> <candidateDir> <patches/ks dir> [--prev <previousCandidateDir>] [--buildid <14 digits>]
Layout: Linux (application.ini, omni.ja, fonts/ at the top) or macOS (the same under Camoufox.app/Contents/Resources/),
detected from the official; the candidate must have the same one. Unknown layout = FAIL.

PASS requires:
  * the patches/ks dir exists (without it no KS-Bundle-* declaration is checked);
  * identical file list;
  * every non-native file (not ELF / Mach-O) outside omni.ja/fonts identical -- application.ini and platform.ini
    included, BuildID line and all (ks-build.sh package writes the official ini BuildIDs, set-ini-buildid.py);
  * fonts/ and fontconfig/ identical, and at least one font file compared;
  * at least one native binary found (none = the bundle was not unpacked / not what we think it is);
  * omni.ja and browser/omni.ja: an entry may differ only if
      - it is a known build-environment entry (buildconfig.html, AppConstants, RFPTargetConstants) AND the
        difference disappears after normalising build paths / BuildIDs (and ks marker lines), or
      - a ks patch declares it with `KS-Bundle-Diff: <omni>!<entry>` (and then it MUST differ);
  * compiled BuildID: the main binary (camoufox-bin / MacOS/camoufox; application.ini.h -> sAppData = the runtime
    Services.appinfo.appBuildID that goes into the aus5 GMP update URL) holds exactly one BuildID string in the
    official and in the candidate, and they are equal (and == --buildid when given); every other native binary
    (libxul / XUL ...) holds the same set of BuildID strings as the official's. Since v159 the official's ini
    files carry a later BuildID than its binaries (ks/verify/official-buildids.py), so pinning KS_BUILD_DATE to
    the application.ini value, as up to v156, now FAILs here;
  * macOS: the main binary MacOS/camoufox equals the official's byte for byte except the linker's LC_UUID digest
    and the ad-hoc code signature that hashes it. From v159 lld's UUID (a hash over the unstripped output, whose
    symbol table carries ThinLTO `.llvm.<module hash>` suffixes; the module hash covers the source path) differs
    when the build directory differs (/work/camoufox vs /home/runner/work/camoufox/camoufox). Any other byte = FAIL.
Native binaries (ELF / Mach-O) are reported (identical / BuildID strings), and with --prev compared with the previous
candidate, which shows whether a patch touched native code at all."""
import argparse, difflib, hashlib, os, re, sys, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mozjar import open_jar     # v159+ omni.ja is a Mozilla optimized jar (MOZILLA_OFFICIAL)

ap = argparse.ArgumentParser()
ap.add_argument('off'); ap.add_argument('cand'); ap.add_argument('patches')
ap.add_argument('--prev'); ap.add_argument('--buildid')
a = ap.parse_args()
fail = []
def FAIL(msg): fail.append(msg); print('FAIL', msg)

# declarations from patch headers
declared, markers = {}, {}
if not os.path.isdir(a.patches): FAIL(f'patches dir {a.patches} does not exist: no KS-Bundle-* declaration can be checked')
for n in sorted(os.listdir(a.patches)) if os.path.isdir(a.patches) else []:
    if not n.endswith('.patch'): continue
    for line in open(os.path.join(a.patches, n), encoding='utf-8', errors='replace'):
        if line.startswith(('diff ', '--- ')): break
        m = re.match(r'KS-Bundle-Diff:\s*(\S+)', line)
        if m: declared[m.group(1)] = n
        m = re.match(r'KS-Bundle-Marker:\s*(\S+)\s+(.+)', line)
        if m: markers[m.group(1)] = (m.group(2).strip(), n)

def files(d):
    out = []
    for r, ds, fs in os.walk(d):
        for f in fs + [x for x in ds if os.path.islink(os.path.join(r, x))]:
            out.append(os.path.relpath(os.path.join(r, f), d))
    return set(out)
def sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''): h.update(b)
    return h.hexdigest()
# ELF, Mach-O 64/32-bit (either byte order), Mach-O universal ("fat")
NATIVE_MAGIC = (b'\x7fELF', b'\xcf\xfa\xed\xfe', b'\xce\xfa\xed\xfe', b'\xfe\xed\xfa\xcf', b'\xfe\xed\xfa\xce', b'\xca\xfe\xba\xbe')
def is_elf(p):     # any native binary (name kept: Linux was first)
    try:
        with open(p, 'rb') as f: return f.read(4) in NATIVE_MAGIC
    except OSError: return False
BID = re.compile(rb'(?<!\d)20\d{12}(?!\d)')
def ini_bid(p):
    m = re.search(r'^BuildID=(\d+)', open(p).read(), re.M); return m.group(1) if m else None
def compiled_bids(p):
    """NUL-delimited 14-digit BuildID C strings in a binary (main binary: sAppData.buildID from application.ini.h)"""
    try: t = open(p, 'rb').read()
    except OSError: return []
    return sorted(set(m.decode() for m in re.findall(rb'(?<=\x00)(20\d{12})(?=\x00)', t)))

def layout(d):
    """'' for the Linux bundle, the Resources/ prefix for macOS, None if neither"""
    for pre in ('', 'Camoufox.app/Contents/Resources/'):
        if os.path.isfile(os.path.join(d, pre + 'application.ini')) and os.path.isfile(os.path.join(d, pre + 'omni.ja')):
            return pre
    return None
RES, RES_C = layout(a.off), layout(a.cand)
print(f'## layout: official={RES!r} candidate={RES_C!r}')
if RES is None or RES_C != RES:
    FAIL(f'unknown or different bundle layout (official={RES!r} candidate={RES_C!r})')
    print('bundle-check:', f'FAIL ({len(fail)})'); sys.exit(1)

fo, fc = files(a.off), files(a.cand)
fc.discard('version.json'); fo.discard('version.json')   # written at install time, not part of a release zip
print(f'## file list: official={len(fo)} candidate={len(fc)}', 'IDENTICAL' if fo == fc else 'DIFFERENT')
for x in sorted(fo - fc)[:20]: FAIL(f'missing in candidate: {x}')
for x in sorted(fc - fo)[:20]: FAIL(f'extra in candidate: {x}')

print('## non-ELF files outside omni.ja')
elf, nfont = [], 0
for rel in sorted(fo & fc):
    po, pc = os.path.join(a.off, rel), os.path.join(a.cand, rel)
    if os.path.islink(po) or os.path.isdir(po): continue
    if rel.endswith('omni.ja'): continue
    if is_elf(po): elf.append(rel); continue
    if rel.startswith((RES + 'fonts/', RES + 'fontconfig/')):
        nfont += 1
        if sha(po) != sha(pc): FAIL(f'font/fontconfig differs: {rel}')
        continue
    if sha(po) == sha(pc): continue
    if rel.endswith('.ini'): FAIL(f'{rel} differs: BuildID official={ini_bid(po)} candidate={ini_bid(pc)}'); continue
    FAIL(f'non-native file differs: {rel}')
print(f'  fonts+fontconfig: {nfont} files', 'IDENTICAL' if not any('font' in f for f in fail) else 'DIFFER')
if nfont == 0: FAIL('no font file compared (fonts/ missing from both bundles?)')

print('## omni.ja entries')
KNOWN_ENV = {'omni.ja!chrome/toolkit/content/global/buildconfig.html', 'omni.ja!modules/AppConstants.sys.mjs',
             'omni.ja!modules/RFPTargetConstants.sys.mjs'}
def norm(t):
    t = re.sub(r'/home/runner/work/camoufox/camoufox/|/work/camoufox/', '<SRCROOT>/', t)
    t = re.sub(r'/home/(runner|builder)/', '<HOME>/', t)
    t = re.sub(r'toolchains/[^/]+-x86_64-unknown-linux-gnu', 'toolchains/<TC>', t)
    t = re.sub(r' MOZBUILD_STATE_PATH=\S+', '', t)
    t = BID.sub(b'<BUILDID>', t.encode()).decode()
    return [l for l in t.splitlines() if 'ks-build' not in l]
appconst = {}
for om in ('omni.ja', 'browser/omni.ja'):
    zo, zc = open_jar(os.path.join(a.off, RES + om)), open_jar(os.path.join(a.cand, RES + om))
    eo = {i.filename: zo.read(i) for i in zo.infolist()}; ec = {i.filename: zc.read(i) for i in zc.infolist()}
    if not eo or not ec: FAIL(f'{om}: no entries read (official={len(eo)} candidate={len(ec)})')
    if set(eo) != set(ec): FAIL(f'{om}: entry list differs (+{len(set(ec)-set(eo))} -{len(set(eo)-set(ec))})')
    diff = sorted(k for k in set(eo) & set(ec) if eo[k] != ec[k])
    print(f'  {om}: {len(eo)} entries, {len(diff)} differ')
    for k in diff:
        key = f'{om}!{k}'
        to, tc = eo[k].decode('utf-8', 'replace'), ec[k].decode('utf-8', 'replace')
        resid = [l for l in difflib.unified_diff(norm(to), norm(tc), lineterm='', n=0) if l[:1] in '+-' and l[:3] not in ('+++', '---')]
        if key in declared:
            print(f'    {k}: declared by {declared[key]}')
            for l in difflib.unified_diff(to.splitlines(), tc.splitlines(), lineterm='', n=0):
                if l[:1] in '+-' and l[:3] not in ('+++', '---') and 'ks-build' in l: print('      ', l[:160])
        elif key in KNOWN_ENV and not resid:
            print(f'    {k}: build path / BuildID only')
        else:
            FAIL(f'{key} differs (not declared by any ks patch)')
            for l in resid[:8]: print('      ', l[:200])
        if k == 'modules/AppConstants.sys.mjs':
            appconst = {w: re.search(r'MOZ_BUILDID: "(\d+)"', t).group(1) for w, t in (('official', to), ('candidate', tc))}
    for key, n in declared.items():
        o, _, k = key.partition('!')
        if o == om and k in eo and eo[k] == ec.get(k): FAIL(f'{key} declared by {n} but identical to official (patch not in bundle?)')
    for key, (needle, n) in markers.items():
        o, _, k = key.partition('!')
        if o == om:
            ok = needle.encode() in ec.get(k, b'')
            print(f'    marker {needle!r} in {k}:', 'present' if ok else 'MISSING')
            if not ok: FAIL(f'marker {needle!r} missing from {key} ({n})')

print('## BuildID')
MAIN = 'Camoufox.app/Contents/MacOS/camoufox' if RES else 'camoufox-bin'
co, cc = compiled_bids(os.path.join(a.off, MAIN)), compiled_bids(os.path.join(a.cand, MAIN))
ok = len(co) == 1 and co == cc and (not a.buildid or cc == [a.buildid])
print(f'  compiled into {MAIN} (runtime appBuildID): official={co} candidate={cc}'
      + (f' --buildid={a.buildid}' if a.buildid else '') + ' ->', 'ALIGNED' if ok else 'NOT aligned')
if len(co) != 1: FAIL(f'cannot determine the BuildID compiled into the official {MAIN} (found {co})')
if len(cc) != 1: FAIL(f'cannot determine the BuildID compiled into the candidate {MAIN} (found {cc})')
elif co != cc: FAIL(f'BuildID compiled into the candidate {MAIN} {cc[0]} != official {co} (KS_BUILD_DATE must be '
                    f'the official compiled value: ks/verify/official-buildids.py)')
if a.buildid and cc != [a.buildid]: FAIL(f'BuildID compiled into the candidate {MAIN} {cc} != --buildid {a.buildid}')
for n in ('application.ini', 'platform.ini'):
    io_, ic = ini_bid(os.path.join(a.off, RES + n)), ini_bid(os.path.join(a.cand, RES + n))
    print(f'  {n:<16} official={io_} candidate={ic} ->', 'SAME' if io_ == ic and io_ else 'DIFFERENT (FAIL above)')
    if not io_: FAIL(f'official {n}: no BuildID line')
if appconst: print(f'  AppConstants.MOZ_BUILDID official={appconst["official"]} candidate={appconst["candidate"]}'
                   ' (omni.ja; not rewritten: build path / BuildID only)')

import struct
def macho_masked(p):
    """bytes of a thin 64-bit little-endian Mach-O with LC_UUID and the LC_CODE_SIGNATURE blob zeroed, or None"""
    b = bytearray(open(p, 'rb').read())
    if b[:4] != b'\xcf\xfa\xed\xfe': return None
    ncmds, off, seen = struct.unpack_from('<I', b, 16)[0], 32, set()
    for _ in range(ncmds):
        cmd, size = struct.unpack_from('<II', b, off)
        if size < 8 or off + size > len(b): return None
        if cmd == 0x1b: b[off + 8:off + 24] = bytes(16); seen.add('uuid')
        if cmd == 0x1d:
            do, ds = struct.unpack_from('<II', b, off + 8)
            if do + ds > len(b): return None
            b[do:do + ds] = bytes(ds); seen.add('sig')
        off += size
    return bytes(b), seen
print('## main binary')
if sha(os.path.join(a.off, MAIN)) == sha(os.path.join(a.cand, MAIN)): print(f'  {MAIN}: byte-identical to official')
elif not RES: print(f'  {MAIN}: differs from the official (ELF: reported, not gated)')
else:
    mo, mc = macho_masked(os.path.join(a.off, MAIN)), macho_masked(os.path.join(a.cand, MAIN))
    if not mo or not mc: FAIL(f'{MAIN}: not a thin 64-bit Mach-O, cannot compare')
    elif mo[0] == mc[0]: print(f'  {MAIN}: identical except {sorted(mc[1])} (linker UUID digest / ad-hoc signature: build path)')
    else:
        nd = sum(x != y for x, y in zip(mo[0], mc[0])) + abs(len(mo[0]) - len(mc[0]))
        FAIL(f'{MAIN}: differs from the official outside LC_UUID / code signature ({nd} bytes)')

from collections import Counter
def estrings(p):
    t = open(p, 'rb').read()
    t = re.sub(rb'/home/runner/work/camoufox/camoufox/|/work/camoufox/', b'<SRC>/', t)
    t = re.sub(rb'/home/(runner|builder)/', b'<HOME>/', t)
    t = re.sub(rb'toolchains/[\w.-]+?-x86_64-unknown-linux-gnu', b'toolchains/<TC>', t)
    return Counter(BID.sub(b'<BUILDID>', x) for x in re.findall(rb'[\x20-\x7e]{6,}', t))
print('## native binaries (ELF / Mach-O)')
if not elf: FAIL('no native binary found in the official bundle')
nbid = nbad = 0
for e in elf:      # BuildID strings compiled into every binary must be the official's (none, or the same set)
    bo_, bc_ = compiled_bids(os.path.join(a.off, e)), compiled_bids(os.path.join(a.cand, e))
    nbid += bool(bo_); nbad += bo_ != bc_
    if bo_ != bc_: FAIL(f'{e}: compiled BuildID strings official={bo_} candidate={bc_}')
print(f'  binaries with a compiled BuildID: {nbid}/{len(elf)}, differing from the official: {nbad}')
if not nbid: FAIL('no compiled BuildID found in any official binary')
same = [e for e in elf if sha(os.path.join(a.off, e)) == sha(os.path.join(a.cand, e))]
print(f'  identical to official: {len(same)}/{len(elf)}')
for e in sorted(set(elf) - set(same)):
    po, pc = os.path.join(a.off, e), os.path.join(a.cand, e)
    ids = lambda p: sorted(set(x.decode() for x in BID.findall(open(p, 'rb').read()) if x.startswith(b'2026')))
    print(f'  {e:<28} size official={os.path.getsize(po)} candidate={os.path.getsize(pc)} buildid-strings official={ids(po)} candidate={ids(pc)}')
    # printable strings after normalising build paths / toolchain dir / BuildIDs: what is left besides code layout
    so, sc = estrings(po), estrings(pc)
    resid = (so - sc) + (sc - so)
    print(f'  {"":<28} strings residual after path/BuildID normalisation: {sum(resid.values())}'
          + (f'  e.g. {[x[:80] for x in list(resid)[:3]]}' if resid else ''))
if a.prev and os.path.isdir(a.prev):
    sp = [e for e in elf if os.path.exists(os.path.join(a.prev, e)) and sha(os.path.join(a.prev, e)) == sha(os.path.join(a.cand, e))]
    print(f'  vs previous candidate ({a.prev}): identical {len(sp)}/{len(elf)}; changed: {sorted(set(elf) - set(sp))}')
print('bundle-check:', 'PASS' if not fail else f'FAIL ({len(fail)})')
sys.exit(1 if fail else 0)
