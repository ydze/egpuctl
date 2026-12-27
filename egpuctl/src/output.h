/**
 * @file output.h
 * @brief egpuctl's messages: on the terminal, in the journal, and as JSON lines.
 *
 * @details Prints a command's steps, information, warnings and failure, each on the terminal, or
 * with --json as one JSON object per line on stdout, and each into the journal (R5); the result of
 * a success is a line of --json alone. One place for every message is needed so that the terminal
 * has one look, the tray gets a stream it can read line by line, and the journal keeps the record
 * of every run, even one whose reader went away. It is used by every command, from output_init()
 * at its start to its result at its end, but for help, and version without --json, which print
 * their text in main.c.
 *
 * @par On the terminal
 * The four kinds of message, where BULLET is TXT_OUTPUT_BULLET, a bullet and a space:
 * @verbatim
 *   step      a blank line, then BULLET "1/5 Title" or BULLET "Title"   stdout
 *   info      "  text"                                                  stdout
 *   warning   "  [!] text"                                              stderr
 *   failure   a blank line, then "[X] text"                             stderr
 * @endverbatim
 *
 * @par In the journal
 * The messages have the tag egpuctl and the facility user: a step reads BULLET "1/5 Title" or
 * BULLET "Title", and information "text", both at notice; a warning reads "WARN: text", at warning,
 * and a failure "FAIL: text", at err.
 *
 * @par With --json
 * stdout carries one JSON object per line instead, and nothing else:
 * @verbatim
 *   {"v":1,"event":"step","n":1,"total":5,"title":"..."}       n 0: a step without a number
 *   {"v":1,"event":"info","text":"..."}
 *   {"v":1,"event":"warn","text":"..."}
 *   {"v":1,"event":"result","ok":false,"code":"gen-too-high","text":"..."}
 * @endverbatim
 * "v" is the interface version. The result line always comes last, on success too
 * ("ok":true,"code":"done"), and a command that reports data adds its own members to it. Once the
 * result is out, any later message goes to the journal only. On the terminal the result is the
 * failure; a success prints none, but is out just the same.
 *
 * @see output.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_OUTPUT_H
#define EGPUCTL_OUTPUT_H

#include "json.h"

/**
 * @brief The code in the result line: done, or why the command stopped.
 *
 * @details One code for each reason a command can stop for; the comment on each quotes its message,
 * or the main ones of several, or says when it is given. A code may be added, but a name never
 * changes once it is out, as the tray acts on the names.
 */
