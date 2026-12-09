#!/usr/bin/env bash
# ==============================================================================
# PUROJAS design token guard (docs/PUROJAS_DESIGN_SYSTEM.md, section 9, phase 0)
#
# Every stylesheet in the console must take its colours from the design tokens
# (frontend/urban-console/src/styles/tokens.scss). This fails when a stylesheet
# uses a raw colour: a hex value (#0e3a52) or rgb()/rgba()/hsl()/hsla().
#
# There are no exceptions: the redesign is complete, so every stylesheet is checked.
#
# Usage: ./scripts/check_design_tokens.sh        (exit 1 on any raw colour)
# ==============================================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP="frontend/urban-console"
TOKENS="$APP/src/styles/tokens.scss"
cd "$REPO_ROOT"

checked=0
failed=0
while IFS= read -r file; do
  [ "$file" = "$TOKENS" ] && continue
  checked=$((checked + 1))
  # comment lines (// or /* or *) are ignored; anything else with a raw colour in a value fails
  hits=$(grep -nE '(:[^;{]*#[0-9a-fA-F]{3,8}\b|\b(rgba?|hsla?)\()' "$file" | grep -vE '^[0-9]+:[[:space:]]*(//|/\*|\*)' || true)
  if [ -n "$hits" ]; then
    failed=$((failed + 1))
    echo "[error] raw colour in $file (use a --pj- token from $TOKENS):"
    echo "$hits" | sed 's/^/    line /'
  fi
done < <(find "$APP/src" -type f \( -name '*.scss' -o -name '*.css' \) | sed "s|^\./||" | sort)

echo "Design tokens: $checked stylesheet(s) checked, $failed with raw colours."
if [ "$failed" -gt 0 ]; then
  exit 1
fi
