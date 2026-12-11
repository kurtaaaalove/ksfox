# ks fork: macOS arm64 build (cross-compiled on Linux)

Same source, same patches (`ks/main`, incl. `zz-ks-*`), same container as the Linux build; only the target
changes. This is how upstream CI builds every macOS release (`.github/workflows/release.yml`, job
`build-browser`, matrix `macos/arm64`, `runs-on: ubuntu-24.04`, `python3 -m ci.run_build --target macos --arch arm64`
-> `browser/multibuild.py`): Linux host, clang + ld64.lld from `mach bootstrap`, the macOS SDK.

From v158 the browser build lives in `browser/` (Makefile, scripts/, patches/, assets/); `ks/container/ks-build.sh`
handles both layouts, so the commands below are the same for 156 and 159.

## SDK

Firefox 156 and 159 refuse any SDK older than **26.5** (`build/moz.configure/toolchain.configure`,
`mac_sdk_min_version()`), and `browser/assets/macos.mozconfig` (`assets/` up to v156) points at
`~/.mozbuild/MacOSX26.5.sdk`.

`prepare` (with `KS_TARGET=macos,arm64`) runs the upstream `make setup-macos-sdk`, which downloads Apple's own
Command Line Tools SDK package from `swcdn.apple.com` and unpacks it with Mozilla's
`taskcluster/scripts/misc/unpack-sdk.py`, refusing anything whose **sha512 differs from the value pinned in the
upstream Makefile** (the same URL + hash as Mozilla's `macosx64-sdk-26.5` toolchain in the Firefox tree's
`taskcluster/kinds/toolchain/macos-sdk.yml`). No third-party re-packaged SDK is used.

`setup-macos-sdk` only looks for `~/.mozbuild/MacOSX26.5.sdk/SDKSettings.plist`: an SDK already there is reused
without re-checking. Before a new Firefox version, check all three still agree (159: they do, same pkg URL and
sha512 as 156, so the 2026-10-20 SDK was reused):

```bash
T=$B/work/camoufox-mac/browser/camoufox-<ver>     # after prepare
grep -A1 'def mac_sdk_min_version' $T/build/moz.configure/toolchain.configure      # "26.5"
grep -A10 '^macosx64-sdk-26' $T/taskcluster/kinds/toolchain/macos-sdk.yml         # URL + sha512 Mozilla pins
grep -A8 '^setup-macos-sdk:' $R/browser/Makefile                                    # URL + sha512 upstream pins
```

If the minimum goes up, upstream changes the Makefile target (new URL, sha512, `MacOSX<ver>.sdk`); prepare then
downloads the new one next to the old.

The SDK (≈840 MB) stays in the build machine's `work/mozbuild/MacOSX26.5.sdk`. It is covered by Apple's
Xcode/SDK licence: never commit it, never upload it, never ship it inside anything. The build output links
against it but does not contain it.

A Mac's own Xcode/CLT SDK only works if it is ≥ 26.5 (`xcrun --show-sdk-version`); the Mac mini had 26.4
(Xcode) / 15.5 (CLT) on 2026-10-20, so it could not be used, natively or copied.

## Build

```bash
B=/home/kurt/camoufox-build; R=$B/camoufox
export KS_TARGET=macos,arm64 KS_WORK_CAMOUFOX=$B/work/camoufox-mac   # own build tree: Linux obj/state untouched
eval "$(python3 -I $R/ks/verify/official-buildids.py $B/official/camoufox-<ver>-mac.arm64.zip)"   # 3 values, see below
export KS_BUILD_DATE KS_INI_BUILDID_APP KS_INI_BUILDID_PLATFORM
CFWAIT=1 $B/bin/cfrun prepare        # fonts, Firefox source, patches, bootstrap, SDK (unit cfbuild-prepare-macos-arm64)
CFWAIT=1 $B/bin/cfrun build          # MOZ_BUILD_DATE=$KS_BUILD_DATE (unit cfbuild-build-macos-arm64)
CFWAIT=1 $B/bin/cfrun package        # make package-macos arch=arm64 + ini BuildIDs -> /work/dist/camoufox-<ver>-mac.arm64.zip
```

- `KS_TARGET` is passed into the container (`BUILD_TARGET`), a non-default target gets its own unit/log name
  (`cfbuild-<stage>-macos-arm64`, `/var/log/cfbuild/cfbuild-<stage>-macos-arm64.log`).
