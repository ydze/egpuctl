// egpu_driver.c - finds the eGPU through egpu.c, for check_discover.py.
//
//   egpu_driver text|json [ADDRESS]
//
// ADDRESS stands for --gpu's. When egpu_find() finds the eGPU, it prints one line each:
//
//   gpu 0000:03:00.0
//   port 0000:02:00.0
//   functions 0000:03:00.0 0000:03:00.1
//   path 0000:03:00.0 0000:02:00.0 0000:01:00.0 0000:00:01.1
//
// Otherwise it stops as egpuctl does, with v4's message (egpu_fail()): on the terminal, or
// with json as the result line.

#include <stdio.h>
#include <string.h>

#include "egpu.h"
#include "output.h"

static struct egpu egpu;   // static: it's over 4 KB

int main(int argc, char *argv[])
{
    if (argc < 2 || argc > 3) {
        return 2;
    }
    output_init(strcmp(argv[1], "json") == 0);

    char address[PCI_ADDRESS_SIZE] = "";
    if (argc == 3 && snprintf(address, sizeof address, "%s", argv[2]) >= (int)sizeof address) {
        return 2;   // longer than a PCI address, which args_parse() refuses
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
