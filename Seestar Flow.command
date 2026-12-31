#!/bin/zsh
# Double-click launcher for Seestar Flow on a Mac.
# 1. Pick every stacked FITS of one target in one go (Command-click): any nights, any sub exposure,
#    LP on or off, EQ or Alt-Az. The flow sorts them by filter and lines them all up itself.
# 2. Only for a burned-out bright core (like M42): optionally pick one extra short-exposure stack, or press No.
# 3. Say what you shot. With LP and LP-off stacks together, pick LP picture with true star colors, or an average.
# 4. Pick normal or strong noise cleanup. It runs Siril, then opens the results folder.

cd "$(dirname "$0")"

MAIN_LIST=$(osascript \
  -e 'set fs to choose file with prompt "Pick ALL your stacked Seestar FITS of this target. Command-click to pick several: every night, any exposure (10 s, 20 s, 30 s), LP on or off, EQ or Alt-Az. The flow sorts them itself." with multiple selections allowed' \
  -e 'set out to ""' \
  -e 'repeat with f in fs' \
  -e 'set out to out & POSIX path of f & linefeed' \
  -e 'end repeat' \
  -e 'return out') || exit 0
FILES=("${(@f)MAIN_LIST}")
FILES=(${FILES:#})                       # drop empty lines
[ ${#FILES[@]} -ge 1 ] || exit 0

CORE=""
ASK=$(osascript -e 'button returned of (display dialog "Only for a burned-out bright core, like the center of M42. Do you have one extra short-exposure stack to repair just that core?

This is not for adding nights or exposures. Those all go in the first pick." buttons {"No", "Pick core stack"} default button "No" with title "Seestar Flow")') || exit 0
if [ "$ASK" = "Pick core stack" ]; then
  CORE=$(osascript -e 'POSIX path of (choose file with prompt "Pick the one short-exposure stack used only for the bright core")') || exit 0
fi

CHOICE=$(osascript -e 'button returned of (display dialog "What did you shoot?" buttons {"Galaxy / no LP filter", "Nebula / LP filter", "Decide from the file"} default button "Decide from the file" with title "Seestar Flow")') || exit 0
case "$CHOICE" in
  "Nebula / LP filter") PRESET=nebula ;;
  "Galaxy / no LP filter") PRESET=galaxy ;;
  *) PRESET=auto ;;
esac

# LP and LP-off stacks together: LP picture with LP-off star colors, or an average like older versions
NLP=0
for f in "${FILES[@]}"; do [[ "${f:t:u}" == *_LP_* ]] && NLP=$((NLP + 1)); done
MIXED=0
[ $NLP -gt 0 ] && [ $NLP -lt ${#FILES[@]} ] && MIXED=1
BLEND=auto
if [ $MIXED -eq 1 ]; then
  HOW=$(osascript -e 'button returned of (display dialog "You picked LP and LP-off stacks together.

LP picture, true star colors: the picture comes from your LP stacks, processed just like an LP-only run, and the stars get their natural colors from the LP-off stacks.
Average: all stacks averaged into one, like older versions of Seestar Flow." buttons {"Average", "LP picture, true star colors"} default button "LP picture, true star colors" with title "Seestar Flow")') || exit 0
  [ "$HOW" = "Average" ] && BLEND=off
fi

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

# LP and LP-off stacks together get their own results folder name
FIRST="${FILES[1]}"
STEM="${FIRST:t:r}"
if [ $MIXED -eq 1 ] && [ "$BLEND" = "auto" ]; then
  OUTDIR="${FIRST:h}/${STEM}_lp_star_color_siril_flow"
elif [ ${#FILES[@]} -gt 1 ]; then
  OUTDIR="${FIRST:h}/${STEM}_${#FILES[@]}nights_siril_flow"
else
  OUTDIR="${FIRST:h}/${STEM}_siril_flow"
fi
EXTRA=()
[ -n "$CORE" ] && EXTRA=(--core "$CORE")

echo "Processing ${#FILES[@]} file(s) ($PRESET, $DENOISE noise cleanup, LP blend: $BLEND)..."
for f in "${FILES[@]}"; do echo "  $f"; done
[ -n "$CORE" ] && echo "  core stack: $CORE"
"$PY" seestar_flow.py "${FILES[@]}" --preset "$PRESET" --denoise "$DENOISE" --blend "$BLEND" --outdir "$OUTDIR" "${EXTRA[@]}"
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
