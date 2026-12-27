/**
 * @file program.h
 * @brief Other programs, run safely: by absolute path, in a fixed environment, with a time limit
 * (S4, R1).
 *
 * @details Runs the programs of enum program, and only those, each from its path in /usr/bin, keeps
 * what each one printed, and tells how it ended. egpuctl starts them through glibc's pidfd_spawn(),
 * posix_spawn() that gives back a file descriptor for the process instead of its number: egpuctl
 * waits for it and signals it through that descriptor, which can never reach another process that
 * got the number later. Never through a shell, never by a PATH search. This care is needed because
 * egpuctl runs as root: whatever it was started with must not change which program runs or how, and
 * a program that hangs, as one stuck in a driver does, must not hang egpuctl. It is used to load
 * the driver and wait for udev, to ask systemctl and modprobe, to run nvidia-smi for the GPU's
 * numbers, clocks and persistence mode, to rebuild the GRUB menu, and to flush the journal, such as
 * before a step that could reset the computer.
 *
 * @par How every program starts
 * Whatever egpuctl itself was started with:
 * @verbatim
 *   arguments     its name, then the ones egpuctl passes, exactly as they are
 *   environment   PATH=/usr/bin and LC_ALL=C, nothing else (S2)
 *   folder        /
 *   input         /dev/null
 *   output        a pipe to egpuctl, or /dev/null (enum program_output)
 *   session       a session of its own, without a terminal, so egpuctl can stop the program
 *                 together with whatever it starts
 *   signals       none blocked, none ignored
 *   files         none open besides stdin, stdout and stderr
 * @endverbatim
 *
 * @par Time limits
 * Every run has a time limit (R1). At the limit the program, and whatever it started that is still
 * in its process group, gets SIGTERM, then SIGCONT, so that a stopped program can act on it; 2 s
 * later SIGKILL. A program still there 2 s after that is waiting in the kernel, where no signal
 * reaches it, as one stuck in a driver does: egpuctl leaves it running and goes on. A program that
 * couldn't start, or ran past its limit, is reported as a warning.
 *
 * @see program.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_PROGRAM_H
#define EGPUCTL_PROGRAM_H

#include <stddef.h>

/** @brief Every program egpuctl runs; program.c has their paths. */
enum program {
    /** journalctl --sync, which gets the journal onto the disk. */
    PROGRAM_JOURNALCTL,
    /** sync, run right after it, for whatever else isn't on the disk yet. */
    PROGRAM_SYNC,
    /** Loads the driver, and tells whether the driver's block works. */
    PROGRAM_MODPROBE,
    /** Waits for udev. */
    PROGRAM_UDEVADM,
    /** The GPU's numbers and clocks, and persistence mode. */
    PROGRAM_NVIDIA_SMI,
    /** Tells whether supergfxd is enabled or running. */
    PROGRAM_SYSTEMCTL,
    /** Rebuilds the GRUB menu. */
    PROGRAM_UPDATE_GRUB,
    /** The same, where update-grub is missing. */
    PROGRAM_GRUB_MKCONFIG,
};

/** @brief How many programs enum program names. */
constexpr unsigned PROGRAM_COUNT = PROGRAM_GRUB_MKCONFIG + 1;

/** @brief Where a program's output goes, as a shell would redirect it. */
enum program_output {
    /** stdout and stderr to /dev/null, as "cmd >/dev/null 2>&1". */
    PROGRAM_DISCARD,
    /** stdout kept, stderr to /dev/null, as "$(cmd 2>/dev/null)". */
    PROGRAM_STDOUT,
    /** Both kept, in the order written, as "$(cmd 2>&1)". */
    PROGRAM_STDOUT_STDERR,
};

/** @brief How a run ended. */
enum program_end {
    /** The program exited; status is its exit code. */
    PROGRAM_EXITED,
    /** A signal ended it, before its time limit; status is the signal. */
    PROGRAM_SIGNALED,
    /** It couldn't start; status is the error number (errno). */
    PROGRAM_NOT_STARTED,
    /** It ran past its time limit, then ended, by a signal or by itself. */
    PROGRAM_TIMED_OUT,
    /** It ran past its time limit and couldn't be stopped. */
    PROGRAM_ABANDONED,
};

/** @brief The most arguments egpuctl passes to a program. */
constexpr size_t PROGRAM_ARGS_MAX = 8;

/** @brief Room for all of a program's arguments with its name, each with its NUL. */
constexpr size_t PROGRAM_ARGS_SIZE = 1024;

