/**
 * @file fuzz_args.c
 * @brief Fuzz target of args.c: args_parse() on the input as a command line, against the grammar
 * written out a second time, and args_show(), args_is_pci_address() and args_parse_clocks().
 *
 * @details The input is a command line, the arguments after "egpuctl", split at its NUL bytes,
 * each in a buffer of its own size, so that a read past an argument's end shows. What
 * args_parse() makes of it is checked against the grammar of args.h, written out here a second
 * time: help, -h or --help after a command gives that command's help, whatever else is there;
 * --json is seen even when the command line is wrong, if the command takes it; otherwise a model
 * walks the arguments as the grammar reads them, the actions and --plan with them, and must find
 * the same result, the same argument at fault or none, and for a command line it takes the same
 * action, GEN or CLOCKS, and options. args_show() must keep the first 40 characters, each
 * printable or '?', then "..."; and args_is_pci_address() and args_parse_clocks() must agree with
 * naive versions. It is needed because the grammar keeps a command line egpuctl doesn't know from
 * reaching any action, which runs as root, and an argument no test thought of must neither
 * overrun a buffer nor be taken for another (S3, C5). It runs in the test fuzz and in
 * tools/fuzz.sh, as fuzz.h says.
 *
 * @see args.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "args.h"
#include "fuzz.h"

/**
 * @brief A command of the grammar: a name it answers to, its options and its actions.
 *
 * @details Each action takes --plan too, with the action's name after it.
 */
struct row {
    /** The name. */
    const char *name;
    /** The command it is. */
    enum command command;
    /** Whether it takes --json. */
    bool json;
    /** Whether it takes --gpu ADDRESS. */
    bool gpu;
    /** Whether it takes --force. */
    bool force;
    /** Whether it takes link's actions: --lock GEN, --unlock, --plan lock GEN, --plan unlock. */
    bool link;
    /** Whether it takes clock's: --lock CLOCKS, --unlock, --plan lock CLOCKS, --plan unlock. */
    bool clock;
    /** Whether it takes system's: --prepare, --restore, --plan prepare, --plan restore. */
    bool system;
};

/** @brief The grammar: every name a command answers to. */
static const struct row grammar[] = {
    {
        .name = "link",
        .command = COMMAND_LINK,
        .json = true,
        .gpu = true,
        .force = true,
        .link = true,
        .clock = false,
        .system = false,
    },
    {
        .name = "clock",
        .command = COMMAND_CLOCK,
        .json = true,
        .gpu = true,
        .force = false,
        .link = false,
        .clock = true,
        .system = false,
    },
    {
        .name = "status",
        .command = COMMAND_STATUS,
        .json = true,
        .gpu = true,
        .force = false,
        .link = false,
        .clock = false,
        .system = false,
    },
    {
        .name = "system",
        .command = COMMAND_SYSTEM,
        .json = true,
        .gpu = false,
        .force = false,
        .link = false,
        .clock = false,
        .system = true,
    },
    {
        .name = "help",
        .command = COMMAND_HELP,
        .json = false,
        .gpu = false,
        .force = false,
        .link = false,
        .clock = false,
        .system = false,
    },
    {
        .name = "-h",
        .command = COMMAND_HELP,
        .json = false,
        .gpu = false,
        .force = false,
        .link = false,
        .clock = false,
        .system = false,
    },
    {
        .name = "--help",
        .command = COMMAND_HELP,
        .json = false,
        .gpu = false,
        .force = false,
        .link = false,
        .clock = false,
        .system = false,
    },
    {
        .name = "version",
        .command = COMMAND_VERSION,
        .json = true,
        .gpu = false,
        .force = false,
        .link = false,
        .clock = false,
        .system = false,
    },
};

/**
 * @brief Returns the grammar's row of the command @p name, or nullptr if it is none.
 *
 * @details It is needed to know what the command typed takes. It is used by check_parse().
 *
 * @param[in] name  The first argument.
 *
 * @return The row, or nullptr.
 */
