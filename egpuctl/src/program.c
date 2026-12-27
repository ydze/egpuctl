/**
 * @file program.c
 * @brief Implementation of program.h: programs started with pidfd_spawn(), and followed through
 * their process file descriptor.
 *
 * @details Implements program.h with glibc's pidfd_spawn(), poll() and waitid(). A run builds the
 * program's arguments in a buffer of its own, sets up its files, folder, session and signals, and
 * starts it; then it waits on the process's descriptor and on the pipe of its output together,
 * until the program ends or its time limit passes, when the program's process group is stopped
 * step by step. Keeping all of this in one file is needed so that a review finds the rules for
 * other programs, S4's and R1's, in one place, and no caller can start a program another way. It
 * runs whenever egpuctl runs a program.
 *
 * @see program.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "program.h"

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdint.h>
#include <string.h>
#include <sys/pidfd.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include "output.h"
#include "texts.h"

/** @brief Number of elements in an array, worked out at compile time. */
#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

/** @brief A program's name and its absolute path. */
struct program_info {
    /** Its first argument, as a shell passes it, and its name in messages. */
    const char *name;
    /** Its absolute path (S4). */
    const char *path;
};

/**
 * @brief Every program egpuctl runs, by its absolute path (S4), one row per value of enum program.
 *
 * @details On Manjaro, /bin, /sbin and /usr/sbin all lead to /usr/bin. modprobe needs its name as
 * its first argument: /usr/bin/modprobe is a link to kmod, which acts by the name it was started
 * as.
 */
static const struct program_info programs[] = {
    [PROGRAM_JOURNALCTL] = {
        .name = "journalctl",
        .path = "/usr/bin/journalctl",
    },
    [PROGRAM_SYNC] = {
        .name = "sync",
        .path = "/usr/bin/sync",
    },
    [PROGRAM_MODPROBE] = {
        .name = "modprobe",
        .path = "/usr/bin/modprobe",
    },
    [PROGRAM_UDEVADM] = {
        .name = "udevadm",
        .path = "/usr/bin/udevadm",
    },
    [PROGRAM_NVIDIA_SMI] = {
        .name = "nvidia-smi",
        .path = "/usr/bin/nvidia-smi",
    },
    [PROGRAM_SYSTEMCTL] = {
        .name = "systemctl",
        .path = "/usr/bin/systemctl",
    },
    [PROGRAM_UPDATE_GRUB] = {
        .name = "update-grub",
        .path = "/usr/bin/update-grub",
    },
    [PROGRAM_GRUB_MKCONFIG] = {
        .name = "grub-mkconfig",
        .path = "/usr/bin/grub-mkconfig",
    },
};
static_assert(ARRAY_SIZE(programs) == PROGRAM_COUNT, "a row for every program");

/**
 * @name Environment
 * The whole environment of every program (S4). PATH is for the programs that are scripts:
 * update-grub runs grub-mkconfig, which runs many more. LC_ALL=C, so their messages and numbers
 * are the same whatever the system's language. pidfd_spawn() wants the strings writable.
 */
/** @{ */
static char path_variable[] = "PATH=/usr/bin";
static char locale_variable[] = "LC_ALL=C";
static char *const environment[] = { path_variable, locale_variable, nullptr };
/** @} */

/** @brief Where a program's input comes from, and its output goes when it is discarded. */
static constexpr char DEV_NULL[] = "/dev/null";

/**
 * @name Grace periods
 * Past the time limit, in milliseconds: from SIGTERM to SIGKILL, then from SIGKILL to giving up.
 */
/** @{ */
static constexpr int64_t TERM_GRACE = 2000;
static constexpr int64_t KILL_GRACE = 2000;
/** @} */

/**
 * @brief The most reads of what is left in the pipe once the program has ended.
 *
 * @details More than a full pipe needs; there is a limit because a process that left the program's
 * group could go on writing.
 */
static constexpr unsigned FINAL_READS = 256;

/**
 * @brief Gives the time in milliseconds on the monotonic clock.
 *
 * @details Reads CLOCK_MONOTONIC, which a change of the system time doesn't move. It is needed so
 * that a time limit holds however the clock is set meanwhile. It is used to set and check the
 * deadlines of a run.
 *
 * @return Milliseconds since an unspecified start, such as the boot.
 */
