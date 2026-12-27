# tools/package.sh

`tools/package.sh` builds the package from `packaging/PKGBUILD` (`docs/build/pkgbuild.md`) and checks it; it installs nothing.

- It runs makepkg, without `-s`, `-r` or `-i` but with `--check`, on a copy of the PKGBUILD in `build/package`, emptied first.
- makepkg writes the version `pkgver()` gives into the PKGBUILD it runs, so the tracked one stays as it is.
- makepkg's clone of the repository, its work and the package stay there too, whatever makepkg.conf says (`BUILDDIR`, `PKGDEST`, `SRCDEST` and `PKGEXT=.pkg.tar.zst`).
- It takes about 2 minutes, nearly all of it the tests.
- It prints one line per check, as `tools/check.sh` does, with the logs in `build/logs/package.log` and `package-contents.log`, and says when the working tree has changes that aren't in `master`, and so aren't in the package.
- Its last line is the command the user runs to install the file it checked: `sudo pacman -U …/build/package/egpuctl-1.0.0dev.r21.g1a2b3c4-1-x86_64.pkg.tar.zst`.
- Not chosen: `makepkg -sri` in `packaging/`, which would leave the PKGBUILD's version changed in git and makepkg's files in `packaging/`, and install a package nobody had checked.

## The package check

Then `tests/check_package.py` checks the package file, as pacman will install it (S1):

- Every entry is root:root; `/usr/bin/egpuctl` is 0755, the documents 0644, the folders 0755, and nothing is setuid, setgid or writable by others.
- It holds exactly the installed files (`docs/build/installed.md`) and makepkg's `.BUILDINFO`, `.MTREE` and `.PKGINFO`, so no test; and no `.INSTALL`, so installing it runs nothing.
- `.PKGINFO` has the name, the architecture, the license, the dependencies as the PKGBUILD lists them and no `backup` entry.
- The package's version must start with the version the program in it gives, run on the fake system, without its dash: `1.0.0dev` for `1.0.0-dev`.
- Last, the hardening test runs on that program, which makepkg has stripped.