[[nodiscard]] static const struct row *lookup(const char *name)
{
    for (size_t i = 0; i < sizeof grammar / sizeof grammar[0]; i++) {
        if (strcmp(name, grammar[i].name) == 0) {
            return &grammar[i];
        }
    }
    return nullptr;
}

/**
 * @brief Tells whether @p arg asks for help: help, -h or --help.
 *
 * @details It is needed because help after a command wins over everything else. It is used by
 * check_parse().
 *
 * @param[in] arg  The argument.
 *
 * @retval true   It asks for help.
 * @retval false  It doesn't.
 */
[[nodiscard]] static bool is_help(const char *arg)
{
    return strcmp(arg, "help") == 0 || strcmp(arg, "-h") == 0 || strcmp(arg, "--help") == 0;
}

/**
 * @brief Tells whether @p arg is a GEN: one digit, 1 to 4, as v4 checks it.
 *
 * @details It is needed by the model of link --lock. It is used by walk().
 *
 * @param[in] arg  The argument.
 *
 * @retval true   It is a GEN.
 * @retval false  It isn't.
 */
[[nodiscard]] static bool naive_gen(const char *arg)
{
    return strlen(arg) == 1 && arg[0] >= '1' && arg[0] <= '4';
}

/**
 * @brief Returns the action of @p row's command that @p arg names: as an option, or after --plan
 * as a word.
 *
 * @details It is needed by the model to tell an action from an option. It is used by walk().
 *
 * @param[in] row   The command's row.
 * @param[in] arg   The argument.
 * @param[in] word  Whether it comes after --plan, as "lock" rather than "--lock".
 *
 * @return The action, or ACTION_NONE if it names none the command takes.
 */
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

/**
 * @brief Reads @p arg as CLOCKS as clock takes it: low or none.
 *
 * @details It is needed by the model of clock --lock. It is used by walk().
 *
 * @param[in]  arg     The argument.
 * @param[out] clocks  Receives the CLOCKS; left as it was on failure.
 *
 * @retval true   It is low or none.
 * @retval false  It isn't.
 */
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

/**
 * @brief Reads @p arg as CLOCKS as the lock record keeps it: v4's low, p0 or none.
 *
 * @details It is needed as the naive version args_parse_clocks() is checked against. It is used
 * by check_words().
 *
 * @param[in]  arg     The argument.
 * @param[out] clocks  Receives the CLOCKS; left as it was on failure.
 *
 * @retval true   It is low, p0 or none.
 * @retval false  It isn't.
 */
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

/** @brief What the grammar makes of a command line, as the model walks it. */
struct model {
    /** The error, or ARGS_OK. */
    enum args_error error;
    /** The argument at fault, as an index into the tokens; -1 for none. */
    int bad;
    /** After ARGS_TWO_ACTIONS: the action given first. */
    const char *first;
    /** The action. */
    enum action action;
    /** Whether --plan was given. */
    bool plan;
    /** The GEN, for link --lock. */
    unsigned gen;
    /** The CLOCKS, for clock --lock. */
    enum clocks clocks;
    /** Whether --json was given. */
    bool json;
    /** Whether --force was given. */
    bool force;
    /** The ADDRESS after --gpu, or nullptr. */
    const char *gpu;
};

/**
 * @brief Returns @p model with the error @p error at the argument @p bad.
 *
 * @details It is needed so that each refusal in walk() is one line. It is used by walk().
 *
 * @param[in] model  What the model found so far.
 * @param[in] error  The error.
 * @param[in] bad    The argument at fault, as an index into the tokens; -1 for none.
 *
 * @return The model, refused.
 */
static struct model refuse(struct model model, enum args_error error, int bad)
{
    model.error = error;
    model.bad = bad;
    return model;
}

