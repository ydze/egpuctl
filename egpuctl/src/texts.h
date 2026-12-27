/**
 * @file texts.h
 * @brief Every text egpuctl shows (C6), each a string literal under a name of its own.
 *
 * @details Holds every message, help text and word egpuctl prints, as macros that expand to
 * string literals, in groups by the command or the part of the program that shows them. The code
 * prints a text as a literal format string, so the compiler checks every placeholder against the
 * values printed with it (-Wformat); and the texts are compiled in because a program that runs as
 * root takes no instructions from files (S2). Having them all in one place also lets them be read
 * and changed as a whole, so that egpuctl speaks with one voice. It is used wherever egpuctl
 * prints something: on the terminal, in the journal and in JSON lines.
 *
 * @par Conventions
 * No text ends with a line break: the code that prints it adds one. In a text of several lines,
 * every line but the last ends with a line break, and the source holds one line of the text per
 * line. Help texts are named TXT_HELP and are at most 80 columns wide; the others are named TXT_
 * and then the part that shows them. Where a text has placeholders, the comment above it says
 * what each stands for, in order. The names of the commands, actions and options the program
 * matches, such as link and --lock, aren't texts: they stay in the code.
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_TEXTS_H
#define EGPUCTL_TEXTS_H

/**
 * @name Help
 * The overview, which help, -h and --help show, then one text per command, which COMMAND help
 * shows; each command's text starts with its synopsis.
 */
/** @{ */

#define TXT_HELP \
    "egpuctl - keeps the NVIDIA eGPU stable on this AMD computer by locking its\n" \
    "PCIe link speed before loading the NVIDIA driver.\n" \
    "\n" \
    "  sudo egpuctl link --lock GEN        lock the link, then load the driver\n" \
    "  sudo egpuctl link --unlock          unlock the link while no driver is loaded\n" \
    "  sudo egpuctl link --plan lock GEN   show what --lock would do, change nothing\n" \
    "  sudo egpuctl clock --lock CLOCKS    lock the GPU and memory clocks at CLOCKS\n" \
    "  sudo egpuctl clock --unlock         put the clocks back to driver defaults\n" \
    "  sudo egpuctl status                 show the blocks, the link and the lock\n" \
    "  sudo egpuctl system --prepare       block automatic loading of the driver\n" \
    "  sudo egpuctl system --restore       remove the blocks (the resets come back!)\n" \
    "  sudo egpuctl system --plan prepare  show what --prepare would change\n" \
    "  sudo egpuctl system --plan restore  show what --restore would change\n" \
    "  egpuctl help                        show this\n" \
    "  egpuctl COMMAND help                show what COMMAND does, and its options\n" \
    "  egpuctl version                     show the program and interface version"

#define TXT_HELP_LINK \
    "sudo egpuctl link --lock GEN [--json] [--gpu ADDRESS] [--force]\n" \
    "sudo egpuctl link --unlock [--json] [--gpu ADDRESS] [--force]\n" \
    "sudo egpuctl link --plan lock GEN [--json] [--gpu ADDRESS] [--force]\n" \
    "sudo egpuctl link --plan unlock [--json] [--gpu ADDRESS] [--force]\n" \
    "\n" \
    "--lock locks the eGPU's PCIe link, then loads the NVIDIA driver. Run it after\n" \
    "logging in, once the box has settled. In this order, it:\n" \
    "  1. keeps every port on the eGPU path out of runtime suspend\n" \
    "  2. turns off ASPM and L1 substates on the eGPU's PCIe links\n" \
    "  3. locks the GPU link to one PCIe speed and disables autonomous speed changes\n" \
    "    (Link Control 2), retrains it, and checks that the GPU still answers\n" \
    "  4. loads the driver with runtime D3 off and re-checks that nothing was undone\n" \
    "  5. turns on persistence mode, and leaves clocks and power at driver defaults\n" \
    "If a check before step 4 fails, it stops without loading the driver. Ctrl+C\n" \
    "during step 3 or 4 stops the run only once that step's checks are done. How the\n" \
    "run ended is recorded in /run/egpuctl/state.json, which 'egpuctl status' shows.\n" \
    "Every message also goes to the journal (journalctl -t egpuctl).\n" \
    "\n" \
    "--unlock sets Link Control 2 of the port and the GPU back to the PCIe defaults:\n" \
    "each at its own top speed, with autonomous speed changes allowed. It refuses\n" \
    "while a driver is at work on the GPU, because the unlocked link could change\n" \
    "speed, which resets the computer; in that case, reboot to unlock the link. It\n" \
    "doesn't retrain the link, which keeps its speed until it next trains. Ctrl+C no\n" \
    "longer stops it once the writes begin. The unlock is recorded in\n" \
    "/run/egpuctl/state.json, in place of the lock.\n" \
    "\n" \
    "--plan lock and --plan unlock do every check and show each register write\n" \
    "--lock or --unlock would make, with its old and new value, and the programs it\n" \
    "would run, but change nothing.\n" \
    "\n" \
    "  GEN\n" \
    "    1, 2, 3 or 4: the PCIe generation to lock the link at (4 is 16 GT/s); the\n" \
    "    link runs through USB4, but GEN is a PCIe generation, not a USB4 one\n" \
    "  --json\n" \
    "    print JSON lines instead of text (for egpuctl-tray)\n" \
    "  --gpu ADDRESS\n" \
    "    pick the GPU if there are several, such as 0000:03:00.0\n" \
    "  --force\n" \
    "    skip the check that the port above the GPU is a switch port"

#define TXT_HELP_CLOCK \
    "sudo egpuctl clock --lock CLOCKS [--json] [--gpu ADDRESS]\n" \
    "sudo egpuctl clock --unlock [--json] [--gpu ADDRESS]\n" \
    "sudo egpuctl clock --plan lock CLOCKS [--json] [--gpu ADDRESS]\n" \
    "sudo egpuctl clock --plan unlock [--json] [--gpu ADDRESS]\n" \
    "\n" \
    "--lock uses nvidia-smi to lock the GPU's graphics clock and memory clock at\n" \
    "values from the driver's own list of supported clocks. It locks both or neither:\n" \
    "if either can't be locked, it puts both back to the driver's defaults. --unlock\n" \
    "puts both back to the driver's defaults, the same as --lock none.\n" \
    "\n" \
    "Run either one after 'egpuctl link --lock' has locked the link and loaded the\n" \
    "driver. It stops if the driver isn't loaded, the GPU doesn't answer or the link\n" \
    "isn't locked: waking the GPU on a link that isn't locked could reset the\n" \
    "computer. Ctrl+C no longer stops it once it starts to set the clocks. What it\n" \
    "set is recorded in /run/egpuctl/clocks.json, which 'egpuctl status' shows.\n" \
    "\n" \
    "--plan lock and --plan unlock do every check, read the driver's list, and show\n" \
    "the nvidia-smi calls --lock or --unlock would make, but change nothing.\n" \
    "\n" \
    "  CLOCKS\n" \
    "    low: the lowest memory clock the driver lists, and the lowest graphics clock\n" \
    "    it lists for that memory clock\n" \
    "    none: the driver's defaults, the same as --unlock\n" \
    "  --json\n" \
    "    print JSON lines instead of text (for egpuctl-tray)\n" \
    "  --gpu ADDRESS\n" \
    "    pick the GPU if there are several, such as 0000:03:00.0"