/**
 * @brief The most output egpuctl keeps from one run, its NUL included: 64 KiB.
 *
 * @details modprobe's errors, nvidia-smi's numbers and the GRUB menu's rebuild log fit easily,
 * and so does nvidia-smi's list of the clocks the driver supports, about 18 KB on the user's
 * computer; more is read and dropped, and marked (C2). Every struct program_result is static, as it
 * is that large.
 */
constexpr size_t PROGRAM_OUTPUT_SIZE = 65536;

/** @brief How a run ended, and what the program printed. */
struct program_result {
    /** How it ended. */
    enum program_end end;
    /** The exit code, signal or error number, as enum program_end says; 0 for the others. */
    int status;
    /** The program printed more than output holds. */
    bool cut;
    /** The length of output, without its NUL. */
    size_t length;
    /** What it printed, as bash's $(...) gives it: no NUL bytes, no line breaks at the end. */
    char output[PROGRAM_OUTPUT_SIZE];
};

/**
 * @brief Runs @p program with @p args, and tells how it ended and what it printed.
 *
 * @details Starts the program as the file block says, sends its output where @p output says, and
 * follows it to its end or past @p limit (R1). A program that couldn't start, or ran past its
 * limit, is reported with output_warn(); how it ended by itself is for the caller to judge. It is
 * needed so that every program egpuctl runs is run the one safe way. It is used for every program
 * egpuctl runs; as it never stops egpuctl, output_fail() can use it too, to flush the journal.
 *
 * @param[in]  program  The program.
 * @param[in]  args     Its arguments, without its name, in a list that ends with nullptr.
 * @param[in]  output   Where its output goes.
 * @param[in]  limit    Its time limit, in seconds.
 * @param[out] result   Receives how it ended and what it printed.
 *
 * @retval true   It exited with 0.
 * @retval false  It exited with another code, a signal ended it, it couldn't start, or it ran past
 *                its limit; @p result says which.
 *
 * @warning Changes the system as the program does, such as modprobe loading the driver.
 */
[[nodiscard]] bool program_run(enum program program, const char *const args[], enum program_output output, unsigned limit, struct program_result *result);

/**
 * @brief Shows every line of what a program printed, each as a message.
 *
 * @details Shows each line with output_info(); a last line that was cut says so (C2). It is needed
 * so that what these programs print reaches the journal and the JSON too, not only the terminal.
 * It is used for what nvidia-smi printed in status and clock, and for what update-grub or
 * grub-mkconfig printed in system --prepare and --restore.
 *
 * @param[in] result  What program_run() gave.
 */
void program_show_output(const struct program_result *result);

/**
 * @brief Shows "Would run PROGRAM ARGS ...", as a plan's message.
 *
 * @details Shows the program's name and @p args as program_run() would pass them, with a space
 * between. They always fit; were they longer, the line would say it was cut (C2). It is needed so
 * that a plan shows the programs the command would run, with their arguments. It is used by the
 * plans of link --lock and clock.
 *
 * @param[in] program  The program.
 * @param[in] args     Its arguments, without its name, in a list that ends with nullptr.
 */
void program_would_run(enum program program, const char *const args[]);

/**
 * @brief Tells whether @p program is installed.
 *
 * @details Checks that the program's path leads to a regular file that egpuctl may execute. It is
 * needed because some programs are optional, such as nvidia-smi and update-grub, and a missing one
 * calls for a message of its own, not a failed start. It is used before running such a program.
 *
 * @param[in] program  The program.
 *
 * @retval true   Its path leads to a regular file egpuctl may execute.
 * @retval false  It doesn't.
 */
[[nodiscard]] bool program_installed(enum program program);

/**
 * @brief Gives @p program's name, such as "modprobe".
 *
 * @details Returns the name it is started with and named by in messages. It is needed to name the
 * program a command uses. It is used to say which program rebuilds the GRUB menu, and by the unit
 * tests' driver.
 *
 * @param[in] program  The program.
 *
 * @return The name, a string that lives as long as the program.
 */
[[nodiscard]] const char *program_name(enum program program);

/**
 * @brief Gives @p program's path, such as "/usr/bin/modprobe".
 *
 * @details Returns the absolute path it is started from (S4). It is needed so that the tests can
 * check every path. It is used by the unit tests' driver.
 *
 * @param[in] program  The program.
 *
 * @return The path, a string that lives as long as the program.
 */
[[nodiscard]] const char *program_path(enum program program);

#endif
