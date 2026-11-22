"""check_output.py OUTPUT_DRIVER: v4's messages through output.c (R5).

output_driver prints every kind of message once in text mode and in JSON mode, and ends
three ways. Its stdout, stderr and journal are compared byte for byte.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import check, check_json_lines, finish, result, run  # noqa: E402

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
failed = "egpuctl user.err FAIL: Gen4 is above what this link supports"

print("== text mode")
check("done", [driver, "text", "done"], 0, text_out, text_err, journal)
check("done with data", [driver, "text", "data"], 0, text_out, text_err, journal)
check("failure", [driver, "text", "fail"], 1, text_out,
      text_err + b"\n[X] Gen4 is above what this link supports\n", journal + [failed])

print("== JSON mode")
for ending, rc, last, extra in (
        ("done", 0, result(True, "done", "Setup finished: Gen4 lock, clocks=none"), []),
        ("data", 0, result(True, "done", "with data", number=7, flag=True), []),
        ("fail", 1, result(False, "gen-too-high", "Gen4 is above what this link supports"),
         [failed])):
    check(ending, [driver, "json", ending], rc, json_out + last, b"", journal + extra)
    check_json_lines(ending, run([driver, "json", ending])[1])

finish()