#define TXT_HELP_STATUS \
    "sudo egpuctl status [--json] [--gpu ADDRESS]\n" \
    "\n" \
    "Shows the eGPU's state and changes nothing:\n" \
    "  - the last lock, from /run/egpuctl/state.json, and whether it still applies;\n" \
    "    the clocks the last 'egpuctl clock' set, from /run/egpuctl/clocks.json\n" \
    "  - a warning if supergfxd (ASUS GPU switching) is enabled or running\n" \
    "  - the driver autoload blocks: the boot blacklist, the block file in\n" \
    "    /etc/modprobe.d and whether modprobe obeys it (modprobe --show-depends),\n" \
    "    and whether the NVIDIA driver is loaded\n" \
    "  - the PCI path from the GPU to the computer, the link speed and width, and for\n" \
    "    the port above the GPU and the GPU itself: target speed, autonomous speed\n" \
    "    changes, ASPM and L1 substates\n" \
    "  - whether the GPU answers on the bus\n" \
    "  - with the driver loaded: link, P-state, clocks and power from nvidia-smi\n" \
    "\n" \
    "  --json\n" \
    "    print one JSON object instead of text\n" \
    "  --gpu ADDRESS\n" \
    "    pick the GPU if there are several, such as 0000:03:00.0"

#define TXT_HELP_SYSTEM \
    "sudo egpuctl system --prepare [--json]\n" \
    "sudo egpuctl system --restore [--json]\n" \
    "sudo egpuctl system --plan prepare [--json]\n" \
    "sudo egpuctl system --plan restore [--json]\n" \
    "\n" \
    "--prepare blocks automatic loading of the NVIDIA driver, so the eGPU stays\n" \
    "untouched until 'egpuctl link --lock' loads the driver on purpose. Reboot\n" \
    "afterwards. It sets up:\n" \
    "  - /etc/modprobe.d/egpuctl-block.conf, which makes every automatic attempt to\n" \
    "    load the driver fail (udev, and apps that load it through nvidia-modprobe)\n" \
    "  - /etc/modprobe.d/egpuctl-softdep.conf, needed because modprobe skips that\n" \
    "    block for a module with a softdep, and the NVIDIA driver 620 has one\n" \
    "  - kernel parameters in /etc/default/grub: a boot blacklist for the driver, and\n" \
    "    USB4 low-power states (CLx) off\n" \
    "Before it changes /etc/default/grub, it saves a copy as grub.egpuctl-backup next\n" \
    "to it. It rebuilds the GRUB menu only if the menu lacks the parameters, and it\n" \
    "leaves alone what is already in place.\n" \
    "\n" \
    "--restore removes those blocks again: both files in /etc/modprobe.d and the\n" \
    "kernel parameters, then it rebuilds the GRUB menu. Reboot afterwards. Without\n" \
    "the link lock, the NVIDIA driver loads at boot as before, and rendering on the\n" \
    "eGPU will reset the computer again. egpuctl itself stays installed:\n" \
    "'sudo pacman -R egpuctl' removes it.\n" \
    "\n" \
    "--plan prepare and --plan restore show what --prepare or --restore would\n" \
    "change, but change nothing.\n" \
    "\n" \
    "  --json\n" \
    "    print JSON lines instead of text"

#define TXT_HELP_HELP \
    "egpuctl help\n" \
    "egpuctl COMMAND help\n" \
    "\n" \
    "Shows the overview, or what COMMAND does. COMMAND is link, clock, status,\n" \
    "system, help or version. -h and --help do the same as help."

#define TXT_HELP_VERSION \
    "egpuctl version [--json]\n" \
    "\n" \
    "Shows the program version and the interface version. egpuctl-tray checks the\n" \
    "interface version and runs only an egpuctl that has the one it expects.\n" \
    "\n" \
    "  --json\n" \
    "    print one JSON object instead of text"

/** @} */

/**
 * @name Version
 * What egpuctl version shows.
 */
/** @{ */
/** `%s`: the program version, such as "1.0.0-dev"; `%d`: the interface version. */
#define TXT_VERSION "egpuctl %s (interface %d)"
/** @} */

/**
 * @name Output: the bullet
 * What starts a step's title and a closing text, on the terminal and in the journal (output.c).
 */
/** @{ */
/**
 * A bullet, U+2022, and a space: two columns, so that the messages under a title, indented by
 * two, line up with it. The one text that isn't plain ASCII.
 */
#define TXT_OUTPUT_BULLET "\u2022 "
/** @} */

/**
 * @name Environment
 * main.c empties the environment before anything else (S2). glibc's clearenv() never fails, but
 * should it, egpuctl stops.
 */
/** @{ */
#define TXT_ENVIRONMENT_NOT_CLEARED "Could not clear the environment, so egpuctl stops here."
/** @} */

/**
 * @name Arguments
 * What is wrong with a command line (S3): args.c finds it, and main.c reports it.
 */
/** @{ */
#define TXT_ARGS_GEN "GEN must be 1, 2, 3 or 4"
#define TXT_ARGS_CLOCKS "CLOCKS must be low or none"
#define TXT_ARGS_GPU "--gpu needs a full PCI address, such as 0000:03:00.0"
/** `%s`: the command as typed; `%s`: the argument, as args_show() shows it. */
#define TXT_ARGS_UNEXPECTED "egpuctl %s doesn't take '%s'"
/** `%s`: the option. */
#define TXT_ARGS_REPEATED "%s is given twice"
/** `%s`: the command; `%s`: the TXT_ARGS_NEEDS_ text for it. */
#define TXT_ARGS_NO_ACTION "egpuctl %s needs %s"
#define TXT_ARGS_NEEDS_LINK "--lock GEN, --unlock, --plan lock GEN or --plan unlock"
#define TXT_ARGS_NEEDS_CLOCK "--lock CLOCKS, --unlock, --plan lock CLOCKS or --plan unlock"
#define TXT_ARGS_NEEDS_SYSTEM "--prepare, --restore, --plan prepare or --plan restore"
/** `%s`: the command; `%s`: the action given first; `%s`: the one after it. */
#define TXT_ARGS_TWO_ACTIONS "egpuctl %s takes one action at a time, not both %s and %s"
/** `%s`: the TXT_ARGS_PLANS_ text for the command. */
#define TXT_ARGS_BAD_PLAN "--plan must be followed by %s"
#define TXT_ARGS_PLANS_LINK "lock or unlock"
#define TXT_ARGS_PLANS_CLOCK "lock or unlock"
#define TXT_ARGS_PLANS_SYSTEM "prepare or restore"
/** @} */

/**
 * @name Preflight checks
 * The checks before a command reads or changes the hardware (host.c).
 */
/** @{ */
#define TXT_PREFLIGHT_NOT_ROOT "Please run with sudo."
#define TXT_PREFLIGHT_LOCKDOWN "Kernel lockdown is on, usually because of Secure Boot, and it blocks PCI register writes."
/** @} */

/**
 * @name Run lock
 * One link --lock, link --unlock, clock --lock, clock --unlock, system --prepare or system
 * --restore at a time (runlock.c, H7).
 */
/** @{ */
#define TXT_RUNLOCK_BUSY "Another egpuctl link --lock, link --unlock, clock --lock, clock --unlock, system --prepare or system --restore is running. Try again once it has finished."
/** `%s`: the lock file. It follows a warning with the reason. */
#define TXT_RUNLOCK_FAILED "Could not take the run lock %s"
/** @} */

