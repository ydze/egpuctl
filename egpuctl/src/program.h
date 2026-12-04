// program.h - other programs, run safely: by absolute path, in a fixed environment, with a time
// limit (S4, R1).
//
// egpuctl runs only the programs of enum program, each from its path in /usr/bin. It starts them
// through glibc's pidfd_spawn(), posix_spawn() that gives back a file descriptor for the process
// instead of its number: egpuctl waits for it and signals it through that descriptor, which can
// never reach another process that got the number later. Never through a shell, never by a PATH
// search. Whatever egpuctl itself was started with, every program starts the same way:
//
//   arguments     its name, then the ones egpuctl passes, exactly as they are
//   environment   PATH=/usr/bin and LC_ALL=C, nothing else (S2)
//   folder        /
//   input         /dev/null
//   output        a pipe to egpuctl, or /dev/null (enum program_output)
//   session       a session of its own, without a terminal, so egpuctl can stop the program
//                 together with whatever it starts
//   signals       none blocked, none ignored
//   files         none open besides those three
//
// Every run has a time limit (R1). At the limit the program, and whatever it started, gets
// SIGTERM (and SIGCONT, should it be stopped); 2 s later SIGKILL. A program still there 2 s
// after that is waiting in the kernel, where no signal reaches it, as one stuck in a driver
// does: egpuctl leaves it running and goes on. A program that couldn't start, or ran past its
// limit, is reported as a warning.

#ifndef EGPUCTL_PROGRAM_H
#define EGPUCTL_PROGRAM_H

#include <stddef.h>

// Every program egpuctl runs (program.c has their paths)
enum program {
    PROGRAM_JOURNALCTL,      // journalctl --sync, as v4's flush_logs()
    PROGRAM_SYNC,            // sync, the same
    PROGRAM_MODPROBE,        // loads the driver
    PROGRAM_UDEVADM,         // waits for udev
    PROGRAM_NVIDIA_SMI,      // the GPU's numbers and clocks
    PROGRAM_SYSTEMCTL,       // whether supergfxd runs; system --restore's daemon-reload
    PROGRAM_UPDATE_GRUB,     // rebuilds the GRUB menu
    PROGRAM_GRUB_MKCONFIG,   // the same, where update-grub is missing
};
constexpr unsigned PROGRAM_COUNT = PROGRAM_GRUB_MKCONFIG + 1;

// Where a program's output goes, as v4 redirected it
enum program_output {
    PROGRAM_DISCARD,         // stdout and stderr to /dev/null: v4's "cmd >/dev/null 2>&1"
    PROGRAM_STDOUT,          // stdout kept, stderr to /dev/null: v4's "$(cmd 2>/dev/null)"
    PROGRAM_STDOUT_STDERR,   // both kept, in the order written: v4's "$(cmd 2>&1)"
};

// How a run ended
enum program_end {
    PROGRAM_EXITED,          // the program exited; status is its exit code
    PROGRAM_SIGNALED,        // a signal ended it, before its time limit; status is the signal
    PROGRAM_NOT_STARTED,     // it couldn't start; status is the error number (errno)
    PROGRAM_TIMED_OUT,       // it ran past its time limit and was stopped, however it ended
    PROGRAM_ABANDONED,       // it ran past its time limit and couldn't be stopped
};

// The most arguments egpuctl passes to a program, and the room for all of them with the
// program's name, each with its NUL
constexpr size_t PROGRAM_ARGS_MAX = 8;
constexpr size_t PROGRAM_ARGS_SIZE = 1024;

// The most output egpuctl keeps from one run, with its NUL: 64 KiB (8 KiB until step 19).
// modprobe's errors, nvidia-smi's numbers and the GRUB menu's rebuild log fit easily, and so
// does nvidia-smi's list of the clocks the driver supports, about 18 KB on this laptop; more is
// read and dropped, and marked (C2). Every program_result is static, as it is that large.
constexpr size_t PROGRAM_OUTPUT_SIZE = 65536;

struct program_result {
    enum program_end end;
    int status;                          // see enum program_end; 0 for the others
    bool cut;                            // the program printed more than output holds
    size_t length;                       // of output, without its NUL
    char output[PROGRAM_OUTPUT_SIZE];    // what it printed, as bash's $(...) gives it: NUL bytes
                                         // dropped, trailing line breaks removed
};

// Runs PROGRAM with ARGS, a list that ends with nullptr, without the program's name. Its output
// goes where OUTPUT says, and it may run for LIMIT seconds (R1). True if it exited with 0;
// RESULT says how it ended and what it printed. A program that couldn't start, or ran past its
// limit, is reported with output_warn(). It never stops egpuctl, so output_fail() can use it.
[[nodiscard]] bool program_run(enum program program, const char *const args[],
                               enum program_output output, unsigned limit,
                               struct program_result *result);

// Every line of what a program printed, each a message, in place of v4 letting it print to the
// terminal: status's nvidia-smi, prepare's update-grub. A last line that was cut says so (C2).
void program_show_output(const struct program_result *result);

// For a dry run: "Would run PROGRAM ARGS ...", the program's name and ARGS as program_run() would
// pass them, as a message. They always fit; were they longer, the line would say it was cut (C2).
void program_would_run(enum program program, const char *const args[]);

// Whether PROGRAM is installed: its path leads to a regular file that egpuctl may execute, as
// v4's "command -v" tests it
[[nodiscard]] bool program_installed(enum program program);

// PROGRAM's name, such as "modprobe", and its path, such as "/usr/bin/modprobe"
[[nodiscard]] const char *program_name(enum program program);
[[nodiscard]] const char *program_path(enum program program);

#endif
