// program_driver.c - runs programs through program.c, for check_programs.py.
//
//   program_driver list
//   program_driver run PROGRAM discard|stdout|both LIMIT [ARG ...]
//
// list prints a line for each program egpuctl can run: its name, its path, and "installed" or
// "missing". run runs one, by its name, for at most LIMIT seconds, then prints how it went:
//
//   end exited 0        exited, signaled, not-started, timed-out or abandoned, and the status
//   ok yes              what program_run() returned
//   cut no              whether the output was cut
//   output 6f75740a65   the output, in hex
//   elapsed 12          how long program_run() took, in milliseconds
//
// What program_run() reports goes to stderr and the journal, as egpuctl's warnings do. Before a
// run, the driver leaves its own process as awkward as whoever starts egpuctl could: stdin
// closed, a file open that isn't closed on exec, SIGCHLD and SIGHUP ignored (and SIGPIPE, by
// output_init()), SIGINT and SIGTERM blocked. The program must see none of it.

#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "output.h"
#include "program.h"

static struct program_result result;   // static: it's over 8 KB
static int open_on_exec = -1;           // the file left open on purpose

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

static long long milliseconds(void)
{
    struct timespec t = {};
    (void)clock_gettime(CLOCK_MONOTONIC, &t);
    return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static void make_awkward(void)
{
    open_on_exec = open("/proc/version", O_RDONLY);
    if (open_on_exec < 0 || close(STDIN_FILENO) != 0) {
        exit(2);
    }
    struct sigaction ignore = { .sa_handler = SIG_IGN };
    sigemptyset(&ignore.sa_mask);
    sigset_t blocked;
    sigemptyset(&blocked);
    sigaddset(&blocked, SIGINT);
    sigaddset(&blocked, SIGTERM);
    if (sigaction(SIGCHLD, &ignore, nullptr) != 0 || sigaction(SIGHUP, &ignore, nullptr) != 0
        || sigprocmask(SIG_BLOCK, &blocked, nullptr) != 0) {
        exit(2);
    }
}

int main(int argc, char *argv[])
{
    output_init(false);
    if (argc == 2 && strcmp(argv[1], "list") == 0) {
        for (unsigned i = 0; i < PROGRAM_COUNT; i++) {
            printf("%s %s %s\n", program_name(i), program_path(i),
                   program_installed(i) ? "installed" : "missing");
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
    const bool ok = program_run(program, (const char *const *)&argv[5], output,
                                (unsigned)limit, &result);
    const long long elapsed = milliseconds() - started;

    printf("end %s %d\nok %s\ncut %s\noutput ", end_name(result.end), result.status,
           ok ? "yes" : "no", result.cut ? "yes" : "no");
    for (size_t i = 0; i < result.length; i++) {
        printf("%02x", (unsigned)(unsigned char)result.output[i]);
    }
    printf("\nelapsed %lld\n", elapsed);
    return 0;
}
