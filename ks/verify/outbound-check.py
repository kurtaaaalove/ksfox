#!/usr/bin/env python3
"""Destinations contacted by the candidate binary during an outbound probe, against the official baseline.
usage: outbound-check.py <probe.pcap> <probe.ss> <baseline.txt> [exe-substring=selfbuild]
A connection is attributed to the probe when `ss -tunap` shows it owned by a pid whose /proc/<pid>/exe contains
<exe-substring>; UDP/QUIC flows ss did not catch are 'unattributed' (other VM traffic can land there).
FAIL = a probe-attributed hostname outside every baseline host/suffix. WARN = new host under a known suffix, or an
unattributed new name.

Fail-closed: this gate PASSes only when it actually saw the probe. It FAILs (exit 1) when
  * the pcap is missing / empty, pcap-dests.py exits != 0, its output lacks `# DEST-NAMES:` or `# STATS:`,
    the capture holds 0 packets, ends inside a record (truncated), or too many records fail to decode (below);
  * the ss sample file is missing, has no samples, or never shows a process whose exe contains <exe-substring>
    (the sampler broke or the binary never ran: every flow would be 'unattributed' = WARN only);
  * no destination at all is attributed to the probe (the probe opens example.com, so a working capture always
    has at least one; 10/20 runs had 7-9);
  * the baseline has no `host` line."""
import collections, os, re, subprocess, sys

# Decode errors: real tcpdump captures of the probe decode with 0 errors (3 runs on 10/20, 4163-4320 records each).
# A few odd frames are tolerated (printed), but above 1 % of records the decoder is not reading this capture
# correctly (wrong linktype / framing), so destinations may be missing -> FAIL.
MAX_PARSE_ERROR_RATIO = 0.01

pcap, ssf, basef = sys.argv[1:4]; needle = sys.argv[4] if len(sys.argv) > 4 else 'selfbuild'
broken = []
def BROKEN(msg): broken.append(msg); print('FAIL', msg)

hosts, suffixes = set(), set()
for l in open(basef):
    f = l.split()
    if len(f) == 2 and f[0] == 'host': hosts.add(f[1])
    if len(f) == 2 and f[0] == 'suffix': suffixes.add(f[1])
if not hosts: BROKEN(f'baseline {basef} has no host lines')

out = ''
if not os.path.isfile(pcap) or os.path.getsize(pcap) <= 24:
    BROKEN(f'pcap {pcap} missing or empty ({os.path.getsize(pcap) if os.path.isfile(pcap) else "absent"} bytes)')
else:
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pcap-dests.py'), pcap],
                       capture_output=True, text=True)
    out = r.stdout
    if r.returncode != 0: BROKEN(f'pcap-dests.py exit {r.returncode}')
    if not re.search(r'^# DEST-NAMES:', out, re.M): BROKEN('pcap-dests.py output has no "# DEST-NAMES:" line')
    m = re.search(r'^# STATS: packets=(\d+) parse_errors=(\d+) truncated=(\d+)', out, re.M)
    if not m: BROKEN('pcap-dests.py output has no "# STATS:" line')
    else:
        npkt, nerr, trunc = map(int, m.groups())
        print(f'capture: {npkt} records, {nerr} failed to decode, truncated={trunc}')
        if npkt == 0: BROKEN('capture has 0 packets: nothing was verified')
        if trunc: BROKEN('capture ends inside a record (truncated / corrupt pcap)')
        if nerr and npkt and nerr / npkt > MAX_PARSE_ERROR_RATIO:
            BROKEN(f'{nerr}/{npkt} records failed to decode (> {MAX_PARSE_ERROR_RATIO:.0%})')
    if r.stderr.strip() and (broken or r.returncode != 0 or 'failed to decode' in r.stderr):
        for l in r.stderr.strip().splitlines()[-10:]: print('  pcap-dests stderr:', l[:300])

L = open(ssf, errors='replace').read().splitlines() if os.path.isfile(ssf) else []
pid2exe = {m.group(1): m.group(2) for m in (re.match(r'PID (\d+) (\S+)', l) for l in L) if m}
if not any(l.startswith('== ') for l in L): BROKEN(f'ss samples {ssf} missing or empty')
elif not any(needle in exe for exe in pid2exe.values()):
    BROKEN(f'ss samples never show a process whose exe contains {needle!r} (sampler broken or binary never ran)')
ip2 = collections.defaultdict(set)
for l in L:
    if l.startswith(('tcp', 'udp')) and len(l.split()) > 5:
        ip = l.split()[5].rsplit(':', 1)[0].strip('[]')
        for name, pid in re.findall(r'\(\("([^"]+)",pid=(\d+)', l):
            exe = pid2exe.get(pid, '')
            ip2[ip].add('probe' if needle in exe else ('other-camoufox' if 'camoufox' in exe else name))
fails, warns, rows = [], [], []
for l in out.splitlines():
    if not l[:1].isdigit(): continue
    # lower-case: resolvers using DNS 0x20 randomise query case (mOZILLA.MAp.Fastly.nET)
    f = l.split(); ip = f[1]; names = sorted({x.lower().rstrip('.') for x in f[4:] if not x.startswith('(') and '.' in x})
    owner = ','.join(sorted(ip2.get(ip, {'unattributed'})))
    if 'probe' not in owner and owner != 'unattributed': continue      # someone else's traffic
    rows.append((ip, ' '.join(names) or '(no DNS/SNI name)', owner))
    for n in names:
        if n in hosts: continue
        known_suffix = any(n == s or n.endswith('.' + s) for s in suffixes)
        if 'probe' in owner and not known_suffix: fails.append(n)
        else: warns.append(f'{n} ({owner}{", known suffix" if known_suffix else ""})')
for ip, n, o in rows: print(f'  {ip:<40} {n:<60} <- {o}')
names = sorted({x for _, n, _ in rows for x in n.split() if '.' in x})
nprobe = sum('probe' in o for _, _, o in rows)
print(f'destination names (probe+unattributed): {len(names)}; destinations attributed to the probe: {nprobe}')
if out and not broken and nprobe == 0: BROKEN('no destination is attributed to the probe binary: nothing was verified')
for w in sorted(set(warns)): print('WARN new name:', w)
for x in sorted(set(fails)): print('FAIL new destination from candidate binary:', x)
ok = not fails and not broken
print('outbound:', 'PASS' if ok else 'FAIL' + (' (capture/attribution broken: see FAIL lines above)' if broken else ''))
sys.exit(0 if ok else 1)
