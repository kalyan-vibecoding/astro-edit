#!/usr/bin/env python3
"""
Seestar Flow: one-command Siril processing for a stacked Seestar FITS.

    python3 seestar_flow.py Stacked_M42.fit                 # preset picked from the FITS FILTER keyword
    python3 seestar_flow.py Stacked_M42.fit --preset nebula # emission nebula shot with the LP filter
    python3 seestar_flow.py Stacked_M33.fit --preset galaxy # galaxy, cluster or anything without the LP filter
    python3 seestar_flow.py night1.fit night2.fit night3.fit  # several nights of one target, combined first
    python3 seestar_flow.py Stacked_M42_20s.fit --core Stacked_M42_10s.fit  # short stack fills the clipped core

Needs Siril 1.4.0 or newer (tested with 1.4.2). Uses only the Python standard library,
so the Mac's own python3 is enough (macOS blocks Siril's bundled one).

Steps, in order:
  0. Only when asked: combine several nightly stacks (star registration, weighted by frame count),
     then blend a short-exposure stack into the clipped core (HDR style, on linear data).
  1. Copy the file, convert to 32-bit, trim the ragged stacking edges.
  2. Background (light pollution gradient) removal: GraXpert AI if installed, else Siril subsky.
  3. Plate solve + SPCC (photometric color calibration against Gaia star spectra).
  4. Optional green removal, optional deconvolution, noise reduction (GraXpert or Siril).
  5. Optional StarNet star removal so the nebula and the stars are stretched separately.
  6. Stretch with GHS, set a neutral dark-gray background, gentle saturation.
  7. Exports: 4:5 1080x1350 sRGB JPG for social, full-size 16-bit TIFF with lifted shadows for print,
     plus the calibrated linear FITS and the final FITS for SyQon or Lightroom work.

Every value you might want to change is in PRESETS below.
"""

import argparse
import datetime
import glob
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
        "stretch_bg_target": 0.10,             # where the GHS stretch should put the background (0..1)
        "final_bg_target": 0.11,               # final background level: neutral dark gray
        "black_point_sigma": 3.0,              # black point = background minus this many noise sigmas
        "saturation": 0.30,                    # +30 % saturation
        "saturation_bg_factor": 1.5,           # only pixels brighter than 1.5 x (median + sigma) get saturated
        "starnet_star_strength": 0.75,         # with StarNet: stars get 75 % of the nebula's stretch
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
        "stretch_bg_target": 0.09,
        "final_bg_target": 0.10,
        "black_point_sigma": 3.0,
        "saturation": 0.25,
        "saturation_bg_factor": 1.5,
        "starnet_star_strength": 0.8,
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
SEESTAR_NAME_RE = re.compile(r"Stacked_(\d+)_(.+?)_(\d+(?:\.\d+)?)s_([A-Za-z0-9]+)(?:_|\.|$)", re.I)


def stack_info(path):
    """What we know about one stacked file: frames, target, sub exposure, filter, and where each came from."""
    hdr, _ = read_fits_header(path)
    base = os.path.basename(path)
    info = {"path": path, "name": base, "hdr": hdr, "frames": None, "frames_from": None,
            "target": None, "exp": None, "filter": None}
    m = SEESTAR_NAME_RE.search(base)
    if m:
        info.update(frames=int(m.group(1)), frames_from="file name", target=m.group(2).strip(),
                    exp=float(m.group(3)), filter=m.group(4).upper())
    if not info["frames"]:
        for key in ("STACKCNT", "NCOMBINE", "NSTACK"):
            v = hdr.get(key)
            if isinstance(v, (int, float)) and v >= 1:
                info.update(frames=int(v), frames_from=f"FITS header {key}")
                break
    if not info["target"]:
        info["target"] = str(hdr.get("OBJECT", "")).strip() or None
    if not info["filter"]:
        info["filter"] = str(hdr.get("FILTER", "")).strip().upper() or None
    return info


def _same(values):
    vals = {re.sub(r"\s+", "", str(v)).upper() for v in values if v not in (None, "")}
    return len(vals) <= 1


def describe(info):
    bits = [f"{info['frames']} frames ({info['frames_from']})" if info["frames"] else "frame count unknown"]
    if info["exp"]:
        bits.append(f"{fmt(info['exp'])} s subs")
    if info["filter"]:
        bits.append(f"filter {info['filter']}")
    return f"{info['name']}: " + ", ".join(bits)


