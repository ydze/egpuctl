# The presets

`CMakePresets.json`: each way the build is configured, built and tested, by name.
It is version 10, for its `$comment` fields, so it needs CMake 3.31 or newer; the package build doesn't use it.

| Preset | Settings |
| --- | --- |
| `base` (hidden) | Generator Ninja; `binaryDir` = `${sourceDir}/build/${presetName}` |
| `dev` | Inherits base; `CMAKE_BUILD_TYPE` Debug, `EGPUCTL_WERROR` ON |
| `sanitize` | Inherits dev; `CMAKE_C_FLAGS` = `-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer`, `CMAKE_EXE_LINKER_FLAGS` = `-fsanitize=address,undefined` |
| `analyze` | Inherits dev; `EGPUCTL_ANALYZE` ON: GCC's analyzer and clang-tidy, and any finding stops the build (`docs/build/analysis.md`) |
| `release` | Inherits base; `CMAKE_BUILD_TYPE` Release |
| `fuzz` | Inherits base; `CMAKE_C_COMPILER` clang, `CMAKE_BUILD_TYPE` RelWithDebInfo, `EGPUCTL_WERROR` and `EGPUCTL_FUZZ` ON, `CMAKE_C_FLAGS` = `-fsanitize=fuzzer-no-link,address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer`, `CMAKE_EXE_LINKER_FLAGS` = `-fsanitize=address,undefined`. It builds everything, so every source but `tests/fuzz/replay.c` is compiled by clang too, with its warnings as errors |

- Build presets: the same names, so it's `cmake --preset dev` and then `cmake --build --preset dev`.
- Test presets: dev, sanitize and release run CTest, as in `ctest --preset dev`, with tests side by side on 8 cores (`docs/testing/parallel.md`); sanitize also sets `ASAN_OPTIONS` and `UBSAN_OPTIONS`.
- Workflow presets: configure, build and test in one command, as in `cmake --workflow --preset dev`; the analyze and fuzz workflows only build.
- `./tools/fuzz.sh` runs the fuzz workflow, then the fuzz targets.
