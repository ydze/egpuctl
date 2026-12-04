// output.c - egpuctl's messages: the terminal as in v4, the journal, and JSON lines. See
// output.h.
//
// Write errors on stdout and stderr are ignored on purpose, hence the (void) casts: the
// journal keeps the record, and a run must finish even when its reader is gone (R2).

#include "output.h"

#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <syslog.h>

#include "exit_codes.h"
#include "program.h"
#include "texts.h"

// Even a message made only of escapes fits a JSON line.
static_assert(JSON_SIZE >= 6 * OUTPUT_MESSAGE_SIZE + 512, "a message must always fit a JSON line");
static_assert(sizeof TXT_OUTPUT_CUT < OUTPUT_MESSAGE_SIZE);
static_assert(sizeof TXT_OUTPUT_BAD_MESSAGE <= OUTPUT_MESSAGE_SIZE);

// Time limits for syncing the journal (R1), in seconds. journalctl --sync takes a moment; sync
// waits for every disk, and a slow USB stick full of new files can take a while.
static constexpr unsigned JOURNAL_SYNC_LIMIT = 10;
static constexpr unsigned SYNC_LIMIT = 60;

static bool json_mode;
static char message[OUTPUT_MESSAGE_SIZE];
static char failure[OUTPUT_MESSAGE_SIZE];   // its own, so the hook's warnings leave it alone
static struct json line;          // a step, info, warn or failure line
static struct json done_line;     // the success line, which a command may fill with data

// The command's result is out: the result line, or the failure on the terminal. Any message
// after it goes to the journal only, so the result line stays the last line.
static bool finished;

// What output_fail() calls first (output_on_fail())
static void (*fail_hook)(enum result_code code, const char *text);

const char *result_name(enum result_code code)
{
    switch (code) {
    case RESULT_DONE: return "done";
    case RESULT_BAD_ARGUMENTS: return "bad-arguments";
    case RESULT_NOT_ROOT: return "not-root";
    case RESULT_LOCKDOWN: return "lockdown";
    case RESULT_BUSY: return "busy";
    case RESULT_DRIVER_ALREADY_LOADED: return "driver-already-loaded";
    case RESULT_NO_GPU: return "no-gpu";
    case RESULT_SEVERAL_GPUS: return "several-gpus";
    case RESULT_GPU_NOT_FOUND: return "gpu-not-found";
    case RESULT_NO_GPU_PATH: return "no-gpu-path";
    case RESULT_NO_PORT_ABOVE_GPU: return "no-port-above-gpu";
    case RESULT_GPU_BOUND: return "gpu-bound";
    case RESULT_PORT_UNREADABLE: return "port-unreadable";
    case RESULT_NOT_SWITCH_PORT: return "not-switch-port";
    case RESULT_GEN_TOO_HIGH: return "gen-too-high";
    case RESULT_GPU_CHANGED: return "gpu-changed";
    case RESULT_WRITE_FAILED: return "write-failed";
    case RESULT_GPU_LOST_AFTER_RETRAIN: return "gpu-lost-after-retrain";
    case RESULT_LOCK_NOT_TAKEN: return "lock-not-taken";
    case RESULT_INTERRUPTED: return "interrupted";
    case RESULT_DRIVER_LOAD_FAILED: return "driver-load-failed";
    case RESULT_GPU_LOST_AFTER_LOAD: return "gpu-lost-after-load";
    case RESULT_GRUB_FILE_MISSING: return "grub-file-missing";
    case RESULT_NO_GRUB_CMDLINE: return "no-grub-cmdline";
    case RESULT_BACKUP_FAILED: return "backup-failed";
    case RESULT_FILE_READ_FAILED: return "file-read-failed";
    case RESULT_FILE_WRITE_FAILED: return "file-write-failed";
    case RESULT_FILE_REMOVE_FAILED: return "file-remove-failed";
    case RESULT_NO_GRUB_TOOL: return "no-grub-tool";
    case RESULT_GRUB_UPDATE_FAILED: return "grub-update-failed";
    case RESULT_PCI_ERROR: return "pci-error";
    case RESULT_DRIVER_NOT_LOADED: return "driver-not-loaded";
    case RESULT_NO_NVIDIA_SMI: return "no-nvidia-smi";
    case RESULT_GPU_NOT_ANSWERING: return "gpu-not-answering";
    case RESULT_LINK_NOT_LOCKED: return "link-not-locked";
    case RESULT_CLOCKS_UNREADABLE: return "clocks-unreadable";
    case RESULT_CLOCKS_NOT_SET: return "clocks-not-set";
    }
    return "unknown";   // not reached: -Wswitch makes sure every code has its name above
}

