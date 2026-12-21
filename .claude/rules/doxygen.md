---
paths:
  - "**/*.{c,h}"
---

# Doxygen comments

How the C sources' comments are laid out; what each says is in `.claude/rules/comments.md`.
They use Doxygen, with `egpuctl/src/sysfs.h` and `egpuctl/src/sysfs.c` as the model.
clang's `-Wdocumentation` checks them in the analyze build, and clangd shows its warnings in the editor.

## A file's block

Every source file starts with a `/** */` block:

- `@file`: the file's name.
- `@brief`: a sentence or two.
- `@details`: one paragraph that answers the three questions for the file's code.
- `@see`: its header or source, if it has one.
- `@author Claude Code (Anthropic)`.
- `@par Reviewer`, with Yuriy Dzera on the line after it.

## A function's block

Every function has a `/** */` block above it:

- `@brief`: a short line on what the function does.
- `@details`: one paragraph that answers the three questions for the function.
- `@param[in]`, `@param[out]` or `@param[in,out]`: one for each parameter.
- `@return`, or one `@retval` per outcome, unless it returns nothing.
- `@pre`, `@warning` for what it changes on the system, `@note` and `@see`, where they help.

A public function's block is in its header, above the declaration, and only there; a `static` function's is in its `.c` file.
A public variable's block is on its `extern` declaration in the header, as a public function's is.

## A block's layout

Every block is laid out as the model's are:

- `@brief`: at most three lines.
- Every paragraph starts with a tag.
- A blank line between the brief, the details, the parameters, the results and the notes.
- The parameters' names and the `@retval` values in a column, each with its text after it.
- `@p name` for a parameter named in the text.
- A function named with its `()`, so that Doxygen links it.

## Other items

- Every type, constant, macro and file-scope variable has a `/** @brief ... */` above it.
- An include guard and a `static_assert` need none.
- Every field and enumerator has a `/** ... */` line above it.
- Items of one kind, such as the texts in `texts.h`, can share a member group in place of a block each: a `/** @name TITLE */` block with a sentence or two on what the items are, then `/** @{ */` before them and `/** @} */` after.

## Header and source

- A header documents the contract, what a caller must know: sizes, NUL termination, what an output holds after a failure, what changes on the system.
- How the code works goes in the `.c` file.
