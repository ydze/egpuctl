// program.c - other programs, run safely. See program.h.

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

#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

// Every program egpuctl runs, by its absolute path (S4); on Manjaro, /bin, /sbin and /usr/sbin
// all lead to /usr/bin. The name is the program's first argument, as a shell passes it, and its
// name in messages. modprobe needs it: /usr/bin/modprobe is a link to kmod, which acts by the
// name it was started as.
static const struct program_info {
    const char *name;
    const char *path;
} programs[] = {
    [PROGRAM_JOURNALCTL] = { "journalctl", "/usr/bin/journalctl" },
    [PROGRAM_SYNC] = { "sync", "/usr/bin/sync" },
    [PROGRAM_MODPROBE] = { "modprobe", "/usr/bin/modprobe" },
    [PROGRAM_UDEVADM] = { "udevadm", "/usr/bin/udevadm" },
    [PROGRAM_NVIDIA_SMI] = { "nvidia-smi", "/usr/bin/nvidia-smi" },
    [PROGRAM_SYSTEMCTL] = { "systemctl", "/usr/bin/systemctl" },
    [PROGRAM_UPDATE_GRUB] = { "update-grub", "/usr/bin/update-grub" },
    [PROGRAM_GRUB_MKCONFIG] = { "grub-mkconfig", "/usr/bin/grub-mkconfig" },
};
static_assert(ARRAY_SIZE(programs) == PROGRAM_COUNT, "a row for every program");

// The whole environment of every program (S2). PATH is for the programs that are scripts:
// update-grub runs grub-mkconfig, which runs many more. LC_ALL=C, so their messages and numbers
// are the same whatever the system's language. pidfd_spawn() wants the strings writable.
static char path_variable[] = "PATH=/usr/bin";
static char locale_variable[] = "LC_ALL=C";
static char *const environment[] = { path_variable, locale_variable, nullptr };

static constexpr char DEV_NULL[] = "/dev/null";

// Past the time limit: from SIGTERM to SIGKILL, and from SIGKILL to giving up, in milliseconds
static constexpr int64_t TERM_GRACE = 2000;
static constexpr int64_t KILL_GRACE = 2000;

// The most reads of what is left in the pipe once the program has ended: a full pipe's worth
static constexpr unsigned FINAL_READS = 256;

// Milliseconds on the monotonic clock, which a change of the system time doesn't move
[[nodiscard]] static int64_t now(void)
{
    struct timespec t = {};
    (void)clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

// The arguments of one run: the program's NAME, then ARGS, copied into STORAGE because
// pidfd_spawn() wants them writable. False if there are more than PROGRAM_ARGS_MAX, or they
// don't fit STORAGE (C2).
[[nodiscard]] static bool build_argv(const char *name, const char *const args[],
                                     char storage[static PROGRAM_ARGS_SIZE],
                                     char *argv[static PROGRAM_ARGS_MAX + 2])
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
            return false;   // the last place is for the nullptr
        }
        argv[i] = memcpy(&storage[used], arg, size);
        used += size;
    }
    return false;   // not reached: the loop's last round returns
}

// How the program starts, as program.h lists it. 0, or an error number.
[[nodiscard]] static int prepare(posix_spawn_file_actions_t *actions,
                                 posix_spawnattr_t *attributes, enum program_output output,
                                 int pipe_end)
{
    int error = posix_spawn_file_actions_addopen(actions, STDIN_FILENO, DEV_NULL, O_RDONLY, 0);
    // stdout: the pipe, or /dev/null. Then stderr: /dev/null, or where stdout goes.
    if (error == 0) {
        error = output == PROGRAM_DISCARD
                    ? posix_spawn_file_actions_addopen(actions, STDOUT_FILENO, DEV_NULL,
                                                       O_WRONLY, 0)
                    : posix_spawn_file_actions_adddup2(actions, pipe_end, STDOUT_FILENO);
    }
    if (error == 0) {
        error = output == PROGRAM_STDOUT
                    ? posix_spawn_file_actions_addopen(actions, STDERR_FILENO, DEV_NULL,
                                                       O_WRONLY, 0)
                    : posix_spawn_file_actions_adddup2(actions, STDOUT_FILENO, STDERR_FILENO);
    }
    if (error == 0) {
        error = posix_spawn_file_actions_addchdir_np(actions, "/");
    }
    if (error == 0) {
        // Every other file egpuctl has open, the pipe's own two ends included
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
        error = posix_spawnattr_setflags(
            attributes, (short)(POSIX_SPAWN_SETSID | POSIX_SPAWN_SETSIGMASK
                                | POSIX_SPAWN_SETSIGDEF));
    }
    return error;
}

