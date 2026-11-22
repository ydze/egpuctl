// texts.h - every text egpuctl shows (C6).
//
// Each text is a #define'd string literal. The code prints it as a literal format string,
// so the compiler checks every placeholder against the values printed with it (-Wformat).
// The texts are compiled in because a program that runs as root takes no instructions from
// files (S2).
//
// No text ends with a line break; the code that prints it adds one. In a text over several
// lines, every line but the last ends with \n. Names are TXT_HELP... for help texts and
// TXT_... for the rest, grouped by command. The command names the program matches (run,
// status, ...) aren't texts; they stay in the code.

#ifndef EGPUCTL_TEXTS_H
#define EGPUCTL_TEXTS_H

// ---- help: the overview, then one text per command that starts with its synopsis

#define TXT_HELP \
    "egpuctl - keeps the NVIDIA eGPU stable on this AMD laptop by locking its PCIe link\n" \
    "speed before the NVIDIA driver loads.\n" \
    "\n" \
    "  sudo egpuctl run GEN CLOCKS   lock the link and load the driver\n" \
    "  sudo egpuctl status           show the driver blocks, the link state and the lock\n" \
    "  sudo egpuctl prepare          block automatic loading of the driver, then reboot\n" \
    "  sudo egpuctl undo             remove those blocks again (the resets come back!)\n" \
    "  egpuctl help [COMMAND]        show this, or what one command does\n" \
    "  egpuctl version               show the program and interface version"

#define TXT_HELP_RUN \
    "sudo egpuctl run GEN CLOCKS [--dry-run] [--json] [--gpu ADDRESS] [--force]\n" \
    "\n" \
    "Locks the eGPU's PCIe link, then loads the NVIDIA driver by hand. Run it after\n" \
    "logging in, once the box has settled. In this order, it:\n" \
    "  1. keeps every port on the eGPU path out of runtime suspend\n" \
    "  2. turns off ASPM and L1 substates on the eGPU's PCIe links\n" \
    "  3. locks the GPU link to one PCIe speed and disables autonomous speed changes\n" \
    "     (Link Control 2), retrains it, and checks the GPU still answers\n" \
    "  4. loads the driver with runtime D3 off and re-checks that nothing was undone\n" \
    "  5. optionally limits clocks/power (\"low\") or pins the GPU in P0 (\"p0\")\n" \
    "If a check before step 4 fails, it stops without loading the driver. Every\n" \
    "message also goes to the journal (journalctl -t egpuctl).\n" \
    "\n" \
    "  GEN    = 1, 2, 3 or 4  (PCIe generation for the GPU link)\n" \
    "  CLOCKS = low  (clocks 210-1000 MHz + minimum power limit)\n" \
    "           p0   (GPU pinned at high clocks, no P-state changes)\n" \
    "           none (driver defaults)\n" \
    "\n" \
    "  --dry-run       do every check and show each planned register write, with its\n" \
    "                  old and new value, but change nothing\n" \
    "  --json          print JSON lines instead of text (for egpuctl-tray)\n" \
    "  --gpu ADDRESS   pick the GPU if there are several, such as 0000:03:00.0\n" \
    "  --force         skip the check that the port above the GPU is a switch port"

#define TXT_HELP_STATUS \
    "sudo egpuctl status [--json] [--gpu ADDRESS]\n" \
    "\n" \
    "Shows the eGPU's state and changes nothing:\n" \
    "  - the last lock, from /run/egpuctl/state.json, and whether it still applies\n" \
    "  - a warning if supergfxd (ASUS GPU switching) is enabled or running\n" \
    "  - the driver autoload blocks: the boot blacklist, the block file in\n" \
    "    /etc/modprobe.d, and whether the NVIDIA driver is loaded\n" \
    "  - the PCI path from the GPU to the laptop, the link speed and width, and for\n" \
    "    the port above the GPU and the GPU itself: target speed, autonomous speed\n" \
    "    changes, ASPM and L1 substates\n" \
    "  - whether the GPU answers on the bus\n" \
    "  - with the driver loaded: link, P-state, clocks and power from nvidia-smi\n" \
    "\n" \
    "  --json          print one JSON object instead of text\n" \
    "  --gpu ADDRESS   pick the GPU if there are several, such as 0000:03:00.0"

