# Contributing

## Code style

Every file type in this repository has a linter or formatter, run through
[pre-commit](https://pre-commit.com). The **Lint** workflow runs the same hooks
on every pull request, and a pull request must pass it before it is merged.

```sh
pip install pre-commit
pre-commit install            # check and fix staged files on every commit
pre-commit run --all-files    # check and fix everything (what CI runs)
```

| Files | Tools | Settings |
| --- | --- | --- |
| Python (`*.py`, `*.spec`) | [Ruff](https://docs.astral.sh/ruff/) lint and format | `ruff.toml` |
| C and C++ (`payload/`, `tools/`) | [clang-format](https://clang.llvm.org/docs/ClangFormat.html) | `.clang-format` |
| Markdown | [markdownlint-cli2](https://github.com/DavidAnson/markdownlint-cli2) | `.markdownlint-cli2.yaml` |
| YAML | [yamllint](https://yamllint.readthedocs.io/) | `.yamllint.yaml` |
| GitHub Actions workflows | [actionlint](https://github.com/rhysd/actionlint) | |
| Shell | [ShellCheck](https://www.shellcheck.net/) and [shfmt](https://github.com/mvdan/sh) | `.pre-commit-config.yaml` |
| JavaScript | [Prettier](https://prettier.io/) and [ESLint](https://eslint.org/) | `.prettierrc.json`, `eslint.config.cjs` |
| Everything | trailing whitespace, final newline, LF line endings, valid JSON/YAML/TOML, no large files | `.pre-commit-config.yaml` |

`.editorconfig` gives editors the same basics. MIPS assembly (`*.S`), linker
scripts and the Makefile have no widely used formatter and are left as
written. JSON tables are checked for validity but keep their hand-aligned
layout. `tools/emu-patches/*.patch` are diffs and are never touched.

Formatting must not change the built ROM: after a formatting change to
`payload/`, build the release ROM before and after and compare SHA-1s.

To skip formatting commits in `git blame`:

```sh
git config blame.ignoreRevsFile .git-blame-ignore-revs
```
