# The docs' map

Every file of the brief, what it holds and when to read it.
How the docs are written is in `docs/conventions/docs.md`.

## Sources of truth

- The brief, CLAUDE.md and the files below: what egpuctl and egpuctl-tray do and why, down to each command's checks, their order, the waits, the register writes and what each message means.
- The code: how it is done; `egpuctl/src/texts.h` holds every message's exact text.
- The tests: they pin the behaviour; the harness's expected files in `tests/expected/` hold what each scenario's run does, its messages included, and the `run` and `blocks` tests hold what the lock and prepare must do as constants of their own.
- Where they disagree, the user says which is right.

The brief replaces the planning conversations of Oct–Nov 2026 and the original design doc, [egpuctl: Design](https://claude.ai/artifact/5FJrusRHRbqMLtW6a2LyUb), which is kept for the user; Claude Code needs neither.

## The old files

`docs/restructure.md` is moving the old files into small ones, a step at a time.
An old file stays valid for what it still holds.
In an old file, "this doc" means the brief as a whole, and a section it names ("under State file") is in the file this map lists for it.
The old files quote some commands by their old names: `run GEN CLOCKS` is now `link --lock GEN`, `prepare` is `system --prepare`, `undo` or `uninstall` is `system --restore`, and `--dry-run` is `--plan`.

## The files

| File | What it holds | Read it |
| --- | --- | --- |
| `docs/architecture.md` | Goals, constraints and non-goals; the two programs, split by privilege, and what connects them | Before any work |
| `docs/hardware/link-fix.md` | Why egpuctl exists: the link speed change that resets the user's computer, and the register writes that stop it | Before any work on the code |
| `docs/hardware/driver-block.md` | How the driver is kept from loading at boot: the block file, the kernel parameters, the softdep file and kmod's rules; why the lock runs by hand | When a step touches the blocks, prepare, restore, the block's check or loading the driver |
| `docs/hardware/computer.md` | The user's computer now: model, eGPU, system and versions, the egpuctl package installed, graphics, development tools, supergfxd, the box | When a step depends on the user's computer |
| `docs/hardware/egpu-readings.md` | The eGPU path read from the user's computer, with dates: its devices, the iGPU, the driver link, the registers before and after the lock, the unlock's defaults | When a test or a fake models the eGPU, or the user reads its registers |
| `docs/hardware/program-readings.md` | What nvidia-smi, modprobe and the kernel printed on the user's computer, with dates: status's query, the list of clocks, clock's calls, the driver's softdeps and the block's check | When a fake program or a test's data models one, or the user runs one |
| `docs/hardware/boot-setup.md` | What the user's computer boots with: egpuctl's files, the GRUB file and menu, why nothing loads the driver at boot, the boot image, what else acts on the eGPU | When a step touches the blocks, the GRUB file or the boot, or something acts on the eGPU besides egpuctl |
| `docs/state.md` | What exists now: the repository, the helper, its checks and package, the user's computer, the tray, the work in progress | Before any work |
| `docs/workflow/user.md` | Working with the user: who does what, how to explain, the rollout gates, their computer, changes to the system | Before any work |
| `docs/workflow/steps.md` | How work is split into steps, when a step is checked and done; its commit: title, tag, message, the facts it removes, staging | Before any work |
| `docs/workflow/shell.md` | Running commands: what the permission rules match, the sandbox's placeholders, scripted rewrites | Before any work |
| `docs/conventions/docs.md` | How CLAUDE.md and the docs are written: files, sentences, facts, history, messages, words | Before changing CLAUDE.md or a doc |
| `docs/plan/next.md` | The work to come, in order; the development steps to come | At the start of every step |
| `docs/plan/tray-steps.md` | The tray's draft step list | At the tray's go-ahead |
| `docs/plan/rollout.md` | The four rollout gates and their state; what to do when something goes wrong | When a gate comes up, or something goes wrong |
| `docs/build/layout.md` | The repository's folders and files, `tests/` and `tools/` among them, the build folder, and what comes with the tray | When a step adds, moves or removes a file |
| `docs/build/sources.md` | The helper's source files in `egpuctl/src/`, a row each | When a step adds a source file, or needs to know which file does what |
| `docs/build/cmake.md` | The top `CMakeLists.txt` and `egpuctl/CMakeLists.txt`: the C standard, the options, the versions, the flags and PIE (S7), the analyzers and libFuzzer, the install rules, the helper's library and program | When a step changes a CMake file, a flag or an option |
| `docs/build/presets.md` | `CMakePresets.json`: each preset's settings; the build, test and workflow presets | When a step changes a preset, or builds or tests in a way of its own |
| `docs/build/analysis.md` | GCC's analyzer, clang-tidy and clangd: the checks in `.clang-tidy` and `tests/.clang-tidy`, the ones left out, `.clangd` | When a step changes the analyzers' checks, or a finding comes up |
| `docs/build/dependencies.md` | The packages the two programs need, what each is for, and where the PKGBUILD lists it | When a step needs a new library or program, or changes the package's dependencies |
| `docs/build/pkgbuild.md` | The package and `packaging/PKGBUILD`: its source, version, build, check, install, and no install script | When a step changes the PKGBUILD or how the package is built |
| `docs/build/package-sh.md` | `tools/package.sh`, which builds the package and installs nothing, and the package check, `check_package.py` | When a step changes package.sh or check_package.py, or the user is to install a new build |
| `docs/build/installed.md` | The files the package installs, the tray's to come among them; what egpuctl makes outside the package; removing everything | When a step changes what is installed or left on the system |
| `docs/conventions/files.md` | Source files: indentation, line ends, plain ASCII and its one exception; in C, headers and the order of includes | Before writing or reviewing code |
| `docs/conventions/names.md` | Names in C: their case, the texts', a header's prefix and the names without it, no typedefs | Before writing or reviewing code |
| `docs/conventions/lines.md` | Lines: no line of code wrapped, initializers and lists, texts of several lines, the comments' width | Before writing or reviewing code |
| `docs/conventions/c.md` | The C code: the standard, warnings and analysis, constants, registers, results and attributes, memory, files opened, no test hooks, stdout and stderr, braces | Before writing or reviewing code |
| `docs/conventions/texts.md` | The texts egpuctl shows: where they live, what isn't a text, their look and indents, how one changes | Before writing or reviewing a text |
| `docs/conventions/comments.md` | What a comment says, in every source: what, why and when; each kind of comment; no trace of the script egpuctl replaced | Before writing or reviewing code |
| `docs/conventions/doxygen.md` | The C sources' Doxygen comments: a file's block, a function's, their layout, other items, header and source | Before writing or reviewing C |
| `docs/conventions/settings-files.md` | The comments in the build's settings files: the CMake files, the presets, `.clang-tidy`, `.clangd`, `.gitignore` | Before changing a settings file |
| `docs/conventions/scripts.md` | Python and bash: the first comment; Python's names, docstrings, tables, texts and `-I -B`; bash's function comments and arrays; the PKGBUILD | Before writing or reviewing a script |
| `docs/conventions/tests.md` | The tests' code: scratch folders in /tmp, the C tests' clang-tidy checks, a case as one macro call | Before writing or reviewing a test |
| `docs/helper/parts.md` | How each part is built: what egpuctl uses for each thing it reads or changes; sysfs files | For any work on the helper |
| `docs/helper/egpu.md` | Finding the eGPU: the search, `--gpu`, the functions and the path | When a step touches how the eGPU is found |
| `docs/helper/pcie.md` | PCI registers: opening a device, the registers, reads, writes, words for values, libpci | When a step reads or writes a register |
| `docs/helper/programs.md` | Running other programs: which, how one starts, its output, its time limit, Ctrl+C; the journal's sync | When a step runs a program |
| `docs/helper/runlock.md` | The run lock (H7) and `/run/egpuctl` | When a step changes which commands take the run lock, or `/run/egpuctl` |
| `docs/helper/files.md` | Files in /etc and /boot: reading, writing whole, removing | When a step reads or writes a file in /etc or /boot |
| `docs/helper/output.md` | The output format on the terminal and in the journal, and how `output.c` makes it | When a step changes how output looks |
| `docs/helper/command-line.md` | The command line: its grammar, how it is read, its mistakes | When changing the command line or a command's options |
| `docs/commands/overview.md` | Every command in a line, and its file | When changing a command |
| `docs/commands/preflight.md` | Root and kernel lockdown, checked first | When changing a command |
| `docs/commands/status.md` | `status` | When changing `status` |
| `docs/commands/block-check.md` | The block's check: `modprobe --show-depends`, its output judged | When changing the block's check |
| `docs/commands/system.md` | What prepare and restore share | When changing prepare or restore |
| `docs/commands/prepare.md` | `system --prepare` and its plan | When changing prepare or its files |
| `docs/commands/restore.md` | `system --restore` and its plan | When changing restore |
| `docs/commands/plans.md` | What every `--plan` shares | When changing a plan |
| `docs/commands/lock.md` | `link --lock`: its outline, start, checks and Before | When changing the lock |
| `docs/commands/lock-plan.md` | The lock's plan | When changing the lock |
| `docs/commands/lock-recheck.md` | H1: the lock's target checked again | When changing the lock |
| `docs/commands/lock-link.md` | The lock's steps 1 to 3: the path awake, ASPM off, the lock | When changing the lock |
| `docs/commands/lock-driver.md` | The lock's steps 4 and 5: the driver, the clocks; its end | When changing the lock |
| `docs/commands/lock-signals.md` | R3: the lock's held signals | When changing the lock |
| `docs/commands/lock-record.md` | When the lock writes its record | When changing the lock or its record |
| `docs/commands/unlock.md` | `link --unlock` and its plan | When changing the unlock |
| `docs/commands/clock.md` | `clock --lock` and `clock --unlock`, and their plans | When changing `clock` |
| `docs/interface/calling.md` | Calling the helper: the tray's calls through pkexec, the exit codes, what the tray reads without root | When a step changes an exit code; for the tray |
| `docs/interface/json.md` | JSON output: the lines, their strings, the result codes | When a step changes the JSON lines or a result code; for the tray |
| `docs/interface/status-json.md` | `status --json`: the members of its result line | When a step changes what `status` reports; for the tray |
| `docs/interface/lock-record.md` | The lock record, `/run/egpuctl/state.json`, the old files' State file: the lock's, the unlock's, how it is read, when the lock applies | When a step changes the lock record; for the tray |
| `docs/interface/clock-record.md` | The clock record, `/run/egpuctl/clocks.json`: its members, how it is read | When a step changes the clock record; for the tray |
| `docs/interface/version.md` | The interface's number: what it covers, why it is 1, `version`, the tray's check | When a step changes the command line, the JSON, a record or an exit code |
| `docs/requirements/security.md` | Security requirements, S1 to S8, what checks each and how it is met | When code or a test names an S ID; before a review |
| `docs/requirements/inputs.md` | S2: what egpuctl reads besides its arguments, the environment, files root writes, the kernel log, programs' output, and why none of it steers it | When a step reads something new; before a review |
| `docs/requirements/hardware.md` | Hardware safety requirements, H1 to H7, what checks each and how it is met | When code or a test names an H ID; before a review |
| `docs/requirements/run.md` | Run requirements, R1 to R5, what checks each and how it is met | When code or a test names an R ID; before a review |
| `docs/requirements/code.md` | Code requirements, C1 to C6, what checks each and where the code's rules for them are | When code or a test names a C ID; before a review |
| `docs/requirements/tray.md` | Tray requirements, T1 to T3, and what checks each | When code or a test names a T ID; for the tray |
| `docs/testing/tests.md` | The CTest tests, a row each, and the file that describes each; the package check; the checks' texts, `tests/texts.py` | When a step adds or changes tests |
| `docs/testing/unit.md` | The unit tests in C, each one and what it covers; the tray's state logic | When a step adds or changes a unit test, or the code one covers |
| `docs/testing/parts.md` | The checks of egpuctl's parts: `output`, `cli`, `fakesys`, `discover`, `registers`, `programs` | When a step changes the output, the command line, sysfs, finding the eGPU, the registers or running programs |
| `docs/testing/status.md` | The `status` test: its cases, the block's check, the clock and unlock records | When changing `status` or the block's check |
| `docs/testing/clock.md` | The `clock` test: its cases and R3 | When changing `clock` |
| `docs/testing/unlock.md` | The `unlock` test: what it compares, its cases, what isn't staged | When changing the unlock |
| `docs/testing/blocks.md` | The `blocks` test: what it compares, prepare's and restore's cases, `--plan restore` | When changing prepare or restore |
| `docs/testing/run.md` | The `run` test: what it compares, its model, the checks with `--plan` and without, the plan's cases, the block's check | When changing the lock or its plan |
| `docs/testing/run-cases.md` | The `run` test's cases that lock | When changing the lock |
| `docs/testing/harness.md` | The harness: its scenarios and checks, an expected file, the rules every check holds egpuctl to, `--update` and `--update-all`, how egpuctl runs in it | When a step adds or changes a scenario, or changes what a run does |
| `docs/testing/simulator.md` | The hardware simulator: how it starts, what it serves, what the hardware does, a hazard, the timeline and its lines in an expected file | When a step changes the simulator, or what a run writes or waits for |
| `docs/testing/fakesystem.md` | The fake system: what runs on it, run.sh and its mounts, fakesys.py and the fake devices, what a fake system holds | When a step adds or changes a test, or what egpuctl reads or changes |
| `docs/testing/fake-programs.md` | The fake programs: program.sh, the fakes that do more (systemctl, update-grub, modprobe's `--show-depends`), the tests' own programs, the `run` test's stand-ins | When a step runs a program, or changes what one is asked |
| `docs/testing/hardening.md` | The `hardening` test: what every build must be (S1, S2, S4, S5, S7) | When a step changes the build's flags, the libraries, the environment or how programs start |
| `docs/testing/check.md` | What `./tools/check.sh` runs, in order; the sanitizers and the analyzers; deliberate faults | When a step changes check.sh or the checks a step must pass |
| `docs/testing/check-docs.md` | What `tools/check_docs.py` checks, in every language and in C, Python and bash | When a step changes check_docs.py, or a rule it checks |
| `docs/testing/fuzzing.md` | Fuzzing: when `./tools/fuzz.sh` runs, the two builds, the `fuzz` test, the seeds | When a step changes a parser or the register reader |
| `docs/testing/fuzz-targets.md` | Each fuzz target and the naive version it is checked against | When a step changes a parser, the register reader or a fuzz target |
| `docs/testing/computer.md` | The checks on the user's computer, in order, and which are done; the tray's on the desktop; Done when | When the user runs something on their computer; when a rollout gate comes up |
| `docs/decisions.md` | The open questions; a settled decision is in its topic's file | When a question comes up |
| `docs/tray/states.md` | The tray's states: when each holds, what the user sees, the path between them, Lock lost | For the tray's steps |
| `docs/tray/watching.md` | What the tray watches: settling, the state at start-up, the GPU numbers from nvidia-smi | For the tray's steps |
| `docs/tray/runs.md` | What happens while the tray runs the helper: the clock commands, one call at a time | For the tray's steps |
| `docs/tray/menu.md` | The tray's menu, details window, Full status, settings and notifications | For the tray's steps |
| `docs/tray/code.md` | How the tray is written: its structure, how it reads the records, the rules for its code, the helper it starts | For the tray's steps |
| `docs/restructure.md` | The docs restructure: how a step runs, the rules it puts in place, what points into docs/, its steps and which are done | At the start of every restructure step |
