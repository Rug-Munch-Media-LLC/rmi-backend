#!/usr/bin/env bash
# scripts/ci/private-deps.sh — make the private pinned dependency resolvable in CI.
#
# pyproject.toml pins:
#   rugmunch-scanner @ git+https://git.rugmunch.io/RugMunchMedia/rugmunch-scanner.git@<sha>
# The CI runner holds no long-lived credential for that host, so a job that
# installs the dependency dies with "could not read Username for
# 'https://git.rugmunch.io'". The fix is a url.<authed>.insteadOf rewrite: pip
# and uv fetch the pinned sha over https using a token, and the repo path and
# pinned commit pass through untouched.
#
# THE BUG THIS FILE FIXED (measured 2026-12-05, three red runs): the rewrite
# used ${HOST/https:/https://oauth2:${TOKEN}@}, which turns
# "https://git.rugmunch.io" into "https://oauth2:TOKEN@//git.rugmunch.io" — a
# double slash with an EMPTY host. git then failed with
# "URL rejected: No host part in the URL" on every run, secret or not, and the
# step reported a credential problem it never had. Replacing the full
# "https://" prefix is what produces a URL with a host.
#
# Secret precedence: a dedicated cross-repo read token wins; the repo-scoped
# job token is the fallback. Never echo either.
set -euo pipefail

HOST="${CI_GIT_HOST:-https://git.rugmunch.io}"
DEP_REPO="RugMunchMedia/rugmunch-scanner.git"
TOKEN="${CI_GIT_TOKEN_SECRET:-${CI_GIT_TOKEN:-}}"

if [[ -z "$TOKEN" ]]; then
	echo "::error::no git token in this job — set repo secret CI_GIT_TOKEN (cross-repo read) for the pinned dependency"
	exit 1
fi

# Replace the SCHEME INCLUDING SLASHES, so the authority keeps its host.
AUTHED="${HOST/https:\/\//https://oauth2:${TOKEN}@}"

# GitHub-Actions-style containers export HOME=/github/home, which may not exist
# or may be read-only; a `git config --global` there fails and kills the step
# before any diagnostic can be written. Use an explicit writable global config
# that git AND the resolver (pip/uv shelling out to git) both inherit.
export GIT_CONFIG_GLOBAL="${GIT_CONFIG_GLOBAL:-${PWD}/.gitconfig-ci}"
: >"$GIT_CONFIG_GLOBAL" 2>/dev/null || export GIT_CONFIG_GLOBAL="${TMPDIR:-/tmp}/.gitconfig-ci"
git config --file "$GIT_CONFIG_GLOBAL" "url.${AUTHED}/.insteadOf" "${HOST}/"
echo "insteadOf rewrite installed for ${HOST}/ (global config ${GIT_CONFIG_GLOBAL}; token from the job)"

# Diagnostics land in the job summary: Forgejo 17 returns 404 for the log API and
# stores no step output rows, so the only readable channel from CI is
# $GITHUB_STEP_SUMMARY (action_task_step_summary in the DB).
SUMMARY="${GITHUB_STEP_SUMMARY:-/dev/null}"
{
	echo "## private-deps probe"
	echo "- token_len=${#TOKEN}"
	echo "- host=${HOST}"
	echo "- dns=$(getent hosts "${HOST#https://}" | head -1 || echo 'no A record')"
} >>"$SUMMARY" 2>&1

if ! OUT=$(git ls-remote "${HOST}/${DEP_REPO}" HEAD 2>&1); then
	echo "- git ls-remote FAILED: ${OUT}" >>"$SUMMARY" 2>&1 || true
	echo "::error::the job token cannot read ${HOST}/${DEP_REPO} — grant the token read access to that repository"
	exit 1
fi
echo "- git ls-remote OK: ${OUT}" >>"$SUMMARY" 2>&1 || true
echo "job token can read ${DEP_REPO}; pinned sha will resolve without a prompt"
