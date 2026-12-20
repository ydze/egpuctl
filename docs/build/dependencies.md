# Dependencies

The packages the two programs need, and where `packaging/PKGBUILD` lists each; all are installed on the user's computer.

| Package | What for | In the PKGBUILD |
| --- | --- | --- |
| glibc | The C library, which the helper links | `depends` |
| pciutils | libpci, which the helper links | `depends` |
| coreutils | sync, which the helper runs | `depends` |
| kmod | modprobe, which the helper runs | `depends` |
| systemd | journalctl, udevadm and systemctl, which the helper runs | `depends` |
| nvidia-utils | nvidia-smi, which both programs run | `depends` |
| grub | grub-mkconfig, which prepare and restore fall back to | `depends` |
| update-grub | Manjaro's own package, which prepare and restore run where it is installed | `optdepends` |
| cmake, ninja, git | Building the package | `makedepends` |
| python | Checking it: the tests need python3, bash and unprivileged user namespaces | `checkdepends` |
| qt6-base, kstatusnotifieritem, knotifications | The tray | Joins with the tray |
| systemd-libs | libudev, for the tray | Joins with the tray |
| polkit | pkexec, for the tray | Joins with the tray |
