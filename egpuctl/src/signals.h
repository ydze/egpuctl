/**
 * @file signals.h
 * @brief Holds Ctrl+C and the signals that ask a program to end, while a change must not stop
 * halfway (R3).
 *
 * @details Blocks SIGINT, SIGTERM, SIGHUP and SIGQUIT, so that one that comes waits, tells the
 * command whether one came, and lets the signals act again. Holding them is needed because a
 * command stopped halfway through a change leaves the system in a state no command meant to leave
 * it in: the link locked with the driver loading unchecked, one clock locked and the other not,
 * one register written and its partner not. It is used by link --lock from its first Link Control
 * 2 write until the driver is checked, by link --unlock from its first write, and by clock --lock
 * and clock --unlock from their first nvidia-smi call that changes a clock, each of the last three
 * to its end.
 *
 * @see signals.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_SIGNALS_H
#define EGPUCTL_SIGNALS_H

/**
 * @brief Holds SIGINT, SIGTERM, SIGHUP and SIGQUIT until signals_release().
 *
 * @details Blocks the four signals with sigprocmask() and keeps the set of signals that were
 * blocked before, which signals_held() and signals_release() need. Holding them is needed so that
 * Ctrl+C or a request to end can't stop a change halfway (R3): a signal that comes waits until the
 * command has decided what becomes of it. It is used once in a run, right before the first change
 * that must not stop halfway.
 *
 * @note A program egpuctl starts doesn't inherit the block: program.c starts every program with no
 * signal blocked. A command that ends while it holds the signals drops one that came, as the
 * kernel drops a blocked signal of a process that exits.
 */
void signals_hold(void);

/**
 * @brief Tells which held signal, if any, came since signals_hold().
 *
 * @details Looks at the pending signals and returns the first of SIGINT, SIGTERM, SIGHUP and
 * SIGQUIT, in that order, that came and would have stopped egpuctl. A signal egpuctl ignores, as
 * under nohup, or one that was blocked before signals_hold(), wouldn't have stopped it, so it
 * doesn't count. It is needed so that the command decides what becomes of a signal that came:
 * stop with a message before the next part, or finish and drop it. It is used at the points where
 * a command that holds the signals may stop, once a change is complete and checked.
 *
 * @return The signal's name, such as "SIGINT"; nullptr if none came, or none is held.
 */
[[nodiscard]] const char *signals_held(void);

/**
 * @brief Lets the signals act as they did before signals_hold().
 *
 * @details Restores the signal mask from before signals_hold(), so that a signal that came while
 * they were held acts now, as it would have without the hold. It is needed to give Ctrl+C its
 * effect back once a change is safe to interrupt. It is used when the held part of a command is
 * done; without a hold, it does nothing.
 */
void signals_release(void);

#endif
