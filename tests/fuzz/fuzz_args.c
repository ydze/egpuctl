// fuzz_args.c - fuzzes the argument grammar (args.c, S3): args_parse(), args_show(),
// args_is_pci_address() and args_parse_clocks().
//
// The input is a command line, the arguments after "egpuctl", split at its NUL bytes, each in a
// buffer of its own size, so a read past an argument's end shows. What args_parse() makes of it
// is checked against the grammar of args.h, written out here a second time:
//   - a command line it takes is in the grammar: walking the arguments given finds exactly what
//     it found, each option at most once, GEN before CLOCKS;
//   - one it refuses names an argument it was given, or none, with a reason that fits that one;
//   - --json is seen even then, when the command takes it.
// args_show() must keep the first 40 characters, each printable or '?', then "..."; and
// args_is_pci_address() and args_parse_clocks() must agree with naive versions.

#include "args.h"
#include "fuzz.h"

// The grammar: every name a command answers to, what it takes besides options (run: GEN and
// CLOCKS; help: one COMMAND at most), and its options
static const struct row {
    const char *name;
    enum command command;
    int positionals;
    bool dry_run;
    bool json;
    bool gpu;
    bool force;
} grammar[] = {
    { "run", COMMAND_RUN, 2, true, true, true, true },
    { "status", COMMAND_STATUS, 0, false, true, true, false },
    { "prepare", COMMAND_PREPARE, 0, true, true, false, false },
    { "undo", COMMAND_UNDO, 0, false, false, false, false },
    { "uninstall", COMMAND_UNDO, 0, false, false, false, false },
    { "install", COMMAND_INSTALL, 0, false, false, false, false },
    { "help", COMMAND_HELP, 1, false, false, false, false },
    { "-h", COMMAND_HELP, 1, false, false, false, false },
    { "--help", COMMAND_HELP, 1, false, false, false, false },
    { "version", COMMAND_VERSION, 0, false, true, false, false },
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
    return strcmp(arg, "-h") == 0 || strcmp(arg, "--help") == 0;
}

[[nodiscard]] static bool is_option(const char *arg)
{
    return arg[0] == '-' && arg[1] == '-';
}

// Whether ROW's command takes the option ARG
[[nodiscard]] static bool takes(const struct row *row, const char *arg)
{
    return (strcmp(arg, "--dry-run") == 0 && row->dry_run)
           || (strcmp(arg, "--json") == 0 && row->json) || (strcmp(arg, "--gpu") == 0 && row->gpu)
           || (strcmp(arg, "--force") == 0 && row->force);
}

[[nodiscard]] static bool naive_gen(const char *arg)
{
    return strlen(arg) == 1 && arg[0] >= '1' && arg[0] <= '4';
}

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

// A command line args_parse() took: its arguments after the command, walked once, must be
// exactly what it found
static void check_taken(const struct row *row, int count, char *const tokens[],
                        const struct args *args)
{
    bool dry_run = false;
    bool json = false;
    bool gpu = false;
    bool force = false;
    int positionals = 0;
    for (int i = 0; i < count; i++) {
        const char *token = tokens[i];
        if (strcmp(token, "--gpu") == 0) {
            FUZZ_CHECK(row->gpu && !gpu && i + 1 < count);
            FUZZ_CHECK(fuzz_is_pci_address(tokens[i + 1]) && strcmp(tokens[i + 1], args->gpu) == 0);
            gpu = true;
            i++;
            continue;
        }
        bool *seen = strcmp(token, "--dry-run") == 0 ? &dry_run
                   : strcmp(token, "--json") == 0    ? &json
                   : strcmp(token, "--force") == 0   ? &force
                                                     : nullptr;
        if (seen != nullptr) {
            FUZZ_CHECK(takes(row, token) && !*seen);
            *seen = true;
            continue;
        }
        FUZZ_CHECK(!is_option(token) && positionals < row->positionals);
        enum clocks clocks = CLOCKS_NONE;
        if (row->command == COMMAND_RUN && positionals == 0) {
            FUZZ_CHECK(naive_gen(token) && args->gen == (unsigned)(token[0] - '0'));
        } else if (row->command == COMMAND_RUN) {
            FUZZ_CHECK(naive_clocks(token, &clocks) && args->clocks == clocks);
        } else {
            const struct row *topic = lookup(token);
            FUZZ_CHECK(topic != nullptr && args->topic != nullptr
                       && args->topic->command == topic->command
                       && strcmp(args->topic->name, token) == 0);
        }
        positionals++;
    }
    FUZZ_CHECK(row->command != COMMAND_RUN || positionals == 2);
    FUZZ_CHECK(row->command == COMMAND_HELP ? positionals == 1 || args->topic == nullptr
                                            : args->topic == nullptr);
    FUZZ_CHECK(args->command == row->command && args->bad_arg == nullptr);
    FUZZ_CHECK(args->dry_run == dry_run && args->json == json && args->force == force);
    FUZZ_CHECK(gpu || args->gpu[0] == '\0');
}

