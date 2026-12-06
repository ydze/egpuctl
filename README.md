# egpuctl

egpuctl keeps an NVIDIA eGPU on USB4 from resetting the laptop it is plugged into. Before the
NVIDIA driver loads, it locks the PCIe link of the GPU at one speed, with the hardware's own
speed changes turned off, and only then loads the driver. It replaces the bash script
egpu-linklock v4, with v4's checks, register writes, waits and messages.

It is written for one machine: an ASUS Vivobook S 16 OLED (M5606WA) with a GIGABYTE AORUS
RTX 5060 Ti AI BOX, on Manjaro with the NVIDIA open driver. There, a change of the GPU's link
speed resets the whole laptop (kernel bug 221319).

Status: in testing, and in daily use on the laptop, with v4 at hand as the fallback. A tray
program, egpuctl-tray, comes next; v4 retires once both have passed their checks on the laptop.

## How it works

Two blocks keep the driver from loading on its own: `/etc/modprobe.d/egpu-linklock.conf`, with
`egpuctl-softdep.conf` next to it so that modprobe honours it, and two kernel parameters in
`/etc/default/grub`. `egpuctl system --prepare` sets them up once; v4 uses the same block file
and parameters. modprobe skips a module's `install` line when the module has a softdep, as the
NVIDIA driver 620 has; the softdep file's empty softdeps come first, so modprobe runs the
install lines again.
`egpuctl status` asks modprobe itself (`modprobe --show-depends`) whether the block works.

After logging in, once the box has finished connecting, `egpuctl link --lock 4`:

1. keeps every device on the eGPU's PCIe path out of runtime suspend,
2. turns ASPM and L1 substates off on its links,
3. locks the link in Link Control 2 of the switch port above the GPU and of the GPU, retrains
   it and checks that the GPU still answers,
4. loads the driver with runtime D3 off, and checks that it undid nothing,
5. turns persistence mode on, and leaves the clocks at the driver's defaults.

A failed check before step 4 stops it without loading the driver.

## Commands

    sudo egpuctl link --lock GEN        lock the link, then load the driver: link --lock 4
    sudo egpuctl link --plan lock GEN   show what --lock would do, change nothing
    sudo egpuctl link --unlock          unlock the link again, while no driver is loaded
    sudo egpuctl clock --lock CLOCKS    lock the GPU and memory clocks: clock --lock low
    sudo egpuctl clock --unlock         put the clocks back to the driver's defaults
    sudo egpuctl status                 show the driver blocks and whether they work, the
                                        link state and the lock
    sudo egpuctl system --prepare       block automatic loading of the driver, then reboot
    sudo egpuctl system --restore       remove those blocks again (the resets come back!)
    sudo egpuctl system --plan prepare  show what --prepare would change
    sudo egpuctl system --plan restore  show what --restore would change
    egpuctl help                        the overview
    egpuctl COMMAND help                what COMMAND does, and its options
    egpuctl version                     show the program and interface version

GEN is the PCIe generation, 1 to 4. CLOCKS is `low`, the lowest memory clock the driver lists
and the lowest graphics clock it lists with that one, or `none`, the driver's defaults. `clock`
runs only once `link --lock` has locked the link and loaded the driver, and `status` shows what
it set. `link --unlock` puts both ends of the link back at their defaults, without retraining
it, and refuses once the driver is loaded: then only a reboot unlocks the link safely.
`--plan` shows every change the action after it would make, and makes none. Every message also
goes to the journal: `journalctl -t egpuctl`.

Until December 2026 the commands kept v4's names: `run 4 none` is now `link --lock 4`, `prepare`
is `system --prepare`, `undo` is `system --restore`, and `--dry-run` is `--plan`. v4's clocks
`low` and `p0` gave way to `clock`, which takes the clocks from the driver's own list.

## Building and installing

It needs CMake, Ninja, GCC with C23 and pciutils; Python 3 for the tests, and clang-tidy for
`./tools/check.sh`.

    ./tools/check.sh      every check: the documentation comments, GCC's analyzer and
                          clang-tidy, then every test in the dev, sanitize and release builds
    ./tools/package.sh    the pacman package, built from the last commit of master, with every
                          test run on that build, then the package itself checked

package.sh installs nothing; it ends with the command that installs the package it made,
`sudo pacman -U .../build/package/egpuctl-VERSION-1-x86_64.pkg.tar.zst`. pacman then tracks
every file, and `sudo pacman -R egpuctl` removes them all.

The tests run on a fake system, in a user and mount namespace of their own, so they never touch
the real /sys, the journal or the system's programs. Their scratch folders go in /tmp, named
`egpuctl-*`, and are gone when they end. A comparison harness runs v4 itself next to egpuctl on a
simulated laptop and compares what each did.

## If the laptop resets

    sudo journalctl -b -1 -t egpuctl

shows how far the run got in the boot before. Never replug the box while the driver is loaded.

## Going back to v4

v4 and egpuctl use the same blocks, so going back is running v4 instead:
`sudo ./reference/egpu-linklock-v4.sh run 4 none`. Whichever runs second in a boot finds the
driver loaded and stops. To remove egpuctl, run `sudo pacman -R egpuctl` without
`system --restore`, as v4 needs the blocks; the softdep file stays too, and keeps v4's block
working.

## More

`docs/DESIGN.md` and the files it lists in `docs/` have the whole design: requirements,
interfaces, tests and every difference from v4. `CHANGELOG.md` sums up what changed.

## License

MIT; see `LICENSE`.
