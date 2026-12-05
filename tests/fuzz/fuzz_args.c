// fuzz_args.c - fuzzes the argument grammar (args.c, S3): args_parse(), args_show(),
// args_is_pci_address() and args_parse_clocks().
//
// The input is a command line, the arguments after "egpuctl", split at its NUL bytes, each in a
// buffer of its own size, so a read past an argument's end shows. What args_parse() makes of it
// is checked against the grammar of args.h, written out here a second time (since step 18, with
// the actions; since step 19, with clock's; since step 20, with link's --unlock):
//   - help, -h or --help after a command gives that command's help, whatever else is there;
//   - --json is seen even when the command line is wrong, if the command takes it;
//   - otherwise a model walks the arguments as the grammar reads them, and must find the same:
//     the same result, the same argument at fault (or none), and for a command line it takes,
//     the same action, GEN or CLOCKS, and options.
// args_show() must keep the first 40 characters, each printable or '?', then "..."; and
// args_is_pci_address() and args_parse_clocks() must agree with naive versions.

#include "args.h"
#include "fuzz.h"

// The grammar: every name a command answers to, its options, and its actions: link's --lock GEN
// and --unlock, clock's --lock CLOCKS and --unlock, system's --prepare and --restore, and for
// each --plan with an action's name after it
static const struct row {
    const char *name;
    enum command command;
    bool json;
    bool gpu;
    bool force;
    bool link;     // --lock GEN, --unlock, --plan lock GEN, --plan unlock
    bool clock;    // --lock CLOCKS, --unlock, --plan lock CLOCKS, --plan unlock
    bool system;   // --prepare, --restore, --plan prepare, --plan restore
} grammar[] = {
    { "link", COMMAND_LINK, true, true, true, true, false, false },
    { "clock", COMMAND_CLOCK, true, true, false, false, true, false },
    { "status", COMMAND_STATUS, true, true, false, false, false, false },
    { "system", COMMAND_SYSTEM, true, false, false, false, false, true },
    { "help", COMMAND_HELP, false, false, false, false, false, false },
    { "-h", COMMAND_HELP, false, false, false, false, false, false },
    { "--help", COMMAND_HELP, false, false, false, false, false, false },
    { "version", COMMAND_VERSION, true, false, false, false, false, false },
};

[[nodiscard]] static const struct row *lookup(const char *name)
{
    for (size_t i = 0; i < sizeof grammar / sizeof grammar[0]; i++) {
        if (strcmp(name, grammar[i].name) == 0) {
            return &grammar[i];
        }
    }
    return nullptr;
}

[[nodiscard]] static bool is_help(const char *arg)
{
    return strcmp(arg, "help") == 0 || strcmp(arg, "-h") == 0 || strcmp(arg, "--help") == 0;
}

[[nodiscard]] static bool naive_gen(const char *arg)
{
    return strlen(arg) == 1 && arg[0] >= '1' && arg[0] <= '4';
}

// The action ROW's command takes that ARG names: as an option, or after --plan as a WORD
[[nodiscard]] static enum action naive_action(const struct row *row, const char *arg, bool word)
{
    if ((row->link || row->clock) && strcmp(arg, word ? "lock" : "--lock") == 0) {
        return ACTION_LOCK;
    }
    if ((row->link || row->clock) && strcmp(arg, word ? "unlock" : "--unlock") == 0) {
        return ACTION_UNLOCK;
    }
    if (row->system && strcmp(arg, word ? "prepare" : "--prepare") == 0) {
        return ACTION_PREPARE;
    }
    if (row->system && strcmp(arg, word ? "restore" : "--restore") == 0) {
        return ACTION_RESTORE;
    }
    return ACTION_NONE;
}

// CLOCKS as clock takes it: low or none
[[nodiscard]] static bool naive_clock_clocks(const char *arg, enum clocks *clocks)
{
    if (strcmp(arg, "low") == 0) {
        *clocks = CLOCKS_LOW;
    } else if (strcmp(arg, "none") == 0) {
        *clocks = CLOCKS_NONE;
    } else {
        return false;
    }
    return true;
}