/**
 * @name Host: supergfxd
 * Three warnings, one per line, when supergfxd is enabled or running (host.c).
 */
/** @{ */
#define TXT_HOST_SUPERGFXD_1 "supergfxd (ASUS GPU switching) is enabled or running. It treats the eGPU as a built-in laptop GPU:"
#define TXT_HOST_SUPERGFXD_2 "it tries to load the driver, changes the eGPU's power management and starts nvidia-powerd."
#define TXT_HOST_SUPERGFXD_3 "Turn it off with:  sudo systemctl disable --now supergfxd"
/** @} */

/**
 * @name Host: whether the block works
 * Whether the block for apps works, as "modprobe --show-depends" tells it (host.c): modprobe can
 * skip the block file's line even where the file has it.
 */
/** @{ */
#define TXT_HOST_BLOCK_WORKS "The block works: modprobe would load none of nvidia, nvidia_modeset, nvidia_drm and nvidia_uvm (modprobe --show-depends)"
/** `%s`: the module asked for; `%s`: the NVIDIA module a load of it would load. */
#define TXT_HOST_BLOCK_SKIPPED "The block doesn't work: 'modprobe %s' would load %s, as modprobe --show-depends shows"
/**
 * After TXT_HOST_BLOCK_SKIPPED, where prepare would change the block file or the softdep file.
 * `%s`: the block file; `%s`: the softdep file.
 */
#define TXT_HOST_BLOCK_FIX "Running 'sudo egpuctl system --prepare', then rebooting, should fix it: prepare writes %s and %s, and without the second, modprobe skips the install line of a module with a softdep"
/**
 * After TXT_HOST_BLOCK_SKIPPED, where both files are as prepare writes them. `%s`: the module
 * asked for.
 */
#define TXT_HOST_BLOCK_FIX_OTHER "Both files that 'sudo egpuctl system --prepare' writes are in place, so the cause is something else: see what 'modprobe --show-depends %s' prints"
#define TXT_HOST_UNCHECKED_NO_MODPROBE "Could not check the block: modprobe isn't installed"
/** `%s`: the module asked for; `%d`: modprobe's exit code. */
#define TXT_HOST_UNCHECKED_EXIT "Could not check the block: 'modprobe --show-depends %s' exited with %d"
/**
 * A signal ended modprobe, or it ran past its limit or couldn't start; of the last two program.c
 * has said which. `%s`: the module asked for.
 */
#define TXT_HOST_UNCHECKED_ENDED "Could not check the block: 'modprobe --show-depends %s' didn't finish"
/** `%s`: the module asked for. */
#define TXT_HOST_UNCHECKED_CUT "Could not check the block: 'modprobe --show-depends %s' printed more than egpuctl reads"
/** `%s`: the module asked for; `%s`: the line, as args_show() shows it. */
#define TXT_HOST_UNCHECKED_LINE "Could not check the block: 'modprobe --show-depends %s' printed '%s', which egpuctl doesn't understand"
/** `%s`: the module asked for. */
#define TXT_HOST_UNCHECKED_NO_INSTALL "Could not check the block: 'modprobe --show-depends %s' printed no install line"
/** @} */

/**
 * @name Finding the eGPU
 * The GPU, and the PCI path from it up to the root port (egpu.c).
 */
/** @{ */
/** `%s`: the PCI path from the GPU up to the root port, as egpu_join() writes it. */
#define TXT_EGPU_PATH "Path from the GPU to the computer: %s"
#define TXT_EGPU_NO_GPU "No NVIDIA GPU on the PCI bus. Is the box on, plugged in and authorized? (boltctl list)"
/** `%s`: the GPUs found, with a space between; `%s`: TXT_EGPU_MORE_GPUS or "". */
#define TXT_EGPU_SEVERAL_GPUS "Several NVIDIA GPUs found (%s%s). Choose one: sudo egpuctl ... --gpu <address>"
/** Ends that list when more GPUs were found than it shows. */
#define TXT_EGPU_MORE_GPUS " ..."
/** `%s`: the address. */
#define TXT_EGPU_NOT_FOUND "GPU address '%s' not found"
/** `%s`: the GPU's address. */
#define TXT_EGPU_NO_PATH "Cannot resolve the sysfs path of %s"
/** `%s`: the GPU's address. */
#define TXT_EGPU_NO_PORT "Could not find the PCIe port above %s"
/** @} */

/**
 * @name PCI registers: link speeds
 * A link speed, as pcie_speed_text() names it (pcie.c).
 */
/** @{ */
#define TXT_PCIE_SPEED_GEN1 "2.5GT/s (Gen1)"
#define TXT_PCIE_SPEED_GEN2 "5GT/s (Gen2)"
#define TXT_PCIE_SPEED_GEN3 "8GT/s (Gen3)"
#define TXT_PCIE_SPEED_GEN4 "16GT/s (Gen4)"
#define TXT_PCIE_SPEED_GEN5 "32GT/s (Gen5)"
/** `%u`: a speed none of the above names. */
#define TXT_PCIE_SPEED_UNKNOWN "unknown (%u)"
/** @} */

/**
 * @name PCI registers: port types
 * A Device/Port Type, as pcie_type_text() names it (pcie.c).
 */
/** @{ */
#define TXT_PCIE_TYPE_ENDPOINT "endpoint"
#define TXT_PCIE_TYPE_LEGACY_ENDPOINT "legacy endpoint"
#define TXT_PCIE_TYPE_ROOT_PORT "root port"
#define TXT_PCIE_TYPE_UPSTREAM "switch upstream port"
#define TXT_PCIE_TYPE_DOWNSTREAM "switch downstream port"
/** `%u`: a type none of the above names. */
#define TXT_PCIE_TYPE_OTHER "port type %u"
/** @} */

/**
 * @name PCI registers: Link Status
 * The link's speed and width in Link Status, as pcie_link_text() shows them (pcie.c).
 */
/** @{ */
/** `%s`: the speed; `%u`: the width. */
#define TXT_PCIE_LINK "%s x%u"
#define TXT_PCIE_LINK_UNREADABLE "unreadable"
/** @} */

/**
 * @name PCI registers: Link Control 2
 * The target speed and autonomous speed changes, as pcie_lnkctl2_text() shows them (pcie.c).
 */
/** @{ */
/** `%s`: the target speed; `%s`: TXT_PCIE_AUTONOMOUS_ON or TXT_PCIE_AUTONOMOUS_OFF. */
#define TXT_PCIE_LNKCTL2 "target %s, autonomous speed changes %s"
#define TXT_PCIE_AUTONOMOUS_ON "on"
#define TXT_PCIE_AUTONOMOUS_OFF "OFF"
#define TXT_PCIE_LNKCTL2_UNREADABLE "LnkCtl2 unreadable"
/** @} */

/**
 * @name PCI registers: ASPM
 * ASPM Control in Link Control, as pcie_aspm_text() shows it (pcie.c).
 */
/** @{ */
#define TXT_PCIE_ASPM_OFF "ASPM off"
#define TXT_PCIE_ASPM_L0S "ASPM L0s"
#define TXT_PCIE_ASPM_L1 "ASPM L1"
#define TXT_PCIE_ASPM_L0S_L1 "ASPM L0s+L1"
#define TXT_PCIE_ASPM_UNREADABLE "ASPM ?"
/** @} */

