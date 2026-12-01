#!/usr/bin/env bash
# Run aiuse from this source tree (the newest, unreleased code) instead of the
# installed pipx/Homebrew copy. Use it to try changes before `just release`.
#
#   ./aiuse-test.sh [aiuse args...]     e.g. ./aiuse-test.sh --available
#
# Works from any directory; arguments pass straight through to `aiuse`.
set -euo pipefail

# cli.main() execs into the Homebrew formula when that install has the caam
# collector, which would test the released binary instead of this tree.
export AIUSE_SKIP_HOMEBREW_FORMULA=1

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# The Homebrew formula ships browser-cookie3; without the chrome-refresh extra
# the Google Developer collector cannot read Chrome sessions and this run would
# differ from the release (2026-11-30: no credit expiry countdown).
exec uv run --project "$ROOT" --extra chrome-refresh aiuse "$@"
