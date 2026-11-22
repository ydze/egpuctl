// args.c - the command table and the argument grammar (S3). See args.h.

#include "args.h"

#include <string.h>

#include "texts.h"

#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

// Every name a command answers to. Fields left out are zero: no arguments, no options.
static const struct command_info commands[] = {
    { .name = "run", .command = COMMAND_RUN, .takes = TAKES_GEN_CLOCKS,
      .options = OPTION_DRY_RUN | OPTION_JSON | OPTION_GPU | OPTION_FORCE, .help = TXT_HELP_RUN },
    { .name = "status", .command = COMMAND_STATUS, .options = OPTION_JSON | OPTION_GPU,
      .help = TXT_HELP_STATUS },
    { .name = "prepare", .command = COMMAND_PREPARE, .options = OPTION_DRY_RUN | OPTION_JSON,
      .help = TXT_HELP_PREPARE },
    { .name = "undo", .command = COMMAND_UNDO, .help = TXT_HELP_UNDO },
    { .name = "uninstall", .command = COMMAND_UNDO, .help = TXT_HELP_UNDO },
    { .name = "install", .command = COMMAND_INSTALL, .help = TXT_HELP_INSTALL },
    { .name = "help", .command = COMMAND_HELP, .takes = TAKES_COMMAND, .help = TXT_HELP_HELP },
    { .name = "version", .command = COMMAND_VERSION, .options = OPTION_JSON,
      .help = TXT_HELP_VERSION },
};

static const struct option_info {
    const char *name;
    enum option option;
} options[] = {
    { "--dry-run", OPTION_DRY_RUN },
    { "--json", OPTION_JSON },
    { "--gpu", OPTION_GPU },
    { "--force", OPTION_FORCE },
};

static const char *const clocks_names[] = {
    [CLOCKS_NONE] = "none",
    [CLOCKS_LOW] = "low",
    [CLOCKS_P0] = "p0",
};

static bool is_help_option(const char *arg)
{
    return strcmp(arg, "-h") == 0 || strcmp(arg, "--help") == 0;
}

// The table row for NAME, or nullptr. -h and --help are other names for help.
[[nodiscard]] static const struct command_info *find_command(const char *name)
{
    if (is_help_option(name)) {
        name = "help";
    }
    for (size_t i = 0; i < ARRAY_SIZE(commands); i++) {
        if (strcmp(name, commands[i].name) == 0) {
            return &commands[i];
        }
    }
    return nullptr;
}

[[nodiscard]] static const struct option_info *find_option(const char *name)
{
    for (size_t i = 0; i < ARRAY_SIZE(options); i++) {
        if (strcmp(name, options[i].name) == 0) {
            return &options[i];
        }
    }
    return nullptr;
}

// GEN as v4 checks it: ^[1-4]$
[[nodiscard]] static bool parse_gen(const char *arg, unsigned *gen)
{
    if (arg[0] < '1' || arg[0] > '4' || arg[1] != '\0') {
        return false;
    }
    *gen = (unsigned)(arg[0] - '0');
    return true;
}

// CLOCKS as v4 checks it: ^(low|p0|none)$
[[nodiscard]] static bool parse_clocks(const char *arg, enum clocks *clocks)
{
    for (size_t i = 0; i < ARRAY_SIZE(clocks_names); i++) {
        if (strcmp(arg, clocks_names[i]) == 0) {
            *clocks = (enum clocks)i;
            return true;
        }
    }
    return false;
}

static bool is_lower_hex(char c)
{
    return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
}

// A PCI address as v4 checks it: ^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$
static bool is_pci_address(const char *arg)
{
    static const char shape[] = "hhhh:hh:hh.f";   // h: lowercase hex digit, f: 0-7
    for (size_t i = 0; i < sizeof shape - 1; i++) {
        const bool ok = shape[i] == 'h' ? is_lower_hex(arg[i])
                      : shape[i] == 'f' ? (arg[i] >= '0' && arg[i] <= '7')
                      : arg[i] == shape[i];
        if (!ok) {
            return false;   // also where a shorter ARG ends: its '\0' fits no position
        }
    }
    return arg[sizeof shape - 1] == '\0';
}