void output_init(bool json)
{
    json_mode = json;

    // Line by line, so the tray sees each JSON line at once and a terminal shows stdout and
    // stderr in the right order.
    (void)setvbuf(stdout, nullptr, _IOLBF, 0);

    // A reader that goes away (the tray, mid-run) makes writes fail instead of killing
    // egpuctl, so the run finishes and the journal still gets everything (R2).
    struct sigaction ignore = { .sa_handler = SIG_IGN };
    (void)sigemptyset(&ignore.sa_mask);
    (void)sigaction(SIGPIPE, &ignore, nullptr);

    openlog("egpuctl", LOG_PID, LOG_USER);
}

// The message for FORMAT, in BUFFER: the shared one, or the failure's
[[gnu::format(printf, 2, 0)]]
static const char *format_into(char buffer[static OUTPUT_MESSAGE_SIZE], const char *format,
                               va_list ap)
{
    const int length = vsnprintf(buffer, OUTPUT_MESSAGE_SIZE, format, ap);
    if (length < 0) {
        memcpy(buffer, TXT_OUTPUT_BAD_MESSAGE, sizeof TXT_OUTPUT_BAD_MESSAGE);
    } else if ((size_t)length >= OUTPUT_MESSAGE_SIZE) {
        memcpy(&buffer[OUTPUT_MESSAGE_SIZE - sizeof TXT_OUTPUT_CUT], TXT_OUTPUT_CUT,
               sizeof TXT_OUTPUT_CUT);
    }
    return buffer;
}

[[gnu::format(printf, 1, 0)]]
static const char *format_message(const char *format, va_list ap)
{
    return format_into(message, format, ap);
}

// What every JSON line starts with: the interface version and the event
static void json_start(struct json *json, const char *event)
{
    json_begin(json);
    json_add_int(json, "v", EGPUCTL_INTERFACE_VERSION);
    json_add_string(json, "event", event);
}

static void json_start_result(struct json *json, enum result_code code, const char *text)
{
    json_start(json, "result");
    json_add_bool(json, "ok", code == RESULT_DONE);
    json_add_string(json, "code", result_name(code));
    json_add_string(json, "text", text);
}

static void print_json(const struct json *json)
{
    (void)fputs(json->text, stdout);
    (void)fputc('\n', stdout);
}

// A step, info or warn line. If it didn't fit, which a single message can't, a short warn
// line goes out instead, so the reader never gets broken JSON.
static void print_event_line(struct json *json)
{
    if (!json_end(json)) {
        json_start(json, "warn");
        json_add_string(json, "text", TXT_OUTPUT_TOO_LONG);
        (void)json_end(json);
    }
    print_json(json);
}

// A result line. If it didn't fit (too much data), the result still goes out, without the
// data.
static void print_result_line(struct json *json, enum result_code code)
{
    if (!json_end(json)) {
        json_start_result(json, code, TXT_OUTPUT_TOO_LONG);
        (void)json_end(json);
    }
    print_json(json);
}

