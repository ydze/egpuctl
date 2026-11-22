// grub.h - the kernel parameters in /etc/default/grub, and the GRUB menu built from it, as v4's
// apply_blocks(), remove_blocks() and update_grub_cfg() change them.
//
// The parameters go at the start of GRUB_CMDLINE_LINUX_DEFAULT, right after its opening quote.
// This laptop has, in one line:
//
//   GRUB_CMDLINE_LINUX_DEFAULT='modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm
//   thunderbolt.clx=0 quiet splash ...'
//
// update-grub (or grub-mkconfig) builds the menu, /boot/grub/grub.cfg, from that file, so the
// kernel gets them from the next boot on.
//
// The text functions take a file's bytes, any bytes, and read them line by line as sed and awk
// do: a line ends at a line break, and the last one may have none.

#ifndef EGPUCTL_GRUB_H
#define EGPUCTL_GRUB_H

#include <stddef.h>

#include "files.h"   // FILES_SIZE

// v4's PARAMS: the boot blacklist for the driver, and USB4 low-power states (CLx) off. Not in
// texts.h: it is what the files hold, which v4 looks for byte for byte.
constexpr char GRUB_PARAMS[] =
    "modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm thunderbolt.clx=0";

constexpr char GRUB_FILE[] = "/etc/default/grub";
constexpr char GRUB_BACKUP[] = "/etc/default/grub.egpu-backup";   // v4's $GRUB_FILE.egpu-backup
constexpr char GRUB_MENU[] = "/boot/grub/grub.cfg";

// The room for an edited GRUB file: twice the longest file read whole, so the parameters fit
// into every line of any file there is reason to edit
constexpr size_t GRUB_EDITED_SIZE = 2 * FILES_SIZE;

// The next line of TEXT, LENGTH bytes, from *POS on: *LINE and *LINE_LENGTH, without its line
// break, and *POS where the line after it starts. False after the last line.
[[nodiscard]] bool grub_next_line(const char *text, size_t length, size_t *pos,
                                  const char **line, size_t *line_length);

// v4's grep -qF -- "$PARAMS": the parameters anywhere in TEXT
[[nodiscard]] bool grub_has_params(const char *text, size_t length);

// Whether LINE, LENGTH bytes, is where the parameters go: v4's ^GRUB_CMDLINE_LINUX_DEFAULT=["']
[[nodiscard]] bool grub_is_cmdline(const char *line, size_t length);

// v4's grep -qE "^GRUB_CMDLINE_LINUX_DEFAULT=[\"']": TEXT has such a line
[[nodiscard]] bool grub_has_cmdline(const char *text, size_t length);

// v4's sed -E "s/^(GRUB_CMDLINE_LINUX_DEFAULT=[\"'])/\1$PARAMS /": the parameters and a space
// after the opening quote of every such line, and the rest as it was. The result goes into
// EDITED, SIZE bytes, and its length into *EDITED_LENGTH. False if it doesn't fit (C2).
[[nodiscard]] bool grub_add_params(const char *text, size_t length, char *edited, size_t size,
                                   size_t *edited_length);

// v4's awk: in every line the first "$PARAMS " goes, or where there is none, the first
// "$PARAMS"; and every line ends with a line break, as awk prints it. The result goes into
// EDITED as for grub_add_params().
[[nodiscard]] bool grub_remove_params(const char *text, size_t length, char *edited,
                                      size_t size, size_t *edited_length);

// v4's [[ -r $GRUB_CFG ]] && grep -qF -- "$PARAMS" "$GRUB_CFG": the menu has the parameters
[[nodiscard]] bool grub_menu_has_params(void);

// v4's update_grub_cfg(): rebuilds the menu with update-grub, or where that is missing, with
// grub-mkconfig -o /boot/grub/grub.cfg. Each line it prints is a message. Stops egpuctl with
// v4's message if neither is installed, or it fails. DRY_RUN: it only says which it would run.
void grub_update_menu(bool dry_run);

#endif
