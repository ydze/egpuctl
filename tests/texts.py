"""The texts egpuctl shows, as the tests expect them: every text a check compares, in one place.

It holds the texts of egpuctl/src/texts.h that the tests check, each under its name there without
TXT_, in texts.h's groups and order; a placeholder is a str.format() field named for what it
holds, where texts.h has printf's conversion. It is needed so that a text changed on purpose in
texts.h is changed in the tests in one place too, while the tests still hold their own copy: a
text that changes in texts.h alone fails them. It is imported by every check that compares what
egpuctl prints; the harness's expected files take a change of texts through check_harness.py
--update.

Changing a text: change it in texts.h and here, then run check_harness.py --update, which writes
the expected files anew where only texts changed, and ./tools/check.sh.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""

# ---- Help: the overview, then one text per command, each starting with its synopsis

# The overview: what help, -h and --help print, and an unknown command on stderr.
HELP = (
    "egpuctl - keeps the NVIDIA eGPU stable on this AMD computer by locking its\n"
    "PCIe link speed before loading the NVIDIA driver.\n"
    "\n"
    "  sudo egpuctl link --lock GEN        lock the link, then load the driver\n"
    "  sudo egpuctl link --unlock          unlock the link while no driver is loaded\n"
    "  sudo egpuctl link --plan lock GEN   show what --lock would do, change nothing\n"
    "  sudo egpuctl clock --lock CLOCKS    lock the GPU and memory clocks at CLOCKS\n"
    "  sudo egpuctl clock --unlock         put the clocks back to driver defaults\n"
    "  sudo egpuctl status                 show the blocks, the link and the lock\n"
    "  sudo egpuctl system --prepare       block automatic loading of the driver\n"
    "  sudo egpuctl system --restore       remove the blocks (the resets come back!)\n"
    "  sudo egpuctl system --plan prepare  show what --prepare would change\n"
    "  sudo egpuctl system --plan restore  show what --restore would change\n"
    "  egpuctl help                        show this\n"
    "  egpuctl COMMAND help                show what COMMAND does, and its options\n"
    "  egpuctl version                     show the program and interface version"
)

# link help.
HELP_LINK = (
    "sudo egpuctl link --lock GEN [--json] [--gpu ADDRESS] [--force]\n"
    "sudo egpuctl link --unlock [--json] [--gpu ADDRESS] [--force]\n"
    "sudo egpuctl link --plan lock GEN [--json] [--gpu ADDRESS] [--force]\n"
    "sudo egpuctl link --plan unlock [--json] [--gpu ADDRESS] [--force]\n"
    "\n"
    "--lock locks the eGPU's PCIe link, then loads the NVIDIA driver. Run it after\n"
    "logging in, once the box has settled. In this order, it:\n"
    "  1. keeps every port on the eGPU path out of runtime suspend\n"
    "  2. turns off ASPM and L1 substates on the eGPU's PCIe links\n"
    "  3. locks the GPU link to one PCIe speed and disables autonomous speed changes\n"
    "    (Link Control 2), retrains it, and checks that the GPU still answers\n"
    "  4. loads the driver with runtime D3 off and re-checks that nothing was undone\n"
    "  5. turns on persistence mode, and leaves clocks and power at driver defaults\n"
    "If a check before step 4 fails, it stops without loading the driver. Ctrl+C\n"
    "during step 3 or 4 stops the run only once that step's checks are done. How the\n"
    "run ended is recorded in /run/egpuctl/state.json, which 'egpuctl status' shows.\n"
    "Every message also goes to the journal (journalctl -t egpuctl).\n"
    "\n"
    "--unlock sets Link Control 2 of the port and the GPU back to the PCIe defaults:\n"
    "each at its own top speed, with autonomous speed changes allowed. It refuses\n"
    "while a driver is at work on the GPU, because the unlocked link could change\n"
    "speed, which resets the computer; in that case, reboot to unlock the link. It\n"
    "doesn't retrain the link, which keeps its speed until it next trains. Ctrl+C no\n"
    "longer stops it once the writes begin. The unlock is recorded in\n"
    "/run/egpuctl/state.json, in place of the lock.\n"
    "\n"
    "--plan lock and --plan unlock do every check and show each register write\n"
    "--lock or --unlock would make, with its old and new value, and the programs it\n"
    "would run, but change nothing.\n"
    "\n"
    "  GEN\n"
    "    1, 2, 3 or 4: the PCIe generation to lock the link at (4 is 16 GT/s); the\n"
    "    link runs through USB4, but GEN is a PCIe generation, not a USB4 one\n"
    "  --json\n"
    "    print JSON lines instead of text (for egpuctl-tray)\n"
    "  --gpu ADDRESS\n"
    "    pick the GPU if there are several, such as 0000:03:00.0\n"
    "  --force\n"
    "    skip the check that the port above the GPU is a switch port"
)

# clock help.
HELP_CLOCK = (
    "sudo egpuctl clock --lock CLOCKS [--json] [--gpu ADDRESS]\n"
    "sudo egpuctl clock --unlock [--json] [--gpu ADDRESS]\n"
    "sudo egpuctl clock --plan lock CLOCKS [--json] [--gpu ADDRESS]\n"
    "sudo egpuctl clock --plan unlock [--json] [--gpu ADDRESS]\n"
    "\n"
    "--lock uses nvidia-smi to lock the GPU's graphics clock and memory clock at\n"
    "values from the driver's own list of supported clocks. It locks both or neither:\n"
    "if either can't be locked, it puts both back to the driver's defaults. --unlock\n"
    "puts both back to the driver's defaults, the same as --lock none.\n"
    "\n"
    "Run either one after 'egpuctl link --lock' has locked the link and loaded the\n"
    "driver. It stops if the driver isn't loaded, the GPU doesn't answer or the link\n"
    "isn't locked: waking the GPU on a link that isn't locked could reset the\n"
    "computer. Ctrl+C no longer stops it once it starts to set the clocks. What it\n"
    "set is recorded in /run/egpuctl/clocks.json, which 'egpuctl status' shows.\n"
    "\n"
    "--plan lock and --plan unlock do every check, read the driver's list, and show\n"
    "the nvidia-smi calls --lock or --unlock would make, but change nothing.\n"
    "\n"
    "  CLOCKS\n"
    "    low: the lowest memory clock the driver lists, and the lowest graphics clock\n"
    "    it lists for that memory clock\n"
    "    none: the driver's defaults, the same as --unlock\n"
    "  --json\n"
    "    print JSON lines instead of text (for egpuctl-tray)\n"
    "  --gpu ADDRESS\n"
    "    pick the GPU if there are several, such as 0000:03:00.0"
)

# status help.
HELP_STATUS = (
    "sudo egpuctl status [--json] [--gpu ADDRESS]\n"
    "\n"
    "Shows the eGPU's state and changes nothing:\n"
    "  - the last lock, from /run/egpuctl/state.json, and whether it still applies;\n"
    "    the clocks the last 'egpuctl clock' set, from /run/egpuctl/clocks.json\n"
    "  - a warning if supergfxd (ASUS GPU switching) is enabled or running\n"
    "  - the driver autoload blocks: the boot blacklist, the block file in\n"
    "    /etc/modprobe.d and whether modprobe obeys it (modprobe --show-depends),\n"
    "    and whether the NVIDIA driver is loaded\n"
    "  - the PCI path from the GPU to the computer, the link speed and width, and for\n"
    "    the port above the GPU and the GPU itself: target speed, autonomous speed\n"
    "    changes, ASPM and L1 substates\n"
    "  - whether the GPU answers on the bus\n"
    "  - with the driver loaded: link, P-state, clocks and power from nvidia-smi\n"
    "\n"
    "  --json\n"
    "    print one JSON object instead of text\n"
    "  --gpu ADDRESS\n"
    "    pick the GPU if there are several, such as 0000:03:00.0"
)

# system help.
HELP_SYSTEM = (
    "sudo egpuctl system --prepare [--json]\n"
    "sudo egpuctl system --restore [--json]\n"
    "sudo egpuctl system --plan prepare [--json]\n"
    "sudo egpuctl system --plan restore [--json]\n"
    "\n"
    "--prepare blocks automatic loading of the NVIDIA driver, so the eGPU stays\n"
    "untouched until 'egpuctl link --lock' loads the driver on purpose. Reboot\n"
    "afterwards. It sets up:\n"
    "  - /etc/modprobe.d/egpuctl-block.conf, which makes every automatic attempt to\n"
    "    load the driver fail (udev, and apps that load it through nvidia-modprobe)\n"
    "  - /etc/modprobe.d/egpuctl-softdep.conf, needed because modprobe skips that\n"
    "    block for a module with a softdep, and the NVIDIA driver 620 has one\n"
    "  - kernel parameters in /etc/default/grub: a boot blacklist for the driver, and\n"
    "    USB4 low-power states (CLx) off\n"
    "Before it changes /etc/default/grub, it saves a copy as grub.egpuctl-backup next\n"
    "to it. It rebuilds the GRUB menu only if the menu lacks the parameters, and it\n"
    "leaves alone what is already in place.\n"
    "\n"
    "--restore removes those blocks again: both files in /etc/modprobe.d and the\n"
    "kernel parameters, then it rebuilds the GRUB menu. Reboot afterwards. Without\n"
    "the link lock, the NVIDIA driver loads at boot as before, and rendering on the\n"
    "eGPU will reset the computer again. egpuctl itself stays installed:\n"
    "'sudo pacman -R egpuctl' removes it.\n"
    "\n"
    "--plan prepare and --plan restore show what --prepare or --restore would\n"
    "change, but change nothing.\n"
    "\n"
    "  --json\n"
    "    print JSON lines instead of text"
)

# help help.
HELP_HELP = (
    "egpuctl help\n"
    "egpuctl COMMAND help\n"
    "\n"
    "Shows the overview, or what COMMAND does. COMMAND is link, clock, status,\n"
    "system, help or version. -h and --help do the same as help."
)

# version help.
HELP_VERSION = (
    "egpuctl version [--json]\n"
    "\n"
    "Shows the program version and the interface version. egpuctl-tray checks the\n"
    "interface version and runs only an egpuctl that has the one it expects.\n"
    "\n"
    "  --json\n"
    "    print one JSON object instead of text"
)

# ---- Version

# What egpuctl version shows; {version}: the program's, {interface}: the interface's.
VERSION = "egpuctl {version} (interface {interface})"

# ---- Output: the bullet

# What starts a step's title and a closing text, on the terminal and in the journal: a bullet,
# U+2022, and a space, so that the messages under a title, indented by two, line up with it.
OUTPUT_BULLET = "\u2022 "

# ---- Arguments: what is wrong with a command line (S3)

# The failure of a GEN that is missing or not one egpuctl locks at.
ARGS_GEN = "GEN must be 1, 2, 3 or 4"

# The failure of a CLOCKS that is missing or unknown.
ARGS_CLOCKS = "CLOCKS must be low or none"

# The failure of --gpu without a full PCI address after it.
ARGS_GPU = "--gpu needs a full PCI address, such as 0000:03:00.0"

# The failure of an argument the command doesn't take; {command}: the command, {argument}: the
# argument as args_show() shows it.
ARGS_UNEXPECTED = "egpuctl {command} doesn't take '{argument}'"

# The failure of an option given twice; {option}: the option.
ARGS_REPEATED = "{option} is given twice"

# The failure of a command without an action; {command}: the command, {needs}: the ARGS_NEEDS_
# text for it.
ARGS_NO_ACTION = "egpuctl {command} needs {needs}"

# What link needs.
ARGS_NEEDS_LINK = "--lock GEN, --unlock, --plan lock GEN or --plan unlock"

# What clock needs.
ARGS_NEEDS_CLOCK = "--lock CLOCKS, --unlock, --plan lock CLOCKS or --plan unlock"

# What system needs.
ARGS_NEEDS_SYSTEM = "--prepare, --restore, --plan prepare or --plan restore"

# The failure of two actions; {command}: the command, {first}: the action given first,
# {second}: the one after it.
ARGS_TWO_ACTIONS = "egpuctl {command} takes one action at a time, not both {first} and {second}"

# The failure of --plan without what to plan; {plans}: the ARGS_PLANS_ text for the command.
ARGS_BAD_PLAN = "--plan must be followed by {plans}"

# What link plans.
ARGS_PLANS_LINK = "lock or unlock"

# What clock plans.
ARGS_PLANS_CLOCK = "lock or unlock"

# What system plans.
ARGS_PLANS_SYSTEM = "prepare or restore"

# ---- Preflight checks: before a command reads or changes the hardware

# The failure when egpuctl doesn't run as root.
PREFLIGHT_NOT_ROOT = "Please run with sudo."

# The failure under kernel lockdown.
PREFLIGHT_LOCKDOWN = "Kernel lockdown is on, usually because of Secure Boot, and it blocks PCI register writes."

# ---- Run lock: one command that changes the system at a time (H7)

# The failure while another egpuctl holds the run lock.
RUNLOCK_BUSY = "Another egpuctl link --lock, link --unlock, clock --lock, clock --unlock, system --prepare or system --restore is running. Try again once it has finished."

# The failure when the run lock can't be taken, after a warning with the reason; {file}: the
# lock file.
RUNLOCK_FAILED = "Could not take the run lock {file}"

# ---- Host: supergfxd, three warnings, one per line

# The first.
HOST_SUPERGFXD_1 = "supergfxd (ASUS GPU switching) is enabled or running. It treats the eGPU as a built-in laptop GPU:"

# The second.
HOST_SUPERGFXD_2 = "it tries to load the driver, changes the eGPU's power management and starts nvidia-powerd."

# The third.
HOST_SUPERGFXD_3 = "Turn it off with:  sudo systemctl disable --now supergfxd"

# ---- Host: whether the block works, as modprobe --show-depends tells it

# The block works.
HOST_BLOCK_WORKS = "The block works: modprobe would load none of nvidia, nvidia_modeset, nvidia_drm and nvidia_uvm (modprobe --show-depends)"

# The block doesn't work; {module}: the module asked for, {loaded}: the NVIDIA module a load of
# it would load.
HOST_BLOCK_SKIPPED = "The block doesn't work: 'modprobe {module}' would load {loaded}, as modprobe --show-depends shows"

# After HOST_BLOCK_SKIPPED, where prepare would change a file; {block}: the block file,
# {softdep}: the softdep file.
HOST_BLOCK_FIX = "Running 'sudo egpuctl system --prepare', then rebooting, should fix it: prepare writes {block} and {softdep}, and without the second, modprobe skips the install line of a module with a softdep"

# After HOST_BLOCK_SKIPPED, where both files are as prepare writes them; {module}: the module
# asked for.
HOST_BLOCK_FIX_OTHER = "Both files that 'sudo egpuctl system --prepare' writes are in place, so the cause is something else: see what 'modprobe --show-depends {module}' prints"

# The block can't be checked: no modprobe.
HOST_UNCHECKED_NO_MODPROBE = "Could not check the block: modprobe isn't installed"

# The same: modprobe failed; {module}: the module asked for, {code}: modprobe's exit code.
HOST_UNCHECKED_EXIT = "Could not check the block: 'modprobe --show-depends {module}' exited with {code}"

# The same: a signal ended modprobe, it ran past its limit or it couldn't start; {module}: the
# module asked for.
HOST_UNCHECKED_ENDED = "Could not check the block: 'modprobe --show-depends {module}' didn't finish"

# The same: it printed too much; {module}: the module asked for.
HOST_UNCHECKED_CUT = "Could not check the block: 'modprobe --show-depends {module}' printed more than egpuctl reads"

# The same: a line it can't judge; {module}: the module asked for, {line}: the line, as
# args_show() shows it.
HOST_UNCHECKED_LINE = "Could not check the block: 'modprobe --show-depends {module}' printed '{line}', which egpuctl doesn't understand"

# The same: no install line; {module}: the module asked for.
HOST_UNCHECKED_NO_INSTALL = "Could not check the block: 'modprobe --show-depends {module}' printed no install line"

# ---- Finding the eGPU

# The PCI path; {path}: the addresses from the GPU up to the root port, with a space between.
EGPU_PATH = "Path from the GPU to the computer: {path}"

# The failure when no NVIDIA GPU is on the bus.
EGPU_NO_GPU = "No NVIDIA GPU on the PCI bus. Is the box on, plugged in and authorized? (boltctl list)"

# The failure for several GPUs; {gpus}: the GPUs found, with a space between, {more}:
# EGPU_MORE_GPUS or "".
EGPU_SEVERAL_GPUS = "Several NVIDIA GPUs found ({gpus}{more}). Choose one: sudo egpuctl ... --gpu <address>"

# Ends that list when more GPUs were found than it shows.
EGPU_MORE_GPUS = " ..."

# The failure when the GPU --gpu names isn't on the bus; {address}: the address.
EGPU_NOT_FOUND = "GPU address '{address}' not found"

# The failure when the GPU's sysfs path can't be resolved; {gpu}: the GPU.
EGPU_NO_PATH = "Cannot resolve the sysfs path of {gpu}"

# The failure when there is no port above the GPU; {gpu}: the GPU.
EGPU_NO_PORT = "Could not find the PCIe port above {gpu}"

# ---- PCI registers: link speeds, as pcie_speed_text() names them

# Gen1.
PCIE_SPEED_GEN1 = "2.5GT/s (Gen1)"

# Gen2.
PCIE_SPEED_GEN2 = "5GT/s (Gen2)"

# Gen3.
PCIE_SPEED_GEN3 = "8GT/s (Gen3)"

# Gen4.
PCIE_SPEED_GEN4 = "16GT/s (Gen4)"

# Gen5.
PCIE_SPEED_GEN5 = "32GT/s (Gen5)"

# A speed none of the above names; {value}: its number.
PCIE_SPEED_UNKNOWN = "unknown ({value})"

# ---- PCI registers: port types, as pcie_type_text() names them

# An endpoint.
PCIE_TYPE_ENDPOINT = "endpoint"

# A legacy endpoint.
PCIE_TYPE_LEGACY_ENDPOINT = "legacy endpoint"

# A root port.
PCIE_TYPE_ROOT_PORT = "root port"

# A switch's upstream port.
PCIE_TYPE_UPSTREAM = "switch upstream port"

# A switch's downstream port.
PCIE_TYPE_DOWNSTREAM = "switch downstream port"

# A type none of the above names; {value}: its number.
PCIE_TYPE_OTHER = "port type {value}"

# ---- PCI registers: Link Status, Link Control 2, ASPM and L1 substates, in pcie.c's words

# The link's speed and width; {speed}: the speed, {width}: the width.
PCIE_LINK = "{speed} x{width}"

# Link Status that can't be read.
PCIE_LINK_UNREADABLE = "unreadable"

# Link Control 2; {target}: the target speed, {autonomous}: PCIE_AUTONOMOUS_ON or _OFF.
PCIE_LNKCTL2 = "target {target}, autonomous speed changes {autonomous}"

# Autonomous speed changes allowed.
PCIE_AUTONOMOUS_ON = "on"

# Autonomous speed changes disabled, as the lock leaves them.
PCIE_AUTONOMOUS_OFF = "OFF"

# Link Control 2 that can't be read.
PCIE_LNKCTL2_UNREADABLE = "LnkCtl2 unreadable"

# ASPM off.
PCIE_ASPM_OFF = "ASPM off"

# ASPM L0s.
PCIE_ASPM_L0S = "ASPM L0s"

# ASPM L1.
PCIE_ASPM_L1 = "ASPM L1"

# ASPM L0s and L1.
PCIE_ASPM_L0S_L1 = "ASPM L0s+L1"

# Link Control that can't be read.
PCIE_ASPM_UNREADABLE = "ASPM ?"

# L1 substates off.
PCIE_L1SS_OFF = "L1 substates off"

# L1 substates on; {bits}: the enable bits that are on, in hex.
PCIE_L1SS_ON = "L1 substates ON (0x{bits:x})"

# A device without L1 PM Substates.
PCIE_L1SS_NONE = "no L1 substates"

# ---- The eGPU's link, and the registers of the port above the GPU and of the GPU

# The link; {link}: its speed and width as PCIE_LINK, {gpu_max}: the GPU's highest speed,
# {port_max}: the port's.
LINK_NOW = "GPU link now: {link}   (GPU max {gpu_max}, port max {port_max})"

# A device; {device}: the device, then in pcie.c's words {lnkctl2}: its Link Control 2,
# {aspm}: ASPM, {l1ss}: L1 substates.
LINK_DEVICE = "{device}: {lnkctl2}; {aspm}; {l1ss}"

# ---- Lock record: what the last link command in this boot did, and whether its lock still applies

# A run that succeeded; {text}: its last message, {uptime}: when it ran, in seconds after boot.
RECORD_DONE = "In this boot: {text} ({uptime} s after boot)"

# A link --lock that failed; {uptime}: when it ran, {text}: its failure message.
RECORD_FAILED = "In this boot, the last 'egpuctl link --lock' FAILED ({uptime} s after boot): {text}"

# No record.
RECORD_NONE = "In this boot: no lock recorded ('sudo egpuctl link --lock 4' locks the link and loads the driver)"

# A record that can't be read; {file}: the record's file.
RECORD_UNREADABLE = "The lock record {file} can't be read"

# The lock still applies.
RECORD_APPLIES = "The lock still applies: the GPU is the same, and Link Control 2 still holds the lock"

# The lock is lost: the GPU went away or came back.
RECORD_GPU_CHANGED = "The lock is lost: the GPU has gone away or come back since then. Don't use the eGPU; reboot."

# The lock is lost: Link Control 2 changed; {device}: the device, {lnkctl2}: what its Link
# Control 2 holds now, in pcie.c's words.
RECORD_LNKCTL2_CHANGED = "The lock is lost: Link Control 2 of {device} no longer holds it ({lnkctl2}). Don't use the eGPU; reboot."

# A warning, as the run's own result stands; {file}: the record's file, {reason}: why, in the C
# library's words.
RECORD_WRITE_FAILED = "Could not write the lock record {file}: {reason}"

# ---- Clock record: what the last clock --lock or --unlock in this boot set

# A clock command that failed; {uptime}: when it ran, {text}: its failure message.
CLOCK_RECORD_FAILED = "In this boot, the last clock command FAILED ({uptime} s after boot): {text}"

# A record that can't be read; {file}: the record's file.
CLOCK_RECORD_UNREADABLE = "The clock record {file} can't be read"

# The GPU went away or came back since.
CLOCK_RECORD_GPU_CHANGED = "Those clocks no longer apply: the GPU has gone away or come back since then"

# A warning, as the clock command's own result stands; {file}: the record's file, {reason}:
# why, in the C library's words.
CLOCK_RECORD_WRITE_FAILED = "Could not write the clock record {file}: {reason}"

# ---- Status: what status shows, in its order

# The title of the lock's part.
STATUS_STEP_LOCK = "Link lock"

# The title of the blocks' part.
STATUS_STEP_BLOCKS = "Driver autoload blocks"

# The title of the link's part.
STATUS_STEP_LINK = "eGPU link state"

# The boot blacklist on the kernel command line.
STATUS_BLACKLIST_ACTIVE = "Boot blacklist: active in this boot"

# The boot blacklist not on it.
STATUS_BLACKLIST_INACTIVE = "Boot blacklist: not active in this boot"

# The block file in place; {file}: the block file.
STATUS_BLOCK_IN_PLACE = "Block for apps / nvidia-modprobe: in place ({file})"

# The block file not in place.
STATUS_BLOCK_MISSING = "Block for apps / nvidia-modprobe: not in place"

# The driver loaded.
STATUS_DRIVER_LOADED = "NVIDIA driver: loaded"

# The driver not loaded.
STATUS_DRIVER_NOT_LOADED = "NVIDIA driver: not loaded"

# The GPU answers.
STATUS_ANSWERS = "GPU answers on the bus"

# The GPU doesn't answer.
STATUS_NOT_ANSWERING = "GPU does NOT answer on the bus"

# A warning instead of nvidia-smi's numbers; {why}: STATUS_SMI_NOT_ANSWERING or _NOT_LOCKED.
STATUS_SMI_SKIPPED = "nvidia-smi not run: {why}"

# Why: the GPU doesn't answer.
STATUS_SMI_NOT_ANSWERING = "the GPU doesn't answer"

# Why: the link isn't locked.
STATUS_SMI_NOT_LOCKED = "the link isn't locked, so waking the GPU could reset the computer"

# The text of the result line; {gpu}: the GPU.
STATUS_DONE = "Status of the eGPU at {gpu}"

# ---- Files in /etc and /boot: reading, writing and removing them

# The warning before a failure; {file}: the file, {reason}: why, in the C library's words.
FILES_ERROR = "{file}: {reason}"

# A file too long to read whole; {file}: the file, {size}: the longest it reads, in KiB.
FILES_TOO_LONG = "Could not read {file}: it is longer than {size} KiB"

# A file that can't be written; {file}: the file.
FILES_WRITE_FAILED = "Could not write {file}"

# A file that can't be removed; {file}: the file.
FILES_REMOVE_FAILED = "Could not remove {file}"

# ---- GRUB: the GRUB file and menu, as system --prepare and --restore change them

# No GRUB file; {file}: the GRUB file.
GRUB_FILE_MISSING = "{file} not found"

# No GRUB_CMDLINE_LINUX_DEFAULT line; {file}: the GRUB file.
GRUB_NO_CMDLINE = "No GRUB_CMDLINE_LINUX_DEFAULT line in {file}"

# The edited GRUB file can't be made or written; {file}: the GRUB file.
GRUB_EDIT_FAILED = "Editing {file} failed"

# The menu has the parameters.
GRUB_MENU_UP_TO_DATE = "GRUB menu already up to date"

# The menu is rebuilt; {program}: update-grub or grub-mkconfig.
GRUB_UPDATING = "Updating the GRUB menu with {program}"

# A plan's: the menu would be rebuilt; {program}: the program.
GRUB_WOULD_UPDATE = "Would update the GRUB menu with {program}"

# Neither program installed.
GRUB_NO_TOOL = "Neither update-grub nor grub-mkconfig found"

# The program failed.
GRUB_UPDATE_FAILED = "Updating GRUB failed"

# A plan's edit of a GRUB file line; {number}: the line's number, {line}: the line as it would
# read.
GRUB_LINE_WOULD_READ = "Line {number} would read: {line}"

# ---- Plans: the plans of every command

# What every title of a plan's step ends with.
PLAN_STEP = " (plan)"

# A plan's result.
PLAN_DONE = "Plan: nothing was changed."

# A plan's closing text on the terminal.
PLAN_CLOSING = OUTPUT_BULLET + PLAN_DONE

# ---- system --prepare

# Its step's title.
PREPARE_STEP = "Blocking automatic loading of the NVIDIA driver"

# Its plan's step's title.
PREPARE_STEP_PLAN = PREPARE_STEP + PLAN_STEP

# A file in place; {what}: PREPARE_BLOCK or PREPARE_SOFTDEP, {file}: its file.
PREPARE_IN_PLACE = "{what}: already in place ({file})"

# The block file.
PREPARE_BLOCK = "Block for apps / nvidia-modprobe"

# The softdep file.
PREPARE_SOFTDEP = "Block for modules with a softdep"

# A file written; {file}: the block file or the softdep file.
PREPARE_BLOCK_CREATED = "Created {file}"

# A plan's: a file would be written; {file}: the file.
PREPARE_BLOCK_WOULD_CREATE = "Would create {file}"

# A file with another text written over; {file}: the block file or the softdep file.
PREPARE_BLOCK_REPLACED = "Replaced {file}"

# A plan's: a file with another text would be written over; {file}: the file.
PREPARE_BLOCK_WOULD_REPLACE = "Would replace {file}"

# The GRUB file has the parameters; {file}: the GRUB file.
PREPARE_PARAMS_IN_PLACE = "Boot parameters: already in {file}"

# The parameters added; {params}: the kernel parameters.
PREPARE_PARAMS_ADDED = "Added to the kernel command line: {params}"

# A plan's: the parameters would be added; {params}: the kernel parameters.
PREPARE_PARAMS_WOULD_ADD = "Would add to the kernel command line: {params}"

# The backup made; {backup}: the backup.
PREPARE_BACKUP_MADE = "Backup of the old file: {backup}"

# A plan's: the backup would be made; {backup}: the backup.
PREPARE_BACKUP_WOULD = "Would back up the old file as {backup}"

# The backup can't be made; {file}: the GRUB file.
PREPARE_BACKUP_FAILED = "Could not back up {file}"

# The result line's text.
PREPARE_DONE = "Done. Reboot now."

# The closing text on the terminal.
PREPARE_CLOSING = OUTPUT_BULLET + PREPARE_DONE + (
    " After the reboot the eGPU stays unused until you run:\n"
    "    sudo egpuctl link --lock 4"
)

# ---- system --restore

# Its step's title.
RESTORE_STEP_BLOCKS = "Removing the driver-autoload blocks"

# Its plan's step's title.
RESTORE_STEP_BLOCKS_PLAN = RESTORE_STEP_BLOCKS + PLAN_STEP

# A file removed; {file}: the file.
RESTORE_REMOVED = "Removed {file}"

# A plan's: a file would be removed; {file}: the file.
RESTORE_WOULD_REMOVE = "Would remove {file}"

# No block file, or no softdep file; {file}: that file.
RESTORE_BLOCK_ABSENT = "{file} is not there; nothing to remove"

# The parameters removed; {params}: the kernel parameters.
RESTORE_PARAMS_REMOVED = "Removed from the kernel command line: {params}"

# A plan's: the parameters would be removed; {params}: the kernel parameters.
RESTORE_PARAMS_WOULD_REMOVE = "Would remove from the kernel command line: {params}"

# The GRUB file doesn't have the parameters; {file}: the GRUB file.
RESTORE_PARAMS_ABSENT = "The boot parameters are not in {file}; nothing to remove"

# The result line's text.
RESTORE_DONE = "Done. Reboot to return to the normal setup."

# The closing text on the terminal.
RESTORE_CLOSING = OUTPUT_BULLET + RESTORE_DONE + (
    " Note: without the link lock, the NVIDIA\n"
    "  driver loads at boot as before, and rendering on the eGPU will reset the computer again."
)

# ---- link --lock: steps, the checks then five

# The checks' title.
LOCK_STEP_CHECKS = "Checks"

# The title of the state before the steps.
LOCK_STEP_BEFORE = "Before"

# Step 1's title.
LOCK_STEP_AWAKE = "Keeping the eGPU path awake (no runtime suspend)"

# Step 2's title.
LOCK_STEP_ASPM = "Turning off ASPM and L1 substates on the eGPU links"

# Step 3's title; {speed}: the speed to lock at.
LOCK_STEP_LOCK = "Locking the GPU link to {speed}"

# Step 4's title.
LOCK_STEP_DRIVER = "Loading the NVIDIA driver with runtime D3 off"

# Step 5's title; {clocks}: CLOCKS.
LOCK_STEP_CLOCKS = "Clocks: {clocks}"

# ---- link --lock: the driver loaded already; {when}: LOCK_LOADED_AT, or "" if the kernel log
# doesn't say when it loaded

# The block file missing.
LOCK_LOADED_NO_BLOCK = (
    "The NVIDIA driver is already loaded{when}.\n"
    "  The boot blacklist only stops automatic loading. Apps that use the NVIDIA libraries load\n"
    "  the driver through NVIDIA's helper, nvidia-modprobe, which ignores the blacklist.\n"
    "  Fix: run 'sudo egpuctl system --prepare', which blocks that too, then reboot."
)

# The boot blacklist missing.
LOCK_LOADED_NO_BLACKLIST = (
    "The NVIDIA driver is already loaded{when}.\n"
    "  The boot parameters are not active in this boot (they are missing from /proc/cmdline).\n"
    "  Check that 'update-grub' finished without errors ('sudo egpuctl system --prepare' runs it again),\n"
    "  then reboot."
)

# Both blocks in place.
LOCK_LOADED = (
    "The NVIDIA driver is already loaded{when}, so the link can't be changed safely.\n"
    "  If you have already set up the eGPU in this boot, there is nothing to do: 'sudo egpuctl status'\n"
    "  shows the state. Otherwise, report this with the output of:\n"
    "    journalctl -b -o short-monotonic | grep -m8 -iE 'nvidia|NVRM|egpuctl'"
)

# Both blocks in place, but modprobe gets past the one for apps.
LOCK_LOADED_SKIPPED = (
    "The NVIDIA driver is already loaded{when}, so the link can't be changed safely.\n"
    "  Both blocks are in place, but modprobe gets past the block for apps (see above), so\n"
    "  the driver may have loaded on its own. Fix the block as said above, then reboot."
)

# When the driver loaded; {seconds}: in seconds after boot.
LOCK_LOADED_AT = " (it was loaded {seconds} s after boot)"

# ---- link --lock: checks

# The GPU bound to a driver; {driver}: the driver.
LOCK_GPU_BOUND = "The GPU is already bound to the '{driver}' driver. Run 'sudo egpuctl system --prepare', reboot, then try again."

# The port's PCI Express capability can't be read; {port}: the port.
LOCK_PORT_UNREADABLE = "Cannot read the PCIe capability of {port}"

# The port isn't a switch's downstream port; {port}: the port, {kind}: its type, as
# pcie_type_text() names it.
LOCK_NOT_SWITCH_PORT = "{port}, the port above the GPU, is not an eGPU switch port (its type: {kind}). Stopping."

# USB4's low-power states on.
LOCK_CLX_ON = "USB4 low-power states (CLx) are still enabled; run 'sudo egpuctl system --prepare' and reboot to turn them off"

# The block file not in place.
LOCK_NOT_BLOCKED = "Driver autoload is not fully blocked; run 'sudo egpuctl system --prepare' and reboot"

# The GPU; {gpu}: the GPU, {functions}: its functions, with a space between.
LOCK_GPU = "GPU {gpu} (functions: {functions})"

# GEN above what the link supports; {gen}: GEN.
LOCK_GEN_TOO_HIGH = "Gen{gen} is above what this link supports"

# ---- link --lock: the target changed (H1), the driver not loaded

# Ends each of the texts after it.
LOCK_CHANGED_END = " Nothing more was written, and the driver was NOT loaded. Run the command again once the box has settled."

# The GPU went away or came back; {gpu}: the GPU.
LOCK_GPU_GONE = "The GPU {gpu} has gone away or come back since the checks." + LOCK_CHANGED_END

# The GPU no longer answers as an NVIDIA GPU; {gpu}: the GPU.
LOCK_GPU_SILENT = "The GPU {gpu} no longer answers as an NVIDIA GPU." + LOCK_CHANGED_END

# Another port above the GPU; {port}: the port, {gpu}: the GPU.
LOCK_PORT_MOVED = "{port} is no longer the port above the GPU {gpu}." + LOCK_CHANGED_END

# ---- link --lock: step 1

# A device that can't be kept awake; {device}: the device.
LOCK_AWAKE_FAILED = "Could not disable runtime suspend on {device}"

# A device not in D0; {device}: the device, {state}: its power state.
LOCK_NOT_D0 = "{device} is in power state {state} (expected D0)"

# ---- link --lock: step 2

# A link; {port}: the port, {device}: the device below it, then in pcie.c's words
# {port_aspm}: the port's ASPM, {device_aspm}: the device's, {device_l1ss}: its L1 substates.
LOCK_LINK = "link {port} -> {device}: port {port_aspm}, device {device_aspm}, {device_l1ss}"

# ---- link --lock: step 3

# Link Control 2 can't be written; {device}: the device.
LOCK_LNKCTL2_FAILED = "Could not write Link Control 2 on {device}"

# The retrain can't be started; {port}: the port.
LOCK_RETRAIN_FAILED = "Could not trigger link retraining on {port}"

# The link still training before the retrain.
LOCK_STILL_TRAINING = "The link was still training before the retrain"

# The link not done training after it.
LOCK_TRAINING_TIMEOUT = "The link did not report the end of training within 4 s"

# The GPU didn't come back after the retrain.
LOCK_GPU_LOST = "The GPU did not come back after retraining. The driver was NOT loaded. Reboot with the box connected before trying again."

# The link above GEN; {speed}: its speed now.
LOCK_NOT_TAKEN = "The link is at {speed}, so the lock did not take effect. The driver was NOT loaded."

# The link below GEN; {speed}: its speed now, {wanted}: the speed GEN asks for.
LOCK_BELOW_GEN = "The link trained at {speed}, below the requested {wanted}"

# ---- link --lock: Ctrl+C held (R3); {signal}: the signal, such as SIGINT

# Held through the lock.
LOCK_INTERRUPTED = "Stopped by {signal}, which was held until the lock was done: the link is locked, but the driver was NOT loaded."

# Held while the driver loaded.
LOCK_INTERRUPTED_LOADED = "Stopped by {signal}, which was held until the driver was checked: the link is locked and the driver is loaded, but persistence mode was not turned on."

# ---- link --lock: step 4

# nvidia didn't load.
LOCK_LOAD_FAILED = "Loading the nvidia module failed (see: sudo dmesg | tail -n 40)"

# Another module didn't load; {module}: the module.
LOCK_MODULE_FAILED = "Loading {module} failed"

# Link Control 2 can't be read; {device}: the device.
LOCK_LNKCTL2_UNREADABLE = "Cannot read Link Control 2 of {device}"

# The driver changed Link Control 2; {device}: the device.
LOCK_LNKCTL2_CHANGED = "The driver changed Link Control 2 on {device}; restoring the lock"

# The driver turned ASPM on again; {device}: the device.
LOCK_ASPM_BACK = "ASPM was re-enabled on {device}; turning it off again"

# The GPU stopped answering.
LOCK_GPU_LOST_AFTER_LOAD = "The GPU stopped answering after the driver loaded. Don't start anything on it; reboot."

# The link above the lock; {speed}: its speed now.
LOCK_ABOVE_LOCK = "The link is now at {speed}, above the lock. Don't use the eGPU; reboot and report this."

# ---- link --lock: the target changed after the load (H1)

# Ends each of the texts after it.
LOCK_LOST_END = " The driver is loaded, so the lock is lost: nothing more is written. Don't use the eGPU; reboot."

# The GPU went away or came back; {gpu}: the GPU.
LOCK_GPU_GONE_LOADED = "The GPU {gpu} has gone away or come back since the lock." + LOCK_LOST_END

# The port changed; {port}: the port, {gpu}: the GPU.
LOCK_PORT_CHANGED_LOADED = "{port}, the port above the GPU {gpu}, has changed since the lock." + LOCK_LOST_END

# ---- link --lock: step 5

# No nvidia-smi.
LOCK_SMI_MISSING = "nvidia-smi not found; clocks untouched"

# Persistence mode can't be turned on.
LOCK_PERSISTENCE_FAILED = "Could not enable persistence mode"

# The clocks left alone.
LOCK_DEFAULT_CLOCKS = "Clocks and power left at driver defaults"

# ---- link --lock: the end

# The run's last message, and the text of its result line and of the lock record; {gen}: GEN,
# {clocks}: CLOCKS.
LOCK_DONE = "Setup finished: Gen{gen} lock, clocks={clocks}"

# The closing text, when stdout is a terminal; {speed}: the speed of the lock.
LOCK_READY = OUTPUT_BULLET + (
    "Ready. The eGPU link is locked at {speed} and the NVIDIA driver is loaded.\n"
    "  Start games with prime-run (Steam launch options: prime-run %command%).\n"
    "  If the computer ever resets, run these once it has booted again:\n"
    "    sudo journalctl -b -1 -t egpuctl   (how far egpuctl got)\n"
    '    sudo journalctl -b 0 -g "reset reason"   (why the computer reset)'
)

# ---- link: registers that can't be written (H3)

# A write that can't be made; {device}: the device, {write}: the write, in setpci's notation,
# {why}: LOCK_NOT_ANSWERING, LOCK_NO_REGISTER or LOCK_WRITE_REFUSED.
LOCK_CANNOT_WRITE = "Cannot write {device} {write}: {why}"

# Why: the device doesn't answer.
LOCK_NOT_ANSWERING = "it doesn't answer"

# Why: it doesn't have the register.
LOCK_NO_REGISTER = "it doesn't have that register"

# Why: libpci reports the write failed.
LOCK_WRITE_REFUSED = "the write failed"

# ---- link --lock: the plan

# A write; {device}: the device, {write}: the write, in setpci's notation or as
# power/control=on, {now}: what is there, {then}: what it leaves, {change}: LOCK_NO_CHANGE or "".
LOCK_WOULD_WRITE = "Would write {device} {write}: {now} -> {then}{change}"

# Ends a write that changes nothing.
LOCK_NO_CHANGE = " (no change)"

# Stands in for what a file holds when it can't be read.
LOCK_UNREADABLE = "unreadable"

# The checks after the retrain; {speed}: the speed to lock at.
LOCK_WOULD_CHECK_LOCK = "Would then wait for the link to train, and check that the GPU answers and that the link is at {speed} or below"

# The checks once the driver is loaded.
LOCK_WOULD_CHECK_DRIVER = "Would then keep the path awake, restore the lock and turn ASPM off again where the driver changed them, and check that the GPU still answers"

# What step 5 would do with the clocks.
LOCK_WOULD_KEEP_CLOCKS = "Would leave clocks and power at driver defaults"

# The lock record; {file}: its file.
LOCK_WOULD_RECORD = "Would record how the run ended in {file}"

# ---- link --unlock

# Its step's title.
UNLOCK_STEP = "Unlocking the GPU link"

# The driver loaded.
UNLOCK_DRIVER_LOADED = "The NVIDIA driver is loaded, so the link stays locked: once unlocked, it could change speed, which resets the computer. Reboot to unlock it."

# The GPU bound to a driver; {driver}: the driver.
UNLOCK_GPU_BOUND = "The GPU is bound to the '{driver}' driver, so the link stays locked: once unlocked, it could change speed, which resets the computer. Reboot to unlock it."

# A Max Link Speed that can't be read; {device}: the device.
UNLOCK_NO_MAX = "Cannot read the Max Link Speed of {device}, so its default target is unknown; nothing was changed."

# The first write failed; {device}: the device.
UNLOCK_FAILED = "Could not unlock the link: Link Control 2 of {device} couldn't be written; nothing was changed."

# The GPU's write failed after the port's; {gpu}: the GPU, {port}: the port.
UNLOCK_GPU_FAILED = "Could not write Link Control 2 on {gpu}; putting {port} back as it was"

# The port put back; {gpu}: the GPU, {port}: the port.
UNLOCK_UNDONE = "Could not unlock the link: Link Control 2 of {gpu} couldn't be written, so {port} was put back as it was, and the link hasn't changed."

# A signal held (R3); {signal}: the signal, such as SIGINT.
UNLOCK_HELD = "{signal} came while egpuctl was unlocking the link; it was held until both ends were back at the defaults"

# The link keeps its speed; {speed}: the speed it is at, {top}: the highest both ends can do.
UNLOCK_SPEED_STAYS = "The link stays at {speed} until it trains again, at a reboot or a replug; both ends can do {top}"

# The last message, and the text of the result line and of the lock record; {port}: the port,
# {gpu}: the GPU.
UNLOCK_DONE = "Link unlocked: Link Control 2 back at the defaults on {port} and {gpu}"

# The plan's last line; {file}: the lock record's file.
UNLOCK_WOULD_RECORD = "Would record the unlock in {file}"

# ---- clock: steps and checks

# The checks' title.
CLOCK_STEP_CHECKS = "Checks"

# The step's title; {clocks}: CLOCKS.
CLOCK_STEP = "Clocks: {clocks}"

# The driver not loaded.
CLOCK_NO_DRIVER = "The NVIDIA driver isn't loaded, so there are no clocks to set: 'sudo egpuctl link --lock 4' locks the link and loads the driver."

# No nvidia-smi.
CLOCK_NO_SMI = "nvidia-smi not found; clocks untouched"

# The GPU doesn't answer; {gpu}: the GPU.
CLOCK_NOT_ANSWERING = "The GPU {gpu} doesn't answer on the bus; clocks untouched."

# The link isn't locked; {gpu}: the GPU.
CLOCK_NOT_LOCKED = "The link of the GPU {gpu} isn't locked, so waking the GPU could reset the computer; clocks untouched."

# The checks passed; {gpu}: the GPU.
CLOCK_GPU = "GPU {gpu}: the driver is loaded, and the link is locked"

# ---- clock: the driver's list

# nvidia-smi failed.
CLOCK_LIST_FAILED = "Could not read the clocks the driver supports (nvidia-smi --query-supported-clocks); clocks untouched"

# The list too long.
CLOCK_LIST_CUT = "The list of the clocks the driver supports is longer than egpuctl reads; clocks untouched"

# The list empty.
CLOCK_LIST_EMPTY = "The driver's list of supported clocks is empty; clocks untouched"

# A line it can't read; {line}: the line, as args_show() shows it.
CLOCK_LIST_BAD_LINE = "The list of the clocks the driver supports has a line egpuctl can't read, '{line}'; clocks untouched"

# The lowest pair; {memory}: the memory clock, {graphics}: the graphics clock, in MHz.
CLOCK_LOWEST = "The lowest clocks the driver lists: memory {memory} MHz, and graphics {graphics} MHz with it"

# ---- clock: the changes

# The memory clock locked; {memory}: in MHz.
CLOCK_MEMORY_LOCKED = "Memory clock locked at {memory} MHz"

# The graphics clock locked; {graphics}: in MHz.
CLOCK_GRAPHICS_LOCKED = "Graphics clock locked at {graphics} MHz"

# The memory clock can't be locked; {memory}: in MHz.
CLOCK_MEMORY_FAILED = "Could not lock the memory clock at {memory} MHz; putting both clocks back to the driver's defaults"

# The graphics clock can't be locked; {graphics}: in MHz.
CLOCK_GRAPHICS_FAILED = "Could not lock the graphics clock at {graphics} MHz; putting both clocks back to the driver's defaults"

# Both back; {memory}: the memory clock, {graphics}: the graphics clock, in MHz.
CLOCK_LOCK_UNDONE = "Could not lock the clocks low (memory {memory} MHz, graphics {graphics} MHz); both are back at the driver's defaults"

# Not both back; {memory}: the memory clock, {graphics}: the graphics clock, in MHz.
CLOCK_LOCK_NOT_UNDONE = "Could not lock the clocks low (memory {memory} MHz, graphics {graphics} MHz), nor put both back to the driver's defaults: 'sudo egpuctl clock --unlock' tries again"

# The plan's line after the calls of low.
CLOCK_WOULD_UNDO = "Would put both clocks back to the driver's defaults (-rmc, -rgc) if either can't be locked"

# The memory clock reset.
CLOCK_MEMORY_RESET = "Memory clock back at the driver's defaults"

# The graphics clock reset.
CLOCK_GRAPHICS_RESET = "Graphics clock back at the driver's defaults"

# The memory clock can't be reset.
CLOCK_MEMORY_RESET_FAILED = "Could not put the memory clock back to the driver's defaults"

# The graphics clock can't be reset.
CLOCK_GRAPHICS_RESET_FAILED = "Could not put the graphics clock back to the driver's defaults"

# Either can't be reset.
CLOCK_RESET_FAILED = "Could not put both clocks back to the driver's defaults"

# ---- clock: the end

# A signal held while low locked them (R3); {signal}: the signal, such as SIGINT.
CLOCK_HELD_LOW = "{signal} came while egpuctl was setting the clocks; it was held until both were locked"

# The same, for none and --unlock.
CLOCK_HELD_NONE = "{signal} came while egpuctl was setting the clocks; it was held until both were back at the driver's defaults"

# low's last message, and the text of the result line and of the clock record; {memory}: the
# memory clock, {graphics}: the graphics clock, in MHz.
CLOCK_DONE_LOW = "Clocks locked low: memory {memory} MHz, graphics {graphics} MHz"

# The same for none and --unlock.
CLOCK_DONE_NONE = "Clocks back at the driver's defaults"

# The plan's last line; {file}: the clock record's file.
CLOCK_WOULD_RECORD = "Would record the clocks in {file}"

# ---- Other programs: what egpuctl reports of them, as warnings (R1)

# A program that can't start; {program}: the program, {reason}: why, in the C library's words.
PROGRAM_NOT_STARTED = "{program} could not be started: {reason}"

# A program stopped at its limit; {program}: the program, {seconds}: its limit.
PROGRAM_TIMED_OUT = "{program} did not finish within {seconds} s and was stopped"

# A program that can't be stopped; {program}: the program, {seconds}: its limit.
PROGRAM_ABANDONED = "{program} did not finish within {seconds} s and could not be stopped: it is waiting in the kernel, so it was left running"

# A plan's line for a program; {command}: the program and its arguments.
PROGRAM_WOULD_RUN = "Would run {command}"

# ---- Output: what output.c puts in place of a message it can't show whole

# Ends a message too long for its buffer (C2).
OUTPUT_CUT = " [message cut]"