/**
 * @name PCI registers: L1 substates
 * The enable bits of L1 PM Substates Control 1, as pcie_l1ss_text() shows them (pcie.c).
 */
/** @{ */
#define TXT_PCIE_L1SS_OFF "L1 substates off"
/** `%x`: the bits that are on. */
#define TXT_PCIE_L1SS_ON "L1 substates ON (0x%x)"
#define TXT_PCIE_L1SS_NONE "no L1 substates"
/** @} */

/**
 * @name PCI registers: libpci
 * libpci stopped with an error, a failure with the result code pci-error (pcie.c).
 */
/** @{ */
/** `%s`: libpci's own message, or TXT_PCIE_OUT_OF_MEMORY when libpci couldn't even start. */
#define TXT_PCIE_LIBPCI_FAILED "libpci failed: %s"
#define TXT_PCIE_OUT_OF_MEMORY "out of memory"
/** @} */

/**
 * @name The eGPU's link
 * The link, and the registers of the port above the GPU and of the GPU (link.c).
 */
/** @{ */
/**
 * `%s`: the link's speed and width, as TXT_PCIE_LINK; `%s`: the GPU's highest speed; `%s`: the
 * port's.
 */
#define TXT_LINK_NOW "GPU link now: %s   (GPU max %s, port max %s)"
/**
 * `%s`: the device; then in pcie.c's words, `%s`: its Link Control 2; `%s`: ASPM; `%s`: L1
 * substates.
 */
#define TXT_LINK_DEVICE "%s: %s; %s; %s"
/** @} */

/**
 * @name Lock record
 * What the last link --lock or link --unlock in this boot did, and whether its lock still applies
 * (record.c). status shows it first.
 */
/** @{ */
/** `%s`: the run's last message; `%lld`: when it ran, in seconds after boot. */
#define TXT_RECORD_DONE "In this boot: %s (%lld s after boot)"
/**
 * Only link --lock records a failure. `%lld`: when it ran, in seconds after boot; `%s`: its
 * failure message.
 */
#define TXT_RECORD_FAILED "In this boot, the last 'egpuctl link --lock' FAILED (%lld s after boot): %s"
#define TXT_RECORD_NONE "In this boot: no lock recorded ('sudo egpuctl link --lock 4' locks the link and loads the driver)"
/** `%s`: the record's file. */
#define TXT_RECORD_UNREADABLE "The lock record %s can't be read"
#define TXT_RECORD_APPLIES "The lock still applies: the GPU is the same, and Link Control 2 still holds the lock"
#define TXT_RECORD_GPU_CHANGED "The lock is lost: the GPU has gone away or come back since then. Don't use the eGPU; reboot."
/** `%s`: the device; `%s`: what its Link Control 2 holds now, in pcie.c's words. */
#define TXT_RECORD_LNKCTL2_CHANGED "The lock is lost: Link Control 2 of %s no longer holds it (%s). Don't use the eGPU; reboot."
/**
 * A warning, as the run's own result stands. `%s`: the record's file; `%s`: why, in the C
 * library's words.
 */
#define TXT_RECORD_WRITE_FAILED "Could not write the lock record %s: %s"
/** @} */

/**
 * @name Clock record
 * What the last clock --lock or --unlock in this boot set (record.c). status shows it after the
 * lock record, and nothing where there is none; the record of a clock command that succeeded
 * shows as TXT_RECORD_DONE, with that command's text.
 */
/** @{ */
/** `%lld`: when it ran, in seconds after boot; `%s`: its failure message. */
#define TXT_CLOCK_RECORD_FAILED "In this boot, the last clock command FAILED (%lld s after boot): %s"
/** `%s`: the record's file. */
#define TXT_CLOCK_RECORD_UNREADABLE "The clock record %s can't be read"
#define TXT_CLOCK_RECORD_GPU_CHANGED "Those clocks no longer apply: the GPU has gone away or come back since then"
/**
 * A warning, as the clock command's own result stands. `%s`: the record's file; `%s`: why, in
 * the C library's words.
 */
#define TXT_CLOCK_RECORD_WRITE_FAILED "Could not write the clock record %s: %s"
/** @} */

/**
 * @name Status
 * What status shows, in the order it shows it (status.c).
 */
/** @{ */
#define TXT_STATUS_STEP_LOCK "Link lock"
#define TXT_STATUS_STEP_BLOCKS "Driver autoload blocks"
#define TXT_STATUS_STEP_LINK "eGPU link state"
#define TXT_STATUS_BLACKLIST_ACTIVE "Boot blacklist: active in this boot"
#define TXT_STATUS_BLACKLIST_INACTIVE "Boot blacklist: not active in this boot"
/** `%s`: the block file. */
#define TXT_STATUS_BLOCK_IN_PLACE "Block for apps / nvidia-modprobe: in place (%s)"
#define TXT_STATUS_BLOCK_MISSING "Block for apps / nvidia-modprobe: not in place"
#define TXT_STATUS_DRIVER_LOADED "NVIDIA driver: loaded"
#define TXT_STATUS_DRIVER_NOT_LOADED "NVIDIA driver: not loaded"
#define TXT_STATUS_ANSWERS "GPU answers on the bus"
#define TXT_STATUS_NOT_ANSWERING "GPU does NOT answer on the bus"
/**
 * A warning instead of nvidia-smi's numbers. `%s`: TXT_STATUS_SMI_NOT_ANSWERING or
 * TXT_STATUS_SMI_NOT_LOCKED.
 */
#define TXT_STATUS_SMI_SKIPPED "nvidia-smi not run: %s"
#define TXT_STATUS_SMI_NOT_ANSWERING "the GPU doesn't answer"
#define TXT_STATUS_SMI_NOT_LOCKED "the link isn't locked, so waking the GPU could reset the computer"
/** The text of the result line. `%s`: the GPU. */
#define TXT_STATUS_DONE "Status of the eGPU at %s"
/** @} */

/**
 * @name Files in /etc and /boot
 * Reading, writing and removing the files of system --prepare and --restore (files.c). Before a
 * failure, a warning gives its reason.
 */
/** @{ */
/** `%s`: the file; `%s`: the reason, in the C library's words. */
#define TXT_FILES_ERROR "%s: %s"
/** `%s`: the file. */
#define TXT_FILES_READ_FAILED "Could not read %s"
/** `%s`: the file; `%zu`: the longest file egpuctl reads whole, in KiB. */
#define TXT_FILES_TOO_LONG "Could not read %s: it is longer than %zu KiB"
/** `%s`: the file. */
#define TXT_FILES_WRITE_FAILED "Could not write %s"
/** `%s`: the file. */
#define TXT_FILES_REMOVE_FAILED "Could not remove %s"
/** @} */

/**
 * @name GRUB
 * The GRUB file and menu, as system --prepare and --restore change them (grub.c).
 */
/** @{ */
/** `%s`: the GRUB file, /etc/default/grub. */
#define TXT_GRUB_FILE_MISSING "%s not found"
/** `%s`: the GRUB file. */
#define TXT_GRUB_NO_CMDLINE "No GRUB_CMDLINE_LINUX_DEFAULT line in %s"
/** `%s`: the GRUB file. */
#define TXT_GRUB_EDIT_FAILED "Editing %s failed"
#define TXT_GRUB_MENU_UP_TO_DATE "GRUB menu already up to date"
/**
 * `%s`: the program, update-grub or grub-mkconfig. Its lines come only once it has finished, so
 * this text first says what takes the time.
 */
