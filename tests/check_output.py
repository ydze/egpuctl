"""check_output.py OUTPUT_DRIVER: v4's messages through output.c (R5).

output_driver prints every kind of message once in text mode and in JSON mode, and ends seven
ways. Its stdout, stderr and journal are compared byte for byte, and the programs it called:
a failure syncs the journal, as v4's flush_logs() does. Once the result is out, more messages,
even a failure, go to the journal only. A failure's hook (output_on_fail(), which run's lock
record uses) runs once, before the failure is printed, with its code and text; its own warning
comes first and leaves the failure's text as it was; and it doesn't run once the result is out,
or once it was taken away.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import SYNC, check, check_json_lines, finish, result, run  # noqa: E402

driver = sys.argv[1]

# A message longer than output.c's 2048-byte buffer is cut and marked.
cut = "x" * (2048 - len(" [message cut]") - 1) + " [message cut]"

text_out = ("\n== Checks\n"
            "  GPU 0000:03:00.0 (functions: 0000:03:00.0 0000:03:00.1)\n"
            "\n== 3/5 Locking the GPU link to 16GT/s (Gen4)\n"
            "  two lines:\n    the second with \"quotes\" and a \\ backslash\n"
            f"  {cut}\n").encode()
text_err = (b"  [!] USB4 low-power states (CLx) are still enabled; 'sudo egpuctl prepare'"
            b" + reboot turns them off\n"
            b"  [!] a control code \x01 and UTF-8 \xc3\xa4\n")
json_out = ('{"v":1,"event":"step","n":0,"total":5,"title":"Checks"}\n'
            '{"v":1,"event":"info","text":"GPU 0000:03:00.0'
            ' (functions: 0000:03:00.0 0000:03:00.1)"}\n'
            '{"v":1,"event":"warn","text":"USB4 low-power states (CLx) are still enabled;'
            ' \'sudo egpuctl prepare\' + reboot turns them off"}\n'
            '{"v":1,"event":"step","n":3,"total":5,'
            '"title":"Locking the GPU link to 16GT/s (Gen4)"}\n'
            '{"v":1,"event":"info",'
            '"text":"two lines:\\n    the second with \\"quotes\\" and a \\\\ backslash"}\n'
            '{"v":1,"event":"warn","text":"a control code \\u0001 and UTF-8 \\ufffd\\ufffd"}\n'
            f'{{"v":1,"event":"info","text":"{cut}"}}\n').encode()
journal = ["egpuctl user.notice == Checks",
           "egpuctl user.notice GPU 0000:03:00.0 (functions: 0000:03:00.0 0000:03:00.1)",
           "egpuctl user.warning WARN: USB4 low-power states (CLx) are still enabled;"
           " 'sudo egpuctl prepare' + reboot turns them off",
           "egpuctl user.notice == 3/5 Locking the GPU link to 16GT/s (Gen4)",
           "egpuctl user.notice two lines:\n    the second with \"quotes\" and a \\ backslash",
           "egpuctl user.warning WARN: a control code \x01 and UTF-8 \u00e4",
           f"egpuctl user.notice {cut}"]
failure = "Gen4 is above what this link supports"
failed = f"egpuctl user.err FAIL: {failure}"
late = ["egpuctl user.notice == 2/5 a step after the result",
        "egpuctl user.notice an info after the result",
        "egpuctl user.warning WARN: a warning after the result",
        "egpuctl user.err FAIL: a failure after the result"]
hooked = f"the hook: gen-too-high, {failure}"

print("== text mode")
check("done", [driver, "text", "done"], 0, text_out, text_err, journal, calls=[])
check("done with data", [driver, "text", "data"], 0, text_out, text_err, journal, calls=[])
check("failure", [driver, "text", "fail"], 1, text_out,
      text_err + f"\n[X] {failure}\n".encode(), journal + [failed], calls=SYNC)
check("messages after the result", [driver, "text", "late"], 1, text_out, text_err,
      journal + late, calls=SYNC)
check("a failure with a hook: the hook's warning first, the failure as it was",
      [driver, "text", "hook"], 1, text_out,
      text_err + f"  [!] {hooked}\n\n[X] {failure}\n".encode(),
      journal + [f"egpuctl user.warning WARN: {hooked}", failed], calls=SYNC)
check("a hook taken away", [driver, "text", "unhooked"], 1, text_out,
      text_err + f"\n[X] {failure}\n".encode(), journal + [failed], calls=SYNC)
check("a hook, then the result: it doesn't run", [driver, "text", "hook-late"], 1, text_out,
      text_err, journal + late, calls=SYNC)

print("== JSON mode")
done = result(True, "done", "Setup finished: Gen4 lock, clocks=none")
gen_too_high = result(False, "gen-too-high", failure)
hook_line = ('{"v":1,"event":"warn","text":"' + hooked + '"}\n').encode()
for ending, rc, last, extra, calls in (
        ("done", 0, done, [], []),
        ("data", 0, result(True, "done", "with data", number=7, flag=True), [], []),
        ("fail", 1, gen_too_high, [failed], SYNC),
        ("late", 1, done, late, SYNC),
        ("hook", 1, hook_line + gen_too_high, [f"egpuctl user.warning WARN: {hooked}", failed],
         SYNC),
        ("unhooked", 1, gen_too_high, [failed], SYNC),
        ("hook-late", 1, done, late, SYNC)):
    check(ending, [driver, "json", ending], rc, json_out + last, b"", journal + extra,
          calls=calls)
    check_json_lines(ending, run([driver, "json", ending])[1])

finish()