- A new tree saves ~1.6 GB of downloads if the Firefox tarball, `bundle/fonts-bundle-*.tar.xz` and
  `bundle/langpacks/` are copied (`ssudo cp -a`, keeps the builder owner) from the Linux tree first
  (`work/camoufox/browser/…` -> `work/camoufox-mac/browser/…`). The font archive is re-checked by sha256 in
  `fonts-extract`; the tarball is the byte-identical file the Linux build used.
- BuildIDs: every platform of a release has its own, and from v159 one release zip carries two or three:
  | release / platform | compiled into the binaries (runtime appBuildID) | application.ini | platform.ini (+ AppConstants) |
  |---|---|---|---|
  | 156.0.1-beta.36 mac | `20261006020952` | `20261006020952` | `20261006034503` |
  | 156.0.1-beta.36 Linux | `20261006020805` | `20261006020805` | `20261006031529` |
  | 159.0-beta.43 mac | `20261122212729` | `20261122231613` | `20261122231555` |
  | 159.0-beta.43 Linux | `20261122212527` | `20261122224543` | `20261122224543` |
  The official CI does not set `MOZ_BUILD_DATE`; `buildid.h` is a FORCE target that is regenerated at the start
  of `mach build` (the binaries compile it in: `application.ini.h` -> sAppData, `gToolkitBuildID` in XUL/libxul)
  and again in the misc/faster pass at its end, which re-preprocesses platform.ini / AppConstants and then
  application.ini with the later times; the binaries are not relinked. The value that matters at runtime is the
  compiled one (`Services.appinfo.appBuildID`, sent to aus5.mozilla.org in the GMP update URL).
  So: `KS_BUILD_DATE` = the compiled value (`MOZ_BUILD_DATE`, the binaries come out with the official's), and
  the package stage writes the official ini values into the zip (`ks/container/set-ini-buildid.py`, only those
  two members change, checked). `ks/verify/official-buildids.py` reads all three from the official zip
  (fail-closed); never copy them by hand. `AppConstants.MOZ_BUILDID` inside omni.ja keeps the compiled value
  (official: the platform.ini one; bundle-check "build path / BuildID only").
- PGO / LTO (v159): nothing ks-specific, upstream decides per target. `make dir` / `make set-target`
  (`scripts/patch.py`) read `BUILD_TARGET`, fetch Mozilla's PGO profile for it (`scripts/pgo.py`: macos,arm64 ->
  `macosx64-aarch64`, Taskcluster task pinned by sha256 in `scripts/data/pgo-profiles.json`, cached in
  `~/.mozbuild/camoufox-pgo/`) and install Rust 1.95.0 with the darwin targets; `assets/base.mozconfig` asks for
  `--enable-lto=cross,full` only on x86_64 Linux/Windows and `--enable-lto=cross` (ThinLTO) everywhere else. The
  official mac 159 `about:buildconfig` shows exactly `--enable-lto=cross --enable-profile-use=cross
  --with-pgo-profile-path=…/camoufox-pgo/429e07b3…/merged.profdata`, rustc 1.95.0, `MacOSX26.5.sdk`.
- `MacOS/camoufox` from v159 is identical to the official except the linker's LC_UUID digest and the ad-hoc
  signature page hash over it (40 bytes): the main binary now has ThinLTO-promoted symbols
  (`sAppData.llvm.<module hash>`), the module hash covers the source path (`/work/camoufox/…` here,
  `/home/runner/work/camoufox/camoufox/…` upstream), and lld hashes the unstripped output (symbol table included)
  into the UUID. bundle-check masks exactly those two and FAILs on any other byte. In 156 nothing was promoted
  and the file was byte-identical.
- `Assets.car` is committed (`additions/browser/branding/camoufox/Assets.car`); on Linux
  `make generate-assets-car` just keeps it (actool exists only in full Xcode).
- uBO: v159 `package-macos` bundles uBO (`Contents/Resources/addons/UBO`, `scripts/fetch-ubo.py stage`, the
  release pin in `scripts/data/ubo.json`), same as the official zip.
- The bundle is not code-signed beyond the linker's ad-hoc signature (same as the official zip: no
  `_CodeSignature`). Files copied over ssh carry no quarantine attribute; a zip downloaded in a browser does:
  `xattr -dr com.apple.quarantine Camoufox.app`.
- Copy the zip out of the container tree with `ks/safe-copy.py` (never `cp`/`unzip` a container-written path).

## Verify

On ksic (report + gate; the official zip checked against the GitHub asset digest first):

