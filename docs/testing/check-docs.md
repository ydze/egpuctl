# check_docs.py

`tools/check_docs.py` checks the rules of `.claude/rules/` that no compiler checks, in C, Python and bash files alike; `./tools/check.sh` runs it first (`docs/testing/check.md`).
A finding is a line `FILE:LINE: warning: TEXT`.

## In every language

- Nothing outside ASCII (`.claude/rules/files.md`).
- No comment at the end of a line of code, and none over 100 columns.
- No line of code wrapped (`.claude/rules/lines.md`), by each language's signs below.
- Nothing that names the script egpuctl replaced: no "v4" in code, texts or comments, in upper or lower case and inside a name too, and no "egpu-linklock" either (`.claude/rules/comments.md`).
- No "laptop", "dry run", "autoload", "boot parameters" or "GRUB parameters" in code, texts or comments, in upper or lower case and inside a name too, as `.claude/rules/docs.md` has other words for them; a "laptop GPU", modprobe's own dry run and the refused option `--dry-run` pass.

## C

- Every file, function, type, constant, macro, field and enumerator has its Doxygen comment (`.claude/rules/doxygen.md`).
- Every file block has its parts, author and reviewer; every function block a `@brief`, a `@details`, a `@param` for each parameter and its result.
- A `@brief` is at most three lines and every paragraph of a block is under a tag; a member group has its `@name` and its end.
- A public function's or variable's definition needs no block, as its header has it, nor does a `.c` file that declares the function again, as `replay.c` does.
- A wrapped line is a line break inside parentheses, a line that ends with an operator or begins with one, an attribute on a line of its own, a list of plain values that goes on past its line, or a line of a text, in a macro or an initializer, split across source lines.
- No struct is initialized on one line, where a field's name such as `.name =` follows a brace or another field, unless it is among a macro call's arguments, as a test's case is (`.claude/rules/tests.md`).

## Python

Read through Python's own `ast` and `tokenize`, against `.claude/rules/scripts.md`.

- The script's docstring has a summary of one line, the paragraph after it, the author and the reviewer.
- Every function, method and class has its docstring, with the same summary and paragraph (a class's paragraph only where it has more to say).
- `Args:` lists exactly the parameters, `Returns:` is there when a value is returned and only then, `Yields:` when the function yields.
- A class's `Attributes:` lists exactly the names its body assigns and the attributes its methods set on `self`.
- Every name the script assigns at its top level has a comment right above it.
- A wrapped line is a backslash at a line's end or a line break inside brackets, apart from a table or a text of several lines, laid out as `.claude/rules/scripts.md` has them.
- The first line inside the brackets tells which it is: a comma at its end makes a table, a string literal a text.

## bash

Read by a scanner of its own that knows comments, quotes, `$( )`, `${ }` and here-documents, against `.claude/rules/scripts.md`.

- The script's first comment has the same parts as a Python docstring.
- Every function has its comment with a summary and a paragraph, and a function that reads `$1`, `$@` or the like a `Usage: NAME ARG...` line naming at least as many arguments as it reads, with a line for each below it.
- Every setting of a PKGBUILD has a comment right above it.
- A wrapped line is a backslash at a line's end, a line that ends or begins with `&&`, `||` or `|`, a `[[ ]]` test over several lines, or an array over several lines that isn't a table of one entry per line.