#define TXT_GRUB_UPDATING "Updating the GRUB menu with %s"
/** `%s`: the program. */
#define TXT_GRUB_WOULD_UPDATE "Would update the GRUB menu with %s"
#define TXT_GRUB_NO_TOOL "Neither update-grub nor grub-mkconfig found"
#define TXT_GRUB_UPDATE_FAILED "Updating GRUB failed"
/**
 * A plan's edit of the GRUB file: each line it would change. `%zu`: the line's number in the GRUB
 * file; `%s`: the line as it would read.
 */
#define TXT_GRUB_LINE_WOULD_READ "Line %zu would read: %s"
/** @} */

/**
 * @name Plans
 * The plans of every command (--plan): every step's title ends in TXT_PLAN_STEP, and the
 * result is TXT_PLAN_DONE, on the terminal after the bullet.
 */
/** @{ */
#define TXT_PLAN_STEP " (plan)"
#define TXT_PLAN_DONE "Plan: nothing was changed."
#define TXT_PLAN_CLOSING TXT_OUTPUT_BULLET TXT_PLAN_DONE
/** @} */

/**
 * @name system --prepare
 * What prepare says (blocks.c). The plan, --plan prepare, says "Would ..." where prepare changes
 * something.
 */
/** @{ */
#define TXT_PREPARE_STEP "Blocking automatic loading of the NVIDIA driver"
#define TXT_PREPARE_STEP_PLAN TXT_PREPARE_STEP TXT_PLAN_STEP
/** `%s`: TXT_PREPARE_BLOCK or TXT_PREPARE_SOFTDEP; `%s`: its file. */
#define TXT_PREPARE_IN_PLACE "%s: already in place (%s)"
#define TXT_PREPARE_BLOCK "Block for apps / nvidia-modprobe"
/** The softdep file: without it, modprobe skips the block above for a module with a softdep. */
#define TXT_PREPARE_SOFTDEP "Block for modules with a softdep"
/** `%s`: the block file, or the softdep file. */
#define TXT_PREPARE_BLOCK_CREATED "Created %s"
/** `%s`: the block file, or the softdep file. */
#define TXT_PREPARE_BLOCK_WOULD_CREATE "Would create %s"
/** `%s`: the block file, or the softdep file, which held another text. */
#define TXT_PREPARE_BLOCK_REPLACED "Replaced %s"
/** `%s`: the block file, or the softdep file, which holds another text. */
#define TXT_PREPARE_BLOCK_WOULD_REPLACE "Would replace %s"
/** `%s`: the GRUB file. */
#define TXT_PREPARE_PARAMS_IN_PLACE "Boot parameters: already in %s"
/** `%s`: the kernel parameters. */
#define TXT_PREPARE_PARAMS_ADDED "Added to the kernel command line: %s"
/** `%s`: the kernel parameters. */
#define TXT_PREPARE_PARAMS_WOULD_ADD "Would add to the kernel command line: %s"
/** `%s`: the backup. */
#define TXT_PREPARE_BACKUP_MADE "Backup of the old file: %s"
/** `%s`: the backup. */
#define TXT_PREPARE_BACKUP_WOULD "Would back up the old file as %s"
/** `%s`: the GRUB file. */
#define TXT_PREPARE_BACKUP_FAILED "Could not back up %s"
/** The result line's text. */
#define TXT_PREPARE_DONE "Done. Reboot now."
/** The closing text on the terminal. */
#define TXT_PREPARE_CLOSING \
    TXT_OUTPUT_BULLET TXT_PREPARE_DONE " After the reboot the eGPU stays unused until you run:\n" \
    "    sudo egpuctl link --lock 4"
/** @} */

/**
 * @name system --restore
 * What restore says (blocks.c). The plan, --plan restore, says "Would ..." where restore changes
 * something.
 */
/** @{ */
#define TXT_RESTORE_STEP_BLOCKS "Removing the driver-autoload blocks"
#define TXT_RESTORE_STEP_BLOCKS_PLAN TXT_RESTORE_STEP_BLOCKS TXT_PLAN_STEP
/** `%s`: the file. */
#define TXT_RESTORE_REMOVED "Removed %s"
/** `%s`: the file. */
#define TXT_RESTORE_WOULD_REMOVE "Would remove %s"
/** No block file, or no softdep file; `%s`: that file. */
#define TXT_RESTORE_BLOCK_ABSENT "%s is not there; nothing to remove"
/** `%s`: the kernel parameters. */
#define TXT_RESTORE_PARAMS_REMOVED "Removed from the kernel command line: %s"
/** `%s`: the kernel parameters. */
#define TXT_RESTORE_PARAMS_WOULD_REMOVE "Would remove from the kernel command line: %s"
/** `%s`: the GRUB file. */
#define TXT_RESTORE_PARAMS_ABSENT "The boot parameters are not in %s; nothing to remove"
/** The result line's text. */
#define TXT_RESTORE_DONE "Done. Reboot to return to the normal setup."
/** The closing text on the terminal. */
#define TXT_RESTORE_CLOSING \
    TXT_OUTPUT_BULLET TXT_RESTORE_DONE " Note: without the link lock, the NVIDIA\n" \
    "  driver loads at boot as before, and rendering on the eGPU will reset the computer again."
/** @} */

/**
 * @name link --lock: steps
 * The titles of link --lock: its checks, then five steps (lock.c).
 */
/** @{ */
#define TXT_LOCK_STEP_CHECKS "Checks"
#define TXT_LOCK_STEP_BEFORE "Before"
#define TXT_LOCK_STEP_AWAKE "Keeping the eGPU path awake (no runtime suspend)"
#define TXT_LOCK_STEP_ASPM "Turning off ASPM and L1 substates on the eGPU links"
/** `%s`: the speed to lock at, such as "16GT/s (Gen4)". */
#define TXT_LOCK_STEP_LOCK "Locking the GPU link to %s"
#define TXT_LOCK_STEP_DRIVER "Loading the NVIDIA driver with runtime D3 off"
/** `%s`: CLOCKS. */
#define TXT_LOCK_STEP_CLOCKS "Clocks: %s"
/** @} */

/**
 * @name link --lock: the driver loaded already
 * Why the driver could load: one failure for each block that is missing, then two for when both are
 * in place. In each, `%s` is TXT_LOCK_LOADED_AT, or "" if the kernel log doesn't say when the
 * driver loaded.
 */
/** @{ */
#define TXT_LOCK_LOADED_NO_BLOCK \
    "The NVIDIA driver is already loaded%s.\n" \
    "  The boot blacklist only stops automatic loading. Apps that use the NVIDIA libraries load\n" \
    "  the driver through NVIDIA's helper, nvidia-modprobe, which ignores the blacklist.\n" \
    "  Fix: run 'sudo egpuctl system --prepare', which blocks that too, then reboot."
#define TXT_LOCK_LOADED_NO_BLACKLIST \
    "The NVIDIA driver is already loaded%s.\n" \
    "  The boot parameters are not active in this boot (they are missing from /proc/cmdline).\n" \
    "  Check that 'update-grub' finished without errors ('sudo egpuctl system --prepare' runs it again),\n" \
    "  then reboot."
