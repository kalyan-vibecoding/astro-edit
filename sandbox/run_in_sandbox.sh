#!/bin/bash
# Run Seestar Flow headless in a Claude cloud sandbox (Ubuntu 24.04 container with sudo).
#
#   bash /mnt/project-files/astro/siril-flow/sandbox/run_in_sandbox.sh /path/to/Stacked_X.fit [more nights...] [flow options...]
#   e.g. run_in_sandbox.sh night1.fit night2.fit --core short10s.fit --preset nebula
#
# First run builds a small Ubuntu chroot with Siril 1.4 (Ubuntu 24.04's own siril is 1.2, too old),
# about 5 minutes. Later runs reuse it while the container lives.
# Outputs land in /mnt/project-files/astro/siril-flow/outputs/<input name>/.
#
# Known limits in the sandbox (checked 2026-12-20):
#  - Plate solving and SPCC need online star catalogues (VizieR, Gaia, zenodo). The sandbox network
#    blocks them, so the flow falls back to background-neutral color. Tell the user the color is not
#    photometrically calibrated, or ask them to run it on their Mac for SPCC.
#  - GraXpert installs from PyPI but cannot download its AI models here, so Siril's own background
#    removal and denoise are used (the flow does this automatically with --graxpert off).
#  - StarNet is not available here.
set -euo pipefail

[ $# -ge 1 ] || { echo "usage: run_in_sandbox.sh FILE.fit [FILE2.fit ...] [--core SHORT.fit] [flow options]"; exit 1; }
INS=()
while [ $# -gt 0 ] && [ "${1#--}" = "$1" ]; do INS+=("$(readlink -f "$1")"); shift; done
OPTS=(); CORE=""
while [ $# -gt 0 ]; do
  if [ "$1" = "--core" ]; then CORE="$(readlink -f "$2")"; shift 2; else OPTS+=("$1"); shift; fi
done
IN="${INS[0]}"
FLOW_DIR="${FLOW_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
ROOT=/srv/siril-chroot
SUITE="${SIRIL_SUITE:-stonking}"     # an Ubuntu release whose 'siril' package is 1.4.x; check with:
# curl -s http://archive.ubuntu.com/ubuntu/dists/$SUITE/universe/binary-amd64/Packages.xz | xz -d | grep -A2 '^Package: siril$'

if [ ! -x "$ROOT/usr/bin/siril-cli" ]; then
  echo "Building Siril chroot ($SUITE)..."
  sudo apt-get install -y -qq debootstrap git >/dev/null
  [ -e "/usr/share/debootstrap/scripts/$SUITE" ] || sudo ln -s gutsy "/usr/share/debootstrap/scripts/$SUITE"
  sudo debootstrap --variant=minbase --components=main,universe "$SUITE" "$ROOT" http://archive.ubuntu.com/ubuntu/ >/tmp/debootstrap.log
  echo "deb http://archive.ubuntu.com/ubuntu $SUITE main universe" | sudo tee "$ROOT/etc/apt/sources.list" >/dev/null
  sudo chroot "$ROOT" bash -c 'apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends siril python3 ca-certificates >/tmp/inst.log'
  # SPCC sensor and filter definitions (Seestar S50 Pro, Seestar LP filter) come from this repository
  tmp=$(mktemp -d); git clone -q --depth 1 https://gitlab.com/free-astro/siril-spcc-database.git "$tmp/db"
  sudo mkdir -p "$ROOT/root/.local/share"; sudo cp -r "$tmp/db" "$ROOT/root/.local/share/siril-spcc-database"
fi
sudo chroot "$ROOT" siril-cli --version

# fresh bind mounts for the flow code and a job folder
JOB="$(basename "${IN%.*}")"
OUT="$FLOW_DIR/outputs/$JOB"
mkdir -p "$OUT"
for d in proc dev flow job; do sudo mkdir -p "$ROOT/$d"; done
mountpoint -q "$ROOT/proc" || sudo mount --bind /proc "$ROOT/proc"
mountpoint -q "$ROOT/dev"  || sudo mount --bind /dev "$ROOT/dev"
mountpoint -q "$ROOT/flow" && { sudo umount "$ROOT/flow" || sudo umount -l "$ROOT/flow"; }; sudo mount --bind "$FLOW_DIR" "$ROOT/flow"
mountpoint -q "$ROOT/job"  && { sudo umount "$ROOT/job" || sudo umount -l "$ROOT/job"; };  sudo mount --bind "$OUT" "$ROOT/job"

JOBIN=()
for f in "${INS[@]}"; do cp "$f" "$OUT/$(basename "$f")"; JOBIN+=("/job/$(basename "$f")"); done
if [ -n "$CORE" ]; then cp "$CORE" "$OUT/core_$(basename "$CORE")"; OPTS+=(--core "/job/core_$(basename "$CORE")"); fi
sudo chroot "$ROOT" /usr/bin/env HOME=/root python3 -I /flow/seestar_flow.py "${JOBIN[@]}" \
  --outdir /job --graxpert off --starnet off "${OPTS[@]}"
for f in "${INS[@]}"; do rm -f "$OUT/$(basename "$f")"; done
[ -n "$CORE" ] && rm -f "$OUT/core_$(basename "$CORE")"
sudo chown -R "$(id -u):$(id -g)" "$OUT"
echo "Outputs: $OUT"; ls -la "$OUT"
