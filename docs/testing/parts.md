# The checks of egpuctl's parts

The CTest tests that run one part of egpuctl, through a small driver program in `tests/unit` or egpuctl itself, on the fake system (`docs/testing/fakesystem.md`).

## output

- The messages on the terminal, as JSON and in the journal, compared byte for byte, and the journal's sync after a failure.
- Messages after the result, a failure even, go to the journal only.
- A failure's hook runs once, before the failure, its warning first and the failure's text left as it was; not once taken away, nor after the result.

## cli

- The program as the user and the tray see it, and the programs it runs: a failure syncs the journal.
- The general help and each command's help, whole, against texts.py, and the general help under "texts.h" in `docs/build.md` against texts.py too; each help at most 80 columns wide.
- `COMMAND help`, `-h` and `--help` wherever they are, whatever else is there; old commands and other unknown ones, which print the overview on stderr, log nothing and run nothing.
- Grammar errors of every kind for `link`, `clock` and `system`, `link --unlock` and `link --plan unlock` among them, on the terminal (the command's help, then `[X]`) and with `--json` (the result line alone), each line valid JSON; and R2 with `link help` and `clock help`.
- Every one runs on the fake system, as `link`, `clock` and `system` must never reach the real one.

## fakesys

- sysfs.c reading the reference through the real paths.
- The fake modprobe's `--show-depends` (`kmod.py`) against what the user's computer's modprobe printed on Nov 28 (`docs/laptop.md`): nvidia and nvidia_drm with the driver 620's softdeps, and nvidia, nvidia_drm and nvidia_uvm with the softdep file, line for line.
- Each insmod and install line ends with the space kmod's `print_action()` leaves after the options; the lines pasted from the terminal had lost some of those spaces, so each line is compared without its own.

## discover

egpu.c finding the eGPU on fake systems (no box, other devices, several GPUs, `--gpu`, other ways to connect a GPU, odd sysfs entries), with its messages on the terminal, as JSON and in the journal, and the journal's sync.

## registers

- pcie.c reading registers through libpci on fake systems, and the words for them.
- On the reference the words, put into egpuctl's lines as texts.py has them, give exactly what the user's computer logged on Nov 22 (`docs/laptop.md`).
- Then every word there is, and configuration spaces that are short, missing or all ones, or whose capabilities loop or lie where none can be.
- libpci must print nothing, log nothing, run no program and leave no file open.
- Writes too, through `pcie_driver --write`, with every config file compared byte for byte afterwards, and the value each write left, which the lock record keeps.
- They cover egpuctl's writes at both widths, and bits outside the mask kept whatever the value has there (H2).
- Registers that can't be read, or that egpuctl never writes, are left alone (H3).
- A config file on a read-only mount reads as ever but isn't written, so a read never opens one for writing.

## programs

- program.c running the fake programs, about 13 s, most of it the waits.
- Every program egpuctl runs has a fake, and each runs from its path.
- What a program starts with, from a caller as awkward as can be (stdin closed, a file open across exec, signals ignored and blocked).
- Its output in each mode, cut at 64 KiB, with NUL bytes and line breaks; exit codes, signals, a missing program, too many arguments, and what a program leaves running.
- Then the time limits: a program that ends at SIGTERM, one that ignores it, a stopped one, and one stuck in the kernel.