#define TXT_LOCK_LOADED \
    "The NVIDIA driver is already loaded%s, so the link can't be changed safely.\n" \
    "  If you have already set up the eGPU in this boot, there is nothing to do: 'sudo egpuctl status'\n" \
    "  shows the state. Otherwise, report this with the output of:\n" \
    "    journalctl -b -o short-monotonic | grep -m8 -iE 'nvidia|NVRM|egpuctl'"
/**
 * Both blocks in place, but modprobe gets past the one for apps, which the warnings before it
 * say.
 */
#define TXT_LOCK_LOADED_SKIPPED \
    "The NVIDIA driver is already loaded%s, so the link can't be changed safely.\n" \
    "  Both blocks are in place, but modprobe gets past the block for apps (see above), so\n" \
    "  the driver may have loaded on its own. Fix the block as said above, then reboot."
/** `%lld`: when the driver loaded, in seconds after boot. */
#define TXT_LOCK_LOADED_AT " (it was loaded %lld s after boot)"
/** @} */

/**
 * @name link --lock: checks
 * The checks before the steps (lock.c).
 */
/** @{ */
/** `%s`: the driver, as the GPU's driver link names it. */
#define TXT_LOCK_GPU_BOUND "The GPU is already bound to the '%s' driver. Run 'sudo egpuctl system --prepare', reboot, then try again."
/** `%s`: the port above the GPU. */
#define TXT_LOCK_PORT_UNREADABLE "Cannot read the PCIe capability of %s"
/** `%s`: the port; `%s`: its Device/Port Type, as pcie_type_text() names it. */
#define TXT_LOCK_NOT_SWITCH_PORT "%s, the port above the GPU, is not an eGPU switch port (its type: %s). Stopping."
#define TXT_LOCK_CLX_ON "USB4 low-power states (CLx) are still enabled; run 'sudo egpuctl system --prepare' and reboot to turn them off"
#define TXT_LOCK_NOT_BLOCKED "Driver autoload is not fully blocked; run 'sudo egpuctl system --prepare' and reboot"
/** `%s`: the GPU; `%s`: its functions, with a space between. */
#define TXT_LOCK_GPU "GPU %s (functions: %s)"
/** `%u`: GEN. */
#define TXT_LOCK_GEN_TOO_HIGH "Gen%u is above what this link supports"
/** @} */

/**
 * @name link --lock: the target changed (H1)
 * Before each step that writes, and before the retrain, the target is checked again, and egpuctl
 * stops with the code gpu-changed. `%s`: the GPU; for TXT_LOCK_PORT_MOVED, `%s`: the port, then the
 * GPU.
 */
/** @{ */
/** Ends each of the texts after it. */
#define TXT_LOCK_CHANGED_END " Nothing more was written, and the driver was NOT loaded. Run the command again once the box has settled."
#define TXT_LOCK_GPU_GONE "The GPU %s has gone away or come back since the checks." TXT_LOCK_CHANGED_END
#define TXT_LOCK_GPU_SILENT "The GPU %s no longer answers as an NVIDIA GPU." TXT_LOCK_CHANGED_END
#define TXT_LOCK_PORT_MOVED "%s is no longer the port above the GPU %s." TXT_LOCK_CHANGED_END
/** @} */

/**
 * @name link --lock: step 1
 * A device on the path that can't be kept awake, or isn't in D0 once it is (lock.c).
 */
/** @{ */
/** `%s`: the device. */
#define TXT_LOCK_AWAKE_FAILED "Could not disable runtime suspend on %s"
/** `%s`: the device; `%s`: its power state. */
#define TXT_LOCK_NOT_D0 "%s is in power state %s (expected D0)"
/** @} */

/**
 * @name link --lock: step 2
 * Each link once ASPM and L1 substates are off (lock.c).
 */
/** @{ */
/**
 * `%s`: the port; `%s`: the device below it; then in pcie.c's words, `%s`: the port's ASPM; `%s`:
 * the device's; `%s`: the device's L1 substates.
 */
#define TXT_LOCK_LINK "link %s -> %s: port %s, device %s, %s"
/** @} */

/**
 * @name link --lock: step 3
 * The lock, the retrain and the checks after it (lock.c). The lock's writes stop the run when
 * they fail.
 */
/** @{ */
/** `%s`: the device. */
#define TXT_LOCK_LNKCTL2_FAILED "Could not write Link Control 2 on %s"
/** `%s`: the device. */
#define TXT_LOCK_RETRAIN_FAILED "Could not trigger link retraining on %s"
#define TXT_LOCK_STILL_TRAINING "The link was still training before the retrain"
#define TXT_LOCK_TRAINING_TIMEOUT "The link did not report the end of training within 4 s"
#define TXT_LOCK_GPU_LOST "The GPU did not come back after retraining. The driver was NOT loaded. Reboot with the box connected before trying again."
/** `%s`: the speed the link is at now. */
#define TXT_LOCK_NOT_TAKEN "The link is at %s, so the lock did not take effect. The driver was NOT loaded."
/** `%s`: the speed the link is at now; `%s`: the speed GEN asks for. */
#define TXT_LOCK_BELOW_GEN "The link trained at %s, below the requested %s"
/** @} */

/**
 * @name link --lock: Ctrl+C held (R3)
 * Ctrl+C or a termination signal arrived during the lock, or while the driver loaded, and was held
 * until that step was checked; then egpuctl stops with the code interrupted. `%s`: the signal,
 * such as "SIGINT".
 */
/** @{ */
#define TXT_LOCK_INTERRUPTED "Stopped by %s, which was held until the lock was done: the link is locked, but the driver was NOT loaded."
#define TXT_LOCK_INTERRUPTED_LOADED "Stopped by %s, which was held until the driver was checked: the link is locked and the driver is loaded, but persistence mode was not turned on."
/** @} */

/**
 * @name link --lock: step 4
 * Loading the driver, and the checks after it (lock.c). A module that didn't load gives what
 * modprobe printed as a warning first, if anything.
 */
/** @{ */
#define TXT_LOCK_LOAD_FAILED "Loading the nvidia module failed (see: sudo dmesg | tail -n 40)"
/** `%s`: the module. */
#define TXT_LOCK_MODULE_FAILED "Loading %s failed"
/** `%s`: the device. */
#define TXT_LOCK_LNKCTL2_UNREADABLE "Cannot read Link Control 2 of %s"
/** `%s`: the device. */
#define TXT_LOCK_LNKCTL2_CHANGED "The driver changed Link Control 2 on %s; restoring the lock"
/** `%s`: the device. */
#define TXT_LOCK_ASPM_BACK "ASPM was re-enabled on %s; turning it off again"
#define TXT_LOCK_GPU_LOST_AFTER_LOAD "The GPU stopped answering after the driver loaded. Don't start anything on it; reboot."
/** `%s`: the speed the link is at now. */
#define TXT_LOCK_ABOVE_LOCK "The link is now at %s, above the lock. Don't use the eGPU; reboot and report this."
/** @} */

/**
 * @name link --lock: the target changed after the load (H1)
 * Once the driver is loaded, before step 4's writes: the lock is lost then, so these say to
 * reboot, with the code gpu-lost-after-load, and a GPU that doesn't answer gets
 * TXT_LOCK_GPU_LOST_AFTER_LOAD. `%s`: the GPU; for TXT_LOCK_PORT_CHANGED_LOADED, `%s`: the port,
 * then the GPU.
 */
