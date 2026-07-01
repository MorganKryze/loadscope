#!/usr/bin/env bash
# Optional bash-toolbox integration with small local fallbacks.

loadscope_load_ui() {
  if command -v info >/dev/null 2>&1 && command -v prompt >/dev/null 2>&1 && command -v input >/dev/null 2>&1; then
    return 0
  fi

  local candidate=""
  for candidate in \
    "${BASH_TOOLBOX_PATH:-}" \
    "${SCRIPT_DIR:-}/vendor/bash-toolbox/src/prefix.sh" \
    "${SCRIPT_DIR:-}/.toolbox/bash-toolbox/src/prefix.sh" \
    "${SCRIPT_DIR:-}/../bash-toolbox/src/prefix.sh"; do
    if [ -n "$candidate" ] && [ -f "$candidate" ]; then
      local had_nounset=0
      case "$-" in *u*) had_nounset=1; set +u ;; esac
      # shellcheck disable=SC1090
      . "$candidate"
      [ "$had_nounset" -eq 1 ] && set -u
      return 0
    fi
  done

  info() { echo "info: $1"; }
  success() { echo "ok: $1"; }
  warning() { echo "warning: $1" >&2; }
  error() { echo "error: $1" >&2; return 1; }
  action() { echo "action: $1"; }
  prompt() {
    local question="$1" default="${2:-n}" answer=""
    if [ "$default" = "y" ]; then
      printf "%s [Y/n]: " "$question" >&2
    else
      printf "%s [y/N]: " "$question" >&2
    fi
    IFS= read -r answer
    answer="${answer:-$default}"
    case "$answer" in
      [Yy]*) return 0 ;;
      *) return 1 ;;
    esac
  }
  input() {
    local message="$1" default="${2:-}" value=""
    if [ -n "$default" ]; then
      printf "%s [%s]: " "$message" "$default" >&2
    else
      printf "%s: " "$message" >&2
    fi
    IFS= read -r value
    printf '%s\n' "${value:-$default}"
  }
}
