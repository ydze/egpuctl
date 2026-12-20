# The repository's layout

What the repository, `~/Projects/egpuctl/`, holds; one CMake project builds both programs.
The helper's source files are in `docs/build/sources.md`.

- `CLAUDE.md`: what is built and why, the hard rules, the pointer to the map.
- `CMakeLists.txt`, `CMakePresets.json`: the top CMake file and the presets.
- `.clangd`, `.clang-tidy`: clangd's settings and clang-tidy's checks.
- `.gitignore`: what git leaves out, the files the builds and the tools make.
- `.editorconfig`, `README.md`, `LICENSE`: the user's own files.
- `docs/`: the rest of the brief, which `docs/index.md` maps.
- `egpuctl/`: the C23 helper, its `egpuctl/CMakeLists.txt` and its sources in `egpuctl/src/`.
- `tests/`: CTest's tests, below.
- `tools/`: the tools, below.
- `packaging/`: `packaging/PKGBUILD`.
- `build/`, which git leaves out: a folder per preset, `build/PRESET`, with the helper at `build/PRESET/egpuctl/egpuctl`; the logs, the package and the fuzz corpus.

During development the user runs the helper from the project folder as `sudo ./build/dev/egpuctl/egpuctl link --lock 4`.
With the tray come `egpuctl-tray/`, the C++23 tray, and in `packaging/` `egpuctl-tray.desktop` and `egpuctl-tray.notifyrc`.

## tests/

- `tests/unit/`: the unit tests in C, and small driver programs for the checks.
- `tests/fuzz/`: the fuzz targets (`fuzz_*.c`, `tests/fuzz/fuzz.h`), one per parser or two, and the register reader; `tests/fuzz/replay.c`, their `main()` without libFuzzer; `tests/fuzz/seeds.py`, their seeds from the reference; `tests/fuzz/fake_device.py`, `fuzz_pcie`'s fake system.
- `check_*.py`: the checks of the program, such as `tests/check_status.py`; `tests/check_harness.py`, egpuctl on the hardware simulator against `tests/expected/`; `tests/check_fuzz.py`, which runs the fuzz targets, replayed or with libFuzzer; `tests/check_package.py`, the package file, which `tools/package.sh` runs.
- `tests/testlib.py`: what the checks share, running a program on the fake system and reporting each check.
- `tests/texts.py`: every text of texts.h the checks compare, as they expect it.
- `tests/expected/`: the harness's expected files, one per check.
- `tests/.clang-tidy`: the checks the tests leave out.
- `tests/fakesystem/`: the fake system the tests run on, `run.sh`, `fakesys.py` and `listener.py`, and:
    - `tests/fakesystem/program.sh`: every fake program.
    - `tests/fakesystem/stuck.py`: one stuck in the kernel.
    - `tests/fakesystem/hardware.py`: the hardware simulator.
    - `tests/fakesystem/group.py`: a process group of its own.
    - `tests/fakesystem/kmod.py`: the fake modprobe's `--show-depends`.
    - `tests/fakesystem/supported-clocks.csv`: the user's computer's list of clocks.

## tools/

- `tools/check.sh`: every check a step must pass.
- `tools/check_docs.py`: the documentation comments and the code's layout, in C, Python and bash, against `docs/conventions/`.
- `tools/check_brief.py`: CLAUDE.md and `docs/`, against the rules of `docs/conventions/docs.md` that a program can check.
- `tools/docs_moved.py`: the identifiers gone from the brief since a git revision, for the docs restructure.
- `tools/fuzz.sh`: every fuzz target with libFuzzer, for minutes.
- `tools/package.sh`: the package built from master and checked, in `build/package`.
