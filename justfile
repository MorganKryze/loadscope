set dotenv-load := false

default:
    @just --list

# Create config/target.env interactively.
setup:
    ./loadscope setup

# Run only environment validators.
preflight:
    ./loadscope preflight

# Run preflight + remote logger + k6 + report generation.
run:
    ./loadscope run

# Regenerate a report from an existing testid: just report ls-20260701-120000
report testid:
    ./loadscope report --testid "{{testid}}"

# Run the test suite.
test:
    for t in tests/test_*.sh; do bash "$t" || exit 1; done
    python3 -m unittest tests.test_merge

# Install bash-toolbox locally for prettier interactive logs.
toolbox:
    mkdir -p .toolbox
    if [ -d .toolbox/bash-toolbox/.git ]; then git -C .toolbox/bash-toolbox pull --ff-only; else git clone --depth 1 https://github.com/MorganKryze/bash-toolbox.git .toolbox/bash-toolbox; fi

# Print shell completion script: just completions zsh
completions shell="zsh":
    just --completions {{shell}}
