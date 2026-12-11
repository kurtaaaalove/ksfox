# ks fork: upstream sync procedure

This fork (`kurtaaaalove/ksfox`) tracks `daijro/camoufox` and builds **Linux x86_64**, plus **macOS arm64** cross-compiled on the same Linux host (`docs/ks/MACOS.md`).
Nothing here is published as a binary; the fork exists so we can rebuild, audit and (later) patch the
browser ourselves.

## Branches

| Branch | What it is |
|---|---|
| `main` | Mirror of `upstream/main`. Fast-forward only, never commit here. |
| `ks/base-<tag>` | Exactly the upstream commit of a browser release (from that release's `manifest.json`), plus ks tooling only (`docs/ks/`, `ks/`, `ks.mk`). Nothing is added under the hashed directories (`patches/ additions/ settings/ assets/ scripts/`, `Makefile`, `upstream.sh`), so its `source_digest` equals the release manifest and building it must reproduce the official release. |
| `ks/main` | `ks/base-<tag>` + our own patches in `patches/ks/` (`browser/patches/ks/` from v158), see `patches/ks/README.md`. This is what we build, verify (`ks/pipeline.sh`) and deploy. |

Rules:
- The upstream `Makefile` and existing upstream files are not edited; ks targets live in `ks.mk`
  (`make -f ks.mk ks-help`), so `source_digest` of a `ks/base-*` branch stays equal to the release manifest.
- Our patches go in `patches/ks/` and are named `zz-ks-NNN-<topic>.patch`. `scripts/patch.py` applies
  every `patches/**/*.patch` sorted by **basename**, so the `zz-` prefix makes ours apply last.

## Remotes

```bash
git remote -v
# origin    https://github.com/kurtaaaalove/ksfox.git
# upstream  https://github.com/daijro/camoufox.git
```

## 1. See what upstream released

```bash
git fetch upstream --tags
gh release list -R daijro/camoufox --limit 10
TAG=v158.0-beta.40                       # example
curl -fsSL https://github.com/daijro/camoufox/releases/download/$TAG/manifest.json | tee /tmp/manifest.json
# -> {"tag": ..., "source_digest": ..., "commit": "<sha>"}
```

Read `upstream.sh` (Firefox version) and `git log --oneline <old-commit>..<new-commit> -- patches additions settings`
to see which patches changed. A Firefox major-version bump means a long rebuild (ccache mostly misses).

## 2. New base branch for the release

```bash
COMMIT=$(python3 -c 'import json;print(json.load(open("/tmp/manifest.json"))["commit"])')
git switch -c ks/base-${TAG#v} $COMMIT
git checkout ks/main -- docs/ks ks ks.mk     # carry the (newest) ks tooling over
git commit -m "ks: tooling on ${TAG}"
make -f ks.mk ks-verify-manifest KS_TAG=$TAG    # must print digest MATCH
```

## 3. Merge into ks/main

```bash
git switch ks/main
git merge --no-ff ks/base-${TAG#v}       # textual conflicts can only be in ks files (we never edit upstream files)
```

Upstream moved the whole browser build under `browser/` in v158 (`browser/Makefile`, `browser/upstream.sh`,
`browser/patches/`, `browser/scripts/`, `browser/tests/build-tester`). The ks tooling detects either layout
(`ks-build.sh` `BW`, `ks.mk` `KS_BW`, `pipeline.sh`/`new-patch.sh` `PK`), so the merge needs exactly one manual step
when crossing that boundary:

```bash
git mv patches/ks browser/patches/ks     # scripts/patch.py reads <build dir>/patches/**; ours must live there
```

Before touching the main build tree, try the new base in its own worktree and build tree (same container, same
isolation; `KS_REPO` = what is bound read-only at /src, `KS_WORK_CAMOUFOX` = a separate /work/camoufox):

```bash
git worktree add -b ks/try-${TAG#v} ../wt-${TAG#v} $COMMIT && cd ../wt-${TAG#v} && git merge --no-ff ks/main
KS_REPO=$PWD KS_WORK_CAMOUFOX=/home/kurt/camoufox-build/work/camoufox-${TAG#v} KS_TAG=$TAG CFWAIT=1 \
  SUDO=/home/kurt/camoufox-build/bin/ssudo ks/container/cfrun apply   # fresh Firefox tree + every patch, fails on any .rej
```

A rejected upstream patch means upstream itself is broken for that tag (should not happen). A rejected
`zz-ks-*` patch has to be rebased: `ks/new-patch.sh begin` on the new tree, redo the edit, `KS_NUM=NNN ks/new-patch.sh <slug>`.

## 4. Rebuild

From v159 there is nothing to pin: upstream's `scripts/patch.py` installs the Rust Mozilla builds that Firefox
with (1.95.0 for 159) and writes `RUSTUP_TOOLCHAIN` into the mozconfig (the `rustc=` in the `@@KS [sync]` log line is
only the container default). Up to v156: pin rustc to the version the official release used (read it from the release's `about:buildconfig`, see
`ks/verify/README.md`): `CFCMD='. ~/.cargo/env; rustup toolchain install <ver> --profile minimal; rustup default <ver>' ks/container/cfrun shell`.

From the host (see `ks/container/README.md`; each stage runs in the userns build container):

```bash
ks/container/cfrun prepare   # fonts, Firefox tarball, patches (upstream + patches/ks), mach bootstrap
ks/container/cfrun build     # kspatch, then ./mach build -j12 (incremental if obj-* exists)
ks/container/cfrun package   # make package-linux arch=x86_64 -> work/dist/*.zip
```

For a new Firefox version run `prepare` again (it re-extracts the tarball). Within the same Firefox version a
changed / added / removed ks patch needs no manual step: `build` runs `ks-build.sh kspatch`, which swaps the
ks patch stack in the existing tree (see `patches/ks/README.md`). The whole loop including every check below and
the VM deploy is `ks/pipeline.sh`.

## 5. Verify before deploying

1. Bundle contents: `ks/verify/bundle-diff.sh <official.zip> <self.zip>` -- file list, `properties.json`,
   `camoufox.cfg`, `policies.json`, `version.json`, `fontconfig/` must be identical (binaries differ).
2. Fingerprint, same launch config: `ks/verify/fp-compare.mjs` launches the official and the self-built bundle with
   one identical camoufox-js config (2 runs each); `ks/verify/fp-diff.py` must show no field that differs between
   official and self-built unless it also differs between two runs of the same binary.
3. Smoke test through the launcher that production uses (open / screenshot / snapshot / click / evaluate / close).
4. Outbound connections during startup must not include any destination the official build does not contact.

Only after 1-4 pass does a bundle replace the official one.

## 6. Per-version baselines (before `ks/pipeline.sh` on a new tag)

The gates compare the candidate with the OFFICIAL bundle of the same tag, so a new tag needs its own baselines first
(v159 run, 2026-12-11; commands as run on ksic, `B=/home/kurt/camoufox-build`):

```bash
TAG=$(cat ks/upstream-tag); VR=${TAG#v}
# official zip, checked against the asset digest GitHub records
curl -fSL -o $B/official/camoufox-$VR-lin.x86_64.zip https://github.com/daijro/camoufox/releases/download/$TAG/camoufox-$VR-lin.x86_64.zip
gh api repos/daijro/camoufox/releases/tags/$TAG -q ".assets[] | select(.name==\"camoufox-$VR-lin.x86_64.zip\") | .digest"
sha256sum $B/official/camoufox-$VR-lin.x86_64.zip            # must equal the digest above
# official build-tester result (the buildtester step compares against /work/dist/bt-official)
$B/bin/ssudo install -o 492897256 -g 492897256 -m 644 $B/official/camoufox-$VR-lin.x86_64.zip $B/work/dist/official-$VR-lin.x86_64.zip
CFCMD="set -e; cd /work/dist; mkdir bundle-official-$VR; cd bundle-official-$VR; LANG=C.UTF-8 unzip -q ../official-$VR-lin.x86_64.zip || [ \$? -le 1 ]; /opt/ks/build-tester.sh official /work/dist/bundle-official-$VR" $B/bin/cfrun shell
# official outbound baseline: unpack the official (bundle-diff.sh does the same, keyed by the zip), push it to the
# VM's pristine official ref, probe it, compare with the previous baseline using the official's exe path
python3 ks/verify/safe-unzip.py $B/official/camoufox-$VR-lin.x86_64.zip $B/pipeline/off     # after moving the old off/ aside
rsync -a --delete --checksum $B/pipeline/off/ crawler:camoufox-official-ref/
ssh crawler "cd ~/camoufox-selfbuild-verify && bash outbound-probe.sh official-$VR ~/camoufox-official-ref 180"
rsync -rt "crawler:camoufox-selfbuild-verify/probe/official-$VR.*" <evidence>/
python3 ks/verify/outbound-check.py <evidence>/official-$VR.pcap <evidence>/official-$VR.ss ks/verify/outbound-baseline-<prev>.txt camoufox-official-ref
# -> new names (FAIL/WARN lines) are what the official itself now contacts: review them, then write
#    ks/verify/outbound-baseline-<major>.txt (the pipeline picks the file by Firefox major version)
```

Probe the official at least 3 times (labels `official-$VR-a/b/c`), not once. Some destinations only show up on some
cold starts: with v159 the outer SNI `cloudflare-ech.com` (TLS Encrypted Client Hello public name of the Cloudflare
Pages hosts uBO fetches its lists from) was absent from the first official probe, then failed the candidate's first
pipeline run; an alternating A/B afterwards showed it in 1 of 7 official and 1 of 5 self-built cold starts. When the
candidate fails on a name the official probes did not show, rerun official and candidate alternately before deciding
which side it comes from (the per-connection SNI/ECH dump used for that is in the 2026-12-11 evidence as
`p1b/tools/sni-per-conn.py`).

## 7. What changed with v159 (first upgrade across the `browser/` move, 2026-12-11)

- `make dir` now also downloads Mozilla's PGO profile for the Firefox version (Taskcluster artifact, sha256 pinned in
  `browser/scripts/data/pgo-profiles.json`, cached in `~/.mozbuild/camoufox-pgo/`) and installs Mozilla's Rust.
  `base.mozconfig` builds with `--enable-profile-use=cross` and full cross-language LTO on x86_64 Linux: every build,
  incremental ones included, relinks libxul through LTO.
