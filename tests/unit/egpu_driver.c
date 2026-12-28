/**
 * @file egpu_driver.c
 * @brief Finds the eGPU through egpu.c and prints what it found, for the check discover.
 *
 * @details Runs egpu_find() as link, clock and status do, with --gpu's address if one is given, and
 * prints the GPU, its port, its functions and its PCI path, one line each. When it finds no eGPU it
 * stops as egpuctl does, with egpu_fail()'s message and exit code: on the terminal, or as the
 * result line with json. It is needed so that the check can see what egpu.c finds on fake systems,
 * and what it says when it finds nothing, without a whole command around it. It runs only from
 * check_discover.py, on fake systems, as CTest's test discover.
 *
 * @par Usage
 * @verbatim
 *   egpu_driver text|json [ADDRESS]
 * @endverbatim
 *
 * @see egpu.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <stdio.h>
#include <string.h>

#include "egpu.h"
#include "output.h"

/** @brief What egpu_find() finds; static, as it is over 4 KB. */
static struct egpu egpu;

/**
 * @brief Finds the eGPU and prints it, or stops with egpu_fail()'s message.
 *
 * @details It is needed as the driver's program. It runs for each case of the check discover: once
 * where the eGPU is found, and once in each mode where it isn't.
 *
 * @param[in] argc  Number of arguments, the program's name included.
 * @param[in] argv  "text" or "json", then the address, if any.
 *
 * @retval 0  The eGPU was found, and printed.
 * @retval 2  A wrong number of arguments, or an address longer than a PCI address, which egpuctl
 *            refuses.
 */
int main(int argc, char *argv[])
{
    if (argc < 2 || argc > 3) {
        return 2;
    }
    output_init(strcmp(argv[1], "json") == 0);

    char address[PCI_ADDRESS_SIZE] = "";
    // An address longer than a PCI address, which args_parse() refuses before egpu.c sees it.
    if (argc == 3 && snprintf(address, sizeof address, "%s", argv[2]) >= (int)sizeof address) {
        return 2;
    }
    const enum egpu_result result = egpu_find(address, &egpu);
    if (result != EGPU_FOUND) {
        egpu_fail(result, &egpu);
    }

    char list[EGPU_LIST_SIZE];
    printf("gpu %s\nport %s\n", egpu.gpu, egpu.port);
    egpu_join(list, egpu.functions, egpu.function_count);
    printf("functions %s\n", list);
    egpu_join(list, egpu.path, egpu.path_length);
    printf("path %s\n", list);
    return 0;
}
