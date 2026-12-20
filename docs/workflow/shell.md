# Running commands

The user's permission rules, in `~/.claude/settings.json` and `.claude/settings.local.json`, which their global gitignore keeps out of git, match a command by its text, so each command is one a rule can match.

- One command per Bash call, independent ones side by side, filtered with `| grep` or `| head` where needed.
- No shell variables, loops, `&&` chains, or redirects into /tmp.
- Logic that needs a loop: a script in the repository, such as `tools/check.sh`, run as one command.
- Scratch files: in the session's scratchpad or in `build/`, written with the Write tool, not by a redirect.
- The folder: commands run from the project folder and name their files by path, such as `git -C` or `sed -n 1,20p tests/check_cli.py`; never after a `cd` into a subfolder, which leaves placeholders there.

## The sandbox's placeholders

Inside Claude Code's sandbox, names it protects that are missing from the folders a command runs in show as placeholders: `/dev/null`, or empty and read-only, in the sandbox's view alone.
In the project folder they are `.bashrc`, `.gitconfig`, `.mcp.json`, `.vscode`, entries under `.claude/` and others, and `git status` lists them as untracked.
A command run in a subfolder leaves them there too, such as `.claude/.cc-writes`, and they stay: one in `tests/expected/` made the harness's `--update` fail, as it takes every entry there for an expected file.
Claude Code never deletes, moves, stages or commits one; where one is in the way, the user removes it, with the exact `! rm -r PATH` Claude Code gives them.

## Scripted rewrites

- Encoding: a script that rewrites a file encodes the new text first, then opens the file with `"wb"`, as `open(path, "w")` empties the file before an encode error can stop the write.
- An untracked file: copied to the scratchpad before a script rewrites it, as git can't restore it.
