// signals.c - Ctrl+C and the termination signals, held (R3). See signals.h.

#include "signals.h"

#include <signal.h>
#include <stddef.h>

#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

// The signals held: Ctrl+C and those that ask a program to end, by the names a message gives them
static const struct {
    int number;
    const char *name;
} HELD[] = {
    { SIGINT, "SIGINT" }, { SIGTERM, "SIGTERM" }, { SIGHUP, "SIGHUP" }, { SIGQUIT, "SIGQUIT" },
};

static bool holding;
static sigset_t mask_before;   // the signals blocked before signals_hold()

void signals_hold(void)
{
    sigset_t held;
    (void)sigemptyset(&held);
    for (size_t i = 0; i < ARRAY_SIZE(HELD); i++) {
        (void)sigaddset(&held, HELD[i].number);
    }
    (void)sigprocmask(SIG_BLOCK, &held, &mask_before);
    holding = true;
}

const char *signals_held(void)
{
    if (!holding) {
        return nullptr;
    }
    sigset_t pending;
    (void)sigemptyset(&pending);
    (void)sigpending(&pending);
    for (size_t i = 0; i < ARRAY_SIZE(HELD); i++) {
        const int number = HELD[i].number;
        // The kernel keeps a blocked signal pending even where egpuctl ignores it, as the
        // handler could change before it is unblocked.
        struct sigaction action = {};
        (void)sigaction(number, nullptr, &action);
        if (sigismember(&pending, number) == 1 && sigismember(&mask_before, number) == 0
            && action.sa_handler != SIG_IGN) {
            return HELD[i].name;
        }
    }
    return nullptr;
}

void signals_release(void)
{
    if (!holding) {
        return;
    }
    holding = false;
    (void)sigprocmask(SIG_SETMASK, &mask_before, nullptr);
}
