"""kmod.py ROOT MODULE: the fake modprobe's answer to "modprobe --show-depends MODULE", kmod's dry
run, on the fake system at ROOT. program.sh runs it, unless the test has a script of its own for
it (fakesys.FakeSystem.set_show_depends()). It loads nothing and changes nothing.

It works out what kmod 34 prints, by the rules of its libkmod-config.c and libkmod-module.c
(v34.2 and v34.3, read on Nov 28, 2026, the same in both):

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

The modules are this laptop's on kernel 7.4.0-rc2 with the NVIDIA driver 620 (MODULES), their
files and dependencies as modprobe --show-depends printed them there on Nov 28, 2026, with
nvidia.ko's own softdep in modules.softdep. check_fakesys.py compares the model with what
modprobe printed there.
"""
import fnmatch
import os
import sys

KERNEL = "7.4.0-rc2-3-MANJARO"
FOLDERS = ("etc/modprobe.d", "run/modprobe.d", "usr/local/lib/modprobe.d", "usr/lib/modprobe.d",
           "lib/modprobe.d")
MODULE_FOLDER = f"usr/lib/modules/{KERNEL}"

# name: (its file in the module folder, or None if it is built in; its dependencies, all of
# them, in the order they load)
DRM_HELPERS = ("wmi", "video", "cec", "drm_display_helper", "ttm", "drm_ttm_helper")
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
    # nvidia.ko's softdeps (modules.softdep on the laptop)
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
# What a softdep's other names lead to, as kmod looks them up: an alias, or nothing on this
# laptop (ghash_ce is ARM's)
ALIASES = {"aes": ("aesni_intel", "padlock_aes"), "ghash": (), "ghash_ce": ()}


def underscores(name):
    return name.replace("-", "_")


def config_files(root):
    """Every file of the configuration, in the order kmod reads them: (name, path)"""
    found = {"modules.softdep": os.path.join(root, MODULE_FOLDER, "modules.softdep")}
    for folder in FOLDERS:
        path = os.path.join(root, folder)
        if not os.path.isdir(path):
            continue
        for name in os.listdir(path):
            if name.startswith(".") or not name.endswith(".conf") or name in found:
                continue
            if os.path.isfile(os.path.join(path, name)):   # a link is followed, as kmod's stat
                found[name] = os.path.join(path, name)
    return [(name, found[name]) for name in sorted(found, key=os.fsencode)]


def read_lines(path):
    """The lines of the file at PATH, a backslash at the end joining one to the next"""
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
    def __init__(self, root):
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
        for name, command in self.installs:
            if fnmatch.fnmatchcase(module, name):
                return command
        return None

    def options_of(self, module):
        found = [options for name, options in self.options if fnmatch.fnmatchcase(module, name)]
        return " ".join(found) + " " if found else ""

    def softdeps_of(self, module):
        """The modules of the first softdep line that matches MODULE: (pre, post)"""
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
    if name in MODULES:
        return [name]
    return list(ALIASES.get(name, ()))


class Probe:
    """kmod_module_probe_insert_module()'s list for one module, as --show-depends builds it"""

    def __init__(self, config):
        self.config, self.visited, self.ignorecmd, self.list = config, set(), {}, []

    def probe_list(self, module):
        if module in self.visited:
            return
        self.visited.add(module)
        for dependency in MODULES[module][1]:
            self.fill_softdep(dependency)
        self.fill_softdep(module)

    def fill_softdep(self, module):
        pre, post = self.config.softdeps_of(module)
        for softdep in pre:
            self.probe_list(softdep)
        self.list.append(module)
        self.ignorecmd[module] = bool(pre or post)
        for softdep in post:
            self.probe_list(softdep)


def show_depends(root, module):
    """What modprobe --show-depends MODULE prints on stdout and stderr, and its exit code"""
    module = underscores(module)
    if module not in MODULES:
        return ("", f"modprobe: FATAL: Module {module} not found in directory "
                f"/lib/modules/{KERNEL}\n", 1)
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
    root, module = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ""
    out, err, code = show_depends(root, module)
    sys.stdout.write(out)
    sys.stderr.write(err)
    sys.exit(code)


if __name__ == "__main__":
    main()
