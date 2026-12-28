/**
 * @file program.h
 * @brief Other programs, run safely: by absolute path, in a fixed environment, with a time limit
 * (S4, R1).
 *
 * @details Runs the programs of enum program, and only those, keeps what each one printed, and
 * tells how it ended; how each starts, and what happens at its time limit, is in
 * docs/helper/programs.md. This care is needed because egpuctl runs as root: whatever it was
 * started with must not change which program runs or how, and a program that hangs, as one stuck in
 * a driver does, must not hang egpuctl. It is used to load the driver and wait for udev, to ask
 * systemctl and modprobe, to run nvidia-smi, to rebuild the GRUB menu, and to get the journal onto
 * the disk.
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
 * @details More is read and dropped, and marked (C2, docs/helper/programs.md). Every struct
 * program_result is static, as it is that large.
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
 * @details It never stops egpuctl: a program that couldn't start, or ran past its limit, is
 * reported as a warning (R1), and how it ended by itself is for the caller to judge. It is needed
 * so that every program egpuctl runs is run the one safe way (docs/helper/programs.md). It is used
 * for every one of them, when egpuctl fails too, to get the journal onto the disk.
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
 * @details A last line that was cut says so (C2). It is needed so that what these programs print
 * reaches the journal and the JSON too, not only the terminal. It is used for what nvidia-smi
 * printed in status and clock, and for the rebuild of the GRUB menu.
 *
 * @param[in] result  What program_run() gave.
 */
void program_show_output(const struct program_result *result);

/**
 * @brief Shows "Would run PROGRAM ARGS ...", as a plan's message.
 *
 * @details The arguments always fit; were they longer, the line would say it was cut (C2). It is
 * needed so that a plan shows the programs the command would run, with their arguments. It is used
 * by the plans of link --lock and clock.
 *
 * @param[in] program  The program.
 * @param[in] args     Its arguments, without its name, in a list that ends with nullptr.
 */
void program_would_run(enum program program, const char *const args[]);

/**
 * @brief Tells whether @p program is installed.
 *
 * @details It is needed because some programs are optional, such as nvidia-smi and update-grub, and
 * a missing one calls for a message of its own, not a failed start. It is used before running such
 * a program.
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
 * @details It is needed to name the program a command uses in a message. It is used to say which
 * program rebuilds the GRUB menu.
 *
 * @param[in] program  The program.
 *
 * @return The name, a string that lives as long as the program.
 */
[[nodiscard]] const char *program_name(enum program program);

/**
 * @brief Gives @p program's path, such as "/usr/bin/modprobe".
 *
 * @details It is needed so that the tests can check that every path is absolute and the right one
 * (S4). It is used by them alone.
 *
 * @param[in] program  The program.
 *
 * @return The path, a string that lives as long as the program.
 */
[[nodiscard]] const char *program_path(enum program program);

#endif
