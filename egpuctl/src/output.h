// output.h - egpuctl's messages: the terminal as in v4, the journal, and JSON lines.
//
// Every message goes to the terminal, or with --json to the JSON output, and to the journal
// (R5). On the terminal the four kinds look like v4's:
//
//   step      a blank line, then "== 1/5 Title" or "== Title"   stdout
//   info      "  text"                                         stdout
//   warning   "  [!] text"                                     stderr
//   failure   a blank line, then "[X] text"                    stderr
//
// In the journal (tag egpuctl, facility user) they read "== Title" and "text" at notice,
// "WARN: text" at warning and "FAIL: text" at err, as v4's logger calls did.
//
// With --json, stdout carries one JSON object per line instead, and nothing else:
//
//   {"v":1,"event":"step","n":1,"total":5,"title":"..."}       n 0: a step without a number
//   {"v":1,"event":"info","text":"..."}
//   {"v":1,"event":"warn","text":"..."}
//   {"v":1,"event":"result","ok":false,"code":"gen-too-high","text":"..."}
//
// "v" is the interface version. The result line always comes last, on success too
// ("ok":true,"code":"done"), and a command that reports data adds its own members to it. Once
// the result is out (the result line, or the failure on the terminal), any later message goes
// to the journal only.

#ifndef EGPUCTL_OUTPUT_H
#define EGPUCTL_OUTPUT_H

#include "json.h"

// The code in the result line: "done", or why the command stopped. The codes follow v4's
// stopping points (its messages are quoted); new ones may be added, but a name never changes.
enum result_code {
    RESULT_DONE,                     // done
    RESULT_BAD_ARGUMENTS,            // bad-arguments: the command line doesn't fit (S3)
    RESULT_NOT_ROOT,                 // not-root: "Please run with sudo."
    RESULT_LOCKDOWN,                 // lockdown: "Kernel lockdown is on ..."
    RESULT_BUSY,                     // busy: another egpuctl is running (H7)
    RESULT_DRIVER_ALREADY_LOADED,    // driver-already-loaded: "The NVIDIA driver is already loaded"
    RESULT_NO_GPU,                   // no-gpu: "No NVIDIA GPU on the PCI bus. ..."
    RESULT_SEVERAL_GPUS,             // several-gpus: "Several NVIDIA GPUs found ..."
    RESULT_GPU_NOT_FOUND,            // gpu-not-found: "GPU address '...' not found"
    RESULT_NO_GPU_PATH,              // no-gpu-path: "Cannot resolve the sysfs path of ..."
    RESULT_NO_PORT_ABOVE_GPU,        // no-port-above-gpu: "Could not find the PCIe port above ..."
    RESULT_GPU_BOUND,                // gpu-bound: "The GPU is already bound to the '...' driver"
    RESULT_PORT_UNREADABLE,          // port-unreadable: "Cannot read the PCIe capability of ..."
    RESULT_NOT_SWITCH_PORT,          // not-switch-port: "... not an eGPU switch port. Stopping."
    RESULT_GEN_TOO_HIGH,             // gen-too-high: "Gen... is above what this link supports"
    RESULT_GPU_CHANGED,              // gpu-changed: "The GPU ... went away or came back since the
                                     // checks", new in egpuctl: the target changed before a
                                     // write (H1)
    RESULT_WRITE_FAILED,             // write-failed: "Could not write Link Control 2 on ..."
                                     // and "Could not trigger link retraining on ..."
    RESULT_GPU_LOST_AFTER_RETRAIN,   // gpu-lost-after-retrain: "The GPU did not come back ..."
    RESULT_LOCK_NOT_TAKEN,           // lock-not-taken: "The link is at ...; the lock did not take"
    RESULT_INTERRUPTED,              // interrupted: "Stopped by SIGINT, held until the lock was
                                     // done", new in egpuctl (R3)
    RESULT_DRIVER_LOAD_FAILED,       // driver-load-failed: "Loading the nvidia module failed ..."
    RESULT_GPU_LOST_AFTER_LOAD,      // gpu-lost-after-load: "The GPU stopped answering after ..."
    RESULT_GRUB_FILE_MISSING,        // grub-file-missing: "/etc/default/grub not found"
    RESULT_NO_GRUB_CMDLINE,          // no-grub-cmdline: "No GRUB_CMDLINE_LINUX_DEFAULT line in ..."
    RESULT_BACKUP_FAILED,            // backup-failed: "Could not back up ..."
    RESULT_FILE_READ_FAILED,         // file-read-failed: "Could not read ...", new in egpuctl:
                                     // a GRUB file that can't be read whole
    RESULT_FILE_WRITE_FAILED,        // file-write-failed: "Could not write ..." and
                                     // "Editing ... failed"
    RESULT_FILE_REMOVE_FAILED,       // file-remove-failed: "Could not remove ..."
    RESULT_NO_GRUB_TOOL,             // no-grub-tool: "Neither update-grub nor grub-mkconfig found"
    RESULT_GRUB_UPDATE_FAILED,       // grub-update-failed: "Updating GRUB failed"
    RESULT_PCI_ERROR,                // pci-error: libpci stopped with an error (out of memory),
                                     // new in egpuctl
    // clock's, new in step 19
    RESULT_DRIVER_NOT_LOADED,        // driver-not-loaded: "The NVIDIA driver isn't loaded, ..."
    RESULT_NO_NVIDIA_SMI,            // no-nvidia-smi: "nvidia-smi not found; clocks untouched"
    RESULT_GPU_NOT_ANSWERING,        // gpu-not-answering: "The GPU ... doesn't answer on the bus"
    RESULT_LINK_NOT_LOCKED,          // link-not-locked: "The link of the GPU ... isn't locked"
    RESULT_CLOCKS_UNREADABLE,        // clocks-unreadable: the driver's list of clocks can't be
                                     // read
    RESULT_CLOCKS_NOT_SET,           // clocks-not-set: nvidia-smi didn't lock or reset a clock
};

