#!/usr/bin/env python3
"""The BuildIDs a self-build must reproduce, read from the OFFICIAL release zip (Linux or macOS layout).
usage: official-buildids.py <official.zip>      (check the zip against its GitHub asset digest first)
Prints shell assignments, for `eval "$(python3 -I official-buildids.py <zip>)"`:
  KS_BUILD_DATE=<id>             compiled into the binaries (main binary's sAppData = runtime appBuildID, libxul):
                                 the build's MOZ_BUILD_DATE
  KS_INI_BUILDID_APP=<id>        application.ini BuildID=  } written into the package by ks-build.sh package
  KS_INI_BUILDID_PLATFORM=<id>   platform.ini BuildID=     } (ks/container/set-ini-buildid.py)
Why three: up to v156 they were one value (or platform.ini differed). From v159 the official's ini files (and
AppConstants) are regenerated at the very end of its `mach build` (the misc/faster pass rewrites buildid.h with the
current time because the release build does not set MOZ_BUILD_DATE), so they carry later timestamps than the
binaries compiled at the start: Linux 159 binaries 20261122212527 / ini 20261122224543, macOS 159 binaries
20261122212729 / platform.ini 20261122231555 / application.ini 20261122231613.
Fail-closed: exit 1 (and print nothing to stdout) unless every value is found exactly once."""
import re, sys, zipfile

z = zipfile.ZipFile(sys.argv[1])
names = set(z.namelist())
for pre, main in (('', 'camoufox-bin'), ('Camoufox.app/Contents/Resources/', 'Camoufox.app/Contents/MacOS/camoufox')):
    if pre + 'application.ini' in names and main in names:
        break
else:
    sys.exit(f'{sys.argv[1]}: neither the Linux nor the macOS layout (application.ini + main binary)')

def ini(name):
    t = z.read(pre + name).decode('utf-8', 'replace')
    ids = re.findall(r'^BuildID=(\d{14})\r?$', t, re.M)
    if len(ids) != 1: sys.exit(f'{pre}{name}: expected exactly one BuildID=<14 digits> line, found {ids}')
    return ids[0]

compiled = sorted(set(m.decode() for m in re.findall(rb'(?<=\x00)(20\d{12})(?=\x00)', z.read(main))))
if len(compiled) != 1: sys.exit(f'{main}: expected exactly one compiled BuildID string, found {compiled}')
print(f'KS_BUILD_DATE={compiled[0]}')
print(f'KS_INI_BUILDID_APP={ini("application.ini")}')
print(f'KS_INI_BUILDID_PLATFORM={ini("platform.ini")}')
