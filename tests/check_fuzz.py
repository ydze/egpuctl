"""The fuzz targets (fuzz/fuzz_*.c), in either of their builds.

check_fuzz.py FUZZ_DIR
    The test "fuzz": every target, built with fuzz/replay.c in FUZZ_DIR, runs on its seeds
    (fuzz/seeds.py), then on a fixed series of inputs made from them, all side by side, and
    fuzz_pcie on a fake system with one device (fuzz/fake_device.py). Each must find nothing:
    exit 0, nothing on stderr. One that fails shows the input it failed on, and how to get it as
    a file.

check_fuzz.py --libfuzzer SECONDS FUZZ_DIR WORK LOGS
    For tools/fuzz.sh: every target, built with libFuzzer in FUZZ_DIR (the fuzz preset), runs for
    SECONDS, all side by side. Each starts from its seeds and the inputs earlier runs kept in
    WORK/corpus/NAME, where it adds the new ones it finds; an input it fails on goes to
    WORK/crashes. Each one's output goes to LOGS/fuzz-NAME.log.
"""
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "fuzz"))
from testlib import fail, finish, ok  # noqa: E402
import seeds  # noqa: E402

FAKE_DEVICE = os.path.join(HERE, "fuzz", "fake_device.py")

# Each target: the longest input it takes, and how many inputs the test makes from its seeds.
# Some take long ones, to reach a limit egpuctl keeps: kmsg a line longer than any record, egpu a
# path with more devices than any has, grub a GRUB file of FILES_SIZE, nvidia a list of clocks
# longer than PROGRAM_OUTPUT_SIZE.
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
    """How the target NAME runs with ARGS: fuzz_pcie on its fake system, the others as they are"""
    binary = [os.path.join(fuzz_dir, f"fuzz_{name}"), *args]
    return [sys.executable, "-I", "-B", FAKE_DEVICE, *binary] if name == "pcie" else binary


def replay(fuzz_dir):
    print("== every fuzz target on its seeds and on inputs made from them (fuzz/replay.c)")
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        counts = seeds.write(os.path.join(folder, "seeds"))
        running = {}
        for name, (max_length, mutations) in TARGETS.items():
            args = ["--mutations", str(mutations), "--max-length", str(max_length),
                    os.path.join(folder, "seeds", name)]
            running[name] = subprocess.Popen(command(fuzz_dir, name, *args), cwd=folder,
                                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for name, p in running.items():
            out, err = p.communicate()
            max_length, mutations = TARGETS[name]
            if p.returncode == 0 and not err and b"no failure" in out:
                ok(f"{name}: {counts[name]} seeds and {mutations:,} inputs made from them")
                continue
            # The failed check or the sanitizer's finding, then which input it was: the first
            # lines, each cut short, as an input can be long
            shown = [line[:300] for line in err.decode("utf-8", "replace").splitlines()[:30]]
            fail(name, "\n".join([f"exit {p.returncode}", *shown,
                                  f"To have that input as a file: seeds.py FOLDER, then fuzz_{name}"
                                  f" --mutations {mutations} --max-length {max_length} --save "
                                  f"NUMBER FILE FOLDER/{name}"]))
    print(f"  ({time.monotonic() - started:.1f} s, side by side)")


def libfuzzer(seconds, fuzz_dir, work, logs):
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
        log = open(os.path.join(logs, f"fuzz-{name}.log"), "wb")   # closed once it has ended
        args = [f"-max_total_time={seconds}", f"-max_len={max_length}", "-timeout=30",
                "-rss_limit_mb=4096", "-print_final_stats=1",
                f"-artifact_prefix={crashes}/{name}-", corpus, os.path.join(work, "seeds", name)]
        env = dict(os.environ, UBSAN_OPTIONS="print_stacktrace=1")
        running[name] = (log, corpus, subprocess.Popen(command(fuzz_dir, name, *args), cwd=work,
                                                       stdout=log, stderr=subprocess.STDOUT,
                                                       env=env))
    for name, (log, corpus, p) in running.items():
        rc = p.wait()
        log.close()
        with open(log.name, encoding="utf-8", errors="replace") as f:
            text = f.read()
        runs = re.findall(r"stat::number_of_executed_units: (\d+)", text)
        coverage = re.findall(r" cov: (\d+)", text)
        found = sorted(f for f in os.listdir(crashes) if f.startswith(f"{name}-")
                       and os.path.getmtime(os.path.join(crashes, f)) >= started)
        executed = int(runs[-1]) if runs else 0
        summary = (f"{executed:,} inputs, coverage {coverage[-1] if coverage else '?'}, "
                   f"{len(os.listdir(corpus))} kept from {counts[name]} seeds")
        if rc == 0 and not found:
            ok(f"{name}: {summary}")
        else:
            fail(name, f"exit {rc}, {summary}; see {log.name}\n"
                       f"inputs it failed on: {', '.join(found) or 'none saved'}")


if sys.argv[1] == "--libfuzzer":
    libfuzzer(int(sys.argv[2]), *(os.path.abspath(path) for path in sys.argv[3:6]))
else:
    replay(os.path.abspath(sys.argv[1]))
finish()
