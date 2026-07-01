#!/usr/bin/env bash
# Sourced by the dispatcher (config already in env). Fail-fast validators.

pf_ok() {
  if command -v success >/dev/null 2>&1; then
    success "$1"
  else
    echo "  ok  $1"
  fi
}

pf_fail() {
  if command -v error >/dev/null 2>&1; then
    error "$1" || true
    [ -n "${2:-}" ] && hint "fix: $2"
  else
    echo "  !!  $1" >&2
    [ -n "${2:-}" ] && echo "      fix: $2" >&2
  fi
  exit 1
}

# skew_ok <before> <vps> <after> <max> : VPS time must fall within the PC
# measurement window widened by max on both sides (absorbs SSH round-trip).
skew_ok() { [ "$2" -ge "$(( $1 - $4 ))" ] && [ "$2" -le "$(( $3 + $4 ))" ]; }

_check_skew() {
  local max="${CLOCK_SKEW_MAX_S:-2}" before after vps
  before="$(date +%s)"
  vps="$(ssh -o BatchMode=yes -o ConnectTimeout=5 "$SSH_TARGET" 'date +%s' 2>/dev/null)" \
    || pf_fail "clock skew" "cannot read VPS time over SSH"
  after="$(date +%s)"
  if skew_ok "$before" "$vps" "$after" "$max"; then
    pf_ok "clock skew within ${max}s"
  else
    pf_fail "clock skew > ${max}s (PC ~${before}, VPS ${vps})" "sync NTP on both hosts"
  fi
}

preflight_main() {
  # shellcheck disable=SC1091
  . "$SCRIPT_DIR/lib/ui.sh"
  loadscope_load_ui

  info "preflight"

  if command -v k6 >/dev/null 2>&1; then
    pf_ok "k6 installed"
  else
    pf_fail "k6 installed" "https://grafana.com/docs/k6/latest/set-up/install-k6/"
  fi

  if [ -n "${SSH_TARGET:-}" ] && [ -n "${SERVICE_CONTAINER:-}" ] && [ -n "${TARGET_URL:-}" ]; then
    pf_ok "config complete"
  else
    pf_fail "config complete" "set SSH_TARGET, SERVICE_CONTAINER, TARGET_URL in the config"
  fi

  if curl -sf -o /dev/null --max-time 5 "$TARGET_URL"; then
    pf_ok "TARGET_URL reachable ($TARGET_URL)"
  else
    pf_fail "TARGET_URL reachable ($TARGET_URL)" "is the service up and the port exposed to the PC?"
  fi

  if ssh -o BatchMode=yes -o ConnectTimeout=5 "$SSH_TARGET" true 2>/dev/null; then
    pf_ok "SSH reachable ($SSH_TARGET)"
  else
    pf_fail "SSH reachable ($SSH_TARGET)" "key-based SSH must work without a password prompt"
  fi

  if ssh -o BatchMode=yes "$SSH_TARGET" 'command -v docker >/dev/null' 2>/dev/null; then
    pf_ok "docker on VPS"
  else
    pf_fail "docker on VPS" "install/start Docker on the VPS"
  fi

  if ssh -o BatchMode=yes "$SSH_TARGET" "docker inspect -f '{{.State.Running}}' '$SERVICE_CONTAINER'" 2>/dev/null | grep -q true; then
    pf_ok "container '$SERVICE_CONTAINER' running"
  else
    pf_fail "container '$SERVICE_CONTAINER' running" "start it, or fix SERVICE_CONTAINER"
  fi

  _check_skew
  success "preflight: all checks passed"
}