enum result_code {
    /** done. */
    RESULT_DONE,
    /** bad-arguments: the command line doesn't fit the grammar (S3). */
    RESULT_BAD_ARGUMENTS,
    /** not-root: "Please run with sudo.". */
    RESULT_NOT_ROOT,
    /** lockdown: "Kernel lockdown is on ...". */
    RESULT_LOCKDOWN,
    /** busy: another egpuctl is running (H7). */
    RESULT_BUSY,
    /** driver-already-loaded: "The NVIDIA driver is already loaded". */
    RESULT_DRIVER_ALREADY_LOADED,
    /** no-gpu: "No NVIDIA GPU on the PCI bus ...". */
    RESULT_NO_GPU,
    /** several-gpus: "Several NVIDIA GPUs found ...". */
    RESULT_SEVERAL_GPUS,
    /** gpu-not-found: "GPU address '...' not found". */
    RESULT_GPU_NOT_FOUND,
    /** no-gpu-path: "Cannot resolve the sysfs path of ...". */
    RESULT_NO_GPU_PATH,
    /** no-port-above-gpu: "Could not find the PCIe port above ...". */
    RESULT_NO_PORT_ABOVE_GPU,
    /** gpu-bound: "The GPU is already bound to the '...' driver". */
    RESULT_GPU_BOUND,
    /** port-unreadable: "Cannot read the PCIe capability of ...". */
    RESULT_PORT_UNREADABLE,
    /** not-switch-port: "..., the port above the GPU, is not an eGPU switch port ...". */
    RESULT_NOT_SWITCH_PORT,
    /** gen-too-high: "Gen... is above what this link supports". */
    RESULT_GEN_TOO_HIGH,
    /**
     * gpu-changed: "The GPU ... has gone away or come back since the checks": the target changed
     * before a write (H1).
     */
    RESULT_GPU_CHANGED,
    /**
     * write-failed: "Could not write Link Control 2 on ..." and "Could not trigger link
     * retraining on ...".
     */
    RESULT_WRITE_FAILED,
    /** gpu-lost-after-retrain: "The GPU did not come back ...". */
    RESULT_GPU_LOST_AFTER_RETRAIN,
    /** lock-not-taken: "The link is at ..., so the lock did not take effect". */
    RESULT_LOCK_NOT_TAKEN,
    /** interrupted: "Stopped by SIGINT, which was held until the lock was done" (R3). */
    RESULT_INTERRUPTED,
    /** driver-load-failed: "Loading the nvidia module failed ...". */
    RESULT_DRIVER_LOAD_FAILED,
    /** gpu-lost-after-load: "The GPU stopped answering after ...". */
    RESULT_GPU_LOST_AFTER_LOAD,
    /** grub-file-missing: "/etc/default/grub not found". */
    RESULT_GRUB_FILE_MISSING,
    /** no-grub-cmdline: "No GRUB_CMDLINE_LINUX_DEFAULT line in ...". */
    RESULT_NO_GRUB_CMDLINE,
    /** backup-failed: "Could not back up ...". */
    RESULT_BACKUP_FAILED,
    /** file-read-failed: "Could not read ...": a GRUB file that can't be read whole. */
    RESULT_FILE_READ_FAILED,
    /** file-write-failed: "Could not write ..." and "Editing ... failed". */
    RESULT_FILE_WRITE_FAILED,
    /** file-remove-failed: "Could not remove ...". */
    RESULT_FILE_REMOVE_FAILED,
    /** no-grub-tool: "Neither update-grub nor grub-mkconfig found". */
    RESULT_NO_GRUB_TOOL,
    /** grub-update-failed: "Updating GRUB failed". */
    RESULT_GRUB_UPDATE_FAILED,
    /** pci-error: libpci stopped with an error, such as out of memory. */
    RESULT_PCI_ERROR,
    /** driver-not-loaded: "The NVIDIA driver isn't loaded, ..."; only clock gives it. */
    RESULT_DRIVER_NOT_LOADED,
    /** no-nvidia-smi: "nvidia-smi not found; clocks untouched"; only clock gives it. */
    RESULT_NO_NVIDIA_SMI,
    /** gpu-not-answering: "The GPU ... doesn't answer on the bus"; only clock gives it. */
    RESULT_GPU_NOT_ANSWERING,
    /** link-not-locked: "The link of the GPU ... isn't locked"; only clock gives it. */
    RESULT_LINK_NOT_LOCKED,
    /** clocks-unreadable: the driver's list of clocks can't be read; only clock gives it. */
    RESULT_CLOCKS_UNREADABLE,
    /** clocks-not-set: nvidia-smi didn't lock or reset a clock; only clock gives it. */
    RESULT_CLOCKS_NOT_SET,
};

/**
 * @brief Returns the name of a result code, as the result line gives it, such as "gen-too-high".
 *
 * @details Maps each code to its fixed name. It is needed because the tray and the records keep
 * and compare these names, so a name never changes once it is out. It is used for every result
 * line, and whenever a lock record or a clock record is written or read.
 *
 * @param[in] code  A result code.
 *
 * @return Its name, a string literal.
 */
const char *result_name(enum result_code code);

/**
 * @brief Size of the longest message, with its NUL.
 *
 * @details A longer message is cut and ends with " [message cut]", so that a cut is never silent
 * (C2).
 */
constexpr size_t OUTPUT_MESSAGE_SIZE = 2048;

/**
 * @brief Sets up the output: messages or JSON lines, line buffering, SIGPIPE, and the journal.
 *
 * @details Chooses messages for the terminal or JSON lines, makes stdout line-buffered, ignores
 * SIGPIPE, and opens the journal with the tag egpuctl and the facility user. Line buffering is
 * needed so that the tray gets each JSON line at once and a terminal shows stdout and stderr in
 * order; ignoring SIGPIPE so that a reader that goes away makes writes fail instead of ending
 * egpuctl mid-run (R2). It is used once in every call of egpuctl, right after the command line is
 * parsed.
 *
 * @param[in] json  Whether to print JSON lines (--json) instead of messages for the terminal.
 */
void output_init(bool json);

/**
 * @brief Gives a step's title: the bullet and "1/5 Title" on the terminal, a step line with --json.
 *
 * @details Formats the title and prints it on stdout after a blank line, or as a step line, and
 * writes it into the journal at notice. Steps are needed so that whoever follows a run, on the
 * terminal or in the tray, sees how far it got. It is used at the start of each step of a
 * command, and for a heading without a number.
 *
 * @param[in] n       The step's number, 1 to @p total; 0 for a step without a number.
 * @param[in] total   How many steps the command has.
 * @param[in] format  printf format of the title.
 * @param[in] ...     The format's arguments.
 */
[[gnu::format(printf, 3, 4)]] void output_step(unsigned n, unsigned total, const char *format, ...);

