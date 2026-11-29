"""fake_device.py COMMAND [ARGS...]: runs COMMAND, a build of fuzz_pcie, on a fake system with one
PCI device, the laptop's GPU at 0000:03:00.0, whose config file fuzz_pcie writes for each input
(fuzz_pcie.c). It runs through fakesystem/run.sh, in the test's namespace, so nothing it does
reaches the real /sys.

COMMAND's output passes through, and fake_device.py exits with its exit code, or with 1 if
anything reached the fake journal, as nothing should: libpci logs nothing.
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "fakesystem"))
import fakesys  # noqa: E402

RUN = os.path.join(HERE, "..", "fakesystem", "run.sh")

with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.FakeSystem(os.path.join(folder, "root"))
    system.add_device(fakesys.GPU, None, fakesys.NVIDIA, 0x2d04, fakesys.VGA,
                      pcie=fakesys.Pcie(fakesys.TYPE_ENDPOINT, target=5, **fakesys.GPU_LINK))
    journal = os.path.join(folder, "journal.log")
    rc = subprocess.run(["bash", RUN, system.root, journal, *sys.argv[1:]],
                        check=False).returncode
    logged = ""
    if os.path.exists(journal):   # run.sh makes it unless it refuses to run anything
        with open(journal, encoding="utf-8") as f:
            logged = f.read()
if logged:
    print(f"fake_device.py: the journal got {logged[:500]!r}", file=sys.stderr)
    rc = rc or 1
sys.exit(rc)
