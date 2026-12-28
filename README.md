# egpuctl

egpuctl keeps an NVIDIA eGPU on USB4 from resetting the laptop it is plugged into. Before loading
the NVIDIA driver, it locks the PCIe link of the GPU at one speed, with the hardware's own speed
changes turned off.

It is written for one machine: an ASUS Vivobook S 16 OLED (M5606WA) with a GIGABYTE AORUS
RTX 5060 Ti AI BOX, on Manjaro with the NVIDIA open driver. There, a change of the GPU's link
speed resets the whole laptop (kernel bug 221319).

Status: in testing, and in daily use on the laptop. A tray program, egpuctl-tray, comes next.

## How it works

Two blocks keep the driver from loading on its own: the block for apps,
`/etc/modprobe.d/egpuctl-block.conf`, whose `install` lines stop modprobe from loading it, and the
boot blacklist, the kernel parameter `modprobe.blacklist` in `/etc/default/grub`. Next to that
parameter is `thunderbolt.clx=0`, which turns off USB4's low-power states. modprobe skips a
module's `install` line when the module has a softdep, as the NVIDIA driver 620 does, so
`egpuctl-softdep.conf`, in the same folder as the block for apps, gives each module an empty
softdep that comes first, and modprobe runs the `install` lines again. `egpuctl system --prepare`
sets all of this up once, and `egpuctl status` asks modprobe itself (`modprobe --show-depends`)
whether the block for apps works.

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

Until December 2026 the commands had other names: `run 4 none` is now `link --lock 4`, `prepare`
is `system --prepare`, `undo` is `system --restore`, and `--dry-run` is `--plan`. `run`'s
clocks `low` and `p0` gave way to `clock`, which takes the clocks from the driver's own list.

## Building and installing

It needs CMake, Ninja, GCC with C23 support, and pciutils; Python 3 for the tests; and
clang-tidy for `./tools/check.sh`.

    ./tools/check.sh      every check: the documentation comments, GCC's analyzer and
                          clang-tidy, then every test in the dev, sanitize and release builds
    ./tools/package.sh    the pacman package, built from the last commit of master, with every
                          test run on that build, then the package itself checked

package.sh installs nothing; it ends with the command that installs the package it made,
`sudo pacman -U .../build/package/egpuctl-VERSION-1-x86_64.pkg.tar.zst`. pacman then tracks
every file, and `sudo pacman -R egpuctl` removes them all.

The tests run on a fake system, in a user and mount namespace of their own, so they never touch
the real /sys, the journal or the system's programs. Their scratch folders go in /tmp, named
`egpuctl-*`, and are gone when they end. A harness runs egpuctl on a simulated laptop, in 38
scenarios, and compares each run with its expected file in `tests/expected/`: every message,
register write, program and wait, and every file it changed.

## If the laptop resets

    sudo journalctl -b -1 -t egpuctl

shows how far the run got in the boot before. Never replug the box while the driver is loaded.

## Removing it

`sudo egpuctl system --restore` removes the blocks that keep the driver from loading, and
`sudo pacman -R egpuctl` removes the program. Run them in that order, as pacman alone leaves the
blocks in place. After a reboot the driver loads on its own again, and the resets come back.

## More

`docs/` has the whole design, and `docs/index.md` maps it: what each command does,
requirements, interfaces and tests.

## License

MIT; see `LICENSE`.
