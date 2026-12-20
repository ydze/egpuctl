# State of the work

What exists now, and where each part is described.

- The repository: `~/Projects/egpuctl`, branch `master`, with the remote `origin`, github.com/ydze/egpuctl, which the user pushes to themselves, from time to time.
- egpuctl, the helper: whole, every command of its command line (`docs/commands/overview.md`).
- Its checks: the unit tests, the harness on fake systems, the fuzz targets, and the rules for comments on every source, all run by `./tools/check.sh` (`docs/testing/check.md`).
- Its package: built and checked by `./tools/package.sh`, installed by the user alone (`docs/build/package-sh.md`).
- The user's computer: egpuctl's package is installed and in daily use; what is on it, and what the user ran there (`docs/laptop.md`).
- egpuctl-tray: none of it is written; its steps wait for the user's go-ahead (CLAUDE.md).
- In progress: the docs restructure (`docs/restructure.md`).
