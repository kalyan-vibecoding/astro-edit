#!/usr/bin/env python3
"""
Seestar Flow: one-command Siril processing for a stacked Seestar FITS.

    python3 seestar_flow.py Stacked_M42.fit                 # preset picked from the FITS FILTER keyword
    python3 seestar_flow.py Stacked_M42.fit --preset nebula # emission nebula shot with the LP filter
    python3 seestar_flow.py Stacked_M33.fit --preset galaxy # galaxy, cluster or anything without the LP filter
    python3 seestar_flow.py night1.fit night2.fit night3.fit  # several nights of one target, combined first
    python3 seestar_flow.py Stacked_M42_20s.fit --core Stacked_M42_10s.fit  # short stack fills the clipped core
    python3 seestar_flow.py lp_night1.fit lp_night2.fit ircut_night1.fit    # LP and LP-off nights: color blend

Needs Siril 1.4.0 or newer (tested with 1.4.2). Uses only the Python standard library,
so the Mac's own python3 is enough (macOS blocks Siril's bundled one).

Steps, in order:
  0. Only when asked: line several nightly stacks up on one night's stars (any rotation, so EQ and Alt-Az
     nights mix) and crop them to the area they all cover, sort them by filter, combine each filter's nights
     (weighted by total exposure time, any sub exposure), then blend a short-exposure stack into the clipped
     core (HDR style, on linear data).
     With LP and LP-off (IR-cut) stacks together, steps 1 to 3 run for each filter, then the LP image keeps
     everything but its star colors, which come from the LP-off image (--blend gas: experimental gas blend).
  1. Copy the file, convert to 32-bit, trim the ragged stacking edges.
  2. Background (light pollution gradient) removal: GraXpert AI if installed, else Siril subsky.
  3. Plate solve + SPCC (photometric color calibration against Gaia star spectra).
  4. Optional green removal, optional deconvolution, noise reduction (GraXpert or Siril; --denoise strong
     for short, moonlit or Alt-Az stacks).
  5. Optional StarNet star removal so the nebula and the stars are stretched separately, with the stars
     added back smaller and softer.
  6. Stretch with GHS, set a neutral dark-gray background, gentle saturation.
  7. Exports: 4:5 1080x1350 sRGB JPG for social, full-size 16-bit TIFF with lifted shadows for print,
     plus the calibrated linear FITS and the final FITS for SyQon or Lightroom work.

Every value you might want to change is in PRESETS below.
"""

import argparse
import datetime
import glob
import math
import os
import re
import shutil
import struct
import subprocess
import sys
from array import array

# ---------------------------------------------------------------------------------------------
# PRESETS: the values to tweak. Each comment says what the number does.
# ---------------------------------------------------------------------------------------------
PRESETS = {
    "nebula": {
        "label": "Emission nebula, LP (dual-band) filter",
        "spcc_filter": "ZWO Seestar LP",       # SPCC filter curve for the Seestar LP filter
        "subsky_degree": 1,                    # 1 = straight-line gradient only, safest when the nebula fills the frame
        "subsky_samples": 20,                  # background samples per row
        "subsky_tolerance": 1.0,               # lower = more aggressive at ignoring bright areas
        "graxpert_smoothing": 0.2,             # GraXpert background smoothing 0..1
        "rmgreen": False,                      # green removal off: OIII teal is real signal with the LP filter
        "denoise_mod": 0.75,                   # Siril denoise strength 0..1 (1 = full)
        "graxpert_denoise_strength": 0.4,      # GraXpert denoise strength 0..1
        "linear_bp_sigma": 3.0,                # before stretching, keep the sky this many noise sigmas above black
        "ghs_B": 4.0,                          # GHS focus: higher = stretch concentrated just above the background
        "ghs_HP": 0.85,                        # GHS highlight protection: lower protects bright cores and stars more
        "ghs_hp_percentile": 99.8,             # only with --hp auto: the brightest 0.2 % is stretched gently (experimental;
                                               # on real Horsehead data it made the nebula flat, so it is off by default)
        "stretch_bg_target": 0.10,             # where the GHS stretch should put the background (0..1)
        "final_bg_target": 0.11,               # final background level: neutral dark gray
        "black_point_sigma": 3.0,              # black point = background minus this many noise sigmas
        "saturation": 0.30,                    # +30 % saturation
        "saturation_bg_factor": 1.5,           # only pixels brighter than 1.5 x (median + sigma) get saturated
        "starnet_star_strength": 0.75,         # with StarNet: stars get 75 % of the nebula's stretch
        "star_ghs_HP": 0.35,                   # with StarNet: highlight protection for the stars (lower = smaller cores)
        "star_brightness": 0.85,               # with StarNet: star layer brightness (lower = fainter, less dominant stars)
        "star_soften_px": 0.8,                 # with StarNet: blur radius that softens hard star edges (0 = off)
        "star_glow": 0.25,                     # with StarNet: strength of the soft glow around bright stars (0 = off)
        "star_glow_px": 3.0,                   # with StarNet: how far that glow spreads, in pixels
        "print_bg_target": 0.17,               # print TIFF: background lifted to this level for metal prints
    },
    "galaxy": {
        "label": "Galaxy or broadband target, no LP filter (Seestar IR-cut)",
        "spcc_filter": "UV/IR Block",          # Seestar's built-in IR-cut behaves like a generic UV/IR block
        "subsky_degree": 2,
        "subsky_samples": 25,
        "subsky_tolerance": 1.0,
        "graxpert_smoothing": 0.1,
        "rmgreen": True,
        "denoise_mod": 0.7,
        "graxpert_denoise_strength": 0.35,
        "linear_bp_sigma": 3.0,
        "ghs_B": 6.0,
        "ghs_HP": 0.75,                        # galaxies have bright cores, so protect highlights more
        "ghs_hp_percentile": 99.5,             # only with --hp auto
        "stretch_bg_target": 0.09,
        "final_bg_target": 0.10,
        "black_point_sigma": 3.0,
        "saturation": 0.25,
        "saturation_bg_factor": 1.5,
        "starnet_star_strength": 0.8,
        "star_ghs_HP": 0.4,
        "star_brightness": 0.9,
        "star_soften_px": 0.7,
        "star_glow": 0.2,
        "star_glow_px": 3.0,
        "print_bg_target": 0.16,
    },
}

DEFAULT_SENSOR = "ZWO Seestar S50 Pro"         # SPCC sensor name; "ZWO Seestar S50" or "ZWO Seestar S30" also exist
WHITE_REFERENCE = "Average Spiral Galaxy"      # Siril's recommended SPCC white reference
DEFAULT_FOCAL_MM = 250.0                       # Seestar S50 / S50 Pro focal length
DEFAULT_PIXEL_UM = 2.9                         # Seestar S50 / S50 Pro pixel size
SOCIAL_W, SOCIAL_H = 1080, 1350                # Instagram/Facebook 4:5 portrait
JPG_QUALITY = 92
EDGE_MIN_MARGIN = 0.01                         # always trim at least 1 % from each side
EDGE_MAX_MARGIN = 0.15                         # never trim more than 15 % from one side
# Short-exposure core blend (only used with --core). Fractions of the main stack's clipping level.
CORE_FIT_MAX = 0.35            # brightness match uses pixels below this, well away from clipping
CORE_MASK_LOW = 0.45           # the short stack starts to take over above this level...
CORE_MASK_HIGH = 0.80          # ...and fully replaces the main stack above this level
CORE_FEATHER_SIGMA = 8         # Gaussian blur (pixels) that softens the edge of the blend mask
CORE_FEATHER_GAIN = 2.0        # how far the softened edge reaches outward (higher = wider)
CORE_GHS_HP = 0.6              # after a core blend, GHS highlight protection is lowered to this (keeps the core's detail)
# --denoise strong: for short, moonlit or Alt-Az stacks with grainy or streaky (walking) noise
STRONG_DENOISE = {
    "graxpert_denoise_strength": 0.6,  # GraXpert AI denoise strength (normal is 0.35 to 0.4; higher gets blotchy)
    "denoise_mod": 0.9,                # Siril NL-Bayes strength (used when GraXpert isn't installed)
    "black_point_noise_keep": 0.25,    # black points are set as if a quarter of the original noise were left,
                                       # like after a normal denoise, so the background isn't clipped harder
}
DENOISE_PROTECT = (0.80, 0.95)  # fractions of the image's clipping level: above 0.95 the un-denoised data is kept
                                # (saturated star cores), fading in from 0.80. Never reaches the sky or the nebula.
CHROMA_NR_SIGMA = 2.0           # LP plus LP-off star-color runs only: color-noise cleanup on the starless image,
                                # blur radius of the color only (0 = off)
GHS_D_PROBES = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0, 7.0, 8.0, 9.0, 10.0]

MAC_SIRIL_CLI = [
    "/Applications/Siril.app/Contents/MacOS/siril-cli",
    os.path.expanduser("~/Applications/Siril.app/Contents/MacOS/siril-cli"),
]
MAC_GRAXPERT = [
    "/Applications/GraXpert.app/Contents/MacOS/GraXpert",
    os.path.expanduser("~/Applications/GraXpert.app/Contents/MacOS/GraXpert"),
]


# ---------------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------------
class FlowError(Exception):
    pass


def say(msg):
    print(msg, flush=True)


def find_exe(explicit, candidates, names):
    if explicit:
        if os.path.isfile(explicit) and os.access(explicit, os.X_OK):
            return explicit
        raise FlowError(f"Not found or not executable: {explicit}")
    for c in candidates:
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return None


# ---------------------------------------------------------------------------------------------
# FITS reading (standard library only): header keywords and one plane for edge detection
# ---------------------------------------------------------------------------------------------
def read_fits_header(path):
    hdr = {}
    with open(path, "rb") as f:
        nblocks = 0
        while True:
            block = f.read(2880)
            if len(block) < 2880:
                raise FlowError(f"{path} does not look like a FITS file")
            nblocks += 1
            for i in range(0, 2880, 80):
                card = block[i:i + 80].decode("ascii", errors="replace")
                key = card[:8].strip()
                if key == "END":
                    return hdr, nblocks * 2880
                if card[8:10] != "= ":
                    continue
                raw = card[10:].strip()
                if raw.startswith("'"):
                    m = re.match(r"'((?:[^']|'')*)'", raw)
                    val = m.group(1).replace("''", "'").rstrip() if m else raw
                else:
                    raw = raw.split("/")[0].strip()
                    try:
                        val = int(raw)
                    except ValueError:
                        try:
                            val = float(raw)
                        except ValueError:
                            val = {"T": True, "F": False}.get(raw, raw)
                hdr.setdefault(key, val)


def read_plane(path, hdr, data_offset, plane):
    """Return (width, height, list of values) for one colour plane, in file row order."""
    w, h = int(hdr["NAXIS1"]), int(hdr["NAXIS2"])
    bitpix = int(hdr["BITPIX"])
    fmt = {8: "B", 16: "h", 32: "i", -32: "f", -64: "d"}.get(bitpix)
    if fmt is None:
        raise FlowError(f"Unsupported BITPIX {bitpix}")
    bpp = abs(bitpix) // 8
    with open(path, "rb") as f:
        f.seek(data_offset + plane * w * h * bpp)
        buf = f.read(w * h * bpp)
    arr = array(fmt)
    arr.frombytes(buf)
    if sys.byteorder == "little" and bpp > 1:
        arr.byteswap()
    bzero = float(hdr.get("BZERO", 0) or 0)
    bscale = float(hdr.get("BSCALE", 1) or 1)
    if bzero or bscale != 1:
        arr = [v * bscale + bzero for v in arr]
    return w, h, arr