/**
 * @brief Gives a line of information: "  text" on the terminal, an info line with --json.
 *
 * @details Formats the text and prints it on stdout, indented by two spaces, or as an info line,
 * and writes it into the journal at notice. It is needed for what a command finds or does that
 * the user should see and that isn't a warning. It is used whenever a command reports a fact, a
 * value, or a change it makes or would make.
 *
 * @param[in] format  printf format of the text.
 * @param[in] ...     The format's arguments.
 */
[[gnu::format(printf, 1, 2)]] void output_info(const char *format, ...);

/**
 * @brief Gives a warning: "  [!] text" on stderr, a warn line with --json.
 *
 * @details Formats the text and prints it on stderr, or as a warn line, and writes it into the
 * journal at warning, after "WARN: ". It is needed for what the user should know about that
 * doesn't stop the command. It is used for every warning, in every command.
 *
 * @param[in] format  printf format of the text.
 * @param[in] ...     The format's arguments.
 */
[[gnu::format(printf, 1, 2)]] void output_warn(const char *format, ...);

/**
 * @brief Reports a failure, syncs the journal and exits with EXIT_FAILED.
 *
 * @details Formats the text, calls the function set with output_on_fail() if there is one, then
 * prints the failure on stderr after a blank line, "[X] text", or a result line with "ok":false
 * and @p code; writes it into the journal at err, after "FAIL: "; syncs the journal with
 * output_sync(); and exits. It is needed so that every failure ends a command the same way: the
 * reason shown, the record on the disk, exit code 1. It is used wherever a command must stop.
 *
 * @param[in] code    Why the command stopped, for the result line.
 * @param[in] format  printf format of the message.
 * @param[in] ...     The format's arguments.
 *
 * @note After the result is out, the message goes into the journal only.
 */
[[noreturn, gnu::format(printf, 2, 3)]] void output_fail(enum result_code code, const char *format, ...);

/**
 * @brief Sets a function that output_fail() calls before it reports a failure.
 *
 * @details output_fail() calls @p hook with the failure's code and message before it prints them,
 * so that a warning the hook gives comes first; it calls it once at most, and not after the
 * result is out. The hook may give warnings, but must not fail. It is needed by a command that
 * must record how it ended before its failure is reported, as link --lock and clock do in their
 * records. It is used right before such a command's first change, and with nullptr once the
 * command has succeeded.
 *
 * @param[in] hook  The function to call, or nullptr for none.
 */
void output_on_fail(void (*hook)(enum result_code code, const char *text));

/**
 * @brief Gets the journal onto the disk: journalctl --sync, then sync.
 *
 * @details Runs journalctl --sync, then sync, each with its time limit (R1). It is needed so that
 * a reset of the computer still leaves the record of the run in the journal (R4). It is used before
 * a change that could reset the computer, once a command has recorded how it ended, and on every
 * failure.
 */
void output_sync(void);

/**
 * @brief Reports success: the result line with --json, nothing on the terminal.
 *
 * @details Prints the result line, with "ok":true, the code done and the formatted text; after it
 * the result is out. It is needed so that a reader of the JSON lines always gets a result line
 * last, on success as on failure. It is used at the end of a command that did its job and reports
 * no data.
 *
 * @param[in] format  printf format of the result's text.
 * @param[in] ...     The format's arguments.
 */
[[gnu::format(printf, 1, 2)]] void output_done(const char *format, ...);

/**
 * @brief Starts the result line of a success that reports data, and returns it.
 *
 * @details Begins the result line, with "ok":true, the code done and the formatted text, and
 * returns it so that the command can add its own members; output_done_end() then prints it. It is
 * needed by the commands that report data, version and status. It is used at the end of such a
 * command.
 *
 * @param[in] format  printf format of the result's text.
 * @param[in] ...     The format's arguments.
 *
 * @return The result line, for the json_add_ functions; valid until output_done_end().
 */
[[gnu::format(printf, 1, 2)]] struct json *output_done_begin(const char *format, ...);

/**
 * @brief Prints the result line output_done_begin() started.
 *
 * @details Ends the line and prints it with --json; on the terminal it prints nothing. Either way
 * the result is out after it. A line that its data makes too long still goes out, without the data.
 * It is needed to finish a success that reports data. It is used once the command has added its
 * members.
 */
void output_done_end(void);

/**
 * @brief Prints a closing text, such as prepare's, the bullet and "Done. Reboot now. ...".
 *
 * @details Prints the text on stdout after a blank line, for the person at the terminal alone:
 * never into the journal, and nothing with --json or once the result is out. It is needed to tell
 * the user what to do next, which the journal's record doesn't need. It is used at the end of a
 * command, before its result.
 *
 * @param[in] format  printf format of the text.
 * @param[in] ...     The format's arguments.
 */
[[gnu::format(printf, 1, 2)]] void output_closing(const char *format, ...);

#endif
