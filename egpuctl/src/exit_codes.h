// exit_codes.h - egpuctl's exit codes, part of its interface with egpuctl-tray.
//
// pkexec exits with 126 when the user closes the password dialog, and with 127 when the user
// isn't authorized or pkexec itself fails. egpuctl never uses those two, so the tray can tell
// them apart from egpuctl's own codes.

#ifndef EGPUCTL_EXIT_CODES_H
#define EGPUCTL_EXIT_CODES_H

enum exit_code {
    EXIT_DONE = 0,     // the command did its job
    EXIT_FAILED = 1,   // it stopped, as in v4; with --json, the result line says why
};

#endif
