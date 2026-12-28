# Audit batch 5: the registers, the eGPU and sysfs

Terminology, as `docs/plan/audit.md` says; places for W1 to W53 went to the files of batches 1 to 4.

- [x] `egpuctl/src/`: `pcie_regs.h`, and `pcie.c`, `egpu.c`, `sysfs.c`, each with its header
- [x] `tests/unit/`: `test_pcie.c`, `test_egpu.c`, `test_sysfs.c`, `pcie_driver.c`, `egpu_driver.c`, `sysfs_driver.c`
- [x] `tests/fuzz/`: `fuzz_pcie.c`, `fuzz_egpu.c`, `fuzz_sysfs.c`

## Clashes

A text's macro is named without its `TXT_`; each clash was seen in the code or its comments.

| ID | What clashes | Its names or meanings, and the places | Proposed |
| --- | --- | --- | --- |
| W54 | A register's short name | "Link Control 2": every text but one, the comments, `PCIE_LINK_CONTROL_2`; "LnkCtl2": what `PCIE_LNKCTL2_UNREADABLE` prints, and names such as `pcie_lnkctl2_text()`; in names also `PCIE_L1_PM_SUBSTATES_…` in `pcie_regs.h` beside `PCIE_REG_L1SS_CONTROL_1` and `pcie_l1ss_text()` in `pcie.h` | "Link Control 2" in what is printed; the short names stay in the code, as the record's `port_lnkctl2` can't change |
| W55 | A register's value put in words | `pcie_aspm_text()`, from a value; `pcie_aspm_words()`, which also takes how the read ended; `pcie_aspm_line()`, which reads it too; the same three for L1 substates, two for Link Status and Link Control 2, and the comments say "in words" for all; `aspm_words()`, `l1ss_words()` and `lnkctl2_words()`, from a value: `check_lock.py` | Names that say the difference, such as `pcie_aspm_text()`, `pcie_aspm_read_text()` and `pcie_aspm_device_text()` |
| W56 | Nothing at a path | `SYSFS_MISSING` in `enum sysfs_status`, `SYSFS_ABSENT` in `enum sysfs_kind`, both in `sysfs.h`, and both printed by `sysfs_driver.c`, as `check_fakesys.py` expects; `FILES_MISSING`; `RESTORE_BLOCK_ABSENT`; `PCIE_ABSENT` is something else, a device without a capability | "missing" for a path, such as `SYSFS_KIND_MISSING`; "absent" for a capability |
| W57 | "sysfs" | The kernel's file system; egpuctl's functions for any small file: `sysfs_read()` reads /proc and the records in /run/egpuctl too, `sysfs_read_followed()` the block file, and `sysfs_path()` builds the paths of `files.c` | Decide with the audit's structure item, as the name of `sysfs.c` would go too |
| W58 | The second version a test checks against | "naive version", `naive_hex()` and the like: `fuzz.h`, `fuzz_egpu.c`, `fuzz_sysfs.c`, `fuzz_kmsg.c`, `fuzz_nvidia.c`, `fuzz_grub.c`, `fuzz_host.c`; "model": `fuzz_pcie.c`, `fuzz_json.c`, `tests/check_lock.py`; both: `fuzz_args.c`, `docs/testing/fuzz-targets.md`; "a second opinion", "a second way": `check_blocks.py` | "model", in names too |