#define TXT_HELP_PREPARE \
    "sudo egpuctl prepare [--dry-run] [--json]\n" \
    "\n" \
    "Blocks automatic loading of the NVIDIA driver, so the eGPU stays untouched until\n" \
    "'egpuctl run' loads the driver on purpose. Reboot afterwards. It sets up:\n" \
    "  - /etc/modprobe.d/egpu-linklock.conf, which makes every automatic attempt to\n" \
    "    load the driver fail (udev, and apps that load it through nvidia-modprobe)\n" \
    "  - kernel parameters in /etc/default/grub: a boot blacklist for the driver, and\n" \
    "    USB4 low-power states (CLx) off\n" \
    "Before it changes /etc/default/grub, it saves a copy as grub.egpu-backup next to\n" \
    "it. It rebuilds the GRUB menu only if the menu lacks the parameters, and it\n" \
    "leaves alone what is already in place.\n" \
    "\n" \
    "  --dry-run   show what would change, but change nothing\n" \
    "  --json      print JSON lines instead of text"

#define TXT_HELP_UNDO \
    "sudo egpuctl undo\n" \
    "sudo egpuctl uninstall   (the same, under v4's name)\n" \
    "\n" \
    "Removes the driver autoload blocks that 'egpuctl prepare' set up, the file\n" \
    "/etc/modprobe.d/egpu-linklock.conf and the kernel parameters, then rebuilds the\n" \
    "GRUB menu. If egpu-linklock v3 or v4 left its boot service behind, it removes\n" \
    "that too. Reboot afterwards.\n" \
    "\n" \
    "Without the link lock, the NVIDIA driver loads at boot as before, and rendering\n" \
    "on the eGPU will reset the laptop again.\n" \
    "\n" \
    "egpuctl itself comes with its package: 'sudo pacman -R egpuctl' removes it."

// The text after the synopsis is what the install command prints (TXT_INSTALL_GONE, below).
#define TXT_HELP_INSTALL \
    "sudo egpuctl install\n" \
    "\n" \
    TXT_INSTALL_GONE

#define TXT_HELP_HELP \
    "egpuctl help [COMMAND]\n" \
    "\n" \
    "Shows the overview, or what COMMAND does: run, status, prepare, undo, install,\n" \
    "help or version. 'egpuctl COMMAND --help' (or -h) does the same."

#define TXT_HELP_VERSION \
    "egpuctl version [--json]\n" \
    "\n" \
    "Shows the program version and the interface version. egpuctl-tray checks the\n" \
    "interface version and runs only an egpuctl that has the one it expects.\n" \
    "\n" \
    "  --json   print one JSON object instead of text"

// ---- version

// %s: the program version, such as "1.0.0-dev"; %d: the interface version
#define TXT_VERSION "egpuctl %s (interface %d)"

// ---- install

#define TXT_INSTALL_GONE \
    "'install' is gone. In egpu-linklock v3 and v4, it set up a boot service that\n" \
    "locked the link whenever the eGPU appeared. That hung the login screen when the\n" \
    "box reconnected after the driver had loaded, so with egpuctl you lock by hand:\n" \
    "  sudo egpuctl prepare      once: block automatic driver loading, then reboot\n" \
    "  sudo egpuctl run 4 none   after each login, once the box has settled\n" \
    "The program itself comes with the egpuctl package."

// ---- arguments (S3): args.c checks them, main.c reports what is wrong

#define TXT_ARGS_GEN "GEN must be 1, 2, 3 or 4"
#define TXT_ARGS_CLOCKS "CLOCKS must be low, p0 or none"
#define TXT_ARGS_GPU "--gpu needs a full PCI address, such as 0000:03:00.0"
// %s: the command as typed; %s: the argument, as args_show() shows it
#define TXT_ARGS_UNEXPECTED "egpuctl %s doesn't take '%s'"
// %s: the option
#define TXT_ARGS_REPEATED "%s is given twice"

// ---- finding the eGPU (egpu.c), v4's discover()

#define TXT_EGPU_NO_GPU \
    "No NVIDIA GPU on the PCI bus. Is the box on, plugged in and authorized? (boltctl list)"
// %s: the GPUs found, with a space between; %s: TXT_EGPU_MORE_GPUS or ""
#define TXT_EGPU_SEVERAL_GPUS \
    "Several NVIDIA GPUs found (%s%s). Choose one: sudo egpuctl ... --gpu <address>"
// Ends that list when more GPUs were found than it shows
#define TXT_EGPU_MORE_GPUS " ..."
// %s: the address
#define TXT_EGPU_NOT_FOUND "GPU address '%s' not found"
// %s: the GPU's address
#define TXT_EGPU_NO_PATH "Cannot resolve the sysfs path of %s"
// %s: the GPU's address
#define TXT_EGPU_NO_PORT "Could not find the PCIe port above %s"

