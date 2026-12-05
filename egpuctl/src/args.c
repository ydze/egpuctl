// args.c - the command table and the argument grammar (S3). See args.h.

#include "args.h"

#include <string.h>

#include "texts.h"

#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

// Every command. Fields left out are zero: no options.
static const struct command_info commands[] = {
    { .name = "link", .command = COMMAND_LINK, .options = OPTION_JSON | OPTION_GPU | OPTION_FORCE,
      .needs = TXT_ARGS_NEEDS_LINK, .plans = TXT_ARGS_PLANS_LINK, .help = TXT_HELP_LINK },
    { .name = "clock", .command = COMMAND_CLOCK, .options = OPTION_JSON | OPTION_GPU,
      .needs = TXT_ARGS_NEEDS_CLOCK, .plans = TXT_ARGS_PLANS_CLOCK, .help = TXT_HELP_CLOCK },
    { .name = "status", .command = COMMAND_STATUS, .options = OPTION_JSON | OPTION_GPU,
      .help = TXT_HELP_STATUS },
    { .name = "system", .command = COMMAND_SYSTEM, .options = OPTION_JSON,
      .needs = TXT_ARGS_NEEDS_SYSTEM, .plans = TXT_ARGS_PLANS_SYSTEM, .help = TXT_HELP_SYSTEM },
    { .name = "help", .command = COMMAND_HELP, .help = TXT_HELP_HELP },
    { .name = "version", .command = COMMAND_VERSION, .options = OPTION_JSON,
      .help = TXT_HELP_VERSION },
};

static const struct option_info {
    const char *name;
    enum option option;
} options[] = {
    { "--json", OPTION_JSON },
    { "--gpu", OPTION_GPU },
    { "--force", OPTION_FORCE },
};

// What an action takes as the argument after it
enum action_argument {
    TAKES_NOTHING,
    TAKES_GEN,      // link's --lock
    TAKES_CLOCKS,   // clock's --lock
};

// Every action, with the command that takes it: the option that asks for it, the word that
// names it after --plan, and what follows it. A command's actions are its rows here.
static const struct action_info {
    enum command command;
    const char *option;
    const char *word;
    enum action action;
    enum action_argument argument;   // after the option, or after the word
} actions[] = {
    { COMMAND_LINK, "--lock", "lock", ACTION_LOCK, TAKES_GEN },
    { COMMAND_LINK, "--unlock", "unlock", ACTION_UNLOCK, TAKES_NOTHING },
    { COMMAND_CLOCK, "--lock", "lock", ACTION_LOCK, TAKES_CLOCKS },
    { COMMAND_CLOCK, "--unlock", "unlock", ACTION_UNLOCK, TAKES_NOTHING },
    { COMMAND_SYSTEM, "--prepare", "prepare", ACTION_PREPARE, TAKES_NOTHING },
    { COMMAND_SYSTEM, "--restore", "restore", ACTION_RESTORE, TAKES_NOTHING },
};

static constexpr char PLAN[] = "--plan";

static const char *const clocks_names[] = {
    [CLOCKS_NONE] = "none",
    [CLOCKS_LOW] = "low",
    [CLOCKS_P0] = "p0",
};

// help, -h and --help: after a command, its help; as the command, the overview
static bool is_help(const char *arg)
{
    return strcmp(arg, "help") == 0 || strcmp(arg, "-h") == 0 || strcmp(arg, "--help") == 0;
}

