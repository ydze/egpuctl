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

// ---- help and version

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

// %s: the program version, such as "1.0.0-dev"; %d: the interface version
#define TXT_VERSION "egpuctl %s (interface %d)"

// ---- commands that aren't written yet

// %s: the command
#define TXT_NOT_WRITTEN_YET "'%s' is not written yet"

#endif
