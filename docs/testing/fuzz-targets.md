# The fuzz targets

Each target of `tests/fuzz` (`docs/testing/fuzzing.md`) checks what egpuctl's code makes of an input against a naive version written another way, or by writing back what was read.

- `fuzz_args`: `args_parse()` against the grammar written out a second time.
    - The model walks the arguments as the grammar reads them, the actions and `--plan` with them, and must find the same result, the same argument at fault or none, and in a command line `args_parse()` takes, the same action, GEN, CLOCKS and options.
    - Help after a command wins, whatever else is there, and `--json` is seen even in a command line it refuses.
    - It also checks what `args_show()` keeps of an argument, and `args_is_pci_address()` and `args_parse_clocks()` against naive versions.
- `fuzz_sysfs`: the hex, Y/N and lockdown parsers, and `sysfs_read()` and `sysfs_link_name()` on a file and a link made from the input, into buffers of several sizes.
- `fuzz_egpu`: `egpu_parse_path()` against one that splits the whole path first, on paths of more devices than any real one can have too, and `egpu_join()`.
- `fuzz_json`: the reader, whose members the writer gives back byte for byte; the writer, given things to add, some where they can't go, against a model with escapes of its own, and a flat object it wrote read back.
- `fuzz_record`: `record_parse()` keeps every rule of the format or leaves the record empty.
    - Records as the lock fills them, and ones without the GPU's members, are written and read back as written; the clock record the same way; and the unlock's record, which has neither GEN nor CLOCKS and is always of one that succeeded.
- `fuzz_nvidia`: `nvidia_parse()` against a naive splitter, its values rebuilding the line.
    - And `nvidia_lowest_clocks()` on the input as program.c keeps a program's output, whole and cut, against a reading that splits the lines first, matches each with `^[0-9]+, [0-9]+$` through regex.h and picks the lowest pair in two passes.
    - Its inputs are up to 72,000 bytes long, more than program.c keeps.
- `fuzz_host`: the tests on the command line and the block file against naive versions of grep, and prepare's comparison of the block file and the softdep file against cmp's, byte by byte.
    - And `host_parse_depends()` on the input without its NUL bytes, as program.c keeps modprobe's output, against a reading that splits the lines first and reads each with regular expressions (regex.h): the verdict, the module and the very line that decided it.
- `fuzz_grub`: the search and edits against `grep -F`, `grep -E`, sed and awk written again, the expression through regex.h, each edit into buffers with room, just enough and a byte short, and restore after prepare giving the file back.
    - And the menu's search, `files_contains()`, on the input as a file, which reads it 4 KiB at a time: it must find the parameters wherever they are, and the 8 bytes across the end of each chunk.
- `fuzz_kmsg`: `kmsg_parse_line()` against a parser that finds the commas first, and the scanner, fed whole and in pieces of random sizes, against a naive search of the whole log.
- `fuzz_pcie`: the register reader on the input as the fake device's config file, against a model of libpci 3.15's capability walk and pcie.c's rules, with the port type, the speeds and the words pcie.c gives.
    - Then masked writes of the three registers egpuctl writes, and of Link Status, which it never writes, with the config file compared byte for byte after each (H2, H3).
    - It runs only on the fake system, through `fake_device.py`, and refuses to start where `/sys` isn't the fake one, which it knows by a marker file there and by its not being a sysfs.