// ---- PCI registers (pcie.c): v4's words for what they hold

// A link speed, as v4's gen_name(); %u: a speed it has no name for
#define TXT_PCIE_SPEED_GEN1 "2.5GT/s (Gen1)"
#define TXT_PCIE_SPEED_GEN2 "5GT/s (Gen2)"
#define TXT_PCIE_SPEED_GEN3 "8GT/s (Gen3)"
#define TXT_PCIE_SPEED_GEN4 "16GT/s (Gen4)"
#define TXT_PCIE_SPEED_GEN5 "32GT/s (Gen5)"
#define TXT_PCIE_SPEED_UNKNOWN "unknown (%u)"

// A Device/Port Type, as v4's type_name(); %u: a type it has no name for
#define TXT_PCIE_TYPE_ENDPOINT "endpoint"
#define TXT_PCIE_TYPE_LEGACY_ENDPOINT "legacy endpoint"
#define TXT_PCIE_TYPE_ROOT_PORT "root port"
#define TXT_PCIE_TYPE_UPSTREAM "switch upstream port"
#define TXT_PCIE_TYPE_DOWNSTREAM "switch downstream port"
#define TXT_PCIE_TYPE_OTHER "port type %u"

// The link's speed and width in Link Status, as v4's link_line(); %s: the speed; %u: the width
#define TXT_PCIE_LINK "%s x%u"
#define TXT_PCIE_LINK_UNREADABLE "unreadable"

// Link Control 2, as v4's lnkctl2_line(); %s: the target speed; %s: TXT_PCIE_AUTONOMOUS_ON
// or TXT_PCIE_AUTONOMOUS_OFF
#define TXT_PCIE_LNKCTL2 "target %s, autonomous speed changes %s"
#define TXT_PCIE_AUTONOMOUS_ON "on"
#define TXT_PCIE_AUTONOMOUS_OFF "OFF"
#define TXT_PCIE_LNKCTL2_UNREADABLE "LnkCtl2 unreadable"

// ASPM Control in Link Control, as v4's aspm_line()
#define TXT_PCIE_ASPM_OFF "ASPM off"
#define TXT_PCIE_ASPM_L0S "ASPM L0s"
#define TXT_PCIE_ASPM_L1 "ASPM L1"
#define TXT_PCIE_ASPM_L0S_L1 "ASPM L0s+L1"
#define TXT_PCIE_ASPM_UNREADABLE "ASPM ?"

// The enable bits of L1 PM Substates Control 1, as v4's l1ss_line(); %x: the bits that are on
#define TXT_PCIE_L1SS_OFF "L1 substates off"
#define TXT_PCIE_L1SS_ON "L1 substates ON (0x%x)"
#define TXT_PCIE_L1SS_NONE "no L1 substates"

// libpci stopped with an error, a failure with the result code pci-error. %s: libpci's own
// message, or TXT_PCIE_OUT_OF_MEMORY when libpci couldn't even start.
#define TXT_PCIE_LIBPCI_FAILED "libpci failed: %s"
#define TXT_PCIE_OUT_OF_MEMORY "out of memory"

// ---- other programs (program.c): what egpuctl must report of them, as warnings (R1)

// %s: the program, such as "modprobe"; %s: why, in the C library's words
#define TXT_PROGRAM_NOT_STARTED "%s could not be started: %s"
// %s: the program; %u: its time limit in seconds
#define TXT_PROGRAM_TIMED_OUT "%s did not finish within %u s and was stopped"
// %s: the program; %u: its time limit in seconds
#define TXT_PROGRAM_ABANDONED \
    "%s did not finish within %u s and could not be stopped: it is waiting in the kernel, " \
    "so it was left running"

// ---- output (output.c)

// Ends a message that was too long for its buffer, so the cut shows (C2)
#define TXT_OUTPUT_CUT " [message cut]"
// Stands in for a message that didn't fit its JSON line
#define TXT_OUTPUT_TOO_LONG "(message too long for its JSON line)"
// Stands in for a message that couldn't be formatted
#define TXT_OUTPUT_BAD_MESSAGE "(message could not be formatted)"

// ---- commands that aren't written yet (a failure, result code not-written-yet)

// %s: the command
#define TXT_NOT_WRITTEN_YET "'%s' is not written yet"

#endif
