/**
 * @file grub.h
 * @brief The kernel parameters in /etc/default/grub, and the GRUB menu built from it.
 *
 * @details Adds the parameters to /etc/default/grub's text and removes them, checks whether the
 * file and the menu have them, and rebuilds the menu. The parameters go at the start of
 * GRUB_CMDLINE_LINUX_DEFAULT, right after its opening quote; update-grub (or grub-mkconfig) builds
 * the menu, /boot/grub/grub.cfg, from that file, so the kernel gets them from the next boot on. The
 * text functions take a file's bytes, any bytes, and read them line by line as sed and awk do: a
 * line ends at a line break, and the last one may have none. They are needed so that egpuctl
 * changes only the parameters in a file the user also edits, and leaves every other byte as it was,
 * except that removing them also gives a last line without a line break one. They are used by
 * system --prepare and --restore, and their plans.
 *
 * @par The line on the user's computer
 * After system --prepare, in one line:
 * @verbatim
 *   GRUB_CMDLINE_LINUX_DEFAULT='modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm
 *   thunderbolt.clx=0 quiet splash ...'
 * @endverbatim
 *
 * @see grub.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_GRUB_H
#define EGPUCTL_GRUB_H

#include <stddef.h>

// For FILES_SIZE.
#include "files.h"

/**
 * @brief The kernel parameters: the boot blacklist for the driver, and USB4 low-power states (CLx)
 * off.
 *
 * @details Not in texts.h: it is what the files hold, which egpuctl looks for byte for byte.
 */
constexpr char GRUB_PARAMS[] = "modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm thunderbolt.clx=0";

/** @brief The file the parameters go in. */
constexpr char GRUB_FILE[] = "/etc/default/grub";

/** @brief Its backup, made before the parameters are added, so the user can put it back. */
constexpr char GRUB_BACKUP[] = "/etc/default/grub.egpuctl-backup";

/** @brief The GRUB menu, which update-grub builds from GRUB_FILE. */
constexpr char GRUB_MENU[] = "/boot/grub/grub.cfg";

/**
 * @brief The room for an edited GRUB file: twice the longest file read whole, so the parameters
 * fit into every line of any file there is reason to edit.
 */
constexpr size_t GRUB_EDITED_SIZE = 2 * FILES_SIZE;

/**
 * @brief Gives the next line of @p text, from @p pos on.
 *
 * @details A line ends at a line break, which isn't part of it, and the last one may have none,
 * as sed and awk read lines. It is needed so that every function here, and the plans, read
 * the file's lines alike. It is used to go through the lines of the GRUB file, the old and the
 * edited.
 *
 * @param[in]     text         The text; any bytes.
 * @param[in]     length       Its length in bytes.
 * @param[in,out] pos          Where the line starts; receives where the line after it starts.
 * @param[out]    line         Receives the line's first byte.
 * @param[out]    line_length  Receives its length, without its line break.
 *
 * @retval true   The line is in @p line and @p line_length.
 * @retval false  There is none: the last line came before.
 */
[[nodiscard]] bool grub_next_line(const char *text, size_t length, size_t *pos, const char **line, size_t *line_length);

/**
 * @brief Tells whether @p text has the parameters anywhere.
 *
 * @details Looks for GRUB_PARAMS as one run of bytes, in any line and at any place in it. It is
 * needed so that prepare adds the parameters once, and restore removes them only where they are.
 * It is used by both on /etc/default/grub.
 *
 * @param[in] text    The text; any bytes.
 * @param[in] length  Its length in bytes.
 *
 * @retval true   The parameters are there.
 * @retval false  They aren't.
 */
[[nodiscard]] bool grub_has_params(const char *text, size_t length);

/**
 * @brief Tells whether @p text has a line where the parameters go, one that starts
 * `GRUB_CMDLINE_LINUX_DEFAULT="` or `GRUB_CMDLINE_LINUX_DEFAULT='`.
 *
 * @details It is needed because, without such a line, the edit would add the parameters nowhere,
 * and prepare must stop rather than say it added them. It is used by system --prepare before it
 * adds the parameters.
 *
 * @param[in] text    The text; any bytes.
 * @param[in] length  Its length in bytes.
 *
 * @retval true   There is such a line.
 * @retval false  There is none.
 */
[[nodiscard]] bool grub_has_cmdline(const char *text, size_t length);

/**
 * @brief Adds the parameters and a space after the opening quote of every line where they go.
 *
 * @details The rest is as it was, a last line without a line break too. It is needed so that the
 * next boot has the parameters. It is used by system --prepare and its plan.
 *
 * @param[in]  text           The file's text; any bytes.
 * @param[in]  length         Its length in bytes.
 * @param[out] edited         Receives the edited text.
 * @param[in]  size           The size of @p edited.
 * @param[out] edited_length  Receives the edited text's length; 0 if it doesn't fit.
 *
 * @retval true   The edited text is in @p edited.
 * @retval false  It doesn't fit (C2).
 */
[[nodiscard]] bool grub_add_params(const char *text, size_t length, char *edited, size_t size, size_t *edited_length);

/**
 * @brief Removes the parameters from every line.
 *
 * @details In every line, the first GRUB_PARAMS followed by a space goes with its space, as
 * prepare added them, or where there is none, the first GRUB_PARAMS alone; and every line ends
 * with a line break, the last one too. It is needed so that the next boot has neither the boot
 * blacklist nor thunderbolt.clx=0. It is used by system --restore and its plan.
 *
 * @param[in]  text           The file's text; any bytes.
 * @param[in]  length         Its length in bytes.
 * @param[out] edited         Receives the edited text.
 * @param[in]  size           The size of @p edited.
 * @param[out] edited_length  Receives the edited text's length; 0 if it doesn't fit.
 *
 * @retval true   The edited text is in @p edited.
 * @retval false  It doesn't fit (C2).
 */
[[nodiscard]] bool grub_remove_params(const char *text, size_t length, char *edited, size_t size, size_t *edited_length);

/**
 * @brief Tells whether the GRUB menu has the parameters.
 *
 * @details Looks for GRUB_PARAMS as one run of bytes anywhere in the menu, which it reads a chunk
 * at a time, as it may be longer than any buffer (files_contains()). It is needed so that prepare
 * rebuilds the menu only when it must. It is used by system --prepare and its plan.
 *
 * @retval true   The menu has them.
 * @retval false  It doesn't, or it can't be read.
 */
[[nodiscard]] bool grub_menu_has_params(void);

/**
 * @brief Rebuilds the GRUB menu.
 *
 * @details Runs update-grub or, where that is missing, grub-mkconfig -o /boot/grub/grub.cfg. Each
 * line it prints becomes a message once it has finished. It is needed so that the parameters
 * added or removed take hold at the next boot. It is used by system --prepare when the menu lacks
 * the parameters, and always by system --restore, so that the menu matches the GRUB file
 * whatever it held, a part of the parameters too, which grub_menu_has_params() doesn't see.
 *
 * @param[in] plan  Whether only to say which it would run.
 *
 * @warning Stops egpuctl if neither is installed, or it fails.
 */
void grub_update_menu(bool plan);

#endif
