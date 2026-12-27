# Tests side by side

How the tests run at the same time, and why the times they measure still hold.

## Why they can

- Each run of egpuctl has a fake system in a scratch folder of its own, and a mount namespace of its own (`docs/testing/fakesystem.md`), so no run sees another's files, programs or journal.
- Most of a run's time is egpuctl's waits and the start of programs, not work, so one test after another leaves the cores idle.

## Three levels

- Runs in a script: `side_by_side()` in `tests/testlib.py` runs up to 10 at once, for `lock` and `status`; the harness does the same with its scenarios (`docs/testing/harness.md`).
- Tests on a build: CTest starts them on 8 cores in all (`jobs` in `CMakePresets.json`).
- Builds: `./tools/check.sh` tests dev, sanitize and release at the same time, so on 3 times 8 cores, all 24 of the user's computer.

## No more than the computer can run

- The harness, `lock` and `programs` fail a run that takes too long, in the harness by more than 0.5 s, so a busy computer could fail a good build.
- So a test that keeps several cores busy says how many (`PROCESSORS` in `tests/CMakeLists.txt`), measured as its CPU time over its time: `status` 8, `lock` 3, `fuzz` 3; CTest counts them against its 8.
- The harness counts as 6, though it keeps only 2 busy: with six light tests beside it on each build, its whole lock took 3.8 s of the 4 s it may take, and with two it takes 3.3 s.
- The counts of `status`, `lock` and `fuzz` are averages, and `lock` and `fuzz` take far more as they start: beside the harness on three builds, they took its whole lock from 2.9 s to 4.2 s.
- So `status`, `lock` and `fuzz` start once their build's harness is done (`DEPENDS`), whether it passed or not.
- No build goes on while tests run, in `./tools/check.sh`.
- Where a time check fails only under load, `jobs` goes down; the time it allows stays, as it is what the lock needs (H4).

## Rules for a script

- The function given to `side_by_side()` runs later, in a thread: a function made in a loop takes the loop's variables as defaults of its arguments, or it would see their last values and test the wrong case.
- Its lines print in the script's order, so a group's heading goes through `heading()`, not `print()`.
- `settle()` comes before anything that depends on what the runs did, such as the sum over the files they changed, or closing the run lock they need held.
- An error in the function is a check that failed; one in the script itself, or a Ctrl+C, drops the runs not started yet.

Not chosen: `lock` split into several CTest tests, as each would repeat the model of the run, and the sum over every run would be split too.
