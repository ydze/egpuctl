/**
 * @file program_driver.c
 * @brief Runs programs through program.c and prints how each run went, for the check programs.
 *
 * @details With list, prints a line for each program egpuctl can run: its name, its path, and
 * "installed" or "missing". With run, runs one program by its name through program_run(), with a
 * time limit of LIMIT seconds, and prints how it ended, what program_run() returned, whether the
 * output was cut, the output in hex, and how long the run took. What program_run() reports goes to
 * stderr and the journal, as egpuctl's warnings do. Before a run, the driver leaves its own
 * process as awkward as whoever starts egpuctl could: stdin closed, a file open that isn't closed
 * on exec, SIGCHLD and SIGHUP ignored (and SIGPIPE, by output_init()), SIGINT and SIGTERM
 * blocked; the program must see none of it (S4). It is needed so that the check can see
 * program.c run the fake programs: their paths, what they start with, their output and the time
 * limits (R1). It runs only from check_programs.py, on fake systems, as CTest's test programs.
 *
 * @par Usage
 * @verbatim
 *   program_driver list
 *   program_driver run PROGRAM discard|stdout|both LIMIT [ARG ...]
 *
 *   end exited 0        exited, signaled, not-started, timed-out or abandoned, and the status
 *   ok yes              what program_run() returned
 *   cut no              whether the output was cut
 *   output 6f75740a65   the output, in hex
 *   elapsed 12          how long program_run() took, in milliseconds
 * @endverbatim
 * Exits with 0 once it has printed its lines, and with 2 on wrong usage, a program it doesn't
 * know, a LIMIT over an hour, or when it can't make its process awkward.
 *
 * @see program.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "output.h"
#include "program.h"

/** @brief What program_run() gives back; static, as it is 64 KB. */
static struct program_result result;

/** @brief The file left open across exec on purpose, which the program must not inherit (S4). */
static int open_on_exec = -1;

/**
 * @brief Gives the word the driver prints for how a program ended.
 *
 * @details Maps each enum program_end to a word of its own. It is needed so that the check reads
 * the end of a run by its name. It is used once per run.
 *
 * @param[in] end  How the program ended.
 *
 * @return "exited", "signaled", "not-started", "timed-out" or "abandoned"; "?" for a value the
 *         enum doesn't have.
 */
static const char *end_name(enum program_end end)
{
    switch (end) {
    case PROGRAM_EXITED: return "exited";
    case PROGRAM_SIGNALED: return "signaled";
    case PROGRAM_NOT_STARTED: return "not-started";
    case PROGRAM_TIMED_OUT: return "timed-out";
    case PROGRAM_ABANDONED: return "abandoned";
    }
    return "?";
}

/**
 * @brief Gives the time on the monotonic clock, in milliseconds.
 *
 * @details Reads CLOCK_MONOTONIC, which no change of the system's time moves. It is needed to
 * measure how long program_run() took, which the check compares with the time limits. It is used
 * right before and right after the run.
 *
 * @return Milliseconds since some fixed point in the past.
 */
static long long milliseconds(void)
{
    struct timespec t = {};
    (void)clock_gettime(CLOCK_MONOTONIC, &t);
    return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/**
 * @brief Leaves the driver's process as awkward as egpuctl's caller could, and exits if it can't.
 *
 * @details Opens a file without O_CLOEXEC, closes stdin, ignores SIGCHLD and SIGHUP, and blocks
 * SIGINT and SIGTERM. It is needed so that the check can see that program.c gives every program a
 * clean start whatever egpuctl was started with: stdin from /dev/null, no file but its own, and
 * every signal at its default and unblocked (S4). It is used right before the run.
 */
static void make_awkward(void)
{
    open_on_exec = open("/proc/version", O_RDONLY);
    if (open_on_exec < 0 || close(STDIN_FILENO) != 0) {
        exit(2);
    }
    struct sigaction ignore = {
        .sa_handler = SIG_IGN,
    };
    sigemptyset(&ignore.sa_mask);
    sigset_t blocked;
    sigemptyset(&blocked);
    sigaddset(&blocked, SIGINT);
    sigaddset(&blocked, SIGTERM);
    if (sigaction(SIGCHLD, &ignore, nullptr) != 0 || sigaction(SIGHUP, &ignore, nullptr) != 0 || sigprocmask(SIG_BLOCK, &blocked, nullptr) != 0) {
        exit(2);
    }
}

/**
 * @brief Lists the programs, or runs one and prints how it went.
 *
 * @details Takes the program by its name, the output mode and the time limit, makes the process
 * awkward, then runs the program with the rest of the arguments and prints the five lines. It is
 * needed as the driver's program. It runs once per case of the check programs.
 *
 * @param[in] argc  Number of arguments, the program's name included.
 * @param[in] argv  list, or run and the program, the output mode, the limit and its arguments.
 *
 * @retval 0  The list, or the run's lines, were printed.
 * @retval 2  Wrong usage, a program it doesn't know, or a limit over an hour; make_awkward() exits
 *            with it too, when it can't make the process awkward.
 */
int main(int argc, char *argv[])
{
    output_init(false);
    if (argc == 2 && strcmp(argv[1], "list") == 0) {
        for (unsigned i = 0; i < PROGRAM_COUNT; i++) {
            printf("%s %s %s\n", program_name(i), program_path(i), program_installed(i) ? "installed" : "missing");
        }
        return 0;
    }
    if (argc < 5 || strcmp(argv[1], "run") != 0) {
        return 2;
    }

    unsigned program = 0;
    while (program < PROGRAM_COUNT && strcmp(program_name(program), argv[2]) != 0) {
        program++;
    }
    enum program_output output = PROGRAM_DISCARD;
    if (strcmp(argv[3], "stdout") == 0) {
        output = PROGRAM_STDOUT;
    } else if (strcmp(argv[3], "both") == 0) {
        output = PROGRAM_STDOUT_STDERR;
    } else if (strcmp(argv[3], "discard") != 0) {
        return 2;
    }
    char *end = nullptr;
    const unsigned long limit = strtoul(argv[4], &end, 10);
    if (program == PROGRAM_COUNT || *end != '\0' || limit > 3600) {
        return 2;
    }

    make_awkward();
    const long long started = milliseconds();
    const bool ok = program_run(program, (const char *const *)&argv[5], output, (unsigned)limit, &result);
    const long long elapsed = milliseconds() - started;

    printf("end %s %d\nok %s\ncut %s\noutput ", end_name(result.end), result.status, ok ? "yes" : "no", result.cut ? "yes" : "no");
    for (size_t i = 0; i < result.length; i++) {
        printf("%02x", (unsigned)(unsigned char)result.output[i]);
    }
    printf("\nelapsed %lld\n", elapsed);
    return 0;
}