```bash
python3 -I $R/ks/safe-copy.py $B/work dist/camoufox-<ver>-mac.arm64.zip $B/host-stage/ks-main-<ver>-mac.arm64-<MMDD-HHMM>.zip 2000000000
bash $R/ks/verify/bundle-diff-mac.sh $B/official/camoufox-<ver>-mac.arm64.zip $B/host-stage/ks-main-<ver>-mac.arm64-….zip $B/compare-mac-<major> > …/bundle-diff-mac.txt
python3 -I $R/ks/verify/bundle-check.py $B/compare-mac-<major>/off $B/compare-mac-<major>/self $R/browser/patches/ks --buildid "$KS_BUILD_DATE"
```

- `bundle-diff-mac.sh`: file list, config files, fonts, omni.ja entries, Mach-O byte-identity count; exit 1 only
  when the report could not be made. Unpacks are keyed by zip (path/size/mtime), so a new version or a rebuilt zip is
  never compared against an old unpack.
- `bundle-check.py` (same gate as the Linux pipeline; detects the `Camoufox.app/Contents/Resources/` layout):
  same file list, every non-native file identical (application.ini / platform.ini included, BuildID and all),
  fonts identical, omni.ja entries differ only by build path / BuildID / declared ks markers, the BuildID strings
  compiled into every binary equal the official's (main binary exactly one, == `--buildid`), `MacOS/camoufox`
  identical except LC_UUID / ad-hoc signature. Fail-closed on a missing patches dir, 0 fonts, 0 native binaries,
  no compiled BuildID, unreadable omni.ja, unknown layout.
- Not available for mac on ksic: build-tester / fingerprint / outbound (they need the browser running on macOS).

On the Mac mini (kit in `ks/verify/mac/`, ksic side `$B/verify/mac/`; the Mac is reached via Win-1, see the
runbook §13 for the Tailscale check):

```bash
$B/verify/mac/mac-go.sh <self-mac.zip> $B/official/camoufox-<ver>-mac.arm64.zip
#   pushes the kit (+ fp.html, fp-diff.py, fp-check.py), both zips (sha256 re-checked on the Mac), then nohup
#   verify-all.sh: setup-engine.sh official + self (~/engines/official-<ver>, ~/engines/ksfox-<ver>),
#   fp-compare-mac.mjs official vs self x2 (default prefs, then canvas randomisation off) -> fp-check.py gate,
#   9378 outbound official x3 / self x2 (report), 9378 left up 25 min with the self-built engine
# -> ~/engines/ksfox-verify/verify-all.log ends with "VERIFY-ALL: PASS" or "VERIFY-ALL: FAIL (...)"
$B/verify/mac/ksic-smoke.sh      # from ksic through the Mac's ksfox API: 9378 (self) + 9377 (prod, own userId only)
```

- The A side is the unpacked **official zip of the same version**. Up to 156 it was the camoufox-js cache app
  (`~/Library/Caches/camoufox/Camoufox.app`); on the Mac mini that has been a symlink to the self-built 156
  engine since 2026-10-20, so it is no longer an official baseline.
- `build-tester` is not run on the Mac (needs Python ≥ 3.10; the Mac has Xcode's 3.9).

## Result: v159.0-beta.43 mac.arm64 (2026-12-11)

Incremental on the 156 mac tree (new Firefox tree, ccache warm from the Linux 159 build): prepare 3m10s, build
22m31s (ThinLTO + PGO, -j12, cgroup peak 15.2 GB), package 3m15s. A rebuild that only changes `KS_BUILD_DATE`
relinks in 2m21s. Against the official zip: same 2409 paths, configs / Info.plist / application.ini /
platform.ini byte-identical, 1513 fonts identical, omni.ja 3 entries (build paths, MOZ_BUILDID, ks marker),
browser/omni.ja identical, 7 of 21 Mach-O byte-identical, `MacOS/camoufox` identical except LC_UUID + signature
(40 bytes, see Build), XUL −33 KB (ThinLTO/PGO layout, as Linux). Not yet run on the Mac mini.

## Result: v156.0.1-beta.36 mac.arm64 (2026-10-20)

prepare 2m51s, cold build 17m23s (-j12), package 3m18s on the ksic 12-core cap. Against the official zip:
same 1625 paths, same configs/application.ini BuildID/Info.plist, same 1513 fonts, omni.ja differs only in
3 entries (build paths, MOZ_BUILDID, ks marker), browser/omni.ja identical, 11 of 21 Mach-O byte-identical
(incl. `MacOS/camoufox`). On the Mac mini: fingerprint 86/86 fields identical in 4 alternating launches
(canvas randomisation off), ksfox test instance smoke all OK, no new outbound destination.
`build-tester` not run on the Mac (needs Python ≥ 3.10).