- The build sets `MOZILLA_OFFICIAL=1`: omni.ja is a Mozilla optimized jar (central directory first). Python's zipfile
  cannot open it; `ks/verify/mozjar.py` does (bundle-check, bundle-diff, marker-check use it).
- `scripts/verify-fonts.py` imports the camoufox python package: `ks-build.sh prepare` runs it from the build venv
  with `python/` installed editable (upstream CI does `pip install -e ../python`).
- The release zip bundles uBlock Origin (`addons/UBO/`, pinned in `browser/scripts/data/ubo.json`, downloaded from AMO
  by `package.py` and sha256-checked). Launchers that load add-ons from their own cache (camoufox-js 0.10.x on the
  VM) keep loading the cached copy.
- BuildIDs: the official 159 binaries carry an earlier BuildID than its ini files (Linux: compiled 20261122212527,
  both ini 20261122224543; mac: 20261122212729 / application.ini 20261122231613 / platform.ini 20261122231555).
  Its `mach build` regenerates `buildid.h` (FORCE) at the start (compiled into the binaries) and again at the end
  (re-preprocesses platform.ini, AppConstants, application.ini; nothing is relinked), and the release CI does not
  set `MOZ_BUILD_DATE`. The runtime `appBuildID` (aus5 GMP update URL) is the compiled one. `ks/pipeline.sh` takes
  all three from the official zip (`ks/verify/official-buildids.py`): `KS_BUILD_DATE` = compiled value
  (`MOZ_BUILD_DATE`), the ini values are written into the zip in the package stage
  (`ks/container/set-ini-buildid.py`). bundle-check FAILs on any difference in either. Pinning `KS_BUILD_DATE` to
  application.ini, as up to 156, is wrong from 159 (the first ks 159 Linux build did that and needs a rebuild).
