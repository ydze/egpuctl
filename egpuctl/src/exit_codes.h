/**
 * @file exit_codes.h
 * @brief egpuctl's exit codes, part of its interface with egpuctl-tray.
 *
 * @details Names the two codes egpuctl exits with: one when the command did its job, the other
 * when it stopped. Fixing them is needed because the tray runs egpuctl through pkexec and must
 * tell egpuctl's outcome from pkexec's own: pkexec exits with 126 when the user closes the
 * password dialog and with 127 when the user isn't authorized or pkexec itself fails, so egpuctl
 * never uses those two. They are used whenever egpuctl exits.
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_EXIT_CODES_H
#define EGPUCTL_EXIT_CODES_H

/** @brief The codes egpuctl exits with. */
enum exit_code {
    /** The command did its job. */
    EXIT_DONE = 0,
    /** It stopped early, such as at a check that failed; with --json, the result line says why. */
    EXIT_FAILED = 1,
};

#endif
