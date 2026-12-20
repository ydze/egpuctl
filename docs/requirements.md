# Security and correctness requirements

Every requirement has an ID that code, tests and reviews point at. Most are checked by tests; the rest by review, the build, or on the user's machine.

| ID | Requirement | Checked by |
| --- | --- | --- |
| R1 | Every wait and every outside program has a time limit. A program that can't be killed, because it is stuck in the driver, is abandoned and reported | Tests with a hanging program |
| R2 | It ignores SIGPIPE: if the tray disappears mid-run, the run finishes and still logs to the journal | Tests |
| R3 | Ctrl+C and termination signals are held from the first Link Control 2 write until the GPU is checked after the retrain, and while the driver loads until it is checked; and from right before the first change to the end of `clock` and `link --unlock` | Tests |
| R4 | The journal is synced before the retrain, before loading the driver and at the end, so a reset still leaves a trace | Harness |
| R5 | Each message goes, in the same words, to the terminal, the journal and, with `--json`, the JSON output | Harness |
| C1 | C23. Warnings are errors in test builds, but not in the PKGBUILD build, so a newer compiler can't break the install | Build |
| C2 | No variable-length arrays and no recursion. Every buffer has a fixed size, and a truncated string is an error | Review, analyzer |
| C3 | Every function that can fail returns a result the caller must use (`[[nodiscard]]`) | Compiler |
| C4 | Register offsets and masks are named constants in one header, each with its name from the PCIe specification | Review |
| C5 | Clean under GCC's analyzer, clang-tidy and the sanitizers in every test scenario; the text parsers survive fuzzing | Analyzers, fuzzing |
| C6 | Every text the program shows lives in texts.h, one named constant each; the code never spells out a message itself | Review; the compiler checks every placeholder |
| T1 | The tray refuses to run as root | Test |
| T2 | The tray starts the helper only by absolute path, with fixed arguments, and as root only through pkexec; `version`, which needs no root, runs as the user | Review |
| T3 | The tray writes only in the user's home folder: its settings and its autostart entry | Review |

C5 and fuzzing: every parser and the register reader have a fuzz target in `tests/fuzz`, which checks each input's result against a naive version written another way (for some, regular expressions through regex.h) or by writing back what was read. The test `fuzz` replays them in every preset, the sanitize one included; `./tools/fuzz.sh` runs them with libFuzzer (under Testing and verification).

R3 and R4 in the lock: "held" means blocked. The window runs from the first Link Control 2 write through step 4, the driver's load and its checks, which follow the end of step 3 at once. A signal that came during the lock stops the run at the end of step 3, after the GPU's check and `show_state()`, before the driver loads, with `interrupted`; one that came while it loaded stops the run at the end of step 4, once the driver is checked, before the clocks. Without that, Ctrl+C during modprobe would end egpuctl and leave the driver loading on its own, without the checks after the load: Link Control 2 or ASPM changed by the driver would stay changed. The sync "before the retrain" is right before the Retrain Link write, inside that window.

R1 in the lock: a module whose modprobe ran past its limit, or was left running, hasn't loaded, whatever `/sys/module` holds, as its load didn't end as it should.

R3, H1, H7 and R4 for the unlock and the clocks: the unlock and `clock` both change two things that must change together, both clocks, or both ends of the link. So both hold Ctrl+C and the termination signals from right before their first change to the end, `signals.c` shared with the lock; one that came is a warning, and the command finishes as it would have, its record written and exit 0, since stopping halfway is the one way to break the rule (the user's choice, Dec 4). The lock still stops at the end of a step instead, as a run stopped after the lock with the driver not loaded is a state of its own. The unlock checks the target again after its sync, right before the writes (H1), takes the run lock, which its plan doesn't (H7), and syncs the journal before the writes and at the end (R4). Both ends or neither: where the GPU's write fails, the port gets its old value back.

R4 and R5: the harness checks them against its expected files (`docs/testing.md`). The journal's syncs come where the expected files have them, one of them right before the retrain (R4). What egpuctl prints is its messages, on the terminal and in the JSON lines, by output.c's rules, and its messages are the expected files' (R5).