// Starts the program, its output into a pipe unless it is discarded. Gives the process's file
// descriptor, and in OUT the pipe's end to read, or -1; or -1 with RESULT saying why it didn't
// start.
[[nodiscard]] static int start(const struct program_info *info, char *const argv[],
                               enum program_output output, int *out,
                               struct program_result *result)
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
        (void)close(ends[1]);   // the program's end: egpuctl only reads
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

// What a read of the program's output found
enum reading {
    READ_SOME,      // output, and maybe more to come
    READ_NOTHING,   // nothing for now
    READ_END,       // the output has ended: every writer is gone, or the pipe failed
};

// Keeps CHUNK of the program's output, without NUL bytes, as bash's $(...) drops them. What
// doesn't fit is dropped too, and marked (C2).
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

// Reads one chunk of the program's output. OUT doesn't block, so neither does this.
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

// Sends SIG to the program's process group: the program, and whatever it started that stayed
// in it. That there is nobody left (ESRCH) doesn't matter.
static void signal_group(int pidfd, int sig)
{
    (void)pidfd_send_signal(pidfd, sig, nullptr, PIDFD_SIGNAL_PROCESS_GROUP);
}

// The program has ended. Whatever it left running goes too, so it can't run on without a time
// limit; then egpuctl takes the exit status and what is left of the output.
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

// Follows the program to its end, reading its output as it comes; or past its time limit,
// until it is stopped or given up (R1).
static void follow(int pidfd, int out, unsigned limit, struct program_result *result)
{
    enum { RUNNING, TERMINATING, KILLING } phase = RUNNING;
    int64_t deadline = now() + (int64_t)limit * 1000;
    for (;;) {
        const int64_t left = deadline - now();
        if (left <= 0) {
            if (phase == RUNNING) {
                signal_group(pidfd, SIGTERM);
                signal_group(pidfd, SIGCONT);   // a stopped program can't act on SIGTERM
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
            { .fd = pidfd, .events = POLLIN },   // readable once the program has ended
            { .fd = out, .events = POLLIN },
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

// Reports what egpuctl must say of a run (R1): that the program didn't start, or ran past its
// limit. How it ended by itself is for the caller to judge.
static void report(const struct program_info *info, const struct program_result *result,
                   unsigned limit)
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

bool program_run(enum program program, const char *const args[], enum program_output output,
                 unsigned limit, struct program_result *result)
{
    const struct program_info *info = &programs[program];
    result->end = PROGRAM_NOT_STARTED;
    result->status = 0;
    result->cut = false;
    result->length = 0;

    // Had whoever started egpuctl ignored SIGCHLD, egpuctl would have inherited that, and the
    // kernel would reap the program at once: egpuctl couldn't learn how it ended.
    struct sigaction default_action = { .sa_handler = SIG_DFL };
    (void)sigemptyset(&default_action.sa_mask);
    (void)sigaction(SIGCHLD, &default_action, nullptr);

    char storage[PROGRAM_ARGS_SIZE];
    char *argv[PROGRAM_ARGS_MAX + 2];
    int out = -1;
    int pidfd = -1;
    if (build_argv(info->name, args, storage, argv)) {
        pidfd = start(info, argv, output, &out, result);
    } else {
        result->status = E2BIG;   // more than egpuctl ever passes
    }
    if (pidfd >= 0) {
        follow(pidfd, out, limit, result);
    }

    while (result->length > 0 && result->output[result->length - 1] == '\n') {
        result->length--;   // as bash's $(...) removes them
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
        const int length = (int)(stop - line);   // at most PROGRAM_OUTPUT_SIZE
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
    return stat(path, &st) == 0 && S_ISREG(st.st_mode)
           && faccessat(AT_FDCWD, path, X_OK, AT_EACCESS) == 0;
}

const char *program_name(enum program program)
{
    return programs[program].name;
}

const char *program_path(enum program program)
{
    return programs[program].path;
}
