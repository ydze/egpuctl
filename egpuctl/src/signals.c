/**
 * @file signals.c
 * @brief Implementation of signals.h with sigprocmask(), sigpending() and sigaction().
 *
 * @details Blocks the held signals with sigprocmask(), finds one that came with sigpending(), and
 * asks sigaction() whether egpuctl ignores it. Keeping the held signals and the mask from before
 * in one place is needed so that every command holds and releases them the same way (R3). It runs
 * whenever a command holds the signals, asks whether one came, or releases them.
 *
 * @see signals.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "signals.h"

#include <signal.h>
#include <stddef.h>

/** @brief Number of elements in an array, worked out at compile time. */
#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

/**
 * @brief The signals held: Ctrl+C and those that ask a program to end, in the order
 * signals_held() looks at them.
 */
static const struct {
    /** The signal's number. */
    int number;
    /** Its name, as a message gives it. */
    const char *name;
} HELD[] = {
    {
        .number = SIGINT,
        .name = "SIGINT",
    },
    {
        .number = SIGTERM,
        .name = "SIGTERM",
    },
    {
        .number = SIGHUP,
        .name = "SIGHUP",
    },
    {
        .number = SIGQUIT,
        .name = "SIGQUIT",
    },
};

/** @brief Whether the signals are held: from signals_hold() until signals_release(). */
static bool holding;

/** @brief The signals that were blocked before signals_hold(). */
static sigset_t mask_before;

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
        if (sigismember(&pending, number) == 1 && sigismember(&mask_before, number) == 0 && action.sa_handler != SIG_IGN) {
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
