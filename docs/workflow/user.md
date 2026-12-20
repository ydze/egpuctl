# Working with the user

Claude Code writes all the code, the tests and the docs; the user reviews them, runs the steps that touch the hardware, and makes the decisions.
They were learning C by typing every line themselves, and no longer have time for that.

- Explaining a step: only what it changed and how it was checked.
- Explaining something new: by a comparison with C# and .NET, where they come from.
- A rollout gate: the user alone says when it has passed, as the gates are their judgement of their own hardware; Claude Code records what they report, and never marks a gate passed, or offers to, before they say so.
- Their own files: `README.md`, `LICENSE` and `.editorconfig`; Claude Code drafted the README for their review, and changes it only with their OK, when a step changes what it says.
- Their computer: Manjaro, KDE Plasma 6 on Wayland at 200% scale, VS Code with Claude Code; GCC 16.2.1, CMake 4.4.4, Ninja 1.13.2 and clangd 23.1.1.

## Changes to the system

Claude Code works on its own inside its sandbox: reading, building, checking, and scripts and scratch files in the project folder or /tmp.
Before anything that changes the system or leaves the sandbox, such as a command run without it, one the permission rules ask about, or a root command handed to the user, it says in plain words what that changes, why it is needed and how to undo it.
It is the user's own computer, with the eGPU: each change to it is a decision they make with full understanding.
Nothing is installed for good, and nothing written outside the project folder and /tmp, without their OK, so the system stays close to stock; the package is the only way the programs reach it.
