# ADR-0002: Logger pushed via SSH stdin, never on VPS disk

- Status: Accepted
- Date: 2026-07-01

## Context

The remote stats collector (`remote/logger.sh`) must run on the VPS. It could be
cloned there, `curl`ed from a public URL, or `scp`ed and executed.

## Decision

The PC pushes the script to the VPS over SSH stdin:

```bash
ssh "$SSH_TARGET" 'bash -s -- "$CONTAINER" "$INTERVAL" "$TESTID"' < remote/logger.sh
```

The script executes from memory. No file is written to the VPS. Arguments
(container, poll interval, testid) are passed through `bash -s -- ...`.

## Consequences

- No public-repo dependency, no VPS internet access, no on-disk artifact.
- The script stays a real file in the repo, so it is `shellcheck`-able and can be
  run locally against a throwaway container.
- The only residual footprint is the `sshd` login line in the VPS logs.
  Unavoidable and harmless.

## Alternatives rejected

- **`curl | bash` from a public URL:** requires a hosted script and VPS internet
  access; couples the tool to that hosting.
- **`scp` then run:** writes a file to the VPS (a trace) and needs cleanup.
- **Inline one-liner (no script file):** cannot be `shellcheck`ed or tested, and
  the epoch+testid prefixing, CSV header, and first-sample drop become unreadable
  when crammed into an SSH command string.
