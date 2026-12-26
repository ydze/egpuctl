"""Runs a build of fuzz_pcie on a fake system with one PCI device, the reference's GPU.

Builds a fake system with the GPU at 0000:03:00.0, whose config file fuzz_pcie writes for each
input (fuzz_pcie.c), and runs COMMAND on it through fakesystem/run.sh, in the test's namespace.
It is needed because fuzz_pcie writes a device's configuration space and its registers, which
must never reach a real device: in the namespace the fake /sys is mounted over the real one, and
fuzz_pcie refuses to start anywhere else. It runs fuzz_pcie for the test fuzz and for
tools/fuzz.sh, through check_fuzz.py.

Usage: fake_device.py COMMAND [ARGS...]

COMMAND's output passes through. Exits with COMMAND's exit code, or with 1 where that is 0 but
something reached the fake journal, as nothing should: libpci logs nothing.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import os
import subprocess
import sys
import tempfile

# The folder this script is in.
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "fakesystem"))
# fakesys is in tests/fakesystem, which the line above puts on the path.
import fakesys

# The script that runs a command in the test's namespace, on a fake system.
RUN = os.path.join(HERE, "..", "fakesystem", "run.sh")

with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.FakeSystem(os.path.join(folder, "root"))
    system.add_device(fakesys.GPU, None, fakesys.NVIDIA, 0x2d04, fakesys.VGA, pcie=fakesys.Pcie(fakesys.TYPE_ENDPOINT, target=5, **fakesys.GPU_LINK))
    journal = os.path.join(folder, "journal.log")
    rc = subprocess.run(["bash", RUN, system.root, journal, *sys.argv[1:]], check=False).returncode
    logged = ""
    # run.sh makes it unless it refuses to run anything
    if os.path.exists(journal):
        with open(journal, encoding="utf-8") as f:
            logged = f.read()
if logged:
    print(f"fake_device.py: the journal got {logged[:500]!r}", file=sys.stderr)
    rc = rc or 1
sys.exit(rc)