def detect_edges(path):
    """Find the ragged stacking borders (dead or near-black rows and columns).
    Returns (left, right, top, bottom) pixel counts in FITS row order (bottom = first rows in the file)."""
    hdr, off = read_fits_header(path)
    plane = 1 if int(hdr.get("NAXIS", 2)) == 3 else 0
    w, h, a = read_plane(path, hdr, off, plane)
    sample = sorted(a[::97])
    vmin, med = sample[0], sample[len(sample) // 2]
    thr = vmin + 0.25 * (med - vmin)
    dead = bytes(1 if v <= thr else 0 for v in a)

    x0, x1, y0, y1 = 0, w, 0, h            # y0 = first stored row
    min_x, min_y = int(round(w * EDGE_MIN_MARGIN)), int(round(h * EDGE_MIN_MARGIN))
    max_x, max_y = int(w * EDGE_MAX_MARGIN), int(h * EDGE_MAX_MARGIN)
    limit = 0.02                            # a line is "bad" if over 2 % of it is dead

    def row_bad(r):
        return sum(dead[r * w + x0: r * w + x1]) > limit * (x1 - x0)

    def col_bad(c):
        return sum(dead[y0 * w + c: y1 * w + c: w]) > limit * (y1 - y0)

    changed = True
    while changed:
        changed = False
        if y0 < max_y and row_bad(y0):
            y0 += 1; changed = True
        if h - y1 < max_y and row_bad(y1 - 1):
            y1 -= 1; changed = True
        if x0 < max_x and col_bad(x0):
            x0 += 1; changed = True
        if w - x1 < max_x and col_bad(x1 - 1):
            x1 -= 1; changed = True
    left = max(x0, min_x)
    right = max(w - x1, min_x)
    bottom = max(y0, min_y)
    top = max(h - y1, min_y)
    return w, h, left, right, top, bottom


# ---------------------------------------------------------------------------------------------
# Siril runner
# ---------------------------------------------------------------------------------------------
class Siril:
    def __init__(self, exe, wd, logdir):
        self.exe, self.wd, self.logdir = exe, wd, logdir
        self.n = 0

    def run(self, name, lines, allow_fail=False):
        self.n += 1
        script = os.path.join(self.logdir, f"{self.n:02d}_{name}.ssf")
        with open(script, "w") as f:
            f.write("requires 1.4.0\nsetext fit\n" + "\n".join(lines) + "\n")
        proc = subprocess.run([self.exe, "-d", self.wd, "-s", script],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        log = proc.stdout
        with open(script[:-4] + ".log", "w") as f:
            f.write(log)
        ok = proc.returncode == 0 and "Script execution failed" not in log
        if not ok and not allow_fail:
            tail = "\n".join(l for l in log.splitlines() if l.startswith("log:"))[-1500:]
            raise FlowError(f"Siril step '{name}' failed. Last lines:\n{tail}\n(full log: {script[:-4]}.log)")
        return ok, log


def parse_stats(log):
    """Return list of stat blocks, each {'R': (median, bgnoise, max), ...} in normalised 0..1 units."""
    blocks, cur = [], {}
    for line in log.splitlines():
        m = re.search(r"(Red|Green|Blue|Gray|Grey) layer: .*?Median: ([\d.eE+-]+).*?Max: ([\d.eE+-]+), bgnoise: ([\d.eE+-]+)", line)
        if not m:
            continue
        ch = m.group(1)[0]
        if ch in cur:
            blocks.append(cur); cur = {}
        cur[ch] = (float(m.group(2)), float(m.group(4)), float(m.group(3)))
        if ch in ("B", "G") and ("R" in cur and "G" in cur and "B" in cur):
            blocks.append(cur); cur = {}
    if cur:
        blocks.append(cur)
    out = []
    for b in blocks:
        scale = 65535.0 if max(v[2] for v in b.values()) > 1.5 else 1.0
        out.append({k: (v[0] / scale, v[1] / scale, v[2] / scale) for k, v in b.items()})
    return out


def lum_median(st):
    meds = [v[0] for v in st.values()]
    return sum(meds) / len(meds)


def mtf_mid(x, t):
    """Midtone balance m so that MTF(x; m) = t (Siril/PixInsight MTF)."""
    x = min(max(x, 1e-6), 0.999)
    t = min(max(t, 1e-6), 0.999)
    den = 2 * t * x - t - x
    if abs(den) < 1e-12:
        return 0.5
    return min(max(x * (t - 1) / den, 0.0001), 0.9999)


def luminance_percentile(path, pct, step=7):
    """Brightness (0..1) below which pct percent of the image's pixels lie, using human-weighted luminance."""
    hdr, off = read_fits_header(path)
    nplanes = int(hdr.get("NAXIS3", 1)) if int(hdr.get("NAXIS", 2)) == 3 else 1
    planes = [read_plane(path, hdr, off, k)[2][::step] for k in range(min(nplanes, 3))]
    if len(planes) == 3:
        lum = sorted(0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in zip(*planes))
    else:
        lum = sorted(planes[0])
    if not lum:
        return 1.0
    return lum[min(len(lum) - 1, int(len(lum) * pct / 100.0))]


def fmt(v):
    return f"{v:.6f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


# ---------------------------------------------------------------------------------------------
# GraXpert
# ---------------------------------------------------------------------------------------------
def run_graxpert(exe, infile, outbase, args, logdir, tag):
    cmd = [exe, infile, "-cli", "-output", outbase] + args
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    with open(os.path.join(logdir, f"graxpert_{tag}.log"), "w") as f:
        f.write(" ".join(cmd) + "\n\n" + proc.stdout)
    outs = [p for p in glob.glob(outbase + ".*") if not p.endswith(".log")]
    if proc.returncode != 0 or not outs:
        return None
    return os.path.splitext(os.path.basename(outs[0]))[0]


# ---------------------------------------------------------------------------------------------
# Several nights and short-exposure core blend (run before step 1, on linear data)
# ---------------------------------------------------------------------------------------------
# Seestar names its stacks like "Stacked_208_M 42_20.0s_LP_20261220-235959.fit":
# frame count, target, sub exposure, filter, date.
# The filter part is optional (some Seestar apps leave it out and put the date there), and it must start
# with a letter, so a date such as 20261228 is never read as a filter.
SEESTAR_NAME_RE = re.compile(r"Stacked_(\d+)_(.+?)_(\d+(?:\.\d+)?)s(?:_([A-Za-z][A-Za-z0-9]*))?(?:_|\.|$)", re.I)


def stack_info(path):
    """What we know about one stacked file: frames, target, sub exposure, filter, and where each came from."""
    hdr, _ = read_fits_header(path)
    base = os.path.basename(path)
    info = {"path": path, "name": base, "hdr": hdr, "frames": None, "frames_from": None,
            "target": None, "exp": None, "filter": None, "total": None, "total_from": None}
    m = SEESTAR_NAME_RE.search(base)
    if m:
        info.update(frames=int(m.group(1)), frames_from="file name", target=m.group(2).strip(),
                    exp=float(m.group(3)), filter=m.group(4).upper() if m.group(4) else None)
    if not info["frames"]:
        for key in ("STACKCNT", "NCOMBINE", "NSTACK"):
            v = hdr.get(key)
            if isinstance(v, (int, float)) and v >= 1:
                info.update(frames=int(v), frames_from=f"FITS header {key}")
                break
    if not info["exp"]:
        # sub exposure from the header; a value over 5 minutes is a total, not one Seestar sub
        for key in ("EXPTIME", "EXPOSURE"):
            v = hdr.get(key)
            if isinstance(v, (int, float)) and 0 < v <= 300:
                info["exp"] = float(v)
                break
    # total exposure time: frames x sub exposure, else a total from the header
    if info["frames"] and info["exp"]:
        info["total"] = info["frames"] * info["exp"]
        info["total_from"] = f"{info['frames']} x {fmt(info['exp'])} s"
    else:
        for key in ("LIVETIME", "TOTALEXP", "TOTEXP", "EXPTIME", "EXPOSURE"):
            v = hdr.get(key)
            if isinstance(v, (int, float)) and v > (300 if key in ("EXPTIME", "EXPOSURE") else 0):
                info["total"] = float(v)
                info["total_from"] = f"FITS header {key}"
                break
    if not info["target"]:
        info["target"] = str(hdr.get("OBJECT", "")).strip() or None
    if not info["filter"]:
        info["filter"] = str(hdr.get("FILTER", "")).strip().upper() or None
    return info


def _same(values):
    vals = {re.sub(r"\s+", "", str(v)).upper() for v in values if v not in (None, "")}
    return len(vals) <= 1


def is_lp(info):
    """True for a stack shot with the Seestar LP (dual-band) filter, from the file name or the FITS FILTER."""
    return "LP" in str(info.get("filter") or "").upper()


# Galaxies people shoot with a Seestar. With LP and LP-off stacks of one of these, only the LP-off stacks are used:
# the LP filter dims a galaxy's starlight and tints it, so it shouldn't make the picture.
GALAXY_NAMES = {
    "M31", "M32", "M33", "M49", "M51", "M58", "M59", "M60", "M61", "M63", "M64", "M65", "M66", "M74", "M77", "M81",
    "M82", "M83", "M84", "M85", "M86", "M87", "M88", "M89", "M90", "M91", "M94", "M95", "M96", "M98", "M99", "M100",
    "M101", "M102", "M104", "M105", "M106", "M108", "M109", "M110",
    "NGC224", "NGC598", "NGC253", "NGC891", "NGC2403", "NGC4565", "NGC4631", "NGC7331", "NGC7479", "NGC772",
    "NGC5128", "NGC4038", "NGC4039", "NGC3628", "NGC2903", "NGC4216", "NGC5907", "NGC6946", "NGC300", "NGC55",
    "IC342", "NGC147", "NGC185", "NGC205", "NGC4414", "NGC1300", "NGC1365",
}


def is_galaxy_target(*names):
    for n in names:
        key = re.sub(r"[^A-Z0-9]", "", str(n or "").upper())
        key = re.sub(r"^MESSIER", "M", key)
        if key in GALAXY_NAMES:
            return True
        if re.search(r"ANDROMEDA|TRIANGULUM|WHIRLPOOL|PINWHEEL|SOMBRERO|BODE|CIGARGALAXY|GALAXY", key):
            return True
    return False


def same_data(a, b):
    """True when two stacks are the same data saved twice (the Seestar app can save a session's stack more than
    once): same size, frames, sub length and filter, and pixel for pixel almost the same."""
    if (a["frames"], a["exp"], a["filter"]) != (b["frames"], b["exp"], b["filter"]):
        return False
    ha, oa = read_fits_header(a["path"])
    hb, ob = read_fits_header(b["path"])
    if (ha.get("NAXIS1"), ha.get("NAXIS2")) != (hb.get("NAXIS1"), hb.get("NAXIS2")):
        return False
    plane = 1 if int(ha.get("NAXIS", 2)) == 3 else 0
    pa = read_plane(a["path"], ha, oa, plane)[2][::11]
    pb = read_plane(b["path"], hb, ob, plane)[2][::11]
    noise = 1.4826 * _median([abs(pa[i] - pa[i + 1]) for i in range(0, len(pa) - 1, 2)]) / 1.414
    diff = 1.4826 * _median([abs(x - y) for x, y in zip(pa, pb)])
    return noise > 0 and diff < 0.3 * noise


def describe(info):
    bits = [f"{info['frames']} frames ({info['frames_from']})" if info["frames"] else "frame count unknown"]
    if info["exp"]:
        bits.append(f"{fmt(info['exp'])} s subs")
    if info.get("total"):
        bits.append(f"{info['total'] / 60:.0f} min total")
    if info["filter"]:
        bits.append(f"filter {info['filter']}")
    return f"{info['name']}: " + ", ".join(bits)


def fmt_minutes(seconds):
    m = int(round(seconds / 60))
    return f"{m // 60} h {m % 60:02d} min" if m >= 60 else f"{m} min"


def align_nights(S, wd, infos, note):
    """Line every nightly stack up on the first one's stars (any rotation, so EQ and Alt-Az nights mix),
    then crop all of them to the upright rectangle they all cover. Returns (aligned file names in wd,
    the infos that made it). Nights that can't be matched on stars are left out with a warning."""
    d = os.path.join(wd, "align")
    os.makedirs(d)
    lines = ["set32bits", "cd align"]
    for k, info in enumerate(infos, 1):
        shutil.copyfile(info["path"], os.path.join(d, f"a{k:02d}.fit"))
    lines += ["link al", "setref al 1",
              "register al -interp=lanczos4"]       # every night warped onto the first night's framing
    ok, log = S.run("align_nights", lines, allow_fail=True)
    regs, kept = [], []
    for k, info in enumerate(infos, 1):
        rp = os.path.join(d, f"r_al_{k:05d}.fit")
        if os.path.isfile(rp):
            regs.append(rp)
            kept.append(info)
        elif k == 1:
            tail = "\n".join(l for l in log.splitlines() if l.startswith("log:"))[-1200:]
            raise FlowError("Lining the nights up on their stars failed. Last lines:\n" + tail)
        else:
            note(f"WARNING: {info['name']} could not be matched on stars and was left out "
                 "(wrong target, clouds, or too few stars).")
    if len(regs) < 2:
        raise FlowError("Only one night could be matched on stars, so there is nothing to combine.")
    rots = [abs(float(m)) for m in re.findall(r"rotation:\s*([+-]?[\d.]+)\s*deg", log)]
    turn = max(rots) if rots else 0.0
    grids = [_valid_grid(p, 4) for p in regs]
    rect, frac = common_rect(None, grids=grids)
    if not rect or frac < 0.05:
        raise FlowError("The nights overlap too little to combine (less than 5 % of the frame). "
                        "Were they all framed on the same target?")
    x, y, cw, chh = rect
    note(f"Lined up {len(regs)} nights on their stars against {kept[0]['name']}"
         + (f" (turned up to {turn:.1f} deg between nights)" if turn >= 0.5 else "")
         + f"; all cropped to the area every night covers, {cw}x{chh} px ({100 * frac:.0f} % of the frame)")
    if frac < 0.5:
        note("WARNING: that shared area is small because the nights were framed or turned differently "
             "(for example Alt-Az and EQ nights). Shooting every night in the same mode keeps more of the frame.")
        # say which night costs the most frame, so it can be left out of a rerun if the frame matters more
        best = None
        for k in range(1, len(regs)):
            if sum(1 for i in kept if is_lp(i) == is_lp(kept[k])) < 2:
                continue                  # the only stack of its filter: leaving it out would lose that filter
            _r, f_k = common_rect(None, grids=grids[:k] + grids[k + 1:])
            if _r and (best is None or f_k > best[1]):
                best = (k, f_k)
        if best and best[1] > frac + 0.15:
            note(f"Tip: without {kept[best[0]]['name']} the shared area would be {100 * best[1]:.0f} % of the frame. "
                 "Leave that file out of the pick if you'd rather keep more sky than its exposure time.")
    lines, names = ["cd align"], []
    for k in range(1, len(regs) + 1):
        rn = os.path.splitext(os.path.basename(regs[k - 1]))[0]
        names.append(f"al_{k:02d}")
        lines += [f"load {rn}", f"crop {x} {y} {cw} {chh}", f"save ../al_{k:02d}"]
    S.run("align_crop", lines)
    return names, kept


def stack_group(S, wd, names, infos, equal_weights, note, prefix="", tag=""):
    """Average nights that are already lined up, weighted by total exposure time (frames x sub exposure),
    falling back to frame count, then to equal weights. Returns the name (in wd) of the result."""
    if len(names) == 1:
        return names[0]
    for what, key in (("targets", "target"), ("filters", "filter")):
        if not _same(i[key] for i in infos):
            vals = ", ".join(str(i[key]) for i in infos)
            note(f"WARNING{tag}: the files have different {what} ({vals}). Combining anyway; check the result.")
    if not _same(i["exp"] for i in infos):
        note(f"Sub exposures differ{tag}: " + ", ".join(f"{fmt(i['exp'])} s" if i["exp"] else "unknown" for i in infos)
             + ". That's fine, because each night's brightness is matched before averaging.")
    # Siril's -weight=nbstack weighs each file by its STACKCNT keyword, so we write the weight there:
    # total seconds when every night's exposure is known, else frame count.
    if all(i["total"] for i in infos):
        wkind, wvals = "total exposure time", [max(1, int(round(i["total"]))) for i in infos]
    elif all(i["frames"] for i in infos):
        wkind, wvals = "frame count", [i["frames"] for i in infos]
    else:
        wkind, wvals = None, None
    use_weights = bool(wkind) and not equal_weights and len(set(wvals)) > 1
    if equal_weights:
        note(f"Weights{tag}: equal (--equal-weights)")
    elif not wkind:
        note(f"Weights{tag}: equal, because the exposure time and frame count of at least one file are unknown")
    elif not use_weights:
        note(f"Weights{tag}: equal (every night has the same {wkind})")
    else:
        tot = sum(wvals)
        if wkind == "frame count":
            note(f"Weights{tag}: by frame count, because the exposure time of at least one file is unknown")
        note(f"Weights{tag}: by {wkind} (" + ", ".join(f"{100 * v / tot:.0f} %" for v in wvals) + ")")

    ndir, out = f"{prefix}nights", f"{prefix}00_combined"
    os.makedirs(os.path.join(wd, ndir))
    lines = ["set32bits"]
    for k, nm in enumerate(names, 1):
        lines += [f"load {nm}", f"update_key STACKCNT {wvals[k - 1] if use_weights else 1}", f"save {ndir}/n{k:02d}"]
    rej = "w 3 3" if len(names) >= 3 else "none"
    weight = " -weight=nbstack" if use_weights else ""
    lines += [f"cd {ndir}", "link night",
              f"stack night rej {rej} -norm=addscale{weight} -32b -out=../{out}"]
    # put the real totals back in the combined file's header (STACKCNT held the weights)
    fix = [f"load ../{out}"]
    if all(i["frames"] for i in infos):
        fix.append(f"update_key STACKCNT {sum(i['frames'] for i in infos)}")
    if all(i["total"] for i in infos):
        fix.append(f"update_key LIVETIME {sum(i['total'] for i in infos):.1f}")
    if len(fix) > 1:
        lines += fix + [f"save ../{out}"]
    ok, log = S.run(f"{prefix}stack_nights", lines, allow_fail=True)
    if not os.path.isfile(os.path.join(wd, out + ".fit")):
        tail = "\n".join(l for l in log.splitlines() if l.startswith("log:"))[-1200:]
        raise FlowError("Combining the nights failed (stacking). Last lines:\n" + tail)
    if all(i["total"] for i in infos):
        note(f"Total exposure combined{tag}: {fmt_minutes(sum(i['total'] for i in infos))}")
    note(f"Combined {len(names)} nights{tag}: additive+scale normalization, "
         f"{'winsorized rejection' if rej != 'none' else 'no rejection'}")
    return out


def _median(v):
    v = sorted(v)
    return v[len(v) // 2] if v else 0.0


def blend_core(S, wd, main_name, main_info, core_info, note):
    """Replace the clipped core of the main (long) stack with the short-exposure stack, HDR style.
    Works on linear data before color calibration, so SPCC later calibrates the blended image as one.
    Returns the name of the blended FITS in wd, or main_name if the blend had to be skipped."""
    note("Core stack " + describe(core_info))
    if not _same([main_info["target"], core_info["target"]]) or not _same([main_info["filter"], core_info["filter"]]):
        note(f"WARNING: core stack target/filter ({core_info['target']}, {core_info['filter']}) differ from the "
             f"main stack ({main_info['target']}, {main_info['filter']}).")
    exp_ratio = None
    if main_info["exp"] and core_info["exp"]:
        exp_ratio = main_info["exp"] / core_info["exp"]
        if exp_ratio <= 1:
            note("WARNING: the core stack's subs are not shorter than the main stack's. It will not recover much.")

    d = os.path.join(wd, "core")
    os.makedirs(d)
    shutil.copyfile(os.path.join(wd, main_name + ".fit"), os.path.join(d, "c1.fit"))
    shutil.copyfile(core_info["path"], os.path.join(d, "c2.fit"))
    ok, log = S.run("core_register", [
        "set32bits", "cd core", "link core", "setref core 1",
        "register core -interp=lanczos4",               # short stack warped onto the main stack's framing
        "cd ..",
        "load core/r_core_00001", "stat", "split Lr Lg Lb",
        "load core/r_core_00002", "stat", "split Sr Sg Sb",
    ], allow_fail=True)
    if not ok or not os.path.isfile(os.path.join(wd, "Sb.fit")):
        note("Core blend SKIPPED: the short stack could not be matched to the main stack on stars.")
        return main_name
    st = parse_stats(log)
    Lst, Sst = st[0], st[-1]

    # sample both images to fit short -> long brightness on pixels that are bright but not clipped
    planes = {}
    for nm in ("Lr", "Lg", "Lb", "Sr", "Sg", "Sb"):
        p = os.path.join(wd, nm + ".fit")
        h_, off = read_fits_header(p)
        _, _, a = read_plane(p, h_, off, 0)
        planes[nm] = a[::7]
    L = [planes["Lr"], planes["Lg"], planes["Lb"]]
    Sv = [planes["Sr"], planes["Sg"], planes["Sb"]]
    n = len(L[0])
    idx = [i for i in range(n) if L[1][i] > 0 and Sv[1][i] > 0]
    bgL = [_median([L[c][i] for i in idx]) for c in range(3)]
    bgS = [_median([Sv[c][i] for i in idx]) for c in range(3)]
    nL = 1.4826 * _median([abs(L[1][i] - bgL[1]) for i in idx])
    nS = 1.4826 * _median([abs(Sv[1][i] - bgS[1]) for i in idx])
    sat = max(v[2] for v in Lst.values())
    ratios = []
    for i in idx:
        lmax = max(L[0][i], L[1][i], L[2][i])
        if lmax < CORE_FIT_MAX * sat and L[1][i] - bgL[1] > 15 * nL and Sv[1][i] - bgS[1] > 10 * nS:
            for c in range(3):
                ds = Sv[c][i] - bgS[c]
                if ds > 5 * nS:
                    ratios.append((L[c][i] - bgL[c]) / ds)
    fit = _median(ratios) if len(ratios) >= 200 else None
    if fit and (not exp_ratio or 0.5 * exp_ratio <= fit <= 2 * exp_ratio):
        a = fit
        how = f"fitted on {len(ratios)} unclipped pixels" + (f" (exposure ratio {exp_ratio:.2f})" if exp_ratio else "")
    elif exp_ratio:
        a = exp_ratio
        how = "from the exposure ratio" + (f" (the pixel fit gave {fit:.2f}, too far off to trust)" if fit else
                                          " (too few unclipped pixels to fit)")
    else:
        note("Core blend SKIPPED: not enough unclipped pixels to match brightness, and no exposure times in the names.")
        return main_name
    b = [bgL[c] - a * bgS[c] for c in range(3)]
    D = max(1.0, max(a * Sst[ch][2] + b[c] for c, ch in enumerate("RGB")))
    lo, hi = CORE_MASK_LOW * sat, CORE_MASK_HIGH * sat
    replaced = sum(1 for i in range(n) if max(L[0][i], L[1][i], L[2][i]) >= hi) * 7

    lines = [
        # 0..1 weight: 0 below lo, 1 at hi and above, using the brightest channel so any clipped channel counts
        f'pm "min(1,max(0,(max(max($Lr$,$Lg$),$Lb$)-{lo:.6f})/{hi - lo:.6f}))"', "save core_m0",
        f"gauss {fmt(CORE_FEATHER_SIGMA)}", "save core_mb",
        # widen and soften the edge, keep full weight on clipped pixels, never use empty short-stack borders
        f'pm "iif($Sg$>0, min(1,max($core_m0$,{fmt(CORE_FEATHER_GAIN)}*$core_mb$)), 0)"', "save core_w",
    ]
    for c, ch in enumerate("rgb"):
        lines += [f'pm "((1-$core_w$)*$L{ch}$ + $core_w$*($S{ch}$*{a:.6f} + ({b[c]:.6f})))/{D:.6f}" -nosum',
                  f"save core_o{ch}"]
    lines += ["rgbcomp core_or core_og core_ob -out=00_hdr -nosum"]
    S.run("core_blend", lines)
    note(f"Core blend: short stack registered on stars, brightness x{a:.3f} {how}, "
         f"mask from {lo:.3f} to {hi:.3f} of full scale, feathered (Gaussian {fmt(CORE_FEATHER_SIGMA)} px), "
         f"about {replaced} pixels fully replaced, whole image scaled by 1/{D:.3f} to stay in range")
    return "00_hdr"


# ---------------------------------------------------------------------------------------------
# Common area: the largest upright rectangle that every (rotated, shifted) frame covers
# ---------------------------------------------------------------------------------------------
def _valid_grid(path, step, thr=None):
    """Rows (file order) of 0/1 flags, every step-th pixel of the green plane: 1 where the frame has data.
    thr None: above a quarter of the way from the darkest value to the median (like the edge trim)."""
    hdr, off = read_fits_header(path)
    plane = 1 if int(hdr.get("NAXIS", 2)) == 3 else 0
    w, h, a = read_plane(path, hdr, off, plane)
    if thr is None:
        sample = sorted(a[::97])
        vmin, med = sample[0], sample[len(sample) // 2]
        thr = vmin + 0.25 * (med - vmin)
    rows = []
    for r in range(0, h, step):
        rows.append([1 if v > thr else 0 for v in a[r * w:(r + 1) * w:step]])
    return w, h, rows


def common_rect(paths, step=4, margin=8, thresholds=None, grids=None):
    """Largest upright rectangle covered by every file (same size), as (x, y_top, width, height) for Siril's crop
    (y measured from the top of the displayed image), plus the fraction of the frame it keeps.
    grids: already loaded (w, h, rows) per file, from _valid_grid, to skip reading the files again."""
    if grids is None:
        grids = [_valid_grid(p, step, thresholds[k] if thresholds else None) for k, p in enumerate(paths)]
    grid, w, h = None, None, None
    for pw, ph, rows in grids:
        if grid is None:
            grid, w, h = [list(r) for r in rows], pw, ph
        else:
            if (pw, ph) != (w, h):
                raise FlowError("Internal error: registered frames have different sizes.")
            grid = [[a & b for a, b in zip(ra, rb)] for ra, rb in zip(grid, rows)]
    # Each frame's footprint is a (turned) rectangle, so fill every row between its first and last valid
    # pixel, and every column the same way. Dark nebulae inside the frame then never count as missing.
    for row in grid:
        on = [c for c, v in enumerate(row) if v]
        if on:
            row[on[0]:on[-1] + 1] = [1] * (on[-1] + 1 - on[0])
    ncol = len(grid[0])
    for c in range(ncol):
        on = [r for r in range(len(grid)) if grid[r][c]]
        for r in range(on[0], on[-1] + 1) if on else ():
            grid[r][c] = 1
    heights = [0] * ncol
    best = (0, 0, 0, 0, 0)        # area, first grid row, last grid row (incl.), first col, last col (excl.)
    for gr, row in enumerate(grid):
        for c in range(ncol):
            heights[c] = heights[c] + 1 if row[c] else 0
        stack = []
        for c in range(ncol + 1):
            hc = heights[c] if c < ncol else 0
            start = c
            while stack and stack[-1][1] >= hc:
                start, hs = stack.pop()
                area = hs * (c - start)
                if area > best[0]:
                    best = (area, gr - hs + 1, gr, start, c)
            stack.append((start, hc))
    if best[0] == 0:
        return None, 0.0
    _, g0, g1, c0, c1 = best
    x0 = c0 * step + margin
    x1 = (c1 - 1) * step - margin + 1
    r0 = g0 * step + margin
    r1 = g1 * step - margin + 1
    if x1 - x0 < 64 or r1 - r0 < 64:
        return None, 0.0
    cw, chh = x1 - x0, r1 - r0
    return (x0, h - r1, cw, chh), (cw * chh) / float(w * h)


# ---------------------------------------------------------------------------------------------
# LP plus broadband (LP-off) color blend
# ---------------------------------------------------------------------------------------------
LP_STAR_HP_SIGMA = 2.5          # high-pass scale (pixels) that keeps stars and drops smooth nebula, for star matching
LP_STAR_FIT_SIGMA = 10          # star pixels used for matching: this many noise sigmas above the local background
LP_STARMASK_SIGMA = 4           # star protection mask starts at this many sigmas
LP_EXCESS_SMOOTH = 1.0          # light blur (pixels) on the emission-line layer before the noise threshold
LP_EXCESS_THRESHOLD = 1.0       # emission-line layer: this many of its own noise sigmas are treated as noise
LP_FILL_SIGMA = 6               # under star cores, the line layer is filled in from its surroundings (pixels)
LP_DEFAULT_STRENGTH = 0.5       # how much of the line layer is added (1 = as much contrast as the LP stack itself)
LP_BRIGHT_START = 0.05          # the line layer fades out where the LP-off image is brighter than this fraction of
LP_BRIGHT_END = 0.25            # ...its clipping level and is gone above this one, so bright cores (M42) keep LP-off light
LP_SAT_LEVEL = 0.8              # LP-off pixels above this fraction of clipping count as saturated star or core pixels
LP_SAT_ZONE_SIGMA = 150         # around big saturated stars no line layer is added, out to a radius that grows with
LP_SAT_ZONE_MIN_PX = 40         # ...the star's size; stars with fewer saturated pixels than this get no zone, so the
                                # LP's halos and rays around bright stars (amplified by the scale) never show


def _plane_sample(wd, name, stride):
    p = os.path.join(wd, name + ".fit")
    h_, off = read_fits_header(p)
    return read_plane(p, h_, off, 0)[2][::stride]


def _mad_sigma(v):
    m = _median(v)
    return 1.4826 * _median([abs(x - m) for x in v]), m


def blend_lp_color(S, wd, bb_name, lp_name, strength, note):
    """Add the emission-line light that the LP stack caught to the broadband (LP-off) image, in its real color.

    Both inputs are linear, background-flattened 32-bit RGB, already lined up and cropped the same way.
    The broadband image keeps its own SPCC colors, stars and dust. Each LP channel is put on the broadband scale
    with the stars (stars are continuum light, which both filters see the same way). What is left over in LP
    after the broadband continuum is taken away is the emission-line light (H-alpha in red, OIII and H-beta in
    green and blue), seen through the same camera. strength 1 adds it so the nebula stands out from the stars
    as much as it does in the LP stack (default 0.5). Stars get no line layer, so they keep their broadband color, and
    bright areas (cores) and the zones around saturated stars get none either.
    Writes 03_color.fit in wd and returns its (width, height)."""
    hb, _ = read_fits_header(os.path.join(wd, bb_name + ".fit"))
    hl, _ = read_fits_header(os.path.join(wd, lp_name + ".fit"))
    cw, chh = int(hb["NAXIS1"]), int(hb["NAXIS2"])
    if (int(hl["NAXIS1"]), int(hl["NAXIS2"])) != (cw, chh):
        raise FlowError("Internal error: the LP and LP-off images are not the same size after lining up.")
    S.run("lp_split", [f"load {bb_name}", "split bbR bbG bbB", f"load {lp_name}", "split lpR lpG lpB"])
    med, mx = {}, {}
    for n in ("bbR", "bbG", "bbB", "lpR", "lpG", "lpB"):
        pth = os.path.join(wd, n + ".fit")
        h_, off = read_fits_header(pth)
        a = read_plane(pth, h_, off, 0)[2]
        med[n], mx[n] = _median(a[::7]), max(a)

    # high-pass images: stars stand out, smooth nebula and gradients drop out
    hp = []
    for n in ("bbR", "bbG", "bbB", "lpR", "lpG", "lpB"):
        hp += [f"load {n}", "gauss 8", f"save {n}_s8", f'pm "${n}$-${n}_s8$" -nosum', f"save {n}_hp0",
               f"gauss {fmt(LP_STAR_HP_SIGMA)}", f"save {n}_hp"]
    S.run("lp_highpass", hp)
    stride = 5
    H = {n: _plane_sample(wd, n + "_hp", stride) for n in ("bbR", "bbG", "bbB", "lpR", "lpG", "lpB")}
    O = {n: _plane_sample(wd, n, stride) for n in ("bbG", "lpG")}
    sig = {n: _mad_sigma(H[n])[0] for n in H}
    sat_bb, sat_lp = 0.5 * max(mx[c] for c in ("bbR", "bbG", "bbB")), 0.5 * max(mx[c] for c in ("lpR", "lpG", "lpB"))
    idx = [i for i in range(len(H["bbG"]))
           if H["bbG"][i] > LP_STAR_FIT_SIGMA * sig["bbG"] and H["lpG"][i] > LP_STAR_FIT_SIGMA * sig["lpG"]
           and O["bbG"][i] < sat_bb and O["lpG"][i] < sat_lp]
    if len(idx) < 100:
        raise FlowError("Too few stars are bright in both stacks to match the LP colors to the LP-off colors "
                        f"({len(idx)} star pixels). Blend skipped.")
    # first guess from the star peaks (blurred, so small focus differences matter less) ...
    k0 = {}
    for c in "RGB":
        ratios = [H["lp" + c][i] / H["bb" + c][i] for i in idx if H["bb" + c][i] > 3 * sig["bb" + c]]
        if len(ratios) < 50:
            raise FlowError(f"Too few stars in the {c} channel to match LP to LP-off. Blend skipped.")
        k0[c] = _median(ratios)
        if k0[c] <= 0:
            raise FlowError("Star matching between LP and LP-off gave a nonsense scale. Blend skipped.")
    # ... then the whole light of each star (sum over the star and its wings), which doesn't depend on how
    # sharp each night was. Pixels whose LP light is far above continuum (nebula edges) are left out.
    H0 = {n: _plane_sample(wd, n + "_hp0", stride) for n in ("bbR", "bbG", "bbB", "lpR", "lpG", "lpB")}
    region = [i for i in range(len(H["bbG"]))
              if H["bbG"][i] > 5 * sig["bbG"] and O["bbG"][i] < sat_bb and O["lpG"][i] < sat_lp
              and H["lpR"][i] / k0["R"] < 2.0 * H["bbR"][i] + 3 * sig["bbR"]]
    k = {}
    for c in "RGB":
        sb = sum(H0["bb" + c][i] for i in region)
        sl = sum(H0["lp" + c][i] for i in region)
        k[c] = sl / sb if sb > 0 and sl > 0 and len(region) >= 200 else k0[c]
        if not 0.5 * k0[c] <= k[c] <= 2 * k0[c]:
            k[c] = k0[c]
    note(f"LP matched to LP-off on {len(idx) * stride} star pixels: LP continuum scale "
         + ", ".join(f"{c} {k[c]:.3f}" for c in "RGB"))

    # emission-line layer per channel: LP on the broadband scale minus the broadband continuum
    tR, tB = LP_STARMASK_SIGMA * sig["bbG"], 2.5
    lines = [
        # star mask from the broadband image: star-like spots whose LP light is continuum-like (not a nebula edge)
        f'pm "iif($bbG_hp$>{tR:.6g}, iif($lpR_hp$/{k["R"]:.6g} < {tB}*$bbR_hp$+{3 * sig["bbR"]:.6g}, 1, 0), 0)" -nosum',
        "gauss 2.5", "save lp_m1",
        'pm "min(1,3*$lp_m1$)" -nosum', "save lp_mask",
        'pm "1-$lp_mask$" -nosum', "save lp_keep", f"gauss {fmt(LP_FILL_SIGMA)}", "save lp_keepb",
    ]
    for c in "RGB":
        lines += [
            f'pm "($lp{c}$-{med["lp" + c]:.6g})/{k[c]:.6g} - ($bb{c}$-{med["bb" + c]:.6g})" -nosum',
            f"gauss {fmt(LP_EXCESS_SMOOTH)}", f"save lp_e{c}",
            f'pm "$lp_e{c}$*$lp_keep$" -nosum', f"gauss {fmt(LP_FILL_SIGMA)}", f"save lp_f{c}",
            f'pm "$lp_keep$*$lp_e{c}$ + $lp_mask$*($lp_f{c}$/max($lp_keepb$,0.05))" -nosum', f"save lp_x{c}",
        ]
    S.run("lp_excess", lines)
    nmask = sum(1 for v in _plane_sample(wd, "lp_mask", stride) if v > 0.5) * stride
    lines, info = [], []
    for c in "RGB":
        xs = _plane_sample(wd, f"lp_x{c}", stride)
        s_c, m_c = _mad_sigma(xs)
        t = LP_EXCESS_THRESHOLD * s_c
        # line light above the noise only, then the frame's median taken back out so the sky stays neutral
        kept = sorted(max(0.0, v - t) for v in xs)
        off = kept[len(kept) // 2]
        top = kept[min(len(kept) - 1, int(len(kept) * 0.9999))]
        info.append((c, s_c, t, off, top))
        lines += [f'pm "max(0,$lp_x{c}$-{t:.6g})" -nosum', f"save lp_t{c}"]
    S.run("lp_threshold", lines)

    # Where the line layer is allowed: not in bright areas (cores like M42's stay pure LP-off, so they keep their
    # detail and color), and not around saturated stars, where the two filters' halos differ (no blue glows or rays).
    sat = max(mx["bbR"], mx["bbG"], mx["bbB"])
    sky = sum(med["bb" + c] for c in "RGB") / 3
    a_lvl = sky + LP_BRIGHT_START * (sat - sky)
    b_lvl = sky + LP_BRIGHT_END * (sat - sky)
    zone_gain = 0.5 * 2 * math.pi * LP_SAT_ZONE_SIGMA ** 2 / LP_SAT_ZONE_MIN_PX
    S.run("lp_protect", [
        'pm "($bbR$+$bbG$+$bbB$)/3" -nosum', "gauss 3", "save lp_lum",
        f'pm "1-min(1,max(0,($lp_lum$-{a_lvl:.6g})/{b_lvl - a_lvl:.6g}))" -nosum', "save lp_wb",
        f'pm "iif(max(max($bbR$,$bbG$),$bbB$)>{LP_SAT_LEVEL * sat:.6g},1,0)" -nosum',
        f"gauss {fmt(LP_SAT_ZONE_SIGMA)}", "save lp_sb",
        # a saturated blob of LP_SAT_ZONE_MIN_PX pixels reaches 0.5 at its center: the zone starts there and is
        # full where the blur reaches 2.5 (a blob 5x that size, out to about one blur radius), fading smoothly
        f'pm "$lp_wb$*(1-min(1,max(0,($lp_sb$*{zone_gain:.6g}-0.5)/2)))" -nosum', "save lp_w",
    ])
    wv = _plane_sample(wd, "lp_w", stride)
    n_full = sum(1 for v in wv if v > 0.95) / max(1, len(wv))
    n_none = sum(1 for v in wv if v < 0.05) / max(1, len(wv))
    lines = []
    for c, _s, _t, off, _top in info:
        lines += [f'pm "min(1,max(0,$bb{c}$ + {strength:.4g}*$lp_w$*($lp_t{c}$-{off:.6g})))" -nosum',
                  f"save lp_o{c}"]
    lines += ["rgbcomp lp_oR lp_oG lp_oB -out=03_color -nosum",
              "load 03_color", "icc_assign working", "save 03_color"]   # pixel math output has no color profile
    S.run("lp_blend", lines)
    note(f"LP emission-line layer (H-alpha red, OIII teal) added to the LP-off colors at strength {strength:g} "
         f"(--lp-strength); noise below {LP_EXCESS_THRESHOLD:g} sigma ignored; about {nmask} star pixels keep pure "
         f"LP-off color")
    note(f"Bright areas and saturated stars are protected: full LP layer on {100 * n_full:.0f} % of the image, "
         f"none on {100 * n_none:.0f} % (bright cores and the zones around bright stars keep pure LP-off light), "
         f"fading in between")
    return cw, chh


STAR_HP_SIGMA = 8               # star colors: high-pass scale (pixels) that keeps stars and drops nebula
STAR_SMOOTH = 1.5               # star colors: light blur so each star's color is read from its whole profile
STAR_MASK_SIGMA = 5             # star colors: stars brighter than this many noise sigmas get LP-off color
STAR_CHROMA_LIMIT = 3.0         # star colors: a channel can be at most this many times the star's average
STAR_HALO_SIGMA = 60            # star halos: reach (pixels) of the gray zone around big saturated stars
STAR_HALO_WIDE = 150            # star halos: the glow is what stands above a blur this wide (nebula and sky stay)
STAR_HALO_AREA = 100            # star halos: a star with this many saturated pixels gets a full gray zone at its
                                # center; bigger stars get wider zones, small saturated stars almost none


def transfer_star_colors(S, wd, lp_name, bb_name, note):
    """Keep the LP image as it is (nebula, noise, sharpness, star shapes) and give its stars the colors they
    have in the LP-off image. Both inputs are linear, lined up and cropped the same way.

    For each star: the LP image's own star light (its high-pass part: the star minus the smooth nebula under it)
    is taken out and put back with the same brightness but the LP-off star's color balance. Pixels that are
    not stars are left exactly as they were. Writes 03_color.fit in wd and returns its (width, height)."""
    hb, _ = read_fits_header(os.path.join(wd, bb_name + ".fit"))
    hl, _ = read_fits_header(os.path.join(wd, lp_name + ".fit"))
    cw, chh = int(hl["NAXIS1"]), int(hl["NAXIS2"])
    if (int(hb["NAXIS1"]), int(hb["NAXIS2"])) != (cw, chh):
        raise FlowError("Internal error: the LP and LP-off images are not the same size after lining up.")
    S.run("sc_split", [f"load {bb_name}", "split bbR bbG bbB", f"load {lp_name}", "split lpR lpG lpB"])
    lines = []
    for n in ("bbR", "bbG", "bbB", "lpR", "lpG", "lpB"):
        # star light only: the image minus a wide blur of itself, never below zero
        # _r: sharp star light (put back exactly), _h: lightly blurred (to read colors from)
        lines += [f"load {n}", f"gauss {fmt(STAR_HP_SIGMA)}", f"save {n}_s",
                  f'pm "max(0,${n}$-${n}_s$)" -nosum', f"save {n}_r", f"gauss {fmt(STAR_SMOOTH)}", f"save {n}_h"]
        if n in ("bbG", "lpG"):
            # the same without the cut at zero, only to measure the noise (the cut would hide half of it)
            lines += [f'pm "${n}$-${n}_s$" -nosum', f"gauss {fmt(STAR_SMOOTH)}", f"save {n}_hs"]
    S.run("sc_highpass", lines)
    stride = 5
    sig = {}
    for n in ("bbG", "lpG"):
        v = _plane_sample(wd, n + "_hs", stride)
        sig[n] = _mad_sigma(v)[0] or 1e-6
    eps = 3 * sig["bbG"]
    lines = [
        # where the stars are: a point of light in both images (noise and streaks show in one image only),
        # with a soft edge
        f'pm "iif($bbG_h$>{STAR_MASK_SIGMA * sig["bbG"]:.6g}, iif($lpG_h$>{STAR_MASK_SIGMA * sig["lpG"]:.6g},1,0), 0)"'
        ' -nosum', "gauss 2", "save sc_m0",
        'pm "min(1,3*$sc_m0$)" -nosum', "save sc_mask",
        'pm "($bbR_h$+$bbG_h$+$bbB_h$)/3" -nosum', "save sc_bbL",
        'pm "($lpR_r$+$lpG_r$+$lpB_r$)/3" -nosum', "save sc_lpL",
    ]
    for c in "RGB":
        lim = STAR_CHROMA_LIMIT
        lines += [
            # LP-off star color balance for this channel, kept within sane limits
            f'pm "min({lim},max({1 / lim:.4f},($bb{c}_h$+{eps:.6g})/($sc_bbL$+{eps:.6g})))" -nosum', f"save sc_c{c}",
            f'pm "min(1,max(0,$lp{c}$ + $sc_mask$*($sc_lpL$*$sc_c{c}$ - $lp{c}_r$)))" -nosum', f"save sc_o{c}",
        ]
    lines += ["rgbcomp sc_oR sc_oG sc_oB -out=sc_col -nosum"]
    S.run("sc_blend", lines)

    # Wide halos around big saturated stars (Alnitak): the LP filter tints them teal, and the LP-off halo is a
    # blue scatter glow, so neither is the star's real color. Their wide glow is turned gray (same brightness),
    # out to a distance that grows with the star's size. Smaller stars keep their LP-off color.
    lp_max = 0.0
    for n in ("lpR", "lpG", "lpB"):
        pth = os.path.join(wd, n + ".fit")
        h_, off = read_fits_header(pth)
        lp_max = max(lp_max, max(read_plane(pth, h_, off, 0)[2]))
    zg = 2 * math.pi * STAR_HALO_SIGMA ** 2 / STAR_HALO_AREA
    hl = [f'pm "iif(max(max($lpR$,$lpG$),$lpB$)>{0.8 * lp_max:.6g},1,0)" -nosum',
          f"gauss {fmt(STAR_HALO_SIGMA)}", "save sc_sat", f'pm "min(1,{zg:.6g}*$sc_sat$)" -nosum', "save sc_z"]
    for c in "RGB":
        hl += [f"load sc_o{c}", f"gauss {fmt(STAR_HALO_WIDE)}", f"save sc_w{c}",
               f'pm "max(0,$sc_o{c}$-$sc_w{c}$)" -nosum', f"save sc_v{c}"]
    hl += ['pm "($sc_vR$+$sc_vG$+$sc_vB$)/3" -nosum', "save sc_vL"]
    for c in "RGB":
        # inside the zone the whole glow turns gray, the star's own disc included: its LP-off color there is the
        # blue scatter glow, not the star. The saturated core is white anyway.
        hl += [f'pm "min(1,max(0,$sc_o{c}$ + $sc_z$*($sc_vL$-$sc_v{c}$)))" -nosum', f"save sc_f{c}"]
    hl += ["rgbcomp sc_fR sc_fG sc_fB -out=03_color -nosum",
           "load 03_color", "icc_assign working", "save 03_color"]    # pixel math output has no color profile
    S.run("sc_halo", hl)
    zv = _plane_sample(wd, "sc_z", stride)
    nz = sum(1 for v in zv if v > 0.5) * stride
    nmask = sum(1 for v in _plane_sample(wd, "sc_mask", stride) if v > 0.5) * stride
    note(f"Star colors: about {nmask} star pixels take their color from the LP-off image (SPCC broadband). "
         "Their brightness and shape, and everything that isn't a star, stay exactly as in the LP image.")
    if nz:
        note(f"Star halos: the wide glow around the biggest saturated stars turned gray (about {nz} pixels), "
             "so it has no teal or blue tint")
    return cw, chh


# ---------------------------------------------------------------------------------------------
# Main flow
# ---------------------------------------------------------------------------------------------
def coords_from_header(hdr):
    if "RA" in hdr and "DEC" in hdr and isinstance(hdr["RA"], (int, float)):
        return f"{float(hdr['RA']):.5f},{float(hdr['DEC']):+.5f}"
    if "OBJCTRA" in hdr and "OBJCTDEC" in hdr:
        ra = str(hdr["OBJCTRA"]).strip().replace(" ", ":")
        dec = str(hdr["OBJCTDEC"]).strip().replace(" ", ":")
        return f"{ra},{dec}"
    if "CRVAL1" in hdr and "CRVAL2" in hdr:
        return f"{float(hdr['CRVAL1']):.5f},{float(hdr['CRVAL2']):+.5f}"
    return None


def main():
    ap = argparse.ArgumentParser(description="Process a stacked Seestar FITS with Siril, start to finish.")
    ap.add_argument("input", nargs="+",
                    help="stacked FITS from the Seestar (or from Siril stacking). Give several files of the same "
                         "target and exposure (one per night) to combine them into one image first")
    ap.add_argument("--core", metavar="SHORT_STACK",
                    help="optional short-exposure stack of the same target (for example 10 s for M42). "
                         "Its data replaces the clipped bright core of the main stack before stretching")
    ap.add_argument("--equal-weights", action="store_true",
                    help="with several nights, give every night the same weight instead of weighting by total exposure time")
    ap.add_argument("--preset", choices=["auto", "nebula", "galaxy"], default="auto",
                    help="auto picks nebula when the FITS FILTER says LP, else galaxy")
    ap.add_argument("--name", help="name used for the output files (default: OBJECT keyword or file name)")
    ap.add_argument("--outdir", help="output folder (default: <input name>_siril_flow next to the input)")
    ap.add_argument("--siril", help="path to siril-cli (found automatically on a Mac)")
    ap.add_argument("--sensor", help=f"SPCC sensor name (default from the FITS INSTRUME, else '{DEFAULT_SENSOR}')")
    ap.add_argument("--graxpert", default="auto",
                    help="'auto' uses GraXpert when installed (except in an LP plus LP-off star-color run, which uses "
                         "Siril's tools like an LP-only run), 'on' always, 'off' never, or the GraXpert path")
    ap.add_argument("--starnet", default="auto",
                    help="'auto' uses StarNet if its path is set in Siril Preferences, 'off', or a path to set it")
    ap.add_argument("--deconv", action="store_true", help="add a mild Richardson-Lucy deconvolution (sharpening)")
    ap.add_argument("--denoise", choices=["normal", "strong", "off"], default="normal",
                    help="noise reduction: 'normal' (gentle), 'strong' for short, moonlit or Alt-Az stacks with grainy "
                         "or streaky (walking) noise, or 'off'")
    ap.add_argument("--no-denoise", action="store_true", help="same as --denoise off")
    ap.add_argument("--saturation", type=float, help="override the preset saturation (0.3 = +30 %%)")
    ap.add_argument("--background", type=float, help="override the final background level (0.11 = dark gray)")
    ap.add_argument("--hp",
                    help="GHS highlight protection, a number such as 0.6 (lower keeps bright cores and stars from "
                         "turning white), or 'auto' to set it from the image (experimental)")
    ap.add_argument("--flip", choices=["auto", "on", "off"], default="auto",
                    help="flip top to bottom so north is up; 'auto' flips unless the FITS says ROWORDER=BOTTOM-UP. Use 'off' for files stacked in Siril")
    ap.add_argument("--blend", choices=["auto", "stars", "gas", "off"], default="auto",
                    help="with both LP and LP-off (IR-cut) stacks: 'auto' or 'stars' keeps the LP image as it is and "
                         "gives its stars their LP-off colors. 'gas' adds the LP's glowing gas to the LP-off image "
                         "(experimental, can look harsh). 'off' averages all files as one")
    ap.add_argument("--lp-strength", type=float, default=LP_DEFAULT_STRENGTH,
                    help=f"with --blend gas: how strongly the LP's glowing gas is added (default "
                         f"{LP_DEFAULT_STRENGTH:g}). 1 = the faint nebula stands out from the stars as much as in the "
                         "LP stack, 0 = LP-off only. Bright cores and bright stars always keep LP-off light")
    ap.add_argument("--keep-work", action="store_true", help="keep intermediate files and logs (always kept on error)")
    args = ap.parse_args()

    srcs = [os.path.abspath(p) for p in args.input]
    if len(set(srcs)) != len(srcs):
        raise FlowError("The same file was given twice.")
    core_src = os.path.abspath(args.core) if args.core else None
    for p in srcs + ([core_src] if core_src else []):
        if not os.path.isfile(p):
            raise FlowError(f"File not found: {p}")
    if core_src in srcs:
        raise FlowError("The core stack is also one of the main stacks. Pick the short-exposure file only once, as the core stack.")
    if args.lp_strength < 0:
        raise FlowError(f"--lp-strength can't be negative ({LP_DEFAULT_STRENGTH:g} is the default, 0 is LP-off only).")

    # Sort the files by filter: LP (dual-band) stacks and broadband (LP off / IR-cut) stacks.
    infos = [stack_info(p) for p in srcs]
    early = []                            # notes for the report, said once the run has started
    dups = []
    for k, i in enumerate(infos):
        if any(same_data(j, i) for j in infos[:k] if j not in dups):
            dups.append(i)
    for i in dups:
        early.append(f"Left out {i['name']}: it is the same data as another file you picked (saved twice by the "
                     "Seestar app), and counting it twice would add no detail.")
    infos = [i for i in infos if i not in dups]
    srcs = [i["path"] for i in infos]
    lp_infos = [i for i in infos if is_lp(i)]
    bb_infos = [i for i in infos if not is_lp(i)]
    hdr0, _ = read_fits_header(srcs[0])
    galaxy = args.preset == "galaxy" or (args.preset == "auto" and is_galaxy_target(
        hdr0.get("OBJECT"), *[i["target"] for i in infos]))
    dropped_lp = False
    if lp_infos and bb_infos and galaxy and args.blend != "off":
        dropped_lp = True
        for i in lp_infos:
            early.append(f"Left out {i['name']}: its filter is LP, and a galaxy is made from LP-off stacks only, "
                         "because the LP filter dims and tints a galaxy's starlight (--blend off averages it in anyway).")
        infos = bb_infos
        srcs = [i["path"] for i in infos]
        lp_infos = []
    mixed = bool(lp_infos) and bool(bb_infos) and args.blend != "off"
    gas = mixed and args.blend == "gas"
    if mixed:
        # gas blend: the LP-off stacks are the base image; star colors (default): the LP stacks are
        infos = (bb_infos + lp_infos) if gas else (lp_infos + bb_infos)
        srcs = [i["path"] for i in infos]
    src = srcs[0]
    hdr, _ = read_fits_header(src)        # orientation, filter and pointing come from the first main stack

    filt = (infos[0]["filter"] or str(hdr.get("FILTER", ""))).upper()
    preset_name = args.preset
    if preset_name == "auto":
        preset_name = "galaxy" if dropped_lp else "nebula" if (lp_infos or "LP" in filt) else "galaxy"
    P = dict(PRESETS[preset_name])
    if args.saturation is not None:
        P["saturation"] = args.saturation
    if args.background is not None:
        P["final_bg_target"] = args.background
    hp_auto = False
    if args.hp is not None:
        if args.hp.strip().lower() == "auto":
            hp_auto = True
        else:
            try:
                P["ghs_HP"] = float(args.hp)
            except ValueError:
                raise FlowError(f"--hp takes a number such as 0.6, or 'auto' (got '{args.hp}')")
    if args.no_denoise:
        args.denoise = "off"
    if args.denoise == "strong":
        P["graxpert_denoise_strength"] = STRONG_DENOISE["graxpert_denoise_strength"]
        P["denoise_mod"] = STRONG_DENOISE["denoise_mod"]

    inst = str(hdr.get("INSTRUME", "")) + " " + str(hdr.get("TELESCOP", ""))
    sensor = args.sensor or ("ZWO Seestar S30" if "S30" in inst else DEFAULT_SENSOR)
    focal = float(hdr.get("FOCALLEN") or DEFAULT_FOCAL_MM)
    pixel = float(hdr.get("XPIXSZ") or DEFAULT_PIXEL_UM)

    stem = os.path.splitext(os.path.basename(src))[0]
    name = args.name or str(hdr.get("OBJECT", "")).strip() or infos[0]["target"] or stem
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") or "image"
    if mixed:
        default_out = f"{stem}_lp_color_blend_siril_flow" if gas else f"{stem}_lp_star_color_siril_flow"
    else:
        default_out = f"{stem}_siril_flow" if len(srcs) == 1 else f"{stem}_{len(srcs)}nights_siril_flow"
    outdir = os.path.abspath(args.outdir or os.path.join(os.path.dirname(src), default_out))
    wd = os.path.join(outdir, "work")
    logdir = os.path.join(wd, "logs")
    if os.path.isdir(wd):
        shutil.rmtree(wd, ignore_errors=True)   # leftovers from an earlier run of the same file
    os.makedirs(logdir, exist_ok=True)

    siril_exe = find_exe(args.siril, MAC_SIRIL_CLI, ["siril-cli"])
    if not siril_exe:
        raise FlowError("siril-cli not found. Install Siril 1.4 in /Applications, or pass --siril /path/to/siril-cli")
    gx = None
    gx_skipped = False
    if args.graxpert != "off":
        gx = find_exe(None if args.graxpert in ("auto", "on") else args.graxpert, MAC_GRAXPERT, ["GraXpert", "graxpert"])
    gx_bge = gx                     # GraXpert for the gradient; gx alone is used for noise reduction
    if gx and args.graxpert == "auto" and mixed and not gas:
        gx_bge, gx_skipped = None, True

    S = Siril(siril_exe, wd, logdir)
    report = []

    def note(line):
        report.append(line)
        say("  " + line)

    if gas:
        label = "LP + LP-off gas blend, " + P["label"].split(",")[0] + " stretch"
    elif mixed:
        label = P["label"] + ", star colors from LP-off"
    else:
        label = P["label"]
    say(f"Seestar Flow: {name}  |  preset: {label}  |  sensor: {sensor}")
    for line in early:
        note(line)
    if gx_skipped:
        note("Gradient: Siril's gradient removal in this LP plus LP-off run, because GraXpert's AI can take faint "
             "dust for background when the nebula fills the frame. GraXpert still does the noise reduction "
             "(--graxpert on uses it for both). Single-stack runs are unchanged.")
    if mixed:
        def total(group):
            t = [i["total"] for i in group]
            return f", {fmt_minutes(sum(t))} total" if all(t) else ""
        note(f"Input: {len(lp_infos)} LP stack(s){total(lp_infos)} and {len(bb_infos)} LP-off (broadband) "
             f"stack(s){total(bb_infos)}. "
             + ("The LP-off stacks give the natural colors and stars, the LP stacks add the glowing gas." if gas else
                "The LP stacks make the picture, the LP-off stacks give the stars their natural colors."))
        for i in infos:
            note("  " + describe(i))
    else:
        note(f"Input: {os.path.basename(src)} ({hdr.get('NAXIS1')}x{hdr.get('NAXIS2')}, FILTER={filt or 'none'})")
        if lp_infos and bb_infos:
            note("LP and LP-off stacks averaged as one (--blend off), like older versions. "
                 "Color is calibrated as LP data, so stars and dust are less natural than with the blend.")

    core_info = stack_info(core_src) if core_src else None

    # 0. Several files: line them all up on one night's stars and crop to the shared area ---------------
    aligned = {}
    if len(srcs) > 1:
        # reference night: the longest night of the base image's filter, so that one keeps its own pixels
        pool = (bb_infos if gas else lp_infos) if mixed else infos
        ref = max(pool, key=lambda i: i["total"] or 0)
        infos = [ref] + [i for i in infos if i is not ref]
        say(f"0/7 Lining up {len(srcs)} nights on their stars")
        names, kept = align_nights(S, wd, infos, note)
        aligned = {i["path"]: n for i, n in zip(kept, names)}
        infos = kept
        lp_infos = [i for i in infos if is_lp(i)]
        bb_infos = [i for i in infos if not is_lp(i)]
        if mixed and not (lp_infos and bb_infos):
            mixed = gas = False
            note("WARNING: every stack of one filter was left out above, so there is nothing to blend. "
                 "Processing the rest on its own.")

    def prepare_group(prefix, ginfos, tag, spcc_filter, trim=None):
        """Steps 0 to 3 for one group of stacks with the same filter.
        Returns (color FITS name, color ok, w, h, trim used)."""
        ghdr, _ = read_fits_header(ginfos[0]["path"])
        gsrc = ginfos[0]["path"]
        prepared = None
        if aligned:
            if len(ginfos) > 1:
                say(f"0/7 Combining {len(ginfos)} nights into one stack{tag}")
            prepared = stack_group(S, wd, [aligned[i["path"]] for i in ginfos], ginfos, args.equal_weights,
                                   note, prefix, tag)
        if core_info and (not mixed or is_lp(core_info) == is_lp(ginfos[0])):
            say(f"0/7 Blending the short-exposure stack into the bright core{tag}")
            if not prepared:
                shutil.copyfile(gsrc, os.path.join(wd, f"{prefix}00_main.fit"))
                prepared = f"{prefix}00_main"
            prepared = blend_core(S, wd, prepared, ginfos[0], core_info, note)
            if prepared == "00_hdr" and (args.hp is None or hp_auto):
                P["ghs_HP"] = min(P["ghs_HP"], CORE_GHS_HP)
                note(f"Highlight protection lowered to HP={P['ghs_HP']} so the recovered core keeps its detail")

        # 1. Copy, convert to 32-bit, trim stacking edges -------------------------------------------
        say(f"1/7 Preparing and trimming stacking edges{tag}")
        inp = f"{prefix}input"
        shutil.copyfile(os.path.join(wd, prepared + ".fit") if prepared else gsrc, os.path.join(wd, inp + ".fit"))
        w, h, left, right, top, bottom = trim or detect_edges(os.path.join(wd, inp + ".fit"))
        trim = (w, h, left, right, top, bottom)
        # Siril's crop y is measured from the top of the displayed image; FITS rows are stored bottom-up,
        # so the first stored rows ("bottom") are the bottom of the picture.
        cw, ch = w - left - right, h - top - bottom
        S.run(f"{prefix}prepare", [
            f'pm "${inp}$" -nosum',                # pixel math result is 32-bit float
            f"crop {left} {top} {cw} {ch}",
            f"save {prefix}01_crop",
        ])
        note(f"Edge trim{tag}: left {left}, right {right}, top {top}, bottom {bottom} px -> {cw}x{ch}")
        roworder = str(ghdr.get("ROWORDER", "")).strip().upper()
        do_flip = args.flip == "on" or (args.flip == "auto" and roworder != "BOTTOM-UP")
        if do_flip:
            S.run(f"{prefix}flip", [f"load {prefix}01_crop", "mirrorx", f"save {prefix}01_crop"])
            note(f"Orientation{tag}: flipped top to bottom so north is up (ROWORDER={roworder or 'not set'}; use --flip off to skip)")
        else:
            note(f"Orientation{tag}: unchanged (ROWORDER={roworder or 'not set'})")

        # 2. Background extraction --------------------------------------------------------------------
        say(f"2/7 Removing the light-pollution gradient{tag}")
        bge_name = None
        if gx_bge:
            bge_name = run_graxpert(gx_bge, os.path.join(wd, f"{prefix}01_crop.fit"), os.path.join(wd, f"{prefix}02_bge_gx"),
                                    ["-cmd", "background-extraction", "-correction", "Subtraction",
                                     "-smoothing", fmt(P["graxpert_smoothing"])], logdir, f"{prefix}background")
            if bge_name:
                S.run(f"{prefix}bge_graxpert_load", [f"load {bge_name}", f"save {prefix}02_bge"])
                note(f"Background{tag}: GraXpert AI, smoothing {P['graxpert_smoothing']}")
            else:
                note(f"Background{tag}: GraXpert failed, falling back to Siril (see logs/graxpert_{prefix}background.log)")
        if not bge_name:
            S.run(f"{prefix}bge_siril", [
                f"load {prefix}01_crop",
                f"subsky {P['subsky_degree']} -samples={P['subsky_samples']} -tolerance={fmt(P['subsky_tolerance'])}",
                f"save {prefix}02_bge",
            ])
            note(f"Background{tag}: Siril subsky, polynomial degree {P['subsky_degree']}")

        # 3. Plate solve + SPCC -----------------------------------------------------------------------
        if not spcc_filter:
            return f"{prefix}02_bge", True, cw, ch, trim
        say(f"3/7 Plate solving and photometric color calibration (SPCC){tag}")
        coords = coords_from_header(ghdr)
        ps = "platesolve"
        if coords:
            ps += f" {coords}"
        ps += f" -focal={fmt(focal)} -pixelsize={fmt(pixel)} -force"
        spcc = (f'spcc "-oscsensor={sensor}" "-oscfilter={spcc_filter}" "-whiteref={WHITE_REFERENCE}"')
        out = f"{prefix}03_color"
        ok, log = S.run(f"{prefix}color", [f"load {prefix}02_bge", ps, spcc, f"save {out}"], allow_fail=True)
        # Siril can exit with an error code after SPCC succeeded (on macOS its helper Python gets blocked),
        # so trust the log line and the saved file rather than the exit code.
        if not ok and "Color Calibration succeeded" in log and os.path.isfile(os.path.join(wd, out + ".fit")):
            ok = True
        if ok:
            note(f"Color{tag}: SPCC with sensor '{sensor}', filter '{spcc_filter}', white ref '{WHITE_REFERENCE}'")
        else:
            why = "plate solve failed" if "Plate solving failed" in log or "Cannot plate solve" in log else "SPCC failed"
            note(f"Color{tag}: {why}. Falling back to background-neutral color only (star colors NOT calibrated).")
            S.run(f"{prefix}color_fallback", [f"load {prefix}02_bge", f"save {out}"])
        return out, ok, cw, ch, trim

    if mixed and not gas:
        # The LP stack is processed exactly like a single LP stack (same SPCC, same everything); the LP-off
        # stack is calibrated with broadband SPCC only to read its star colors. Same trim keeps them lined up.
        lp_color, color_ok, cw, ch, trim = prepare_group("lp_", lp_infos, " (LP)", PRESETS["nebula"]["spcc_filter"])
        bb_color, bb_ok, _w, _h, _t = prepare_group("bb_", bb_infos, " (LP-off)", PRESETS["galaxy"]["spcc_filter"],
                                                    trim)
        if not bb_ok:
            note("WARNING: the LP-off image's SPCC failed, so its star colors are only roughly balanced.")
        say("3/7 Giving the stars their LP-off colors")
        cw, ch = transfer_star_colors(S, wd, lp_color, bb_color, note)
    elif mixed:
        bb_color, color_ok, cw, ch, trim = prepare_group("bb_", bb_infos, " (LP-off)", PRESETS["galaxy"]["spcc_filter"])
        # The LP stack needs no SPCC of its own: its colors are matched to the LP-off stars in the blend.
        # Same trim as the LP-off image, so the two stay lined up pixel for pixel.
        lp_color = prepare_group("lp_", lp_infos, " (LP)", None, trim)[0]
        say("3/7 Blending the LP light into the LP-off colors")
        cw, ch = blend_lp_color(S, wd, bb_color, lp_color, args.lp_strength, note)
    else:
        _c, color_ok, cw, ch, _t = prepare_group("", infos, "", P["spcc_filter"])

    # 4. Linear clean-up: green, deconvolution, noise --------------------------------------------------
    say("4/7 Linear clean-up")
    lines = ["load 03_color"]
    if P["rmgreen"]:
        lines.append("rmgreen 0")
        note("Green removal: SCNR average neutral")
    if args.deconv:
        lines += ["makepsf stars -sym", "rl -alpha=3000 -iters=10 -tv"]
        note("Deconvolution: Richardson-Lucy, PSF from stars, 10 iterations, TV regularisation")
    lines.append("save 04_pre")
    strong = args.denoise == "strong"
    siril_dn = f"denoise -mod={fmt(P['denoise_mod'])}"
    siril_dn_note = f"Siril NL-Bayes, mod {P['denoise_mod']}" + (" (strong)" if strong else "")
    denoise_done = args.denoise == "off"
    if denoise_done:
        note("Noise reduction: off")
    if not denoise_done and not gx:
        lines.append(siril_dn)
        note(f"Noise reduction: {siril_dn_note}")
        denoise_done = True
    lines.append("save 04_linear")
    S.run("linear", lines)
    if not denoise_done:
        dn = run_graxpert(gx, os.path.join(wd, "04_linear.fit"), os.path.join(wd, "04_linear_gxdn"),
                          ["-cmd", "denoising", "-strength", fmt(P["graxpert_denoise_strength"])], logdir, "denoise")
        if dn:
            S.run("denoise_graxpert_load", [f"load {dn}", "save 04_linear"])
            note(f"Noise reduction: GraXpert AI, strength {P['graxpert_denoise_strength']}" + (" (strong)" if strong else ""))
        else:
            S.run("denoise_siril", ["load 04_linear", siril_dn, "save 04_linear"])
            note(f"Noise reduction: GraXpert denoise unavailable, used {siril_dn_note}")
    if args.denoise != "off":
        # Denoisers treat the flat, saturated tops of bright stars as defects and fill them in, which leaves
        # dark holes or rings in star cores. Bright areas have almost no visible noise, so blend the original
        # back in there, fading in smoothly between the two levels below.
        _, plog = S.run("pre_stats", ["load 04_pre", "stat"])
        pst = parse_stats(plog)[-1]
        sat = max(v[2] for v in pst.values())
        sky = max(v[0] for v in pst.values())
        lo = max(DENOISE_PROTECT[0] * sat, sky + 0.5 * (sat - sky))
        hi = max(DENOISE_PROTECT[1] * sat, lo + 0.01)
        S.run("denoise_protect", [
            "load 04_linear",
            f'pm "$04_pre$*min(1,max(0,($04_pre$-{fmt(lo)})/{fmt(hi - lo)})) + '
            f'$04_linear$*(1-min(1,max(0,($04_pre$-{fmt(lo)})/{fmt(hi - lo)})))" -nosum',
            "save 04_linear",
        ])
        note(f"Saturated star cores protected from noise reduction (original data above {hi:.3f}, "
             f"blended from {lo:.3f}, clipping level {sat:.3f})")

    # 5. Optional StarNet ------------------------------------------------------------------------------
    use_starnet = False
    if args.starnet == "off":
        say("5/7 StarNet switched off (--starnet off)")
        note("Stars: StarNet switched off, so the stars stay in the image and the stretch protects them")
    else:
        pre = []
        if args.starnet != "auto":
            pre.append(f'set "core.starnet_exe={args.starnet}"')
        _, glog = S.run("starnet_check", pre + ["get core.starnet_exe"], allow_fail=True)
        m = re.search(r"core\.starnet_exe = (.*)", glog)
        sn_path = m.group(1).strip() if m else ""
        if sn_path and sn_path not in ("(not set)", "(null)", "''", '""'):
            say("5/7 Removing stars with StarNet (soft stars)")
            ok, _ = S.run("starnet", ["load 04_linear", "starnet -stretch", "save 05_starless"], allow_fail=True)
            if ok and glob.glob(os.path.join(wd, "starmask_04_linear.*")):
                use_starnet = True
                note("Stars: StarNet took them out, so the nebula is stretched on its own; "
                     "the stars go back smaller and softer at the end")
            else:
                say("    StarNet did not run, so the stars stay in the image. The log is in work/logs.")
                note(f"Stars: StarNet is set ({sn_path}) but did not run, so the stars stay in the image "
                     "(see the starnet log in work/logs)")
        else:
            say("5/7 Soft stars skipped: StarNet isn't set up on this computer "
                "(the README section 'Soft stars with StarNet' shows how)")
            note("Stars: StarNet isn't set up, so the stars stay in the image and the stretch protects them. "
                 "The README section 'Soft stars with StarNet' shows how to turn soft stars on.")

    # 6. Stretch ---------------------------------------------------------------------------------------
    say("6/7 Stretching, background and saturation")
    base = "05_starless" if use_starnet else "04_linear"
    if use_starnet and mixed and not gas and args.denoise != "off" and CHROMA_NR_SIGMA > 0:
        # color noise: keep each pixel's brightness, blur only its color a little, so the sky has no colored
        # speckles. Done on the starless image, so star colors are not touched.
        cl = [f"load {base}", "split cn_r cn_g cn_b", 'pm "($cn_r$+$cn_g$+$cn_b$)/3" -nosum', "save cn_l"]
        for c in "rgb":
            cl += [f'pm "$cn_{c}$-$cn_l$" -nosum', f"gauss {fmt(CHROMA_NR_SIGMA)}", f"save cn_d{c}",
                   f'pm "max(0,$cn_l$+$cn_d{c}$)" -nosum', f"save cn_o{c}"]
        cl += ["rgbcomp cn_or cn_og cn_ob -out=05_cnr -nosum", "load 05_cnr", "icc_assign working", "save 05_cnr"]
        S.run("chroma_nr", cl)
        base = "05_cnr"
        note(f"Color noise: colors blurred over {fmt(CHROMA_NR_SIGMA)} px on the starless image (brightness and "
             "detail kept), so the background has no colored speckles")
    # remove the sky pedestal first, so the stretch works on the faint signal and not on the offset
    _, slog = S.run("stats_linear", [f"load {base}", "stat", "load 04_linear", "stat", "load 04_pre", "stat"])
    sts = parse_stats(slog)
    st, st_lin, st_pre = sts[0], sts[-2], sts[-1]
    noise = sum(v[1] for v in st.values()) / len(st)
    # Black points are placed a few noise sigmas below the sky. Two things shrink the measured noise without
    # removing streaks and blotches (walking noise): StarNet's smooth starless image and --denoise strong.
    # Black points then use the noise of the normal denoised image with stars, so neither clips the
    # background harder or blows up the stretch.
    noise_ref = sum(v[1] for v in st_lin.values()) / len(st_lin)
    if args.denoise == "strong":
        noise_pre = sum(v[1] for v in st_pre.values()) / len(st_pre)
        noise_ref = max(noise_ref, STRONG_DENOISE["black_point_noise_keep"] * noise_pre)
    nr = max(1.0, noise_ref / noise) if noise > 0 else 1.0
    lin_bp = max(0.0, min(v[0] for v in st.values()) - P["linear_bp_sigma"] * noise * nr)
    _, blog = S.run("linear_blackpoint", [f"load {base}", f"linstretch -BP={lin_bp:.6f}", "save 05_bp", "stat"])
    base = "05_bp"
    st = parse_stats(blog)[-1]
    bg = lum_median(st)
    noise = sum(v[1] for v in st.values()) / len(st)
    sp = max(0.0, bg - 0.5 * noise)
    note(f"Linear black point: {lin_bp:.5f} (sky pedestal removed, background kept {P['linear_bp_sigma']} sigma above zero)")

    # Highlight protection (GHS HP): above HP the stretch turns into a gentle straight line, so star halos and
    # the brightest nebula keep their gradations instead of piling up at pure white.
    if not hp_auto:
        hp = P["ghs_HP"]
        hp_how = "fixed with --hp" if args.hp is not None else "preset"
    else:
        pct = P["ghs_hp_percentile"]
        p_lum = luminance_percentile(os.path.join(wd, base + ".fit"), pct)
        hp = min(P["ghs_HP"], max(p_lum, sp + 20 * noise, 0.01))
        hp_how = (f"automatic: the brightest {100 - pct:g} % of the image starts at {p_lum:.4f}"
                  + (f", capped at {P['ghs_HP']}" if hp == P["ghs_HP"] and p_lum > hp else ""))
    hp = min(1.0, max(hp, sp + 0.005))
    ghs = f"-B={fmt(P['ghs_B'])} -SP={sp:.6f} -HP={hp:.6f} -human"

    probe = []
    for d in GHS_D_PROBES:
        probe += [f"load {base}", f"ght -D={fmt(d)} {ghs}", "stat"]
    _, plog = S.run("stretch_probe", probe)
    pst = parse_stats(plog)
    best_d, best_err = GHS_D_PROBES[0], 9.0
    for d, s in zip(GHS_D_PROBES, pst):
        err = abs(lum_median(s) - P["stretch_bg_target"])
        if err < best_err:
            best_d, best_err = d, err

    _, s2log = S.run("stretch", [f"load {base}", f"ght -D={fmt(best_d)} {ghs}", "save 06_stretched", "stat"])
    st2 = parse_stats(s2log)[-1]
    note(f"Stretch: GHS D={fmt(best_d)}, B={P['ghs_B']}, SP={sp:.4f}, HP={hp:.4f} ({hp_how}), luminance weighted")

    tone = ["load 06_stretched"]
    target = P["final_bg_target"]
    if color_ok:
        bgm = lum_median(st2)
        nz = sum(v[1] for v in st2.values()) / len(st2)
        lo = max(0.0, min(min(v[0] for v in st2.values()) - P["black_point_sigma"] * nz * nr, bgm * 0.9))
        mid = mtf_mid((bgm - lo) / (1 - lo), target)
        tone.append(f"mtf {lo:.6f} {mid:.6f} 1")
        note(f"Background: black point {lo:.4f}, midtone {mid:.4f}, linked (keeps SPCC balance), target {target:g}")
    else:
        for chan in ("R", "G", "B"):
            m_, n_, _x = st2[chan]
            lo = max(0.0, min(m_ - P["black_point_sigma"] * n_ * nr, m_ * 0.9))
            mid = mtf_mid((m_ - lo) / (1 - lo), target)
            tone.append(f"mtf {lo:.6f} {mid:.6f} 1 {chan}")
        note(f"Background: neutralised per channel to {target:g} (fallback, no SPCC)")
    tone.append(f"satu {fmt(P['saturation'])} {fmt(P['saturation_bg_factor'])}")
    note(f"Saturation: +{int(round(P['saturation'] * 100))} %, background protected (factor {P['saturation_bg_factor']})")
    tone.append("save 07_tone")
    S.run("tone", tone)

    if use_starnet:
        # stars: their own gentler stretch with strong highlight protection, a slight blur that softens hard
        # edges, a little dimming, and a faint wide glow, then screen-blended onto the nebula
        sd = best_d * P["starnet_star_strength"]
        lines = ["load starmask_04_linear",
                 f"ght -D={fmt(sd)} -B={fmt(P['ghs_B'])} -SP=0 -HP={fmt(P['star_ghs_HP'])} -human",
                 "save 07_stars_raw"]
        soft = "07_stars_raw"
        if P["star_soften_px"] > 0:
            lines += [f"gauss {fmt(P['star_soften_px'])}", "save 07_stars_soft"]
            soft = "07_stars_soft"
        layer = f"${soft}$*{fmt(P['star_brightness'])}"
        if P["star_glow"] > 0:
            lines += ["load 07_stars_raw", f"gauss {fmt(P['star_glow_px'])}", "save 07_stars_glow"]
            layer = f"~((~({layer}))*(~($07_stars_glow$*{fmt(P['star_glow'])})))"
        lines += [f'pm "{layer}" -nosum', "save 07_stars",
                  'pm "~((~$07_tone$)*(~$07_stars$))" -nosum',
                  "icc_assign working",          # pixel math output has no color profile; the exports need one
                  "save 08_final"]
        S.run("stars", lines)
        note(f"Stars: GHS D={fmt(sd)}, HP={P['star_ghs_HP']}, softened {P['star_soften_px']} px, "
             f"brightness {P['star_brightness']}, glow {P['star_glow']} over {P['star_glow_px']} px, screen-blended back")
    else:
        S.run("final", ["load 07_tone", "save 08_final"])

    # 7. Exports ---------------------------------------------------------------------------------------
    say("7/7 Exporting")
    _, flog = S.run("final_stats", ["load 08_final", "stat"])
    fst = parse_stats(flog)[-1]
    fbg = lum_median(fst)

    # print TIFF: lift the shadows slightly, full resolution, sRGB, 16-bit
    pmid = mtf_mid(fbg, P["print_bg_target"])
    print_name = f"{name}_print_16bit"
    S.run("export_print", ["load 08_final", f"mtf 0 {pmid:.6f} 1", "icc_convert_to sRGB relative",
                           f"savetif ../{print_name}"])
    note(f"Print TIFF: shadows lifted (background {fbg:.3f} -> {P['print_bg_target']}), sRGB, 16-bit, {cw}x{ch}")

    # social JPG: centred 4:5 crop, 1080x1350, sRGB
    if cw / ch > 0.8:
        sh = ch - (ch % 5)
        sw = sh * 4 // 5
    else:
        sw = cw - (cw % 4)
        sh = sw * 5 // 4
    sx, sy = (cw - sw) // 2, (ch - sh) // 2
    social_name = f"{name}_social_4x5"
    S.run("export_social", ["load 08_final", f"crop {sx} {sy} {sw} {sh}",
                            f"resample -width={SOCIAL_W} -interp=lanczos4",
                            "icc_convert_to sRGB relative", f"savejpg ../{social_name} {JPG_QUALITY}"])
    note(f"Social JPG: centred 4:5 crop {sw}x{sh} -> {SOCIAL_W}x{SOCIAL_H}, sRGB, quality {JPG_QUALITY}")

    # FITS for SyQon / further editing
    shutil.copyfile(os.path.join(wd, "04_linear.fit"), os.path.join(outdir, f"{name}_linear_calibrated.fit"))
    shutil.copyfile(os.path.join(wd, "08_final.fit"), os.path.join(outdir, f"{name}_final.fit"))

    # report
    rep = os.path.join(outdir, f"{name}_report.md")
    with open(rep, "w") as f:
        f.write(f"# Seestar Flow report: {name}\n\n")
        f.write(f"Run {datetime.datetime.now():%Y-%m-%d %H:%M}. Preset: {label}. Sensor: {sensor}.\n\n")
        f.write("\n".join(f"- {r}" for r in report) + "\n\n")
        if not color_ok:
            f.write("**Color was not photometrically calibrated** (see work/logs/*color*.log). "
                    "Rerun when online, or install Siril's local Gaia catalogues.\n")
    if not args.keep_work:
        shutil.rmtree(wd, ignore_errors=True)
    say(f"\nDone. Files are in: {outdir}")
    for fn in sorted(os.listdir(outdir)):
        if fn != "work":
            say(f"  {fn}")
    if not color_ok:
        say("\nNote: color fell back to background-only neutralisation. See the report.")


if __name__ == "__main__":
    try:
        main()
    except FlowError as e:
        say(f"\nStopped: {e}")
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