// As in v4, how journalctl and sync end doesn't matter, but program_run() reports one that
// couldn't start or ran past its time limit.
void output_sync(void)
{
    static struct program_result result;   // static: it's 64 KB
    (void)program_run(PROGRAM_JOURNALCTL, (const char *const[]){ "--sync", nullptr },
                      PROGRAM_DISCARD, JOURNAL_SYNC_LIMIT, &result);
    (void)program_run(PROGRAM_SYNC, (const char *const[]){ nullptr }, PROGRAM_DISCARD,
                      SYNC_LIMIT, &result);
}

void output_step(unsigned n, unsigned total, const char *format, ...)
{
    va_list ap;
    va_start(ap, format);
    const char *title = format_message(format, ap);
    va_end(ap);

    if (finished) {
        // the journal only
    } else if (json_mode) {
        json_start(&line, "step");
        json_add_int(&line, "n", n);
        json_add_int(&line, "total", total);
        json_add_string(&line, "title", title);
        print_event_line(&line);
    } else if (n > 0) {
        (void)printf("\n== %u/%u %s\n", n, total, title);
    } else {
        (void)printf("\n== %s\n", title);
    }

    if (n > 0) {
        syslog(LOG_NOTICE, "== %u/%u %s", n, total, title);
    } else {
        syslog(LOG_NOTICE, "== %s", title);
    }
}

void output_info(const char *format, ...)
{
    va_list ap;
    va_start(ap, format);
    const char *text = format_message(format, ap);
    va_end(ap);

    if (finished) {
        // the journal only
    } else if (json_mode) {
        json_start(&line, "info");
        json_add_string(&line, "text", text);
        print_event_line(&line);
    } else {
        (void)printf("  %s\n", text);
    }
    syslog(LOG_NOTICE, "%s", text);
}

void output_warn(const char *format, ...)
{
    va_list ap;
    va_start(ap, format);
    const char *text = format_message(format, ap);
    va_end(ap);

    if (finished) {
        // the journal only
    } else if (json_mode) {
        json_start(&line, "warn");
        json_add_string(&line, "text", text);
        print_event_line(&line);
    } else {
        (void)fprintf(stderr, "  [!] %s\n", text);
    }
    syslog(LOG_WARNING, "WARN: %s", text);
}

void output_on_fail(void (*hook)(enum result_code code, const char *text))
{
    fail_hook = hook;
}

void output_fail(enum result_code code, const char *format, ...)
{
    va_list ap;
    va_start(ap, format);
    const char *text = format_into(failure, format, ap);
    va_end(ap);

    // Cleared before it runs, so it runs once, even if it fails after all
    void (*hook)(enum result_code, const char *) = fail_hook;
    fail_hook = nullptr;
    if (hook != nullptr && !finished) {
        hook(code, text);
    }

    if (finished) {
        // the journal only
    } else if (json_mode) {
        json_start_result(&line, code, text);
        print_result_line(&line, code);
    } else {
        (void)fprintf(stderr, "\n[X] %s\n", text);
    }
    syslog(LOG_ERR, "FAIL: %s", text);
    finished = true;   // so a warning while syncing goes to the journal only
    output_sync();
    exit(EXIT_FAILED);
}

void output_done(const char *format, ...)
{
    va_list ap;
    va_start(ap, format);
    json_start_result(&done_line, RESULT_DONE, format_message(format, ap));
    va_end(ap);
    output_done_end();
}

struct json *output_done_begin(const char *format, ...)
{
    va_list ap;
    va_start(ap, format);
    json_start_result(&done_line, RESULT_DONE, format_message(format, ap));
    va_end(ap);
    return &done_line;
}

void output_done_end(void)
{
    if (json_mode && !finished) {
        print_result_line(&done_line, RESULT_DONE);
    }
    finished = true;
}

void output_closing(const char *format, ...)
{
    if (json_mode || finished) {
        return;
    }
    va_list ap;
    va_start(ap, format);
    const char *text = format_message(format, ap);
    va_end(ap);
    (void)printf("\n%s\n", text);
}
