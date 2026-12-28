#!/bin/zsh
# Double-click launcher for Seestar Flow on a Mac.
# 1. Pick your main stack, or several nights of the same target and exposure (Command-click to pick more than one).
# 2. Optionally pick a short-exposure stack for a bright core (for example 10 s for M42), or press Skip.
# 3. Say what you shot.
# 4. Pick normal or strong noise cleanup. It runs Siril, then opens the results folder.

cd "$(dirname "$0")"

MAIN_LIST=$(osascript \
  -e 'set fs to choose file with prompt "Pick your stacked Seestar FITS. For several nights of the same target, Command-click each night." with multiple selections allowed' \
  -e 'set out to ""' \
  -e 'repeat with f in fs' \
  -e 'set out to out & POSIX path of f & linefeed' \
  -e 'end repeat' \
  -e 'return out') || exit 0
FILES=("${(@f)MAIN_LIST}")
FILES=(${FILES:#})                       # drop empty lines
[ ${#FILES[@]} -ge 1 ] || exit 0

CORE=""
ASK=$(osascript -e 'button returned of (display dialog "Do you also have a short-exposure stack of the same target for the bright core (for example 10 s subs of M42)?" buttons {"Skip", "Pick core stack"} default button "Skip" with title "Seestar Flow")') || exit 0
if [ "$ASK" = "Pick core stack" ]; then
  CORE=$(osascript -e 'POSIX path of (choose file with prompt "Pick the short-exposure stack (for the bright core)")') || exit 0
fi

CHOICE=$(osascript -e 'button returned of (display dialog "What did you shoot?" buttons {"Galaxy / no LP filter", "Nebula / LP filter", "Decide from the file"} default button "Decide from the file" with title "Seestar Flow")') || exit 0
case "$CHOICE" in
  "Nebula / LP filter") PRESET=nebula ;;
  "Galaxy / no LP filter") PRESET=galaxy ;;
  *) PRESET=auto ;;
esac

NOISE=$(osascript -e 'button returned of (display dialog "Noise cleanup: Normal for most nights. Strong for short, moonlit or Alt-Az stacks that look grainy or show diagonal streaks." buttons {"Strong", "Normal"} default button "Normal" with title "Seestar Flow")') || exit 0
DENOISE=normal
[ "$NOISE" = "Strong" ] && DENOISE=strong

# Use the Mac's own python3. macOS blocks Siril's bundled Python from running outside Siril.
if [ -x /opt/homebrew/bin/python3 ]; then
  PY=/opt/homebrew/bin/python3
elif [ -x /usr/local/bin/python3 ]; then
  PY=/usr/local/bin/python3
else
  PY=/usr/bin/python3
fi
if ! "$PY" -c "import sys" >/dev/null 2>&1; then
  echo "Python 3 isn't ready on this Mac yet."
  echo "If a window offered to install the command line developer tools, click Install, wait for it to finish, then run Seestar Flow again."
  read -s -k 1 "?Press any key to close this window."
  exit 1
fi

FIRST="${FILES[1]}"
STEM="${FIRST:t:r}"
if [ ${#FILES[@]} -gt 1 ]; then
  OUTDIR="${FIRST:h}/${STEM}_${#FILES[@]}nights_siril_flow"
else
  OUTDIR="${FIRST:h}/${STEM}_siril_flow"
fi
EXTRA=()
[ -n "$CORE" ] && EXTRA=(--core "$CORE")

echo "Processing ${#FILES[@]} file(s) ($PRESET, $DENOISE noise cleanup)..."
for f in "${FILES[@]}"; do echo "  $f"; done
[ -n "$CORE" ] && echo "  core stack: $CORE"
"$PY" seestar_flow.py "${FILES[@]}" --preset "$PRESET" --denoise "$DENOISE" --outdir "$OUTDIR" "${EXTRA[@]}"
STATUS=$?

if [ $STATUS -eq 0 ] && [ -d "$OUTDIR" ]; then
  open "$OUTDIR"
  osascript -e 'display notification "Your JPG and TIFF are ready." with title "Seestar Flow"'
else
  echo ""
  echo "Something stopped the run. The message above says why."
fi
echo ""
read -s -k 1 "?Press any key to close this window."