/** @{ */
/** Ends each of the texts after it. */
#define TXT_LOCK_LOST_END " The driver is loaded, so the lock is lost: nothing more is written. Don't use the eGPU; reboot."
#define TXT_LOCK_GPU_GONE_LOADED "The GPU %s has gone away or come back since the lock." TXT_LOCK_LOST_END
#define TXT_LOCK_PORT_CHANGED_LOADED "%s, the port above the GPU %s, has changed since the lock." TXT_LOCK_LOST_END
/** @} */

/**
 * @name link --lock: step 5
 * Persistence mode on, and the clocks and the power left at the driver's defaults (lock.c).
 */
/** @{ */
#define TXT_LOCK_SMI_MISSING "nvidia-smi not found; clocks untouched"
#define TXT_LOCK_PERSISTENCE_FAILED "Could not enable persistence mode"
#define TXT_LOCK_DEFAULT_CLOCKS "Clocks and power left at driver defaults"
/** @} */

/**
 * @name link --lock: the end
 * The last message of a run that succeeded, and the closing text (lock.c).
 */
/** @{ */
/**
 * The run's last message, and the text of its result line and of the lock record. `%u`: GEN;
 * `%s`: CLOCKS, "none".
 */
#define TXT_LOCK_DONE "Setup finished: Gen%u lock, clocks=%s"
/**
 * The closing text, when stdout is a terminal: how to use the eGPU, and where to look should the
 * computer reset. `%s`: the speed of the lock.
 */
#define TXT_LOCK_READY \
    TXT_OUTPUT_BULLET "Ready. The eGPU link is locked at %s and the NVIDIA driver is loaded.\n" \
    "  Start games with prime-run (Steam launch options: prime-run %%command%%).\n" \
    "  If the computer ever resets, run these once it has booted again:\n" \
    "    sudo journalctl -b -1 -t egpuctl   (how far egpuctl got)\n" \
    "    sudo journalctl -b 0 -g \"reset reason\"   (why the computer reset)"
/** @} */

/**
 * @name link: registers that can't be written (H3)
 * A register that can't be read isn't written (H3), and a warning says why before the run goes on
 * or stops. A write that fails, which libpci reports, gets the same warning (lock.c).
 */
/** @{ */
/**
 * `%s`: the device; `%s`: the write, in setpci's notation; `%s`: TXT_LOCK_NOT_ANSWERING,
 * TXT_LOCK_NO_REGISTER or TXT_LOCK_WRITE_REFUSED.
 */
#define TXT_LOCK_CANNOT_WRITE "Cannot write %s %s: %s"
#define TXT_LOCK_NOT_ANSWERING "it doesn't answer"
#define TXT_LOCK_NO_REGISTER "it doesn't have that register"
#define TXT_LOCK_WRITE_REFUSED "the write failed"
/** @} */

/**
 * @name link --lock: the plan
 * What --plan lock shows: each write the run would make, and what it would check after them,
 * which a plan can't (lock.c).
 */
/** @{ */
/**
 * A write. `%s`: the device; `%s`: the write, in setpci's notation, such as
 * "CAP_EXP+30.w=0024:002f", or the file and what goes into it, "power/control=on"; `%s`: what is
 * there now; `%s`: what the write leaves there; `%s`: TXT_LOCK_NO_CHANGE or "".
 */
#define TXT_LOCK_WOULD_WRITE "Would write %s %s: %s -> %s%s"
#define TXT_LOCK_NO_CHANGE " (no change)"
/** Stands in for what a file holds when it can't be read. */
#define TXT_LOCK_UNREADABLE "unreadable"
/** `%s`: the speed to lock at. */
#define TXT_LOCK_WOULD_CHECK_LOCK "Would then wait for the link to train, and check that the GPU answers and that the link is at %s or below"
#define TXT_LOCK_WOULD_CHECK_DRIVER "Would then keep the path awake, restore the lock and turn ASPM off again where the driver changed them, and check that the GPU still answers"
/** What step 5 would do with the clocks. */
#define TXT_LOCK_WOULD_KEEP_CLOCKS "Would leave clocks and power at driver defaults"
/** `%s`: the lock record's file. */
#define TXT_LOCK_WOULD_RECORD "Would record how the run ended in %s"
/** @} */

/**
 * @name link --unlock
 * Link Control 2 of the port and the GPU back at the PCIe defaults, while no driver is at work on
 * the GPU (lock.c). Its checks and the link before are the lock's; its plan, --plan unlock, shows
 * the writes in TXT_LOCK_WOULD_WRITE's words.
 */
/** @{ */
#define TXT_UNLOCK_STEP "Unlocking the GPU link"
/**
 * A check: with a driver at work on the GPU, the link could change speed once unlocked, which
 * resets the computer.
 */
#define TXT_UNLOCK_DRIVER_LOADED "The NVIDIA driver is loaded, so the link stays locked: once unlocked, it could change speed, which resets the computer. Reboot to unlock it."
/** The same check. `%s`: the driver, as the GPU's driver link names it. */
#define TXT_UNLOCK_GPU_BOUND "The GPU is bound to the '%s' driver, so the link stays locked: once unlocked, it could change speed, which resets the computer. Reboot to unlock it."
/** A check. `%s`: the device. */
#define TXT_UNLOCK_NO_MAX "Cannot read the Max Link Speed of %s, so its default target is unknown; nothing was changed."
/**
 * The writes are both or neither, and the first failed. `%s`: the device that couldn't be
 * written.
 */
#define TXT_UNLOCK_FAILED "Could not unlock the link: Link Control 2 of %s couldn't be written; nothing was changed."
/**
 * The GPU's write failed after the port's: a warning, then a failure. `%s`: the GPU; `%s`: the
 * port.
 */
#define TXT_UNLOCK_GPU_FAILED "Could not write Link Control 2 on %s; putting %s back as it was"
/** `%s`: the GPU; `%s`: the port. */
#define TXT_UNLOCK_UNDONE "Could not unlock the link: Link Control 2 of %s couldn't be written, so %s was put back as it was, and the link hasn't changed."
/** `%s`: the port; `%s`: the GPU; `%s`: the port. */
#define TXT_UNLOCK_NOT_UNDONE "Could not unlock the link, nor put %s back as it was: Link Control 2 of %s couldn't be written, so only %s is unlocked. 'sudo egpuctl link --lock 4' locks both ends again; a reboot unlocks both."
/**
 * R3: Ctrl+C or a termination signal came during the unlock, and was held until both ends were
 * written; a warning before the last message. `%s`: the signal, such as "SIGINT".
 */
#define TXT_UNLOCK_HELD "%s came while egpuctl was unlocking the link; it was held until both ends were back at the defaults"
/** Nothing retrains the link. `%s`: the speed it is at; `%s`: the highest both ends can do. */
#define TXT_UNLOCK_SPEED_STAYS "The link stays at %s until it trains again, at a reboot or a replug; both ends can do %s"
/**
 * The last message, and the text of the result line and of the lock record. `%s`: the port;
 * `%s`: the GPU.
 */
#define TXT_UNLOCK_DONE "Link unlocked: Link Control 2 back at the defaults on %s and %s"
/** The plan's last line before its result. `%s`: the lock record's file. */
#define TXT_UNLOCK_WOULD_RECORD "Would record the unlock in %s"
/** @} */

