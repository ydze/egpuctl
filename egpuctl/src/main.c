// egpuctl - locks the eGPU's PCIe link speed before the NVIDIA driver loads.
//
// So far only "help" and "version" work, and only the first argument is read. The command
// table and the argument grammar (S3) replace this dispatch in step 2.

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "texts.h"

// egpuctl's commands that aren't written yet; each one fails with exit code 1.
static const char *const unwritten_commands[] = {
    "run", "status", "prepare", "undo", "uninstall", "install",
};

static bool is_help(const char *arg)
{
    return strcmp(arg, "help") == 0 || strcmp(arg, "--help") == 0 || strcmp(arg, "-h") == 0;
}

int main(int argc, char *argv[])
{
    // No command shows the help and succeeds (v4 exited with 1).
    if (argc < 2 || is_help(argv[1])) {
        fputs(TXT_HELP "\n", stdout);
        return EXIT_SUCCESS;
    }

    const char *command = argv[1];

    if (strcmp(command, "version") == 0) {
        printf(TXT_VERSION "\n", EGPUCTL_VERSION, EGPUCTL_INTERFACE_VERSION);
        return EXIT_SUCCESS;
    }

    for (size_t i = 0; i < sizeof unwritten_commands / sizeof unwritten_commands[0]; i++) {
        if (strcmp(command, unwritten_commands[i]) == 0) {
            fprintf(stderr, TXT_NOT_WRITTEN_YET "\n", unwritten_commands[i]);
            return EXIT_FAILURE;
        }
    }

    // Unknown command: the help goes to stderr (v4: stdout), so it can't pass for output.
    fputs(TXT_HELP "\n", stderr);
    return EXIT_FAILURE;
}
