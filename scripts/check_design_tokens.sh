#!/usr/bin/env bash
# ==============================================================================
# PUROJAS design token guard (docs/PUROJAS_DESIGN_SYSTEM.md, section 9, phase 0)
#
# Every stylesheet in the console must take its colours from the design tokens
# (frontend/urban-console/src/styles/tokens.scss). This fails when a stylesheet
# uses a raw colour: a hex value (#0e3a52) or rgb()/rgba()/hsl()/hsla().
#
# Stylesheets written before the redesign are listed in
# frontend/urban-console/design-tokens-legacy.txt and are skipped until they are
# rebuilt; remove a file from that list when its screen moves to the new design.
# The list must be empty by the end of the redesign (phase 8).
#
# Usage: ./scripts/check_design_tokens.sh        (exit 1 on any raw colour)
# ==============================================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP="frontend/urban-console"
TOKENS="$APP/src/styles/tokens.scss"
LEGACY="$APP/design-tokens-legacy.txt"
cd "$REPO_ROOT"

declare -A legacy=()
if [ -f "$LEGACY" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    [[ -z "$line" || "$line" == \#* ]] && continue
    legacy["$line"]=1
  done < "$LEGACY"
fi

checked=0
failed=0
stale=0
for path in "${!legacy[@]}"; do
  [ -f "$path" ] || { echo "[note] legacy list names a file that no longer exists: $path"; stale=$((stale + 1)); }
done

while IFS= read -r file; do
  [ "$file" = "$TOKENS" ] && continue
  [ -n "${legacy[$file]+x}" ] && continue
  checked=$((checked + 1))
  # comment lines (// or /* or *) are ignored; anything else with a raw colour in a value fails
  hits=$(grep -nE '(:[^;{]*#[0-9a-fA-F]{3,8}\b|\b(rgba?|hsla?)\()' "$file" | grep -vE '^[0-9]+:[[:space:]]*(//|/\*|\*)' || true)
  if [ -n "$hits" ]; then
    failed=$((failed + 1))
    echo "[error] raw colour in $file (use a --pj- token from $TOKENS):"
    echo "$hits" | sed 's/^/    line /'
  fi
done < <(find "$APP/src" -type f \( -name '*.scss' -o -name '*.css' \) | sed "s|^\./||" | sort)

echo "Design tokens: $checked stylesheet(s) checked, ${#legacy[@]} on the legacy list, $failed with raw colours."
if [ "$failed" -gt 0 ]; then
  exit 1
fi