/**
 * @name clock: steps and checks
 * clock --lock and clock --unlock set the GPU's clocks through nvidia-smi, from the driver's own
 * list; their plans, --plan lock and --plan unlock, show the nvidia-smi calls they would make
 * (clock.c). The checks let nvidia-smi run only where status would run it.
 */
/** @{ */
#define TXT_CLOCK_STEP_CHECKS "Checks"
/** `%s`: CLOCKS, "low" or "none". */
#define TXT_CLOCK_STEP "Clocks: %s"
#define TXT_CLOCK_NO_DRIVER "The NVIDIA driver isn't loaded, so there are no clocks to set: 'sudo egpuctl link --lock 4' locks the link and loads the driver."
#define TXT_CLOCK_NO_SMI "nvidia-smi not found; clocks untouched"
/** `%s`: the GPU. */
#define TXT_CLOCK_NOT_ANSWERING "The GPU %s doesn't answer on the bus; clocks untouched."
/** `%s`: the GPU. */
#define TXT_CLOCK_NOT_LOCKED "The link of the GPU %s isn't locked, so waking the GPU could reset the computer; clocks untouched."
/** `%s`: the GPU. */
#define TXT_CLOCK_GPU "GPU %s: the driver is loaded, and the link is locked"
/** @} */

/**
 * @name clock: the driver's list
 * The clocks the driver supports, read for low (clock.c). Where nvidia-smi fails, its own lines
 * come first.
 */
/** @{ */
#define TXT_CLOCK_LIST_FAILED "Could not read the clocks the driver supports (nvidia-smi --query-supported-clocks); clocks untouched"
#define TXT_CLOCK_LIST_CUT "The list of the clocks the driver supports is longer than egpuctl reads; clocks untouched"
#define TXT_CLOCK_LIST_EMPTY "The driver's list of supported clocks is empty; clocks untouched"
/** `%s`: the line, as args_show() shows it. */
#define TXT_CLOCK_LIST_BAD_LINE "The list of the clocks the driver supports has a line egpuctl can't read, '%s'; clocks untouched"
/** `%u`: the lowest memory clock; `%u`: the lowest graphics clock listed with it, both in MHz. */
#define TXT_CLOCK_LOWEST "The lowest clocks the driver lists: memory %u MHz, and graphics %u MHz with it"
/** @} */

/**
 * @name clock: the changes
 * First the memory clock, then the graphics clock (clock.c). nvidia-smi's own lines come first,
 * whether it succeeds or fails.
 */
/** @{ */
/** `%u`: the clock in MHz. */
#define TXT_CLOCK_MEMORY_LOCKED "Memory clock locked at %u MHz"
/** `%u`: the clock in MHz. */
#define TXT_CLOCK_GRAPHICS_LOCKED "Graphics clock locked at %u MHz"
/**
 * low locks both clocks or neither: one that can't be locked is a warning, then both go back to
 * the driver's defaults, then the failure says whether they got there. `%u`: the clock in MHz.
 */
#define TXT_CLOCK_MEMORY_FAILED "Could not lock the memory clock at %u MHz; putting both clocks back to the driver's defaults"
/** `%u`: the clock in MHz. */
#define TXT_CLOCK_GRAPHICS_FAILED "Could not lock the graphics clock at %u MHz; putting both clocks back to the driver's defaults"
/** `%u`: the memory clock; `%u`: the graphics clock, in MHz. */
#define TXT_CLOCK_LOCK_UNDONE "Could not lock the clocks low (memory %u MHz, graphics %u MHz); both are back at the driver's defaults"
/** `%u`: the memory clock; `%u`: the graphics clock, in MHz. */
#define TXT_CLOCK_LOCK_NOT_UNDONE "Could not lock the clocks low (memory %u MHz, graphics %u MHz), nor put both back to the driver's defaults: 'sudo egpuctl clock --unlock' tries again"
/** The plan's line after the calls of low. */
#define TXT_CLOCK_WOULD_UNDO "Would put both clocks back to the driver's defaults (-rmc, -rgc) if either can't be locked"
#define TXT_CLOCK_MEMORY_RESET "Memory clock back at the driver's defaults"
#define TXT_CLOCK_GRAPHICS_RESET "Graphics clock back at the driver's defaults"
/** A warning; --unlock tries both clocks, then fails with TXT_CLOCK_RESET_FAILED. */
#define TXT_CLOCK_MEMORY_RESET_FAILED "Could not put the memory clock back to the driver's defaults"
/** A warning, as TXT_CLOCK_MEMORY_RESET_FAILED. */
#define TXT_CLOCK_GRAPHICS_RESET_FAILED "Could not put the graphics clock back to the driver's defaults"
#define TXT_CLOCK_RESET_FAILED "Could not put both clocks back to the driver's defaults"
/** @} */

/**
 * @name clock: the end
 * The last message of a clock command that succeeded, and the warning before it (clock.c).
 */
/** @{ */
/**
 * R3: Ctrl+C or a termination signal came while the clocks changed, and was held until both had;
 * a warning before the last message of a command that succeeded. `%s`: the signal, such as
 * "SIGINT".
 */
#define TXT_CLOCK_HELD_LOW "%s came while egpuctl was setting the clocks; it was held until both were locked"
/** As TXT_CLOCK_HELD_LOW, for none and --unlock. */
#define TXT_CLOCK_HELD_NONE "%s came while egpuctl was setting the clocks; it was held until both were back at the driver's defaults"
/**
 * The last message, and the text of the result line and of the clock record. `%u`: the memory
 * clock; `%u`: the graphics clock, in MHz.
 */
#define TXT_CLOCK_DONE_LOW "Clocks locked low: memory %u MHz, graphics %u MHz"
#define TXT_CLOCK_DONE_NONE "Clocks back at the driver's defaults"
/** The plan's last line before its result. `%s`: the clock record's file. */
#define TXT_CLOCK_WOULD_RECORD "Would record the clocks in %s"
/** @} */

/**
 * @name Other programs
 * What egpuctl must report of the programs it runs, as warnings (program.c, R1).
 */
/** @{ */
/** `%s`: the program, such as "modprobe"; `%s`: why, in the C library's words. */
#define TXT_PROGRAM_NOT_STARTED "%s could not be started: %s"
/** `%s`: the program; `%u`: its time limit in seconds. */
#define TXT_PROGRAM_TIMED_OUT "%s did not finish within %u s and was stopped"
/** `%s`: the program; `%u`: its time limit in seconds. */
#define TXT_PROGRAM_ABANDONED "%s did not finish within %u s and could not be stopped: it is waiting in the kernel, so it was left running"
/** A plan's line for a program. `%s`: the program and its arguments. */
#define TXT_PROGRAM_WOULD_RUN "Would run %s"
/** @} */

/**
 * @name Output
 * What output.c puts in place of a message it can't show whole.
 */
/** @{ */
/** Ends a message that was too long for its buffer, so the cut shows (C2). */
#define TXT_OUTPUT_CUT " [message cut]"
/** Stands in for a message that didn't fit its JSON line. */
#define TXT_OUTPUT_TOO_LONG "(message too long for its JSON line)"
/** Stands in for a message that couldn't be formatted. */
#define TXT_OUTPUT_BAD_MESSAGE "(message could not be formatted)"
/** @} */

#endif
