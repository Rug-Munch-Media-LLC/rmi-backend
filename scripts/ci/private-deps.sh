#!/usr/bin/env bash
# scripts/ci/private-deps.sh — install the vendored private dependency, offline.
#
# HISTORY (why this is not a git fetch any more): `rugmunch-scanner` lives in a
# private Forgejo repo. Installing it as `git+https://git.rugmunch.io/...` from a
# runner failed for three independent reasons, each measured on 2026-12-05:
#
#   1. the rewrite built `https://oauth2:TOKEN@//git.rugmunch.io` (empty
#      authority) -> "URL rejected: No host part in the URL";
#   2. once the URL was correct, the public host answered
#      `403 User permission denied` from Cloudflare even with a valid token;
#   3. `pull_request_sync` runs do not reliably receive repo secrets.
#
# The wheel in `vendor/` is built from the pinned sha (see vendor/README.md), so
# the build path needs no network, no token and no host. This step installs it
# into the job venv and refuses to continue if the version disagrees with the
# pyproject pin — a silent mismatch is how a stale scanner ships unnoticed.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VENV_PY="${VENV_PY:-$ROOT/.venv/bin/python}"
SUMMARY="${GITHUB_STEP_SUMMARY:-/dev/null}"

PIN="$(sed -n 's/.*"rugmunch-scanner==\([0-9][^"]*\)".*/\1/p' "$ROOT/pyproject.toml" | head -1)"
shopt -s nullglob
wheels=("$ROOT"/vendor/rugmunch_scanner-"$PIN"-*.whl)
shopt -u nullglob
if ((${#wheels[@]} > 1)); then
  echo "::error::more than one vendored wheel for rugmunch-scanner==$PIN under vendor/ — a second copy is drift"
  exit 1
fi
WHEEL="${wheels[0]:-}"

{
  echo "## private-deps probe"
  echo "- pyproject pin: ${PIN:-<none found>}"
  echo "- wheel: ${WHEEL:-<none found>}"
} >>"$SUMMARY" 2>&1

if [[ -z "$PIN" || -z "$WHEEL" ]]; then
  echo "::error::vendored wheel for rugmunch-scanner==${PIN:-?} is missing under vendor/ — see vendor/README.md"
  exit 1
fi

if [[ ! -x "$VENV_PY" ]]; then
  echo "::error::no venv python at $VENV_PY — this step must run after 'Setup Python'"
  exit 1
fi

uv pip install --python "$VENV_PY" "$WHEEL" >>"$SUMMARY" 2>&1
"$VENV_PY" -c 'from rugmunch_scanner.detectors.honeypot import HoneypotDetector' || {
  echo "::error::vendored wheel installed but the honeypot package is not importable"
  exit 1
}
echo "vendored rugmunch-scanner==${PIN} installed from $(basename "$WHEEL")" | tee -a "$SUMMARY"
