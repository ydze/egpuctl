# The hardening test

`tests/check_hardening.py`, CTest's `hardening`: what every build of egpuctl must be, read from the program with file and readelf and from the build's compile_commands.json; 14 checks.
It runs on every build, the release one among them; where else it runs, on the package's build, is in `docs/requirements/security.md`.

- S7: the hardening flags; and no text relocations, which PIE code never needs.
- S1 and S2: the libraries of a root program: no RPATH or RUNPATH, which could point the loader at a folder a user can write; only libc and libpci needed, and the sanitizers' runtimes in the sanitize build.
- S2 and S5: no build imports getenv; `clearenv()` imported, and `TZ=UTC-14` in egpuctl's environment leaving the time in the journal at local time.
- S4: programs start only through pidfd_spawn.
