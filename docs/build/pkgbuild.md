# The PKGBUILD

`packaging/PKGBUILD` makes both programs one pacman package, `egpuctl`, so pacman tracks every installed file, and `pacman -R egpuctl` removes them all.
The package holds the helper alone; the tray's files, and its dependencies, join when the tray is done.
`tools/package.sh` builds it (`docs/build/package-sh.md`).

- Its source: the repository it is in, through git, at the last commit of `master`: `git+file://` with the folder `git rev-parse --show-toplevel` finds from where makepkg runs it; only what is committed goes into the package.
- Its version comes from `pkgver()`: the program's own, `1.0.0` and the suffix `-dev` from CMakeLists.txt, without the dash a package version can't have, then how many commits there are and the last one's hash, as `1.0.0dev.r21.g1a2b3c4`.
- A later commit sorts higher, and all of them below the release, `1.0.0` (`vercmp`); `check_package.py` checks the package's version against the one the program gives.
- `build()`: CMake with makepkg's flags alone, which carry Manjaro's own hardening, `CMAKE_BUILD_TYPE=None` as Arch builds CMake packages; egpuctl has no `assert()`, so None and Release differ only in Release's `-O3`.
- `EGPUCTL_WERROR` is off (C1).
- On the user's computer makepkg's flags are `-O2 -pipe -fno-plt -fexceptions -Wp,-D_FORTIFY_SOURCE=3 -Wformat -Werror=format-security -fstack-clash-protection -fcf-protection` with frame pointers, LTO (`-flto=auto`), and `-z relro -z now -z pack-relative-relocs` when linking; then makepkg strips the program.
- `check()`: every test, the harness included, on that build, one at a time as the test presets run them (`ctest --no-tests=error --timeout 300`); a package that fails them isn't built.
- `package()`: `cmake --install` into the package, then the license to `/usr/share/licenses/egpuctl`, where Arch keeps a package's MIT license.
- Its dependencies, the helper's alone: in `docs/build/dependencies.md`.
- No install script, and no file in `/etc`: the block file stays prepare's (`docs/build/installed.md`).