def combine_nights(S, wd, infos, equal_weights, note):
    """Register several nightly stacks on their stars and average them, weighted by frame count.
    Returns the name (in wd) of the combined linear 32-bit FITS."""
    for what, key in (("targets", "target"), ("sub exposures", "exp"), ("filters", "filter")):
        if not _same(i[key] for i in infos):
            vals = ", ".join(str(i[key]) for i in infos)
            note(f"WARNING: the files have different {what} ({vals}). Combining anyway; check the result.")
    known = all(i["frames"] for i in infos)
    use_weights = known and not equal_weights and len({i["frames"] for i in infos}) > 1
    for i in infos:
        note("Night " + describe(i))
    if equal_weights:
        note("Weights: equal (--equal-weights)")
    elif not known:
        note("Weights: equal, because the frame count of at least one file is unknown")
    elif use_weights:
        tot = sum(i["frames"] for i in infos)
        note("Weights: by frame count (" + ", ".join(f"{100 * i['frames'] / tot:.0f} %" for i in infos) + ")")

    d = os.path.join(wd, "nights")
    os.makedirs(d)
    lines = ["set32bits", "cd nights"]
    for k, info in enumerate(infos, 1):
        shutil.copyfile(info["path"], os.path.join(d, f"n{k:02d}.fit"))
        lines += [f"load n{k:02d}", f"update_key STACKCNT {info['frames'] if use_weights else 1}", f"save n{k:02d}"]
    rej = "w 3 3" if len(infos) >= 3 else "none"
    weight = " -weight=nbstack" if use_weights else ""
    lines += [
        "link night",
        "register night -2pass",                       # picks the best night as reference, matches stars
        "seqapplyreg night -framing=min -interp=lanczos4",  # keep only the area all nights share
        f"stack r_night rej {rej} -norm=addscale{weight} -32b -out=../00_combined",
    ]
    ok, log = S.run("combine_nights", lines, allow_fail=True)
    if not os.path.isfile(os.path.join(wd, "00_combined.fit")):
        tail = "\n".join(l for l in log.splitlines() if l.startswith("log:"))[-1200:]
        raise FlowError("Combining the nights failed (registration or stacking). Last lines:\n" + tail)
    m = re.search(r"(\d+) images have been stacked", log)
    n = int(m.group(1)) if m else len(infos)
    if n < len(infos):
        note(f"WARNING: only {n} of {len(infos)} nights could be matched on stars and were combined.")
    m = re.search(r"Saving FITS: file \.\./00_combined\.fit, \d layer\(s\), (\d+)x(\d+)", log)
    size = f", common area {m.group(1)}x{m.group(2)} px" if m else ""
    note(f"Combined {n} nights: star registration, additive+scale normalization, "
         f"{'winsorized rejection' if rej != 'none' else 'no rejection'}{size}")
    return "00_combined"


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
                    help="with several nights, give every night the same weight instead of weighting by frame count")
    ap.add_argument("--preset", choices=["auto", "nebula", "galaxy"], default="auto",
                    help="auto picks nebula when the FITS FILTER says LP, else galaxy")
    ap.add_argument("--name", help="name used for the output files (default: OBJECT keyword or file name)")
    ap.add_argument("--outdir", help="output folder (default: <input name>_siril_flow next to the input)")
    ap.add_argument("--siril", help="path to siril-cli (found automatically on a Mac)")
    ap.add_argument("--sensor", help=f"SPCC sensor name (default from the FITS INSTRUME, else '{DEFAULT_SENSOR}')")
    ap.add_argument("--graxpert", default="auto", help="'auto', 'off', or the path to the GraXpert executable")
    ap.add_argument("--starnet", default="auto",
                    help="'auto' uses StarNet if its path is set in Siril Preferences, 'off', or a path to set it")
    ap.add_argument("--deconv", action="store_true", help="add a mild Richardson-Lucy deconvolution (sharpening)")
    ap.add_argument("--no-denoise", action="store_true", help="skip noise reduction")
    ap.add_argument("--saturation", type=float, help="override the preset saturation (0.3 = +30 %%)")
    ap.add_argument("--background", type=float, help="override the final background level (0.11 = dark gray)")
    ap.add_argument("--hp", type=float,
                    help="override GHS highlight protection (lower keeps bright cores and stars from turning white, e.g. 0.6)")
    ap.add_argument("--flip", choices=["auto", "on", "off"], default="auto",
                    help="flip top to bottom so north is up; 'auto' flips unless the FITS says ROWORDER=BOTTOM-UP. Use 'off' for files stacked in Siril")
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
    src = srcs[0]
    hdr, _ = read_fits_header(src)        # orientation, filter and pointing come from the first main stack

    filt = str(hdr.get("FILTER", "")).upper()
    preset_name = args.preset
    if preset_name == "auto":
        preset_name = "nebula" if "LP" in filt else "galaxy"
    P = dict(PRESETS[preset_name])
    if args.saturation is not None:
        P["saturation"] = args.saturation
    if args.background is not None:
        P["final_bg_target"] = args.background
    if args.hp is not None:
        P["ghs_HP"] = args.hp

    inst = str(hdr.get("INSTRUME", "")) + " " + str(hdr.get("TELESCOP", ""))
    sensor = args.sensor or ("ZWO Seestar S30" if "S30" in inst else DEFAULT_SENSOR)
    focal = float(hdr.get("FOCALLEN") or DEFAULT_FOCAL_MM)
    pixel = float(hdr.get("XPIXSZ") or DEFAULT_PIXEL_UM)
    coords = coords_from_header(hdr)

    stem = os.path.splitext(os.path.basename(src))[0]
    infos = [stack_info(p) for p in srcs]
    name = args.name or str(hdr.get("OBJECT", "")).strip() or infos[0]["target"] or stem
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") or "image"
    default_out = f"{stem}_siril_flow" if len(srcs) == 1 else f"{stem}_{len(srcs)}nights_siril_flow"
    outdir = os.path.abspath(args.outdir or os.path.join(os.path.dirname(src), default_out))
    wd = os.path.join(outdir, "work")
    logdir = os.path.join(wd, "logs")
    os.makedirs(logdir, exist_ok=True)

    siril_exe = find_exe(args.siril, MAC_SIRIL_CLI, ["siril-cli"])
    if not siril_exe:
        raise FlowError("siril-cli not found. Install Siril 1.4 in /Applications, or pass --siril /path/to/siril-cli")
    gx = None
    if args.graxpert != "off":
        gx = find_exe(None if args.graxpert == "auto" else args.graxpert, MAC_GRAXPERT, ["GraXpert", "graxpert"])

    S = Siril(siril_exe, wd, logdir)
    report = []

    def note(line):
        report.append(line)
        say("  " + line)

    say(f"Seestar Flow: {name}  |  preset: {P['label']}  |  sensor: {sensor}")
    note(f"Input: {os.path.basename(src)} ({hdr.get('NAXIS1')}x{hdr.get('NAXIS2')}, FILTER={filt or 'none'})")

    # 0. Optional: combine several nights, blend a short-exposure core -----------------------------------
    prepared = None
    if len(srcs) > 1:
        say(f"0/7 Combining {len(srcs)} nights into one stack")
        prepared = combine_nights(S, wd, infos, args.equal_weights, note)
    if core_src:
        say("0/7 Blending the short-exposure stack into the bright core")
        if not prepared:
            shutil.copyfile(src, os.path.join(wd, "00_main.fit"))
            prepared = "00_main"
        prepared = blend_core(S, wd, prepared, infos[0], stack_info(core_src), note)
        if prepared == "00_hdr" and args.hp is None:
            P["ghs_HP"] = min(P["ghs_HP"], CORE_GHS_HP)
            note(f"Highlight protection lowered to HP={P['ghs_HP']} so the recovered core keeps its detail")

    # 1. Copy, convert to 32-bit, trim stacking edges ---------------------------------------------
    say("1/7 Preparing and trimming stacking edges")
    shutil.copyfile(os.path.join(wd, prepared + ".fit") if prepared else src, os.path.join(wd, "input.fit"))
    w, h, left, right, top, bottom = detect_edges(os.path.join(wd, "input.fit"))
    # Siril's crop y is measured from the top of the displayed image; FITS rows are stored bottom-up,
    # so the first stored rows ("bottom") are the bottom of the picture.
    cw, ch = w - left - right, h - top - bottom
    S.run("prepare", [
        'pm "$input$" -nosum',                 # pixel math result is 32-bit float
        f"crop {left} {top} {cw} {ch}",
        "save 01_crop",
    ])
    note(f"Edge trim: left {left}, right {right}, top {top}, bottom {bottom} px -> {cw}x{ch}")
    roworder = str(hdr.get("ROWORDER", "")).strip().upper()
    is_seestar = "SEESTAR" in inst.upper()
    do_flip = args.flip == "on" or (args.flip == "auto" and roworder != "BOTTOM-UP")
    if do_flip:
        S.run("flip", ["load 01_crop", "mirrorx", "save 01_crop"])
        note(f"Orientation: flipped top to bottom so north is up (ROWORDER={roworder or 'not set'}; use --flip off to skip)")
    else:
        note(f"Orientation: unchanged (ROWORDER={roworder or 'not set'})")

    # 2. Background extraction ----------------------------------------------------------------------
    say("2/7 Removing the light-pollution gradient")
    bge_name = None
    if gx:
        bge_name = run_graxpert(gx, os.path.join(wd, "01_crop.fit"), os.path.join(wd, "02_bge_gx"),
                                ["-cmd", "background-extraction", "-correction", "Subtraction",
                                 "-smoothing", fmt(P["graxpert_smoothing"])], logdir, "background")
        if bge_name:
            S.run("bge_graxpert_load", [f"load {bge_name}", "save 02_bge"])
            note(f"Background: GraXpert AI, smoothing {P['graxpert_smoothing']}")
        else:
            note("Background: GraXpert failed, falling back to Siril (see logs/graxpert_background.log)")
    if not bge_name:
        S.run("bge_siril", [
            "load 01_crop",
            f"subsky {P['subsky_degree']} -samples={P['subsky_samples']} -tolerance={fmt(P['subsky_tolerance'])}",
            "save 02_bge",
        ])
        note(f"Background: Siril subsky, polynomial degree {P['subsky_degree']}")

    # 3. Plate solve + SPCC -------------------------------------------------------------------------
    say("3/7 Plate solving and photometric color calibration (SPCC)")
    ps = "platesolve"
    if coords:
        ps += f" {coords}"
    ps += f" -focal={fmt(focal)} -pixelsize={fmt(pixel)} -force"
    spcc = (f'spcc "-oscsensor={sensor}" "-oscfilter={P["spcc_filter"]}" "-whiteref={WHITE_REFERENCE}"')
    ok, log = S.run("color", ["load 02_bge", ps, spcc, "save 03_color"], allow_fail=True)
    # Siril can exit with an error code after SPCC succeeded (on macOS its helper Python gets blocked),
    # so trust the log line and the saved file rather than the exit code.
    if not ok and "Color Calibration succeeded" in log and os.path.isfile(os.path.join(wd, "03_color.fit")):
        ok = True
    color_ok = ok
    if ok:
        note(f"Color: SPCC with sensor '{sensor}', filter '{P['spcc_filter']}', white ref '{WHITE_REFERENCE}'")
    else:
        why = "plate solve failed" if "Plate solving failed" in log or "Cannot plate solve" in log else "SPCC failed"
        note(f"Color: {why}. Falling back to background-neutral color only (star colors NOT calibrated).")
        S.run("color_fallback", ["load 02_bge", "save 03_color"])

    # 4. Linear clean-up: green, deconvolution, noise --------------------------------------------------
    say("4/7 Linear clean-up")
    lines = ["load 03_color"]
    if P["rmgreen"]:
        lines.append("rmgreen 0")
        note("Green removal: SCNR average neutral")
    if args.deconv:
        lines += ["makepsf stars -sym", "rl -alpha=3000 -iters=10 -tv"]
        note("Deconvolution: Richardson-Lucy, PSF from stars, 10 iterations, TV regularisation")
    denoise_done = args.no_denoise
    if not args.no_denoise and not gx:
        lines.append(f"denoise -mod={fmt(P['denoise_mod'])}")
        note(f"Noise reduction: Siril NL-Bayes, mod {P['denoise_mod']}")
        denoise_done = True
    lines.append("save 04_linear")
    S.run("linear", lines)
    if not denoise_done:
        dn = run_graxpert(gx, os.path.join(wd, "04_linear.fit"), os.path.join(wd, "04_linear_gxdn"),
                          ["-cmd", "denoising", "-strength", fmt(P["graxpert_denoise_strength"])], logdir, "denoise")
        if dn:
            S.run("denoise_graxpert_load", [f"load {dn}", "save 04_linear"])
            note(f"Noise reduction: GraXpert AI, strength {P['graxpert_denoise_strength']}")
        else:
            S.run("denoise_siril", ["load 04_linear", f"denoise -mod={fmt(P['denoise_mod'])}", "save 04_linear"])
            note(f"Noise reduction: GraXpert denoise unavailable, used Siril NL-Bayes, mod {P['denoise_mod']}")

    # 5. Optional StarNet ------------------------------------------------------------------------------
    use_starnet = False
    if args.starnet != "off":
        pre = []
        if args.starnet != "auto":
            pre.append(f'set "core.starnet_exe={args.starnet}"')
        _, glog = S.run("starnet_check", pre + ["get core.starnet_exe"], allow_fail=True)
        m = re.search(r"core\.starnet_exe = (.+)", glog)
        if m and "(not set)" not in m.group(1):
            say("5/7 Removing stars with StarNet")
            ok, _ = S.run("starnet", ["load 04_linear", "starnet -stretch", "save 05_starless"], allow_fail=True)
            if ok and glob.glob(os.path.join(wd, "starmask_04_linear.*")):
                use_starnet = True
                note("Stars: StarNet, nebula and stars stretched separately, then screen-blended")
            else:
                note("Stars: StarNet failed, continuing with stars in the image")
    if not use_starnet:
        say("5/7 StarNet not used (not set in Siril Preferences, or switched off)")

    # 6. Stretch ---------------------------------------------------------------------------------------
    say("6/7 Stretching, background and saturation")
    base = "05_starless" if use_starnet else "04_linear"
    # remove the sky pedestal first, so the stretch works on the faint signal and not on the offset
    _, slog = S.run("stats_linear", [f"load {base}", "stat"])
    st = parse_stats(slog)[0]
    noise = sum(v[1] for v in st.values()) / len(st)
    lin_bp = max(0.0, min(v[0] for v in st.values()) - P["linear_bp_sigma"] * noise)
    _, blog = S.run("linear_blackpoint", [f"load {base}", f"linstretch -BP={lin_bp:.6f}", "save 05_bp", "stat"])
    base = "05_bp"
    st = parse_stats(blog)[-1]
    bg = lum_median(st)
    noise = sum(v[1] for v in st.values()) / len(st)
    sp = max(0.0, bg - 0.5 * noise)
    note(f"Linear black point: {lin_bp:.5f} (sky pedestal removed, background kept {P['linear_bp_sigma']} sigma above zero)")
    ghs = f"-B={fmt(P['ghs_B'])} -SP={sp:.6f} -HP={fmt(P['ghs_HP'])} -human"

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
    note(f"Stretch: GHS D={fmt(best_d)}, B={P['ghs_B']}, SP={sp:.4f}, HP={P['ghs_HP']} (luminance weighted)")

    tone = ["load 06_stretched"]
    target = P["final_bg_target"]
    if color_ok:
        bgm = lum_median(st2)
        nz = sum(v[1] for v in st2.values()) / len(st2)
        lo = max(0.0, min(min(v[0] for v in st2.values()) - P["black_point_sigma"] * nz, bgm * 0.9))
        mid = mtf_mid((bgm - lo) / (1 - lo), target)
        tone.append(f"mtf {lo:.6f} {mid:.6f} 1")
        note(f"Background: black point {lo:.4f}, midtone {mid:.4f}, linked (keeps SPCC balance), target {target}")
    else:
        for chan in ("R", "G", "B"):
            m_, n_, _x = st2[chan]
            lo = max(0.0, min(m_ - P["black_point_sigma"] * n_, m_ * 0.9))
            mid = mtf_mid((m_ - lo) / (1 - lo), target)
            tone.append(f"mtf {lo:.6f} {mid:.6f} 1 {chan}")
        note(f"Background: neutralised per channel to {target} (fallback, no SPCC)")
    tone.append(f"satu {fmt(P['saturation'])} {fmt(P['saturation_bg_factor'])}")
    note(f"Saturation: +{int(round(P['saturation'] * 100))} %, background protected (factor {P['saturation_bg_factor']})")
    tone.append("save 07_tone")
    S.run("tone", tone)

    if use_starnet:
        sd = best_d * P["starnet_star_strength"]
        S.run("stars", [
            "load starmask_04_linear",
            f"ght -D={fmt(sd)} -B={fmt(P['ghs_B'])} -SP=0 -HP=0.6 -human",
            "save 07_stars",
            'pm "~((~$07_tone$)*(~$07_stars$))" -nosum',
            "save 08_final",
        ])
        note(f"Stars: GHS D={fmt(sd)}, screen-blended back")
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
        f.write(f"Run {datetime.datetime.now():%Y-%m-%d %H:%M}. Preset: {P['label']}. Sensor: {sensor}.\n\n")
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
