# vendor/ — pinned dependencies shipped as wheels

Why a wheel is committed here instead of a git dependency: `rugmunch-scanner`
lives in a **private** Forgejo repo. CI installed it from
`git+https://<forgejo-host>/...`, and that path cannot work from a runner:

- the public host resolves through an edge proxy, and the runner gets
  `403 User permission denied` even with a valid token (measured 2026-12-05,
  job summary `private-deps probe`);
- `pull_request_sync` runs receive repo secrets inconsistently, so a token-based
  fix is not reliable;
- the original insteadOf rewrite was itself broken
  (`https://oauth2:t@//host` — empty authority, "No host part in the URL").

A committed wheel removes the network, the credential and the host from the
build path entirely. `pip`/`uv` verify the file hash, and the pin is exact.

## What is vendored

| file | version | source sha |
|---|---|---|
| `rugmunch_scanner-0.2.0-py3-none-any.whl` | 0.2.0 | `62e2b109a909b8721f97e1e33f44d532c2c28f1a` (`the scanner repo`) |

The wheel contains `rugmunch_scanner/detectors/honeypot/` — the package layout
`app/domains/scanners/honeypot_detector.py` imports. Verified with
`unzip -l vendor/rugmunch_scanner-0.2.0-py3-none-any.whl | grep detectors/honeypot`
(9 entries).

## Rebuild / bump procedure

```bash
# 1. check out the pin in the scanner repo (never a working tree)
git -C <scanner-checkout> worktree add /tmp/scanner-pin <sha>

# 2. build the wheel exactly as CI consumes it
cd /tmp/scanner-pin && uv build --wheel --out-dir /tmp/wheels

# 3. replace the committed artefact and record the sha above
cp /tmp/wheels/rugmunch_scanner-<version>-py3-none-any.whl vendor/

# 4. bump the version in pyproject if it changed, then prove the install
uv venv /tmp/vtest && uv pip install --python /tmp/vtest/bin/python vendor/*.whl
/tmp/vtest/bin/python -c "from rugmunch_scanner.detectors.honeypot import HoneypotDetector; print('ok')"

# 5. commit: fix(deps): bump vendored rugmunch-scanner to <short-sha>
```

## Invariants

- Exactly ONE wheel per package in this directory; a second copy is drift.
- The version here MUST equal the `rugmunch-scanner==` pin in `pyproject.toml`;
  `scripts/ci/private-deps.sh` fails the job when they disagree.
- Do not add wheels for packages that resolve from PyPI: this directory exists
  for private, unreachable sources only.