// The table row for NAME, or nullptr. -h and --help are other names for help.
[[nodiscard]] static const struct command_info *find_command(const char *name)
{
    if (is_help(name)) {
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

// The action of INFO's command that ARG names: as its option, such as --lock, or, after --plan,
// as its WORD, such as lock. nullptr if ARG names none of the command's actions.
[[nodiscard]] static const struct action_info *find_action(const struct command_info *info,
                                                         const char *arg, bool word)
{
    for (size_t i = 0; i < ARRAY_SIZE(actions); i++) {
        if (actions[i].command == info->command
            && strcmp(arg, word ? actions[i].word : actions[i].option) == 0) {
            return &actions[i];
        }
    }
    return nullptr;
}

// Whether INFO's command has actions, and so needs one of them
[[nodiscard]] static bool has_actions(const struct command_info *info)
{
    for (size_t i = 0; i < ARRAY_SIZE(actions); i++) {
        if (actions[i].command == info->command) {
            return true;
        }
    }
    return false;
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

// CLOCKS as clock takes it: ^(low|none)$. v4's p0 isn't one (step 19).
[[nodiscard]] static bool parse_clocks(const char *arg, enum clocks *clocks)
{
    if (strcmp(arg, clocks_names[CLOCKS_LOW]) == 0) {
        *clocks = CLOCKS_LOW;
        return true;
    }
    if (strcmp(arg, clocks_names[CLOCKS_NONE]) == 0) {
        *clocks = CLOCKS_NONE;
        return true;
    }
    return false;
}

bool args_parse_clocks(const char *arg, enum clocks *clocks)
{
    for (size_t i = 0; i < ARRAY_SIZE(clocks_names); i++) {
        if (strcmp(arg, clocks_names[i]) == 0) {
            *clocks = (enum clocks)i;
            return true;
        }
    }
    return false;
}

const char *args_clocks_name(enum clocks clocks)
{
    return clocks_names[clocks];
}

static bool is_lower_hex(char c)
{
    return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
}

bool args_is_pci_address(const char *text)
{
    static const char shape[] = "hhhh:hh:hh.f";   // h: lowercase hex digit, f: 0-7
    for (size_t i = 0; i < sizeof shape - 1; i++) {
        const bool ok = shape[i] == 'h' ? is_lower_hex(text[i])
                      : shape[i] == 'f' ? (text[i] >= '0' && text[i] <= '7')
                      : text[i] == shape[i];
        if (!ok) {
            return false;   // also where a shorter TEXT ends: its '\0' fits no position
        }
    }
    return text[sizeof shape - 1] == '\0';
}

// An action at ARGV[*I], ACTION or --plan: what it asks for, and its argument after it. *I ends
// on the last argument it took.
[[nodiscard]] static enum args_error parse_action(const struct action_info *action, int argc,
                                                  char *const argv[], int *i, struct args *args)
{
    if (action == nullptr) {   // --plan: the action to plan comes next
        (*i)++;
        if (*i >= argc) {
            args->bad_arg = nullptr;
            return ARGS_BAD_PLAN;
        }
        args->bad_arg = argv[*i];
        action = find_action(args->info, argv[*i], true);
        if (action == nullptr) {
            return ARGS_BAD_PLAN;
        }
        args->plan = true;
    }
    args->action = action->action;
    if (action->argument == TAKES_NOTHING) {
        return ARGS_OK;
    }
    // Like v4, a missing GEN gets the same message as a wrong one, and so does CLOCKS.
    const enum args_error bad = action->argument == TAKES_GEN ? ARGS_BAD_GEN : ARGS_BAD_CLOCKS;
    (*i)++;
    if (*i >= argc) {
        args->bad_arg = nullptr;
        return bad;
    }
    args->bad_arg = argv[*i];
    const bool ok = action->argument == TAKES_GEN ? parse_gen(argv[*i], &args->gen)
                                                  : parse_clocks(argv[*i], &args->clocks);
    return ok ? ARGS_OK : bad;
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

    // help, -h or --help after the command asks for its help; nothing else matters then.
    for (int i = 2; i < argc; i++) {
        if (is_help(argv[i])) {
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

    unsigned given = 0;                 // the options seen so far
    const char *action_given = nullptr;   // the action's option, as the table spells it
    for (int i = 2; i < argc; i++) {
        const char *arg = argv[i];
        args->bad_arg = arg;   // the argument at fault, if this one is wrong

        // One of the command's actions, or --plan for one of them
        const bool plan = has_actions(info) && strcmp(arg, PLAN) == 0;
        const struct action_info *action = plan ? nullptr : find_action(info, arg, false);
        if (plan || action != nullptr) {
            const char *option = plan ? PLAN : action->option;
            if (action_given != nullptr) {
                if (strcmp(option, action_given) == 0) {
                    return ARGS_REPEATED;
                }
                args->first_action = action_given;
                return ARGS_TWO_ACTIONS;
            }
            action_given = option;
            const enum args_error error = parse_action(action, argc, argv, &i, args);
            if (error != ARGS_OK) {
                return error;
            }
            continue;
        }

        const struct option_info *option = find_option(arg);
        if (option == nullptr || (info->options & option->option) == 0) {
            return ARGS_UNEXPECTED;
        }
        if ((given & option->option) != 0) {
            return ARGS_REPEATED;
        }
        given |= option->option;

        switch (option->option) {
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
            if (!args_is_pci_address(argv[i])) {
                return ARGS_BAD_GPU;
            }
            memcpy(args->gpu, argv[i], PCI_ADDRESS_SIZE);   // checked: exactly this long
            break;
        }
    }
    args->bad_arg = nullptr;

    if (has_actions(info) && action_given == nullptr) {
        return ARGS_NO_ACTION;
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
