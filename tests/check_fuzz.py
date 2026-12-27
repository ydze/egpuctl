"""Runs every fuzz target (fuzz/fuzz_*.c), in either build, and checks that it finds nothing.

In the test build, every target, built with fuzz/replay.c, runs on its seeds (fuzz/seeds.py),
then on a fixed series of inputs made from them; with --libfuzzer, every target, built with
libFuzzer, runs for a given time on inputs libFuzzer makes. All the targets run side by side, and
fuzz_pcie on a fake system with one device (fuzz/fake_device.py). Each must find nothing: exit 0,
and in the test build nothing on stderr. It is needed because egpuctl parses its command line
and what the kernel, other programs and files give it, as root, and the fuzz targets feed those
parsers what a review would not think of (C5). It runs as CTest's test fuzz, in every build but
the fuzz preset's, and with --libfuzzer from tools/fuzz.sh, on the fuzz preset's build.

Usage: check_fuzz.py FUZZ_DIR
       check_fuzz.py --libfuzzer SECONDS FUZZ_DIR WORK LOGS

FUZZ_DIR is the folder the targets were built in. In the test build, a target that fails shows
the input it failed on, and how to get it as a file. With --libfuzzer, every target runs for
SECONDS; each starts from its seeds and the inputs earlier runs kept in WORK/corpus/NAME, where it
adds the new ones it finds, and an input it fails on goes to WORK/crashes. Each target's output
goes to LOGS/fuzz-NAME.log. It prints one line per target, then a last line that sums up. Exits
with 0 when every target found nothing, 1 otherwise.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import os
import re
import subprocess
import sys
import tempfile
import time

# The folder this file is in, tests/.
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "fuzz"))
# testlib is in tests/, which the lines above put on the path.
from testlib import fail, finish, ok
# seeds is in tests/fuzz, which the lines above put on the path.
import seeds

# The script that runs fuzz_pcie on a fake system with one device.
FAKE_DEVICE = os.path.join(HERE, "fuzz", "fake_device.py")

# Each target: the longest input it takes, and how many inputs the test makes from its seeds.
# Some take long ones, to reach a limit egpuctl keeps: kmsg a line longer than KMSG_LINE_SIZE,
# egpu a path with more devices than EGPU_PATH_MAX, grub a GRUB file of FILES_SIZE, nvidia a list
# of clocks longer than PROGRAM_OUTPUT_SIZE.
TARGETS = {
    "args": (4096, 200_000),
    "egpu": (8192, 100_000),
    "grub": (65536, 20_000),
    "host": (8192, 100_000),
    "json": (16384, 50_000),
    "kmsg": (40000, 20_000),
    "nvidia": (72000, 100_000),
    "pcie": (4096, 5_000),
    "record": (16384, 50_000),
    "sysfs": (4096, 20_000),
}


def command(fuzz_dir, name, *args):
    """Gives the command that runs a target: fuzz_pcie on its fake system, the others as they are.

    fuzz_pcie reads a device's config space through libpci, which needs a device in sysfs, so
    fake_device.py mounts one first. It is needed so that both builds start the targets alike. It
    is used for every target, in either build.

    Args:
        fuzz_dir: the folder the targets were built in.
        name: the target's name, without fuzz_.
        *args: the target's arguments.

    Returns:
        The command and its arguments.
    """
    binary = [os.path.join(fuzz_dir, f"fuzz_{name}"), *args]
    return [sys.executable, "-I", "-B", FAKE_DEVICE, *binary] if name == "pcie" else binary


def replay(fuzz_dir):
    """Runs every target built with replay.c on its seeds and on inputs made from them.

    The seeds go to a scratch folder; every target then runs side by side, and must exit with 0,
    print nothing on stderr and say "no failure". It is needed so that CTest runs every target,
    in every build it tests, on the same inputs each time. It runs as the test fuzz.

    Args:
        fuzz_dir: the folder the targets were built in.
    """
    print("== every fuzz target on its seeds and on inputs made from them (fuzz/replay.c)")
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        counts = seeds.write(os.path.join(folder, "seeds"))
        running = {}
        for name, (max_length, mutations) in TARGETS.items():
            args = ["--mutations", str(mutations), "--max-length", str(max_length), os.path.join(folder, "seeds", name)]
            running[name] = subprocess.Popen(command(fuzz_dir, name, *args), cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for name, p in running.items():
            out, err = p.communicate()
            max_length, mutations = TARGETS[name]
            if p.returncode == 0 and not err and b"no failure" in out:
                ok(f"{name}: {counts[name]} seeds and {mutations:,} inputs made from them")
                continue
            # The failed check or the sanitizer's finding, then which input it was: the first
            # lines, each cut short, as an input can be long.
            shown = [line[:300] for line in err.decode("utf-8", "replace").splitlines()[:30]]
            # fuzz_pcie refuses to start outside the fake system, even to save an input.
            target = f"fake_device.py fuzz_{name}" if name == "pcie" else f"fuzz_{name}"
            fail(name, "\n".join([f"exit {p.returncode}", *shown, f"To have that input as a file: seeds.py FOLDER, then {target} --mutations {mutations} --max-length {max_length} --save NUMBER FILE FOLDER/{name}"]))
    print(f"  ({time.monotonic() - started:.1f} s, side by side)")


def libfuzzer(seconds, fuzz_dir, work, logs):
    """Runs every target built with libFuzzer for a time, side by side, and checks each.

    Each target starts from its seeds and its corpus, adds the inputs it finds to the corpus, and
    leaves an input it fails on in WORK/crashes; it must exit with 0, and leave no new input
    there. It is needed so that the fuzzing tools/fuzz.sh does runs every target with the
    settings each needs, and sums up what each did. It runs from tools/fuzz.sh.

    Args:
        seconds: how long each target runs.
        fuzz_dir: the folder the targets were built in, by the fuzz preset.
        work: the folder of the seeds, the corpus and the crashes, kept from run to run.
        logs: the folder each target's log goes to.
    """
    print(f"== every fuzz target with libFuzzer for {seconds} s, side by side")
    started = time.time()
    counts = seeds.write(os.path.join(work, "seeds"))
    crashes = os.path.join(work, "crashes")
    os.makedirs(crashes, exist_ok=True)
    os.makedirs(logs, exist_ok=True)
    running = {}
    for name, (max_length, _) in TARGETS.items():
        corpus = os.path.join(work, "corpus", name)
        os.makedirs(corpus, exist_ok=True)
        # Closed once the target has ended.
        log = open(os.path.join(logs, f"fuzz-{name}.log"), "wb")
        args = [f"-max_total_time={seconds}", f"-max_len={max_length}", "-timeout=30", "-rss_limit_mb=4096", "-print_final_stats=1", f"-artifact_prefix={crashes}/{name}-", corpus, os.path.join(work, "seeds", name)]
        env = dict(os.environ, UBSAN_OPTIONS="print_stacktrace=1")
        running[name] = (log, corpus, subprocess.Popen(command(fuzz_dir, name, *args), cwd=work, stdout=log, stderr=subprocess.STDOUT, env=env))
    for name, (log, corpus, p) in running.items():
        rc = p.wait()
        log.close()
        with open(log.name, encoding="utf-8", errors="replace") as f:
            text = f.read()
        runs = re.findall(r"stat::number_of_executed_units: (\d+)", text)
        coverage = re.findall(r" cov: (\d+)", text)
        found = sorted(f for f in os.listdir(crashes) if f.startswith(f"{name}-") and os.path.getmtime(os.path.join(crashes, f)) >= started)
        executed = int(runs[-1]) if runs else 0
        summary = f"{executed:,} inputs, coverage {coverage[-1] if coverage else '?'}, {len(os.listdir(corpus))} kept from {counts[name]} seeds"
        if rc == 0 and not found:
            ok(f"{name}: {summary}")
        else:
            detail = (
                f"exit {rc}, {summary}; see {log.name}\n"
                f"inputs it failed on: {', '.join(found) or 'none saved'}"
            )
            fail(name, detail)


if sys.argv[1] == "--libfuzzer":
    libfuzzer(int(sys.argv[2]), *(os.path.abspath(path) for path in sys.argv[3:6]))
else:
    replay(os.path.abspath(sys.argv[1]))
finish()
