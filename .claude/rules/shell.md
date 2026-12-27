# Running commands

The user's permission rules, in `~/.claude/settings.json` and `.claude/settings.local.json`, which their global gitignore keeps out of git, match a command by its text, so each command is one a rule can match.
A hook, `tools/claude_hooks.py`, which `.claude/settings.json` sets up, refuses a Bash command that breaks one of the first three rules below, and says which.

- One command per Bash call, independent ones side by side, filtered with `| grep` or `| head` where needed.
- No shell variables, substitutions (`$(…)` or backquotes), loops, `&&` chains, here-documents, or redirects into a file other than /dev/null.
- The folder: commands run from the project folder and name their files by path, such as `git -C` or `sed -n 1,20p tests/check_cli.py`; never after a `cd` into a subfolder, which leaves placeholders there.
- Double quotes: the shell expands a variable and a backquote inside them too, so the hook refuses them there; a text that holds one, such as a commit message's, goes in single quotes.
- Patterns: the shell is zsh, which replaces an unquoted pattern with the files it matches, and says nothing, so one meant for the program is quoted, such as `'--include=*.md'`.
- An unquoted pattern that matches no file reaches the program unchanged: zsh would refuse the whole command, so a SessionStart hook in `.claude/settings.json` has `setopt nonomatch` run before every command.
- `ctest` and `./tools/check.sh`, which the user's settings run outside the sandbox (`.claude/skills/step/SKILL.md`): bare, without a filter: with one, the rule doesn't match, so the command runs inside the sandbox, where every test on the fake system fails; ctest's whole output is in `build/PRESET/Testing/Temporary/LastTest.log`.
- Logic that needs a loop: a script in the repository, such as `tools/check.sh`, run as one command.
- Scratch files: in the session's scratchpad or in `build/`, written with the Write tool, not by a redirect.

## The sandbox's placeholders

Claude Code's sandbox protects certain names, and shows those that are missing from the folders a command runs in as placeholders: `/dev/null`, or empty and read-only, in the sandbox's view alone.
In the project folder they are `.bashrc`, `.gitconfig`, `.mcp.json`, `.vscode`, entries under `.claude/` and others, and `git status` lists them as untracked.
A command run in a subfolder leaves them there too, such as `.claude/.cc-writes`, and they stay: one in `tests/expected/` made the harness's `--update` fail, as it takes every entry there for an expected file.
Claude Code never deletes, moves, stages or commits one; where one is in the way, the user removes it, with the exact `! rm -r PATH` Claude Code gives them.

## Scripted rewrites

- Encoding: a script that rewrites a file encodes the new text first, then opens the file with `"wb"`, as `open(path, "w")` empties the file before an encode error can stop the write.
- An untracked file: copied to the scratchpad before a script rewrites it, as git can't restore it.
- Rules: a file that a script changes, such as with `sed -i`, loads none of its rules from `.claude/rules/`, so it is opened with Read first.
