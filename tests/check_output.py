"""Checks the messages output.c prints, on the terminal, as JSON lines and in the journal.

output_driver prints every kind of message, awkward ones among them, in text mode and in JSON
mode, and ends in each of its seven ways. Its stdout, stderr and journal must be, byte for byte,
the messages as docs/helper/output.md has them, and it may run no program except the journal's
sync after a failure, which gets the messages onto the disk. It is needed because every message
egpuctl gives goes through output.c, and must read as docs/helper/output.md says on the terminal
and in the journal, and as the interface says in JSON (R5). It runs as CTest's test output, in
every build.

Once the result is out, more messages, even a failure, go to the journal only. A failure's hook
(output_on_fail(), which the lock and clock records use) runs once, before the failure is
printed, with the failure's code and text. The warning it gives comes first, and leaves the
failure's text as it was. It doesn't run once the result is out, nor after it has been taken away.

Usage: check_output.py OUTPUT_DRIVER

OUTPUT_DRIVER is the test program built from tests/unit/output_driver.c. It prints one line per
check, then a last line that sums up. Exits with 0 when every check passed, 1 otherwise.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# testlib is in tests/, which the line above puts on the path.
from testlib import SYNC, check, check_json_lines, finish, result, run
# texts too: the texts egpuctl shows, as the tests expect them.
import texts

# The test program output_driver, as CTest gives it.
driver = sys.argv[1]

# What egpuctl prints of a message longer than output.c's 2048-byte buffer: cut, and marked as cut.
cut = "x" * (2048 - len(texts.OUTPUT_CUT) - 1) + texts.OUTPUT_CUT

# What output_driver prints on stdout in text mode, before it ends: step and info lines.
text_out = (
    "\n"
    f"{texts.OUTPUT_BULLET}Checks\n"
    "  GPU 0000:03:00.0 (functions: 0000:03:00.0 0000:03:00.1)\n"
    "\n"
    f"{texts.OUTPUT_BULLET}3/5 Locking the GPU link to 16GT/s (Gen4)\n"
    "  two lines:\n"
    "    the second with \"quotes\" and a \\ backslash\n"
    f"  {cut}\n"
).encode()

# What output_driver prints on stderr in text mode, before it ends: two warnings, one with a
# control code and UTF-8 in it.
text_err = (
    b"  [!] USB4 low-power states (CLx) are still enabled; 'sudo egpuctl prepare' + reboot turns them off\n"
    b"  [!] a control code \x01 and UTF-8 \xc3\xa4\n"
)

# What output_driver prints in JSON mode, before it ends: the same messages as JSON lines, the
# control code escaped and each byte outside ASCII replaced with U+FFFD.
json_out = (
    '{"v":1,"event":"step","n":0,"total":5,"title":"Checks"}\n'
    '{"v":1,"event":"info","text":"GPU 0000:03:00.0 (functions: 0000:03:00.0 0000:03:00.1)"}\n'
    '{"v":1,"event":"warn","text":"USB4 low-power states (CLx) are still enabled; \'sudo egpuctl prepare\' + reboot turns them off"}\n'
    '{"v":1,"event":"step","n":3,"total":5,"title":"Locking the GPU link to 16GT/s (Gen4)"}\n'
    '{"v":1,"event":"info","text":"two lines:\\n    the second with \\"quotes\\" and a \\\\ backslash"}\n'
    '{"v":1,"event":"warn","text":"a control code \\u0001 and UTF-8 \\ufffd\\ufffd"}\n'
    f'{{"v":1,"event":"info","text":"{cut}"}}\n'
).encode()

# The same messages in the journal, in either mode, as testlib.run() gives them.
journal = [
    f"egpuctl user.notice {texts.OUTPUT_BULLET}Checks",
    "egpuctl user.notice GPU 0000:03:00.0 (functions: 0000:03:00.0 0000:03:00.1)",
    "egpuctl user.warning WARN: USB4 low-power states (CLx) are still enabled; 'sudo egpuctl prepare' + reboot turns them off",
    f"egpuctl user.notice {texts.OUTPUT_BULLET}3/5 Locking the GPU link to 16GT/s (Gen4)",
    "egpuctl user.notice two lines:\n    the second with \"quotes\" and a \\ backslash",
    "egpuctl user.warning WARN: a control code \x01 and UTF-8 \u00e4",
    f"egpuctl user.notice {cut}",
]

# The text of the failure output_driver ends with, when it is told to end with one.
failure = "Gen4 is above what this link supports"

# The failure in the journal.
failed = f"egpuctl user.err FAIL: {failure}"

# The messages output_driver gives after the result, told late or hook-late, which go to the
# journal only.
late = [
    f"egpuctl user.notice {texts.OUTPUT_BULLET}2/5 a step after the result",
    "egpuctl user.notice an info after the result",
    "egpuctl user.warning WARN: a warning after the result",
    "egpuctl user.err FAIL: a failure after the result",
]

# The warning the hook gives before the failure, with the failure's result code and text.
hooked = f"the hook: gen-too-high, {failure}"

print("== text mode")
check("done", [driver, "text", "done"], 0, text_out, text_err, journal, calls=[])
check("done with data", [driver, "text", "data"], 0, text_out, text_err, journal, calls=[])
check("failure", [driver, "text", "fail"], 1, text_out, text_err + f"\n[X] {failure}\n".encode(), journal + [failed], calls=SYNC)
check("messages after the result", [driver, "text", "late"], 1, text_out, text_err, journal + late, calls=SYNC)
check("a failure with a hook: the hook's warning first, the failure as it was", [driver, "text", "hook"], 1, text_out, text_err + f"  [!] {hooked}\n\n[X] {failure}\n".encode(), journal + [f"egpuctl user.warning WARN: {hooked}", failed], calls=SYNC)
check("a hook taken away", [driver, "text", "unhooked"], 1, text_out, text_err + f"\n[X] {failure}\n".encode(), journal + [failed], calls=SYNC)
check("a hook, then the result: it doesn't run", [driver, "text", "hook-late"], 1, text_out, text_err, journal + late, calls=SYNC)

print("== JSON mode")
# The result line of a run that ends with done.
done = result(True, "done", "Setup finished: Gen4 lock, clocks=none")

# The result line of a run that ends with the failure.
gen_too_high = result(False, "gen-too-high", failure)

# The hook's warning as a JSON line.
hook_line = ('{"v":1,"event":"warn","text":"' + hooked + '"}\n').encode()

# Each way output_driver ends in JSON mode: its exit code, its last lines, what the journal gets
# after the messages, and the programs it calls.
for ending, rc, last, extra, calls in (
    ("done", 0, done, [], []),
    ("data", 0, result(True, "done", "with data", number=7, flag=True), [], []),
    ("fail", 1, gen_too_high, [failed], SYNC),
    ("late", 1, done, late, SYNC),
    ("hook", 1, hook_line + gen_too_high, [f"egpuctl user.warning WARN: {hooked}", failed], SYNC),
    ("unhooked", 1, gen_too_high, [failed], SYNC),
    ("hook-late", 1, done, late, SYNC),
):
    check(ending, [driver, "json", ending], rc, json_out + last, b"", journal + extra, calls=calls)
    check_json_lines(ending, run([driver, "json", ending])[1])

finish()