// A command line args_parse() refused: the argument it names, TOKENS[AT] or none if AT is -1,
// must fit the reason
static void check_refused(const struct row *row, int count, char *const tokens[], int at,
                          enum args_error error)
{
    // What comes before it, or before the end if it names none: how many arguments that aren't
    // options, and whether its own text came before as an option, not as --gpu's ADDRESS
    const char *bad = at >= 0 ? tokens[at] : nullptr;
    const int before = at >= 0 ? at : count;
    int positionals = 0;
    bool repeated = false;
    for (int i = 0; i < before; i++) {
        const bool option = is_option(tokens[i]);
        repeated = repeated || (option && bad != nullptr && strcmp(tokens[i], bad) == 0);
        if (strcmp(tokens[i], "--gpu") == 0) {
            i++;   // its ADDRESS
        } else if (!option) {
            positionals++;
        }
    }
    enum clocks clocks = CLOCKS_NONE;
    switch (error) {
    case ARGS_OK:
        FUZZ_CHECK(false);
        break;
    case ARGS_UNKNOWN_COMMAND:   // only help's COMMAND here; an unknown command is checked before
        FUZZ_CHECK(row->command == COMMAND_HELP && bad != nullptr && !is_option(bad)
                   && lookup(bad) == nullptr && positionals == 0);
        break;
    case ARGS_BAD_GEN:
        FUZZ_CHECK(row->command == COMMAND_RUN);
        FUZZ_CHECK(bad == nullptr ? positionals == 0
                                  : !is_option(bad) && !naive_gen(bad) && positionals == 0);
        break;
    case ARGS_BAD_CLOCKS:
        FUZZ_CHECK(row->command == COMMAND_RUN);
        FUZZ_CHECK(bad == nullptr ? positionals == 1
                                  : !is_option(bad) && !naive_clocks(bad, &clocks)
                                        && positionals == 1);
        break;
    case ARGS_BAD_GPU:
        FUZZ_CHECK(row->gpu);
        FUZZ_CHECK(bad == nullptr ? count > 0 && strcmp(tokens[count - 1], "--gpu") == 0
                                  : at > 0 && strcmp(tokens[at - 1], "--gpu") == 0
                                        && !fuzz_is_pci_address(bad));
        break;
    case ARGS_UNEXPECTED:
        FUZZ_CHECK(bad != nullptr);
        FUZZ_CHECK(is_option(bad) ? !takes(row, bad) : positionals >= row->positionals);
        break;
    case ARGS_REPEATED:
        FUZZ_CHECK(bad != nullptr && takes(row, bad) && repeated);
        break;
    }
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
    // -h or --help after the command asks for its help, whatever else is there
    if (help) {
        FUZZ_CHECK(error == ARGS_OK && args.command == COMMAND_HELP && args.topic == args.info
                   && !args.json);
        return;
    }
    // --json is seen even when the command line is wrong, if the command takes it
    FUZZ_CHECK(args.json == (json && row->json));
    if (error == ARGS_OK) {
        check_taken(row, count, tokens, &args);
        return;
    }
    int at = -1;
    for (int i = 0; i < count; i++) {
        if (tokens[i] == args.bad_arg) {
            at = i;
        }
    }
    FUZZ_CHECK(args.bad_arg == nullptr || at >= 0);
    check_refused(row, count, tokens, at, error);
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
