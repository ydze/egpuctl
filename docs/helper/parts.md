# How each part is built

What egpuctl uses for each thing it reads or changes, and the file that describes it.

| Part | In egpuctl | Described in |
| --- | --- | --- |
| PCI registers | libpci, the library setpci uses (`pcie.c`) | `docs/helper/pcie.md` |
| sysfs files: vendor, class, power, module | Read and written directly (`sysfs.c`) | Below |
| Other programs | `program.c` (S4, R1) | `docs/helper/programs.md` |
| When the driver loaded | The kernel log, read from `/dev/kmsg` as dmesg reads it (`kmsg.c`) | `docs/commands/lock.md` |
| The journal | `syslog()` (`output.c`) | `docs/helper/output.md` |
| Files in /etc and /boot | `files.c` (S6) | `docs/helper/files.md` |
| Help texts and messages | `texts.h` (C6) | `docs/conventions/texts.md` |

## sysfs files

- A value is read whole into a fixed buffer, and one that doesn't fit is an error, never a cut value.
- Only a regular file is read or written, and a FIFO can't make an open hang.
- A link at the end of a path isn't followed, but by `sysfs_read_followed()`, which reads the block file.
- The parsers accept exactly what the kernel writes, such as `0x10de` in lowercase hex.
- `sysfs_write()` writes `on` and a line break into `power/control`, only into a regular file that is there, never through a link.
