# The fake programs

The fakes of the programs egpuctl runs, on every fake system (`docs/testing/fakesystem.md`), and the tests' own helper programs.

## program.sh

- Every fake system has a fake for each program egpuctl runs: a small bash script that sources `program.sh`.
- It records each call in ROOT/calls: the path it was started as, its arguments, environment and folder, its open files, blocked and ignored signals, and its process, group and session IDs.
- Then it runs the test's own bash script for that program.
- A fake that isn't installed can't be executed, as if the real program were missing.
- A link in /usr/bin, such as `modprobe -> kmod`, is followed, so the fake stands in for its target too.
- program.sh gives the fakes `PATH=/usr/bin`, whatever their caller had.

## Fakes that do more

- systemctl answers `is-enabled` and `is-active` for the services a test names (`set_services()`), and fails for any other, as for a service that isn't installed.
- update-grub and grub-mkconfig build the menu from the GRUB file's `GRUB_CMDLINE_LINUX` lines (`menu()`), as the real ones would put them in, and print what the real ones print.
- modprobe answers `--show-depends` separately from its loads (program.sh): with the test's `modprobe-show-depends.sh` where it has one (`set_show_depends()`), else through `kmod.py`.
    - `kmod.py` works out what kmod 34 prints from the fake system's configuration by kmod's own rules: the fake /etc/modprobe.d and, where a test puts them, `/usr/lib/modprobe.d/nvidia-utils.conf` and nvidia.ko's softdep in `modules.softdep` under ROOT (`set_driver_620()`).
    - It has the user's computer's modules on 7.4-rc2, their files and dependencies as its modprobe printed them.
    - So prepare's softdep file changes what status finds, and a test's modprobe.sh sees only the loads.
    - Without the driver 620's softdeps, as by default, the block works.

## The tests' own programs

- `stuck.py` is a program stuck in the kernel: it waits on a FUSE file system whose server, in a session of its own, never answers, so no signal ends it until the server lets go, once the program's parent, `program_driver` in egpuctl's place, has gone.
- It mounts FUSE only inside the test's namespace, and only if the kernel already has it, as the user's computer's does; it never loads a module.
- `group.py` starts a program in a process group of its own.

## Without the simulator

- Without the simulator, a register keeps what is written to it, and the link never retrains.
- So in the `lock` test a fake program stands in, inside the test's namespace, while egpuctl waits for it: the fake journalctl, which the lock starts right before the retrain (R4), can change config files, move or replace the GPU's folder, put a config file on a read-only mount, or send egpuctl a signal (R3).
- A bash prefix before egpuctl can put config files on read-only mounts before it starts, or set its signals.
