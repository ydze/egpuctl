# PCI registers

How `pcie.c` reads and writes PCI registers, through libpci.

## Opening a device

- libpci reads each device's configuration space from `/sys/bus/pci/devices/ADDRESS/config`, which the kernel gives whole to root alone, through its sysfs method only; left to choose, it could fall back to I/O ports or `/dev/mem`, past the kernel.
- A read opens the config file read-only; only a write has libpci open it read-write, for that write alone, as libpci's `writeable` stays 0; so `status` and a plan never open one for writing.
- strace in the fake system shows it: `O_RDONLY` for every read; for a write, the read `O_RDONLY`, then `O_RDWR` and one `pwrite64` of the register's width. The `registers` test reads every register through a read-only mount.

## The registers

- The seven registers egpuctl reads are an enum, each with its place (the header or a capability), offset, width (`.w` or `.l`, H2) and setpci's name, such as `CAP_EXP+30.w`, which egpuctl shows as it is.
- The offsets and field masks are named constants with the PCIe specification's names in `pcie_regs.h` (C4); `test_pcie` checks each against libpci's own `header.h` at compile time.
- The lock's own mask is one too, `PCIE_LINK_CONTROL_2_LOCK` (`002f`).

## Reads

- Each read starts afresh: libpci looks for the capability again, then reads the register.
- The result is a value, `absent` (the device answers but doesn't have the capability) or `unreadable`: the read failed or gave all ones (H3), or the capability lies where none can be.
- A standard capability must lie between 0x40 and 0xff, an extended one between 0x100 and 0xfff, and the register within that part, so a malformed device can't point a read, or later a write, into the header.

## Writes

- `pcie_write()` does setpci's masked write `REG=VALUE:MASK`: it finds the capability afresh, reads the register (H3: one that is `absent` or `unreadable` isn't written), then writes `(old & ~MASK) | (VALUE & MASK)` at the register's width (H2), through `pci_write_word()` or `pci_write_long()`.
- Bits of VALUE and MASK past the width don't count, so the value written, which the lock record keeps, is what the register holds.
- A write libpci reports failed gives the status `PCIE_WRITE_FAILED`, so a refused write is never missed.
- Only the three registers the lock writes can be written: Link Control, Link Control 2 and L1 PM Substates Control 1; any other is refused untouched, Link Status among them, whose status bits a write would clear.

## Words for values

- The words come from `pcie_speed_text()`, `pcie_type_text()`, `pcie_link_text()`, `pcie_lnkctl2_text()`, `pcie_aspm_text()` and `pcie_l1ss_text()`, and from the `pcie_*_words()`, which also give words for a register that can't be read: `TXT_PCIE_LINK_UNREADABLE`, `TXT_PCIE_LNKCTL2_UNREADABLE`, `TXT_PCIE_ASPM_UNREADABLE` and `TXT_PCIE_L1SS_NONE`.
- For a register that can't be read, `pcie_max_speed()` and `pcie_current_speed()` give 0, and `pcie_port_type()` false, as 0 is a type of its own, an endpoint's.
- The lines built from them are made by `link_show()` in `link.c` and `report_link()` in `lock.c`.

## libpci

- Its warnings are dropped: a failed read already shows as all ones, and stderr stays clean for `--json`.
- Its errors, in practice only running out of memory, fail with the code `pci-error`.
- `pci_alloc()` reads `XDG_CACHE_HOME`, only to name the cache file for DNS lookups of device names, and libpci uses libudev only for name lookups too; egpuctl never looks up names, so neither touches what it does (`docs/requirements/inputs.md`).