// CLOCKS as the lock record keeps it: v4's low, p0 or none
[[nodiscard]] static bool naive_clocks(const char *arg, enum clocks *clocks)
{
    if (strcmp(arg, "low") == 0) {
        *clocks = CLOCKS_LOW;
    } else if (strcmp(arg, "p0") == 0) {
        *clocks = CLOCKS_P0;
    } else if (strcmp(arg, "none") == 0) {
        *clocks = CLOCKS_NONE;
    } else {
        return false;
    }
    return true;
}

// What the grammar makes of a command line
struct model {
    enum args_error error;
    int bad;             // the argument at fault, as an index into the tokens; -1: none
    const char *first;   // ARGS_TWO_ACTIONS: the action given first
    enum action action;
    bool plan;
    unsigned gen;
    enum clocks clocks;
    bool json;
    bool force;
    const char *gpu;     // the ADDRESS, or nullptr
};

static struct model refuse(struct model model, enum args_error error, int bad)
{
    model.error = error;
    model.bad = bad;
    return model;
}

// The grammar of args.h, from the first argument after the command to the first that is wrong
[[nodiscard]] static struct model walk(const struct row *row, int count, char *const tokens[])
{
    struct model m = { .error = ARGS_OK, .bad = -1 };
    const bool actions = row->link || row->clock || row->system;
    const char *action_given = nullptr;
    bool json = false;
    bool gpu = false;
    bool force = false;
    int i = 0;
    while (i < count) {
        const char *token = tokens[i];
        const bool plan = actions && strcmp(token, "--plan") == 0;
        enum action action = naive_action(row, token, false);
        if (plan || action != ACTION_NONE) {
            if (action_given != nullptr) {
                m.first = action_given;
                return refuse(m, strcmp(token, action_given) == 0 ? ARGS_REPEATED
                                                                  : ARGS_TWO_ACTIONS, i);
            }
            action_given = token;
            int next = i + 1;
            if (plan) {
                if (next == count) {
                    return refuse(m, ARGS_BAD_PLAN, -1);
                }
                action = naive_action(row, tokens[next], true);
                if (action == ACTION_NONE) {
                    return refuse(m, ARGS_BAD_PLAN, next);
                }
                m.plan = true;
                next++;
            }
            m.action = action;
            if (action == ACTION_LOCK) {   // GEN for link, CLOCKS for clock
                const enum args_error bad = row->link ? ARGS_BAD_GEN : ARGS_BAD_CLOCKS;
                if (next == count) {
                    return refuse(m, bad, -1);
                }
                if (row->link ? !naive_gen(tokens[next])
                              : !naive_clock_clocks(tokens[next], &m.clocks)) {
                    return refuse(m, bad, next);
                }
                if (row->link) {
                    m.gen = (unsigned)(tokens[next][0] - '0');
                }
                next++;
            }
            i = next;
            continue;
        }
        bool *seen = strcmp(token, "--json") == 0 && row->json     ? &json
                   : strcmp(token, "--gpu") == 0 && row->gpu       ? &gpu
                   : strcmp(token, "--force") == 0 && row->force   ? &force
                                                                   : nullptr;
        if (seen == nullptr) {
            return refuse(m, ARGS_UNEXPECTED, i);
        }
        if (*seen) {
            return refuse(m, ARGS_REPEATED, i);
        }
        *seen = true;
        if (seen == &gpu) {
            if (i + 1 == count) {
                return refuse(m, ARGS_BAD_GPU, -1);
            }
            if (!fuzz_is_pci_address(tokens[i + 1])) {
                return refuse(m, ARGS_BAD_GPU, i + 1);
            }
            m.gpu = tokens[i + 1];
            i++;
        }
        i++;
    }
    if (actions && action_given == nullptr) {
        return refuse(m, ARGS_NO_ACTION, -1);
    }
    m.json = json;
    m.force = force;
    return m;
}