// The name of CODE in the result line, such as "gen-too-high"
const char *result_name(enum result_code code);

// The longest message, with its NUL. A longer one is cut and ends with " [message cut]", so a
// cut is never silent (C2).
constexpr size_t OUTPUT_MESSAGE_SIZE = 2048;

// Call it first, before anything is printed: text or JSON mode, and the journal.
void output_init(bool json);

// A step. N counts the steps of a command, 1 to TOTAL; 0 means a step without a number.
[[gnu::format(printf, 3, 4)]]
void output_step(unsigned n, unsigned total, const char *format, ...);

[[gnu::format(printf, 1, 2)]]
void output_info(const char *format, ...);

[[gnu::format(printf, 1, 2)]]
void output_warn(const char *format, ...);

// A failure: the message, then the journal is synced (output_sync()) and egpuctl exits with 1.
[[noreturn, gnu::format(printf, 2, 3)]]
void output_fail(enum result_code code, const char *format, ...);

// For a command that must do something before its failure is reported, as run records how it
// ended in the lock record: output_fail() calls HOOK with the failure's code and message, before
// it prints them, so a warning HOOK gives comes first. It calls HOOK once at most, and not after
// the result is out. HOOK may give warnings, but not fail. nullptr: nothing.
void output_on_fail(void (*hook)(enum result_code code, const char *text));

// Gets the journal onto the disk, so a reset still leaves a trace (R4), as v4's flush_logs()
// does it: journalctl --sync, then sync, each with its time limit (R1)
void output_sync(void);

// Success. With --json it prints the result line; on the terminal it prints nothing.
[[gnu::format(printf, 1, 2)]]
void output_done(const char *format, ...);

// Success with data, for a command that reports some (version, status): starts the result
// line, returns it so the command can add its members, and output_done_end() prints it.
[[gnu::format(printf, 1, 2)]]
struct json *output_done_begin(const char *format, ...);
void output_done_end(void);

// One of v4's closing texts, which it printed with cat, outside its log, such as prepare's
// "== Done. Reboot now. ...": on the terminal, after a blank line, before the result. Never in
// the journal, and nothing with --json.
[[gnu::format(printf, 1, 2)]]
void output_closing(const char *format, ...);

#endif
