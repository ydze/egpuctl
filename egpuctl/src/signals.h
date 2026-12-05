// signals.h - Ctrl+C and the signals that ask a program to end, held while egpuctl makes changes
// that must not stop halfway (R3): link --lock from its first Link Control 2 write until the
// driver is checked (since step 12, in run.c until step 20); since step 20 clock --lock and
// clock --unlock from their first nvidia-smi call that changes a clock, and link --unlock from its
// first write, each to its end, so they change both clocks or registers, or neither.
//
// Held means blocked (sigprocmask): a signal that comes waits, and the command asks
// signals_held() whether one came, then decides what becomes of it. One that egpuctl ignores, as
// under nohup, or that was blocked before signals_hold(), wouldn't have stopped it, so it doesn't
// count. A program egpuctl starts doesn't inherit the block: program.c starts every program with
// no signal blocked. A command that ends while it holds them drops one that came, as the kernel
// drops a blocked signal of a process that exits.

#ifndef EGPUCTL_SIGNALS_H
#define EGPUCTL_SIGNALS_H

// Holds SIGINT, SIGTERM, SIGHUP and SIGQUIT, and keeps the signals that were blocked before, for
// signals_held() and signals_release(). Once in a run.
void signals_hold(void);

// The name of the first held signal, in the order above, that came since signals_hold() and
// would have stopped egpuctl, such as "SIGINT"; nullptr if none did, or none is held.
[[nodiscard]] const char *signals_held(void);

// The signals act as they did before signals_hold(): one that came acts now.
void signals_release(void);

#endif
