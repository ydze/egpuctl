"""The fake modprobe's answer to "modprobe --show-depends MODULE", kmod's dry run.

It works out what kmod 34 prints for MODULE on the fake system at ROOT, from the fake system's
configuration, by kmod's own rules, and prints it; it loads nothing and changes nothing. It is
needed because status and the lock ask modprobe whether a load would get past the driver's
block (the block's check, docs/commands/block-check.md), and the answer depends on every file
of modprobe's configuration: the softdep file that prepare writes changes it, and so do the
driver 620's softdeps. program.sh runs it for the fake modprobe's --show-depends, unless the
test has a script of its own for it (fakesys.FakeSystem.set_show_depends()).

kmod's rules, from its libkmod-config.c and libkmod-module.c (kmod 34.2 and 34.3, the same in
both):

- The configuration: the files whose names end in .conf in /etc/modprobe.d, /run/modprobe.d,
  /usr/local/lib/modprobe.d, /usr/lib/modprobe.d and /lib/modprobe.d, and modules.softdep in the
  module folder, in one list sorted by file name (strcmp), the first of two with the same name
  kept (conf_files_insert_sorted()). Here each is the fake system's, under ROOT, and the module
  folder is ROOT/usr/lib/modules/KERNEL.
- Its install, softdep and options lines. A line that starts with '#' is a comment, and one that
  ends with a backslash goes on in the next. A module's name reads '-' as '_' (underscores()).
- A module's install command: the first install line that matches it (fnmatch). Its options:
  those of every options line that matches it, in order, then a space (module_options_concat()).
- Its softdeps: the first softdep line that matches it, and only that one. If that line names a
  module, pre or post, modprobe skips the module's install line and loads it from its file
  (ignorecmd), however many install lines it has.
- The list: each of the module's dependencies with its softdeps, then the module with its own:
  its pre softdeps, itself, its post softdeps. A softdep is a module of its own, visited once
  (__kmod_module_get_probe_list(), __kmod_module_fill_softdep()).
- Each module in the list as print_action() prints it: "install COMMAND OPTIONS" where it runs
  the install command, else "insmod PATH OPTIONS", or "builtin NAME" for one built into the
  kernel.

The modules are the user's computer's on kernel 7.4.0-rc2 with the NVIDIA driver 620 (MODULES),
their files and dependencies as modprobe --show-depends printed them there on Nov 28, 2026, with
nvidia.ko's own softdep in modules.softdep. The test fakesys (check_fakesys.py) compares the
model with what modprobe printed there.

Usage: kmod.py ROOT [MODULE]

Prints what modprobe prints, on stdout and stderr, and exits with its exit code: 0, or 1 for a
module that isn't in MODULES, which it reports as modprobe does one it can't find.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import fnmatch
import os
import sys

# The user's computer's kernel: the name of its module folder.
KERNEL = "7.4.0-rc2-3-MANJARO"

# The folders kmod reads its .conf files from, from the fake system's root.
FOLDERS = ("etc/modprobe.d", "run/modprobe.d", "usr/local/lib/modprobe.d", "usr/lib/modprobe.d", "lib/modprobe.d")

# The module folder, from the fake system's root: modules.softdep is there.
MODULE_FOLDER = f"usr/lib/modules/{KERNEL}"

# The modules nvidia_drm needs besides the NVIDIA driver's own, in the order they load.
DRM_HELPERS = ("wmi", "video", "cec", "drm_display_helper", "ttm", "drm_ttm_helper")

# Each module the user's computer has that the lock's modules lead to: name -> (its file in the
# module folder, or None if it is built in; all its dependencies, in the order they load).
MODULES = {
    "nvidia": ("extramodules/nvidia.ko.zst", ()),
    "nvidia_modeset": ("extramodules/nvidia-modeset.ko.zst", ("nvidia",)),
    "nvidia_drm": ("extramodules/nvidia-drm.ko.zst", (*DRM_HELPERS, "nvidia", "nvidia_modeset")),
    "nvidia_uvm": ("extramodules/nvidia-uvm.ko.zst", ("nvidia",)),
    "wmi": ("kernel/drivers/platform/wmi/wmi.ko.zst", ()),
    "video": ("kernel/drivers/acpi/video.ko.zst", ()),
    "cec": ("kernel/drivers/media/cec/core/cec.ko.zst", ()),
    "drm_display_helper": ("kernel/drivers/gpu/drm/display/drm_display_helper.ko.zst", ()),
    "ttm": ("kernel/drivers/gpu/drm/ttm/ttm.ko.zst", ()),
    "drm_ttm_helper": ("kernel/drivers/gpu/drm/drm_ttm_helper.ko.zst", ()),
    # What nvidia.ko's softdeps lead to (modules.softdep on the user's computer), and gf128mul,
    # which aesni_intel needs
    "ecdh_generic": (None, ()),
    "ecdsa_generic": (None, ()),
    "hmac": (None, ()),
    "x509_key_parser": (None, ()),
    "drbg": (None, ()),
    "jitterentropy_rng": (None, ()),
    "ctr": (None, ()),
    "gf128mul": ("kernel/lib/crypto/gf128mul.ko.zst", ()),
    "aesni_intel": ("kernel/arch/x86/crypto/aesni-intel.ko.zst", ("gf128mul",)),
    "padlock_aes": ("kernel/drivers/crypto/padlock-aes.ko.zst", ()),
    "gcm": ("kernel/crypto/gcm.ko.zst", ()),
}

# What a softdep's other names lead to, as kmod looks them up: an alias, or nothing on the reference
# (ghash_ce is ARM's).
ALIASES = {"aes": ("aesni_intel", "padlock_aes"), "ghash": (), "ghash_ce": ()}


def underscores(name):
    """Gives a module's name as kmod reads it, with '_' for each '-'.

    It is needed because kmod matches nvidia-drm and nvidia_drm alike, in a command line and in
    a configuration line. It is used on every module name read.

    Args:
        name: the name as written.

    Returns:
        The name with underscores.
    """
    return name.replace("-", "_")


def config_files(root):
    """Lists every file of the configuration, in the order kmod reads them.

    The .conf files of FOLDERS and modules.softdep, sorted by name, the first of two with the
    same name kept; a link is followed, as kmod's stat() follows it. It is needed because kmod
    takes a module's first softdep line and first install line, so the order decides what it
    does. It is used once for each --show-depends.

    Args:
        root: the fake system's root.

    Returns:
        A list of tuples (name, path).
    """
    found = {"modules.softdep": os.path.join(root, MODULE_FOLDER, "modules.softdep")}
    for folder in FOLDERS:
        path = os.path.join(root, folder)
        if not os.path.isdir(path):
            continue
        for name in os.listdir(path):
            if name.startswith(".") or not name.endswith(".conf") or name in found:
                continue
            # A link is followed, as kmod's stat
            if os.path.isfile(os.path.join(path, name)):
                found[name] = os.path.join(path, name)
    return [(name, found[name]) for name in sorted(found, key=os.fsencode)]


def read_lines(path):
    """Reads a configuration file's lines, a backslash at a line's end joining it to the next.

    A file that can't be read gives no lines, as kmod skips it. It is needed because kmod reads
    a line that ends with a backslash on into the next. It is used on each file of the
    configuration.

    Args:
        path: the file's path.

    Returns:
        A list of the lines, without their line breaks.
    """
    try:
        with open(path, "rb") as f:
            text = f.read().decode("utf-8", "surrogateescape")
    except OSError:
        return []
    lines, pending = [], ""
    for line in text.split("\n"):
        if line.endswith("\\"):
            pending += line[:-1]
            continue
        lines.append(pending + line)
        pending = ""
    if pending:
        lines.append(pending)
    return lines


class Config:
    """modprobe's configuration: its install, softdep and options lines, in kmod's order.

    Each list holds tuples (module, rest of the line), the module's name as kmod reads it, which
    may be a pattern.

    Attributes:
        installs: the install lines: (module, command).
        softdeps: the softdep lines: (module, its pre: and post: lists as written).
        options: the options lines: (module, options).
    """

    def __init__(self, root):
        """Reads the configuration of the fake system at ROOT.

        Comments, lines of fewer than three words and other commands, such as blacklist, are
        skipped, as none of them changes what modprobe prints here. It is needed before a
        module's lines can be looked up. It runs once for each --show-depends.

        Args:
            root: the fake system's root.
        """
        self.installs, self.softdeps, self.options = [], [], []
        for _, path in config_files(root):
            for line in read_lines(path):
                words = line.split(None, 2)
                if not words or words[0].startswith("#") or len(words) < 3:
                    continue
                command, name, rest = words[0], underscores(words[1]), words[2]
                if command == "install":
                    self.installs.append((name, rest))
                elif command == "options":
                    self.options.append((name, rest))
                elif command == "softdep":
                    self.softdeps.append((name, rest))

    def install(self, module):
        """Gives the install command of the first install line that matches a module.

        It is needed because modprobe runs that command in place of loading the module, unless
        the module has softdeps. It is used for each module in the list.

        Args:
            module: the module's name.

        Returns:
            The command, or None if no install line matches.
        """
        for name, command in self.installs:
            if fnmatch.fnmatchcase(module, name):
                return command
        return None

    def options_of(self, module):
        """Gives a module's options: those of every options line that matches it, in order.

        It is needed because print_action() prints them after the module's file or command. It
        is used for each module in the list.

        Args:
            module: the module's name.

        Returns:
            The options joined by spaces, with a space after them, or "" if there are none.
        """
        found = [options for name, options in self.options if fnmatch.fnmatchcase(module, name)]
        return " ".join(found) + " " if found else ""

    def softdeps_of(self, module):
        """Gives the modules of the first softdep line that matches a module.

        Each name in it is looked up as a module, an alias or nothing (lookup()). It is needed
        because those modules load before and after it, and because a module with softdeps
        skips its install line. It is used for the module asked for and each module it leads
        to.

        Args:
            module: the module's name.

        Returns:
            A tuple (pre, post) of lists of module names, both empty if no line matches.
        """
        for name, rest in self.softdeps:
            if not fnmatch.fnmatchcase(module, name):
                continue
            pre, post, mode = [], [], None
            for word in rest.split():
                if word in ("pre:", "post:"):
                    mode = word
                elif mode is not None:
                    (pre if mode == "pre:" else post).extend(lookup(underscores(word)))
            return pre, post
        return [], []


def lookup(name):
    """Finds the modules a softdep's name leads to.

    It is needed because a softdep can name an alias, such as aes, or a module the user's computer
    doesn't have, such as ghash_ce. It is used on each name of a softdep line.

    Args:
        name: the name, with underscores.

    Returns:
        A list of module names: the module itself, those of its alias, or none.
    """
    if name in MODULES:
        return [name]
    return list(ALIASES.get(name, ()))


class Probe:
    """The list of modules --show-depends prints for one module, as kmod builds it.

    It follows kmod_module_probe_insert_module(): the module's dependencies, each with its
    softdeps, then the module with its own. The module asked for and each softdep are visited
    once; a dependency is listed again for each module that needs it.

    Attributes:
        config: the configuration, a Config.
        visited: the modules probe_list() has visited so far.
        ignorecmd: whether each module in the list has softdeps, so that its install line is
            skipped: module -> bool.
        list: the modules, in the order they load.
    """

    def __init__(self, config):
        """Starts an empty list.

        It is needed before probe_list() can fill it. It runs once for each --show-depends.

        Args:
            config: the configuration, a Config.
        """
        self.config, self.visited, self.ignorecmd, self.list = config, set(), {}, []

    def probe_list(self, module):
        """Adds a module and what it needs to the list, unless it was visited already.

        __kmod_module_get_probe_list(): each dependency with its softdeps, then the module with
        its own. It is needed to list the modules in the order modprobe loads them. It runs for
        the module asked for and for each softdep.

        Args:
            module: the module's name.
        """
        if module in self.visited:
            return
        self.visited.add(module)
        for dependency in MODULES[module][1]:
            self.fill_softdep(dependency)
        self.fill_softdep(module)

    def fill_softdep(self, module):
        """Adds a module to the list, with its pre softdeps before it and its post ones after.

        __kmod_module_fill_softdep(); a module with softdeps has its install line skipped. It
        is needed because modprobe loads a module's softdeps around it. It runs for each module
        probe_list() visits and each of its dependencies.

        Args:
            module: the module's name.
        """
        pre, post = self.config.softdeps_of(module)
        for softdep in pre:
            self.probe_list(softdep)
        self.list.append(module)
        self.ignorecmd[module] = bool(pre or post)
        for softdep in post:
            self.probe_list(softdep)


def show_depends(root, module):
    """Works out what modprobe --show-depends prints for a module on the fake system.

    Each module in the list as print_action() prints it, or, for a module that isn't in MODULES,
    modprobe's error for one it can't find. It is needed as the fake modprobe's answer, and the
    test fakesys compares it with what the user's computer's modprobe printed. It runs once for
    each --show-depends.

    Args:
        root: the fake system's root.
        module: the module asked for, as written on the command line.

    Returns:
        A tuple (stdout, stderr, exit code).
    """
    module = underscores(module)
    if module not in MODULES:
        return ("", f"modprobe: FATAL: Module {module} not found in directory /lib/modules/{KERNEL}\n", 1)
    config = Config(root)
    probe = Probe(config)
    probe.probe_list(module)
    out = []
    for name in probe.list:
        options = config.options_of(name)
        command = config.install(name)
        path = MODULES[name][0]
        if command is not None and not probe.ignorecmd[name]:
            out.append(f"install {command} {options}\n")
        elif path is None:
            out.append(f"builtin {name}\n")
        else:
            out.append(f"insmod /lib/modules/{KERNEL}/{path} {options}\n")
    return "".join(out), "", 0


def main():
    """Prints what modprobe --show-depends prints for the module on the command line.

    It is needed as the fake modprobe's answer. It runs once, as the script starts.
    """
    root, module = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ""
    out, err, code = show_depends(root, module)
    sys.stdout.write(out)
    sys.stderr.write(err)
    sys.exit(code)


if __name__ == "__main__":
    main()
