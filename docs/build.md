# Packaging

A PKGBUILD in `packaging/` makes both programs one pacman package, `egpuctl`. pacman then tracks every installed file, and `pacman -R egpuctl` removes them all. For now the package holds the helper alone; the tray's files, and its dependencies, join when the tray is done.

**The PKGBUILD** (`packaging/PKGBUILD`):

- Its source is the repository it is in, through git, at the last commit of `master`: `git+file://` with the folder `git rev-parse --show-toplevel` finds from where makepkg runs it. Only what is committed goes into the package.
- Its version comes from `pkgver()`: the program's own, `1.0.0` and the suffix `-dev` from CMakeLists.txt, without the dash a package version can't have, then the commit, as `1.0.0dev.r21.g1a2b3c4`. A later commit sorts higher, and all of them below the release, `1.0.0` (`vercmp`). `check_package.py` checks it against the version the program gives.
- `build()`: CMake with makepkg's flags alone, which carry Manjaro's own hardening, `CMAKE_BUILD_TYPE=None` as Arch builds CMake packages; egpuctl has no `assert()`, so None and Release differ only in Release's `-O3`. `EGPUCTL_WERROR` is off (C1). On this machine makepkg's flags are `-O2 -pipe -fno-plt -fexceptions -Wp,-D_FORTIFY_SOURCE=3 -Wformat -Werror=format-security -fstack-clash-protection -fcf-protection` with frame pointers, LTO (`-flto=auto`), and `-z relro -z now -z pack-relative-relocs` when linking; then makepkg strips the program.
- `check()`: every test, the harness included, on that build, one at a time as the test presets run them (`ctest --no-tests=error --timeout 300`). A package that fails them isn't built.
- `package()`: `cmake --install` into the package, then the license to `/usr/share/licenses/egpuctl`, where Arch keeps a package's MIT license.
- Dependencies, the helper's alone: glibc and pciutils, which it links; coreutils, kmod, systemd, nvidia-utils and grub, whose programs it runs (sync, modprobe, journalctl, udevadm and systemctl, nvidia-smi, grub-mkconfig); and update-grub, Manjaro's own package, as an optional one, since prepare and restore fall back to grub-mkconfig. To build it: cmake, ninja and git; to check it: python, as the tests need python3, bash and unprivileged user namespaces. All are installed here. qt6-base, kstatusnotifieritem, knotifications, systemd-libs and polkit join with the tray.
- No install script, and no file in `/etc`: the block file stays prepare's (under Outside the package).

**tools/package.sh** builds the package and checks it. It installs nothing.

- It runs makepkg, without `-s`, `-r` or `-i` but with `--check`, on a copy of the PKGBUILD in `build/package`, emptied first. makepkg writes the version `pkgver()` gives into the PKGBUILD it runs, so the tracked one stays as it is. makepkg's clone of the repository, its work and the package stay there too, whatever makepkg.conf says (`BUILDDIR`, `PKGDEST`, `SRCDEST` and `PKGEXT=.pkg.tar.zst`).
- Then `tests/check_package.py` checks the package file, as pacman will install it (S1): every entry is root:root; `/usr/bin/egpuctl` is 0755, the documents 0644, the folders 0755, and nothing is setuid, setgid or writable by others; it holds exactly the files in the table below and makepkg's `.BUILDINFO`, `.MTREE` and `.PKGINFO`, no `.INSTALL`, so no test. `.PKGINFO` has the name, the architecture, the license, the dependencies as the PKGBUILD lists them and no `backup` entry. The package's version must start with the version the program in it gives, run on the fake system. Last, the hardening test runs on that program, which makepkg has stripped.
- It takes about 3.5 minutes, most of it the tests. It prints one line per check, as `tools/check.sh` does, with the logs in `build/logs/package.log` and `package-contents.log`, and says when the working tree has changes `master` hasn't, which aren't in the package. Its last line is the command the user runs to install the file it checked: `sudo pacman -U …/build/package/egpuctl-1.0.0dev.r21.g1a2b3c4-1-x86_64.pkg.tar.zst`.
- Not `makepkg -sri` in `packaging/`: it would leave the PKGBUILD's version changed in git and makepkg's files in `packaging/`, and install a package nobody had checked.

**Installed files**

| Path | Purpose |
| --- | --- |
| `/usr/bin/egpuctl` | The helper, owned by root, mode 0755 (S1) |
| `/usr/share/doc/egpuctl/` | README.md |
| `/usr/share/licenses/egpuctl/LICENSE` | The MIT license |
| `/usr/bin/egpuctl-tray` | The tray; it and the next three come with the tray |
| `/usr/share/applications/egpuctl-tray.desktop` | Its entry in the app menu |
| `/usr/share/knotifications6/egpuctl-tray.notifyrc` | Its notification events, so System Settings can configure them |
| `/usr/share/icons/hicolor/scalable/apps/egpuctl-tray.svg` | The app icon; the state icons are built into the program |

**Outside the package**

- `/run/egpuctl/`: the lock record, the clock record and the run lock, gone at every reboot.
- `/etc/modprobe.d/egpuctl-block.conf` and the GRUB line: made by `system --prepare`, removed by `system --restore`. The GRUB file's backup, `/etc/default/grub.egpuctl-backup`, made by `system --prepare` before it adds the parameters, stays, as the user's copy of their file.
- `/etc/modprobe.d/egpuctl-softdep.conf`: made by `system --prepare`, removed by `system --restore`, as the block file, for the same reasons; on the laptop the user first made it by hand on Nov 28.
- The package doesn't carry the block file. pacman would refuse to install over the file already on the laptop, and prepare is needed anyway for the GRUB parameters, which no package can carry.
- `~/.config`: the tray's settings and, if the user turns it on, its autostart entry.

**Removing everything:** `sudo egpuctl system --restore` removes the driver blocks and kernel parameters (`system --plan restore` shows first what it would remove), then `sudo pacman -R egpuctl` removes the programs. Settings in `~/.config` stay until the user deletes them.
