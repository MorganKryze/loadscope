# ADR-0008: CLI is a self-locating bash dispatcher, run from the clone

- Status: Accepted
- Date: 2026-07-01

## Context

We want a git-style CLI (a single dispatcher with subcommands) that is usable
immediately from a clone, with global PATH installation optional.

## Decision

A `loadscope` executable at the repo root resolves its own real path via
`readlink -f` so a PATH symlink works without breaking internal relative paths:

```bash
SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
```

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
- **`$0`-based path resolution without `readlink`:** breaks when the CLI is
  invoked through a symlink.