enum args_error args_parse(int argc, char *const argv[], struct args *args)
{
    *args = (struct args){ .command = COMMAND_HELP };

    if (argc < 2) {
        return ARGS_OK;   // no command: the overview
    }

    const struct command_info *info = find_command(argv[1]);
    if (info == nullptr) {
        args->bad_arg = argv[1];
        return ARGS_UNKNOWN_COMMAND;
    }
    args->info = info;
    args->command = info->command;

    // -h or --help after the command asks for its help; nothing else matters then.
    for (int i = 2; i < argc; i++) {
        if (is_help_option(argv[i])) {
            args->command = COMMAND_HELP;
            args->topic = info;
            return ARGS_OK;
        }
    }

    // With --json, even a wrong command line is reported as JSON.
    if ((info->options & OPTION_JSON) != 0) {
        for (int i = 2; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) {
                args->json = true;
            }
        }
    }

    unsigned given = 0;    // the options seen so far
    int positionals = 0;   // the arguments seen so far that aren't options
    for (int i = 2; i < argc; i++) {
        const char *arg = argv[i];
        args->bad_arg = arg;   // the argument at fault, if this one is wrong

        if (arg[0] == '-' && arg[1] == '-') {
            const struct option_info *option = find_option(arg);
            if (option == nullptr || (info->options & option->option) == 0) {
                return ARGS_UNEXPECTED;
            }
            if ((given & option->option) != 0) {
                return ARGS_REPEATED;
            }
            given |= option->option;

            switch (option->option) {
            case OPTION_DRY_RUN:
                args->dry_run = true;
                break;
            case OPTION_JSON:
                args->json = true;
                break;
            case OPTION_FORCE:
                args->force = true;
                break;
            case OPTION_GPU:
                if (i + 1 >= argc) {
                    args->bad_arg = nullptr;
                    return ARGS_BAD_GPU;
                }
                i++;
                args->bad_arg = argv[i];
                if (!is_pci_address(argv[i])) {
                    return ARGS_BAD_GPU;
                }
                memcpy(args->gpu, argv[i], PCI_ADDRESS_SIZE);   // checked: exactly this long
                break;
            }
            continue;
        }

        switch (info->takes) {
        case TAKES_NOTHING:
            return ARGS_UNEXPECTED;
        case TAKES_GEN_CLOCKS:
            if (positionals == 0) {
                if (!parse_gen(arg, &args->gen)) {
                    return ARGS_BAD_GEN;
                }
            } else if (positionals == 1) {
                if (!parse_clocks(arg, &args->clocks)) {
                    return ARGS_BAD_CLOCKS;
                }
            } else {
                return ARGS_UNEXPECTED;
            }
            break;
        case TAKES_COMMAND:
            if (positionals >= 1) {
                return ARGS_UNEXPECTED;
            }
            args->topic = find_command(arg);
            if (args->topic == nullptr) {
                return ARGS_UNKNOWN_COMMAND;
            }
            break;
        }
        positionals++;
    }
    args->bad_arg = nullptr;

    // run needs both arguments; like v4, a missing one gets the same message as a wrong one.
    if (info->takes == TAKES_GEN_CLOCKS && positionals == 0) {
        return ARGS_BAD_GEN;
    }
    if (info->takes == TAKES_GEN_CLOCKS && positionals == 1) {
        return ARGS_BAD_CLOCKS;
    }
    return ARGS_OK;
}

void args_show(char shown[static ARGS_SHOWN_SIZE], const char *arg)
{
    size_t n = 0;
    while (arg[n] != '\0' && n < ARGS_SHOWN_MAX) {
        const unsigned char c = (unsigned char)arg[n];
        shown[n] = (c >= 0x20 && c <= 0x7e) ? (char)c : '?';
        n++;
    }
    if (arg[n] != '\0') {
        memcpy(&shown[n], "...", sizeof "...");
    } else {
        shown[n] = '\0';
    }
}