[[nodiscard]] static int64_t now(void)
{
    struct timespec t = {};
    (void)clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/**
 * @brief Builds the arguments of one run: the program's @p name, then @p args.
 *
 * @details Copies each argument into @p storage, because pidfd_spawn() wants them writable, and
 * ends the list with nullptr. It is needed so that the arguments are passed exactly as given, and
 * a list too long for its buffers is an error, not cut short (C2). It is used before each start.
 *
 * @param[in]  name     The program's name, its first argument.
 * @param[in]  args     The arguments egpuctl passes, in a list that ends with nullptr.
 * @param[out] storage  Receives the arguments' text.
 * @param[out] argv     Receives the list for pidfd_spawn(), pointing into @p storage.
 *
 * @retval true   The list is in @p argv.
 * @retval false  There are more than PROGRAM_ARGS_MAX arguments, or they don't fit @p storage.
 */
[[nodiscard]] static bool build_argv(const char *name, const char *const args[], char storage[static PROGRAM_ARGS_SIZE], char *argv[static PROGRAM_ARGS_MAX + 2])
{
    size_t used = 0;
    for (size_t i = 0; i < PROGRAM_ARGS_MAX + 2; i++) {
        const char *arg = i == 0 ? name : args[i - 1];
        if (arg == nullptr) {
            argv[i] = nullptr;
            return true;
        }
        const size_t size = strlen(arg) + 1;
        if (i == PROGRAM_ARGS_MAX + 1 || size > PROGRAM_ARGS_SIZE - used) {
            // The last place is for the nullptr.
            return false;
        }
        argv[i] = memcpy(&storage[used], arg, size);
        used += size;
    }
    // Not reached: the loop's last round returns.
    return false;
}

/**
 * @brief Sets up how the program starts, as the file block of program.h lists it.
 *
 * @details Sets its input to /dev/null; its output to the pipe or /dev/null, and its errors to
 * /dev/null or where its output goes, as @p output says; its folder to /; every other file
 * closed; no signal blocked and every one at its default; and a session of its own. It is needed
 * so that nothing egpuctl was started with reaches the program. It is used before each start.
 *
 * @param[in,out] actions     The file actions to add to.
 * @param[in,out] attributes  The attributes to set.
 * @param[in]     output      Where the program's output goes.
 * @param[in]     pipe_end    The pipe's end the program writes to, or -1 when its output is
 *                            discarded.
 *
 * @return 0, or the error number of the first step that failed.
 */
[[nodiscard]] static int prepare(posix_spawn_file_actions_t *actions, posix_spawnattr_t *attributes, enum program_output output, int pipe_end)
{
    int error = posix_spawn_file_actions_addopen(actions, STDIN_FILENO, DEV_NULL, O_RDONLY, 0);
    // stdout: the pipe, or /dev/null. Then stderr: /dev/null, or where stdout goes.
    if (error == 0) {
        error = output == PROGRAM_DISCARD ? posix_spawn_file_actions_addopen(actions, STDOUT_FILENO, DEV_NULL, O_WRONLY, 0) : posix_spawn_file_actions_adddup2(actions, pipe_end, STDOUT_FILENO);
    }
    if (error == 0) {
        error = output == PROGRAM_STDOUT ? posix_spawn_file_actions_addopen(actions, STDERR_FILENO, DEV_NULL, O_WRONLY, 0) : posix_spawn_file_actions_adddup2(actions, STDOUT_FILENO, STDERR_FILENO);
    }
    if (error == 0) {
        error = posix_spawn_file_actions_addchdir_np(actions, "/");
    }
    if (error == 0) {
        // Every other file egpuctl has open, the pipe's own two ends included.
        error = posix_spawn_file_actions_addclosefrom_np(actions, STDERR_FILENO + 1);
    }

    sigset_t none;
    sigset_t every;
    (void)sigemptyset(&none);
    (void)sigfillset(&every);
    if (error == 0) {
        error = posix_spawnattr_setsigmask(attributes, &none);
    }
    if (error == 0) {
        error = posix_spawnattr_setsigdefault(attributes, &every);
    }
    if (error == 0) {
        error = posix_spawnattr_setflags(attributes, (short)(POSIX_SPAWN_SETSID | POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETSIGDEF));
    }
    return error;
}

/**
 * @brief Starts the program, its output into a pipe unless it is discarded.
 *
 * @details Makes the pipe, with egpuctl's end not blocking and the program's end as programs
 * expect it, sets up the start with prepare(), and starts the program with pidfd_spawn(). It is
 * needed to get the process's file descriptor, through which egpuctl waits for the program and
 * signals it. It is used once per run, after build_argv().
 *
 * @param[in]  info    The program's name and path.
 * @param[in]  argv    Its arguments, as build_argv() built them.
 * @param[in]  output  Where its output goes.
 * @param[out] out     Receives the pipe's end to read, or -1 when the output is discarded; set
 *                     only on success.
 * @param[out] result  Receives in status the error number when the program didn't start.
 *
 * @return The process's file descriptor, or -1 if the program didn't start.
 */
[[nodiscard]] static int start(const struct program_info *info, char *const argv[], enum program_output output, int *out, struct program_result *result)
{
    int ends[2] = { -1, -1 };
    const bool piped = output != PROGRAM_DISCARD;
    if (piped) {
        // egpuctl's end doesn't block; the program's end stays as programs expect it.
        if (pipe2(ends, O_CLOEXEC) != 0) {
            result->status = errno;
            return -1;
        }
        if (fcntl(ends[0], F_SETFL, O_NONBLOCK) != 0) {
            result->status = errno;
            (void)close(ends[0]);
            (void)close(ends[1]);
            return -1;
        }
    }

    int pidfd = -1;
    posix_spawn_file_actions_t actions;
    posix_spawnattr_t attributes;
    int error = posix_spawn_file_actions_init(&actions);
    if (error == 0) {
        error = posix_spawnattr_init(&attributes);
        if (error == 0) {
            error = prepare(&actions, &attributes, output, ends[1]);
            if (error == 0) {
                error = pidfd_spawn(&pidfd, info->path, &actions, &attributes, argv, environment);
            }
            (void)posix_spawnattr_destroy(&attributes);
        }
        (void)posix_spawn_file_actions_destroy(&actions);
    }
    if (piped) {
        // The program's end: egpuctl only reads.
        (void)close(ends[1]);
    }
    if (error != 0) {
        if (piped) {
            (void)close(ends[0]);
        }
        result->status = error;
        return -1;
    }
    *out = ends[0];
    return pidfd;
}

/** @brief What a read of the program's output found. */
enum reading {
    /** Output, and maybe more to come. */
    READ_SOME,
    /** Nothing for now. */
    READ_NOTHING,
    /** The output has ended: every writer is gone, or the pipe failed. */
    READ_END,
};

/**
 * @brief Keeps @p chunk of the program's output in @p result.
 *
 * @details Appends the chunk without its NUL bytes, as bash's $(...) drops them. What doesn't fit
 * is dropped too, and marked (C2). It is needed so that the output reads whole as a C string, no
 * NUL byte cutting it short, and a program can't overrun the buffer. It is used for every chunk
 * read.
 *
 * @param[in,out] result  Holds the output so far.
 * @param[in]     chunk   What was read.
 * @param[in]     length  How many bytes were read.
 */
static void keep(struct program_result *result, const char *chunk, size_t length)
{
    for (size_t i = 0; i < length; i++) {
        if (chunk[i] == '\0') {
            continue;
        }
        if (result->length == sizeof result->output - 1) {
            result->cut = true;
            return;
        }
        result->output[result->length++] = chunk[i];
    }
}

/**
 * @brief Reads one chunk of the program's output.
 *
 * @details Reads what is in the pipe now and keeps it; @p out doesn't block, so neither does
 * this. It is needed so that egpuctl can read the output while it watches the time limit. It is
 * used whenever poll() says the pipe has something, and to read what is left once the program has
 * ended.
 *
 * @param[in]     out     The pipe's end to read.
 * @param[in,out] result  Holds the output so far.
 *
 * @retval READ_SOME     Something was read; more may come.
 * @retval READ_NOTHING  Nothing is there for now.
 * @retval READ_END      The output has ended, or the pipe failed.
 */
[[nodiscard]] static enum reading read_output(int out, struct program_result *result)
{
    char chunk[4096];
    for (;;) {
        const ssize_t n = read(out, chunk, sizeof chunk);
        if (n > 0) {
            keep(result, chunk, (size_t)n);
            return READ_SOME;
        }
        if (n < 0 && errno == EINTR) {
            continue;
        }
        return n < 0 && errno == EAGAIN ? READ_NOTHING : READ_END;
    }
}

/**
 * @brief Sends @p sig to the program's process group.
 *
 * @details Signals the program, and whatever it started that stayed in its group, through the
 * process's file descriptor. That there is nobody left (ESRCH) doesn't matter. It is needed so
 * that stopping a program stops what it started too. It is used past the time limit, and once the
 * program has ended.
 *
 * @param[in] pidfd  The process's file descriptor.
 * @param[in] sig    The signal.
 */
static void signal_group(int pidfd, int sig)
{
    (void)pidfd_send_signal(pidfd, sig, nullptr, PIDFD_SIGNAL_PROCESS_GROUP);
}

/**
 * @brief Finishes a run once the program has ended.
 *
 * @details Kills whatever the program left running in its group, so that it can't run on without
 * a time limit; then takes the exit status and what is left of the output. It is needed so that a
 * run leaves nothing behind and @p result says how it ended. It is used once the process's
 * descriptor says the program has ended.
 *
 * @param[in]  pidfd       The process's file descriptor.
 * @param[in]  out         The pipe's end to read, or -1.
 * @param[in]  past_limit  Whether the program ran past its time limit.
 * @param[out] result      Receives how the program ended, and the rest of its output.
 */
static void ended(int pidfd, int out, bool past_limit, struct program_result *result)
{
    signal_group(pidfd, SIGKILL);
    siginfo_t info = {};
    // WNOHANG: never wait here. The descriptor said the program ended, so its status is there.
    while (waitid(P_PIDFD, (id_t)pidfd, &info, WEXITED | WNOHANG) != 0 && errno == EINTR) {
    }
    for (unsigned i = 0; out >= 0 && i < FINAL_READS; i++) {
        if (read_output(out, result) != READ_SOME) {
            break;
        }
    }
    if (past_limit) {
        result->end = PROGRAM_TIMED_OUT;
    } else if (info.si_code == CLD_EXITED) {
        result->end = PROGRAM_EXITED;
        result->status = info.si_status;
    } else {
        // CLD_KILLED or CLD_DUMPED. Had waitid() failed, which it can't here, the status
        // would be 0: no signal, but no success either.
        result->end = PROGRAM_SIGNALED;
        result->status = info.si_status;
    }
}

/**
 * @brief Follows the program to its end, reading its output as it comes (R1).
 *
 * @details Waits on the process's descriptor and the pipe together. Past the time limit it sends
 * SIGTERM and SIGCONT, after TERM_GRACE SIGKILL, and after KILL_GRACE it gives up on a program
 * that waits in the kernel. It closes both descriptors at the end. It is needed so that no program
 * can hang egpuctl, and its output can't fill the pipe and stall it. It is used once per run, after
 * the program has started.
 *
 * @param[in]  pidfd   The process's file descriptor.
 * @param[in]  out     The pipe's end to read, or -1.
 * @param[in]  limit   The time limit, in seconds.
 * @param[out] result  Receives how the program ended and what it printed.
 */
static void follow(int pidfd, int out, unsigned limit, struct program_result *result)
{
    enum { RUNNING, TERMINATING, KILLING } phase = RUNNING;
    int64_t deadline = now() + (int64_t)limit * 1000;
    for (;;) {
        const int64_t left = deadline - now();
        if (left <= 0) {
            if (phase == RUNNING) {
                signal_group(pidfd, SIGTERM);
                // A stopped program can't act on SIGTERM.
                signal_group(pidfd, SIGCONT);
                phase = TERMINATING;
                deadline = now() + TERM_GRACE;
            } else if (phase == TERMINATING) {
                signal_group(pidfd, SIGKILL);
                phase = KILLING;
                deadline = now() + KILL_GRACE;
            } else {
                // Still there after SIGKILL: it waits in the kernel, which ends it once that
                // wait is over, if ever. egpuctl goes on without it.
                result->end = PROGRAM_ABANDONED;
                break;
            }
            continue;
        }

        struct pollfd fds[] = {
            // Readable once the program has ended.
            {
                .fd = pidfd,
                .events = POLLIN,
            },
            {
                .fd = out,
                .events = POLLIN,
            },
        };
        // A poll() that failed is simply tried again: the time limit still holds.
        if (poll(fds, out >= 0 ? 2u : 1u, (int)(left < INT_MAX ? left : INT_MAX)) <= 0) {
            continue;
        }
        if (out >= 0 && fds[1].revents != 0 && read_output(out, result) == READ_END) {
            (void)close(out);
            out = -1;
        }
        if (fds[0].revents != 0) {
            ended(pidfd, out, phase != RUNNING, result);
            break;
        }
    }
    if (out >= 0) {
        (void)close(out);
    }
    (void)close(pidfd);
}

/**
 * @brief Reports what egpuctl must say of a run (R1): that the program didn't start, or ran past
 * its limit.
 *
 * @details Warns with the program's name and the reason or the limit; how a program ended by
 * itself is for the caller to judge. It is needed so that every such run is reported the same
 * way, whoever ran it. It is used at the end of every run.
 *
 * @param[in] info    The program's name and path.
 * @param[in] result  How the run ended.
 * @param[in] limit   The time limit, in seconds.
 */
static void report(const struct program_info *info, const struct program_result *result, unsigned limit)
{
    switch (result->end) {
    case PROGRAM_EXITED:
    case PROGRAM_SIGNALED:
        break;
    case PROGRAM_NOT_STARTED:
        output_warn(TXT_PROGRAM_NOT_STARTED, info->name, strerror(result->status));
        break;
    case PROGRAM_TIMED_OUT:
        output_warn(TXT_PROGRAM_TIMED_OUT, info->name, limit);
        break;
    case PROGRAM_ABANDONED:
        output_warn(TXT_PROGRAM_ABANDONED, info->name, limit);
        break;
    }
}

bool program_run(enum program program, const char *const args[], enum program_output output, unsigned limit, struct program_result *result)
{
    const struct program_info *info = &programs[program];
    result->end = PROGRAM_NOT_STARTED;
    result->status = 0;
    result->cut = false;
    result->length = 0;

    // Had whoever started egpuctl ignored SIGCHLD, egpuctl would have inherited that, and the
    // kernel would reap the program at once: egpuctl couldn't learn how it ended.
    struct sigaction default_action = {
        .sa_handler = SIG_DFL,
    };
    (void)sigemptyset(&default_action.sa_mask);
    (void)sigaction(SIGCHLD, &default_action, nullptr);

    char storage[PROGRAM_ARGS_SIZE];
    char *argv[PROGRAM_ARGS_MAX + 2];
    int out = -1;
    int pidfd = -1;
    if (build_argv(info->name, args, storage, argv)) {
        pidfd = start(info, argv, output, &out, result);
    } else {
        // More than egpuctl ever passes.
        result->status = E2BIG;
    }
    if (pidfd >= 0) {
        follow(pidfd, out, limit, result);
    }

    // The line breaks at its end go, as bash's $(...) removes them.
    while (result->length > 0 && result->output[result->length - 1] == '\n') {
        result->length--;
    }
    result->output[result->length] = '\0';
    report(info, result, limit);
    return result->end == PROGRAM_EXITED && result->status == 0;
}

void program_show_output(const struct program_result *result)
{
    const char *line = result->output;
    const char *end = &result->output[result->length];
    while (line < end) {
        const char *newline = memchr(line, '\n', (size_t)(end - line));
        const char *stop = newline != nullptr ? newline : end;
        // At most PROGRAM_OUTPUT_SIZE.
        const int length = (int)(stop - line);
        if (newline == nullptr && result->cut) {
            output_info("%.*s" TXT_OUTPUT_CUT, length, line);
        } else {
            output_info("%.*s", length, line);
        }
        line = stop + 1;
    }
}

void program_would_run(enum program program, const char *const args[])
{
    char command[PROGRAM_ARGS_SIZE];
    size_t used = 0;
    bool cut = false;
    for (size_t i = 0;; i++) {
        const char *part = i == 0 ? programs[program].name : args[i - 1];
        if (part == nullptr) {
            break;
        }
        const size_t length = strlen(part);
        const size_t space = i > 0 ? 1 : 0;
        if (used + space + length >= sizeof command) {
            cut = true;
            break;
        }
        if (space > 0) {
            command[used++] = ' ';
        }
        memcpy(&command[used], part, length);
        used += length;
    }
    command[used] = '\0';
    if (cut) {
        output_info(TXT_PROGRAM_WOULD_RUN TXT_OUTPUT_CUT, command);
    } else {
        output_info(TXT_PROGRAM_WOULD_RUN, command);
    }
}

bool program_installed(enum program program)
{
    // As bash's "command -v": a regular file that egpuctl may execute. The kernel says no, too,
    // when it lies on a file system mounted noexec.
    const char *path = programs[program].path;
    struct stat st;
    return stat(path, &st) == 0 && S_ISREG(st.st_mode) && faccessat(AT_FDCWD, path, X_OK, AT_EACCESS) == 0;
}

const char *program_name(enum program program)
{
    return programs[program].name;
}

const char *program_path(enum program program)
{
    return programs[program].path;
}
