# ADR-0008: CLI is a self-locating bash dispatcher, run from the clone

- Status: Accepted
- Date: 2026-07-01

## Context

We want a git-style CLI (a single dispatcher with subcommands) that is usable
immediately from a clone, with global PATH installation optional.

## Decision

A `loadscope` executable at the repo root resolves its own real path by
following symlinks in a portable loop, so a PATH symlink works without breaking
internal relative paths. `readlink -f` is **not** used — it does not exist on
macOS (BSD `readlink`), which is a target platform:

```bash
src="$0"
while [ -h "$src" ]; do
  dir="$(cd -P "$(dirname "$src")" && pwd)"
  src="$(readlink "$src")"
  case "$src" in /*) ;; *) src="$dir/$src" ;; esac
done
SCRIPT_DIR="$(cd -P "$(dirname "$src")" && pwd)"
```

The scripts target **bash 3.2+** (the macOS default shell): no associative
arrays, no `readlink -f`, no `${arr[@]}` on a possibly-empty array under
`set -u`.

It parses the subcommand and global options, sources the config, and delegates to
`lib/*.sh`. Two documented modes:

1. **From the clone (default, zero install):** `./loadscope run`.
2. **PATH symlink (optional):** `ln -s "$(pwd)/loadscope" ~/.local/bin/loadscope`.

## Consequences

- Zero-install default; the repo works straight from the clone.
- The symlink resolves back to the repo, so `scenarios/`, `remote/`, and `lib/`
  paths hold when invoked from anywhere.
- Logic lives in `lib/`; the root dispatcher stays thin.

## Alternatives rejected

- **Global package install (npm/pip/brew):** install friction, versioning, and
  packaging overhead — unnecessary for a clone-first tool.
- **`$0`-based path resolution without following symlinks:** breaks when the CLI
  is invoked through a symlink.
- **`readlink -f`:** the obvious one-liner, but unavailable on macOS — would break
  on a target platform.