/**
 * @brief Walks the arguments after the command as the grammar of args.h reads them, up to the
 * first that is wrong.
 *
 * @details An action, or --plan and an action's name, comes once: a second is ARGS_REPEATED if
 * it is the same, else ARGS_TWO_ACTIONS. --lock takes a GEN for link and CLOCKS for clock. Each
 * option the command takes comes at most once, --gpu with an ADDRESS; anything else is
 * ARGS_UNEXPECTED. A command with actions needs one. It is needed as the model args_parse() is
 * checked against. It is used by check_parse().
 *
 * @param[in] row     The command's row.
 * @param[in] count   How many arguments there are after the command.
 * @param[in] tokens  The arguments after the command.
 *
 * @return What the grammar makes of them.
 */
[[nodiscard]] static struct model walk(const struct row *row, int count, char *const tokens[])
{
    struct model m = {
        .error = ARGS_OK,
        .bad = -1,
    };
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
                return refuse(m, strcmp(token, action_given) == 0 ? ARGS_REPEATED : ARGS_TWO_ACTIONS, i);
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
            // GEN for link, CLOCKS for clock
            if (action == ACTION_LOCK) {
                const enum args_error bad = row->link ? ARGS_BAD_GEN : ARGS_BAD_CLOCKS;
                if (next == count) {
                    return refuse(m, bad, -1);
                }
                if (row->link ? !naive_gen(tokens[next]) : !naive_clock_clocks(tokens[next], &m.clocks)) {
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
        bool *seen = strcmp(token, "--json") == 0 && row->json ? &json : strcmp(token, "--gpu") == 0 && row->gpu ? &gpu : strcmp(token, "--force") == 0 && row->force ? &force : nullptr;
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

/**
 * @brief Checks args_parse() on a command line, against the grammar.
 *
 * @details Fills the result with garbage first, so that a member args_parse() doesn't set shows.
 * No arguments give the overview; an unknown command is refused at it; help after the command
 * gives its help; --json is seen if the command takes it; and everything else must be what walk()
 * finds. It is needed because every command line reaches the actions through args_parse(). It
 * runs first for each input.
 *
 * @param[in] argc  How many arguments there are, "egpuctl" first.
 * @param[in] argv  The arguments, each in a buffer of its own size, ending with nullptr.
 */
static void check_parse(int argc, char *const argv[])
{
    struct args args;
    // Garbage: args_parse() must set every member
    memset(&args, 0x5a, sizeof args);
    const enum args_error error = args_parse(argc, argv, &args);
    if (argc < 2) {
        FUZZ_CHECK(error == ARGS_OK && args.command == COMMAND_HELP && args.info == nullptr && args.topic == nullptr && !args.json);
        return;
    }
    const struct row *row = lookup(argv[1]);
    if (row == nullptr) {
        FUZZ_CHECK(error == ARGS_UNKNOWN_COMMAND && args.bad_arg == argv[1] && args.info == nullptr);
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
        FUZZ_CHECK(error == ARGS_OK && args.command == COMMAND_HELP && args.topic == args.info && !args.json);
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
    FUZZ_CHECK(args.action == want.action && args.plan == want.plan && args.gen == want.gen && args.clocks == want.clocks);
    FUZZ_CHECK(args.json == want.json && args.force == want.force);
    FUZZ_CHECK(want.gpu != nullptr ? strcmp(args.gpu, want.gpu) == 0 : args.gpu[0] == '\0');
}

/**
 * @brief Checks args_show() on @p arg, in a buffer of exactly ARGS_SHOWN_SIZE bytes.
 *
 * @details The first ARGS_SHOWN_MAX characters, each printable ASCII or '?', then "..." if there
 * were more. It is needed because egpuctl shows an argument at fault in its messages through
 * args_show(). It runs for each argument.
 *
 * @param[in] arg  The argument.
 */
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

/**
 * @brief Checks args_is_pci_address() and args_parse_clocks() on @p arg, against naive versions.
 *
 * @details A CLOCKS it takes must also give its name back. It is needed because every address
 * egpuctl takes from outside, and every CLOCKS a record holds, is checked with these. It runs for
 * each argument.
 *
 * @param[in] arg  The argument.
 */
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
