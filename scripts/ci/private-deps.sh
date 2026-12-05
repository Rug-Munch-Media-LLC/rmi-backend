#!/usr/bin/env bash
# scripts/ci/private-deps.sh — prove the pinned private dependency is fetchable.
#
# pyproject.toml pins rugmunch-scanner at a commit sha. The dependency lives in a
# PRIVATE repo, so an anonymous clone of the Forgejo origin cannot read it and
# Forgejo does not deliver repo secrets to `pull_request_sync` runs (measured
# 2026-12-05: the secret was set and still arrived empty, so CI / build-and-test
# died in this exact step on every PR).
#
# The pin therefore points at the GitHub mirror, which is readable anonymously
# at the same sha. This script only proves that reachability up front, so a
# mirror outage fails here with a minute-long explanation instead of surfacing
# as an opaque resolver prompt inside `uv pip install`.
#
# The job token env vars the workflow still passes are intentionally unused:
# with a public-mirror pin there is no credential to leak into a build log.
set -euo pipefail

DEP="https://github.com/Rug-Munch-Media-LLC/rugmunch-scanner.git"
PIN="70be4090e47eebe8ab5ad999a5959e532ffd96c6"

if ! git ls-remote "$DEP" HEAD >/dev/null 2>&1; then
	echo "::error::$DEP is not readable anonymously — the CI pin cannot resolve" >&2
	exit 1
fi

if ! git init -q /tmp/pin-probe && git -C /tmp/pin-probe fetch -q --depth 1 "$DEP" "$PIN" 2>/dev/null; then
	echo "::error::pinned sha $PIN is not present on $DEP — mirror is behind the pin" >&2
	exit 1
fi
rm -rf /tmp/pin-probe
echo "pinned rugmunch-scanner@${PIN:0:8} resolves anonymously from the GitHub mirror"
