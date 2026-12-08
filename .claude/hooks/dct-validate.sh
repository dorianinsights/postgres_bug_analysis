#!/bin/bash
# PostToolUse hook for Edit|Write: validate dbt-charts (dct) boards under
# charts/ with `dct validate` from the project venv. Blocking (exit 2)
# -- surfaces YAML-schema / cross-reference errors back to Claude on stderr so
# the edit must be fixed before continuing; stays silent when the board is clean
# or the file isn't a board. Scoped to charts/ (and any
# subfolders) so it never fires on the dbt project's model schema .yml files.
# It reads transform.duckdb read-only when the file is there and unlocked, and
# validates without it otherwise. The matching commit-time gate is the
# dct-validate hook in .pre-commit-config.yaml.
#
# Mirrors sqlfluff-lint.sh next to it. dct resolves its project by walking up
# from the cwd, so this runs from the repo root (where dbt_charts.yml sits beside
# dbt_project.yml); the venv is one level up at ../venv.

set -u

# cd to the repo root (the dct + dbt project root), resolved from this script's own
# path, so dbt_charts.yml resolves regardless of the invoking cwd.
cd "$(dirname "${BASH_SOURCE[0]}")/../.." || exit 0

f=$(jq -r '.tool_input.file_path // empty')

# Only charts/ boards and templates/ custom-chart templates. In bash `case`,
# * spans '/', so these also match any subfolder. Handles both absolute and
# repo-relative paths. A template is not a board, so dct checks it through
# the boards that use it: a template edit validates the whole charts/ tree.
case "$f" in
  */charts/*.yml | */charts/*.yaml | charts/*.yml | charts/*.yaml) target="$f" ;;
  */templates/*.svg.j2 | templates/*.svg.j2) target=charts ;;
  *) exit 0 ;;
esac

# Skip files that no longer exist (e.g. edited then removed in the same turn).
[ -f "$f" ] || exit 0

# --warehouse also runs every query past transform.duckdb (read-only): the
# static column check cannot attribute a column to its table when a query
# joins several models and leaves the column unqualified
# (WARN-DBT-QUERY-COLUMNS-INDETERMINATE), so only the warehouse checks those
# queries' columns. A missing or write-locked warehouse only warns
# (WARN-WAREHOUSE-CHECK-UNAVAILABLE), never fails.
output=$(env -u FORCE_COLOR -u CLICOLOR_FORCE NO_COLOR=1 ./venv/bin/dct validate --warehouse "$target" 2>&1)
status=$?

if [ "$status" -ne 0 ]; then
  echo "dct validate errors in ${f} — fix before continuing:
${output}" >&2
  exit 2
fi
