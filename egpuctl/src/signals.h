/**
 * @file signals.h
 * @brief Holds Ctrl+C and the signals that ask a program to end, while a change must not stop
 * halfway (R3).
 *
 * @details One that comes waits, and the command is told of it. Holding them is needed because a
 * command stopped halfway through a change leaves the system in a state no command meant to leave
 * it in: the driver loading unchecked, one clock locked and the other not, one register written and
 * its partner not. It is used by link --lock, link --unlock and clock around such changes
 * (docs/requirements/run.md).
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
 * @details A signal that comes waits until the command has decided what becomes of it. It is needed
 * so that Ctrl+C or a request to end can't stop a change halfway (R3). It is used once in a run,
 * right before the first change that must not stop halfway.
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
 * stop with a message before the next part, or finish and drop it. It is used once a change that
 * must not stop halfway is complete.
 *
 * @return The signal's name, such as "SIGINT"; nullptr if none came, or none is held.
 */
[[nodiscard]] const char *signals_held(void);

/**
 * @brief Lets the signals act as they did before signals_hold().
 *
 * @details A signal that came while they were held acts now. It is needed to give Ctrl+C its effect
 * back once a change is safe to interrupt. It is used when the held part of a command is done;
 * without a hold, it does nothing.
 */
void signals_release(void);

#endif
