# GCC's analyzer, clang-tidy and clangd

What the analyze preset runs on every source (`EGPUCTL_ANALYZE`, `docs/build/cmake.md`), the checks clang-tidy takes, and the editor's view of them.

- GCC's analyzer and clang-tidy run in the analyze preset; clangd shows the same checks in the editor.
- `.clang-tidy` has the bug-finding checks (bugprone, cert, clang-analyzer, misc, performance, portability), minus three that don't fit this code, with the reasons in the file; `clang-analyzer-*` takes in the taint checkers too.
- Also `android-cloexec-*`, which checks that every file egpuctl opens says `O_CLOEXEC` (`docs/conventions/c.md`).
- `tests/.clang-tidy` lets the tests ignore printf's result and open files as they please, as program_driver leaves one open across exec on purpose.
- It leaves `clang-analyzer-security.ArrayBound` to egpuctl's own code: once `memcpy()` has filled a buffer the size of a fuzz input, the analyzer no longer knows where its NUL is, and AddressSanitizer checks those reads instead.
- clazy comes with the tray.
- Not chosen: clang-tidy's `concurrency-*`, which would only flag calls such as `exit()` and `strerror()`, safe in a program with one thread.

## .clangd

- It points the editor at `build/dev`: `CompileFlags:` with `CompilationDatabase: build/dev`.
- VS Code's clangd extension reads it.