static void check_parse(int argc, char *const argv[])
{
    struct args args;
    memset(&args, 0x5a, sizeof args);   // garbage: args_parse() must set every member
    const enum args_error error = args_parse(argc, argv, &args);
    if (argc < 2) {
        FUZZ_CHECK(error == ARGS_OK && args.command == COMMAND_HELP && args.info == nullptr
                   && args.topic == nullptr && !args.json);
        return;
    }
    const struct row *row = lookup(argv[1]);
    if (row == nullptr) {
        FUZZ_CHECK(error == ARGS_UNKNOWN_COMMAND && args.bad_arg == argv[1]
                   && args.info == nullptr);
        return;
    }
    FUZZ_CHECK(args.info != nullptr && args.info->command == row->command);
    FUZZ_CHECK(strcmp(args.info->name, is_help(argv[1]) ? "help" : argv[1]) == 0);

    const int count = argc - 2;
    char *const *tokens = &argv[2];
    bool help = false;
    bool json = false;
    for (int i = 0; i < count; i++) {
        help = help || is_help(tokens[i]);
        json = json || strcmp(tokens[i], "--json") == 0;
    }
    // help, -h or --help after the command asks for its help, whatever else is there
    if (help) {
        FUZZ_CHECK(error == ARGS_OK && args.command == COMMAND_HELP && args.topic == args.info
                   && !args.json);
        return;
    }
    // --json is seen even when the command line is wrong, if the command takes it
    FUZZ_CHECK(args.json == (json && row->json));

    const struct model want = walk(row, count, tokens);
    FUZZ_CHECK(error == want.error);
    FUZZ_CHECK(args.bad_arg == (want.bad >= 0 ? tokens[want.bad] : nullptr));
    if (error == ARGS_TWO_ACTIONS) {
        FUZZ_CHECK(args.first_action != nullptr && strcmp(args.first_action, want.first) == 0);
    }
    if (error != ARGS_OK) {
        return;
    }
    FUZZ_CHECK(args.command == row->command && args.topic == nullptr);
    FUZZ_CHECK(args.action == want.action && args.plan == want.plan && args.gen == want.gen
               && args.clocks == want.clocks);
    FUZZ_CHECK(args.json == want.json && args.force == want.force);
    FUZZ_CHECK(want.gpu != nullptr ? strcmp(args.gpu, want.gpu) == 0 : args.gpu[0] == '\0');
}

// args_show(): the first ARGS_SHOWN_MAX characters, each printable ASCII or '?', then "..." if
// there were more; in a buffer of exactly ARGS_SHOWN_SIZE bytes
static void check_show(const char *arg)
{
    char *shown = malloc(ARGS_SHOWN_SIZE);
    if (shown == nullptr) {
        abort();
    }
    args_show(shown, arg);
    const size_t length = strlen(arg);
    const size_t kept = length < ARGS_SHOWN_MAX ? length : ARGS_SHOWN_MAX;
    for (size_t i = 0; i < kept; i++) {
        const unsigned char c = (unsigned char)arg[i];
        FUZZ_CHECK(shown[i] == (c >= 0x20 && c <= 0x7e ? (char)c : '?'));
    }
    FUZZ_CHECK(strcmp(&shown[kept], length > ARGS_SHOWN_MAX ? "..." : "") == 0);
    free(shown);
}

static void check_words(const char *arg)
{
    FUZZ_CHECK(args_is_pci_address(arg) == fuzz_is_pci_address(arg));
    enum clocks got = CLOCKS_NONE;
    enum clocks want = CLOCKS_NONE;
    const bool ok = args_parse_clocks(arg, &got);
    FUZZ_CHECK(ok == naive_clocks(arg, &want));
    FUZZ_CHECK(!ok || (got == want && strcmp(args_clocks_name(got), arg) == 0));
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    // "egpuctl", then each part of the input between NUL bytes; none for an empty input
    size_t parts = 0;
    for (size_t i = 0; i < size; i++) {
        parts += data[i] == '\0' ? 1 : 0;
    }
    parts += size > 0 ? 1 : 0;
    char **argv = (char **)malloc((parts + 2) * sizeof *argv);
    if (argv == nullptr) {
        abort();
    }
    argv[0] = fuzz_copy("egpuctl", sizeof "egpuctl");
    size_t start = 0;
    for (size_t part = 0; part < parts; part++) {
        size_t end = start;
        while (end < size && data[end] != '\0') {
            end++;
        }
        argv[1 + part] = fuzz_string(&data[start], end - start);
        start = end + 1;
    }
    argv[1 + parts] = nullptr;
    const int argc = (int)(parts + 1);

    check_parse(argc, argv);
    for (int i = 1; i < argc; i++) {
        check_show(argv[i]);
        check_words(argv[i]);
    }
    for (int i = 0; i < argc; i++) {
        free(argv[i]);
    }
    free((void *)argv);
    return 0;
}
