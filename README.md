# Seestar Flow: one-click Siril processing

Seestar Flow takes one stacked Seestar FITS, or several nights of the same target, and gives you finished files, with no Siril menus to click. It runs Siril in the background and follows the same recipe we use by hand: trim, gradient removal, plate solve, SPCC color calibration, noise reduction, a gentle stretch, a neutral dark-gray background, light saturation, and two exports.

## What's new (Dec 28)

- **Bright stars stay round glows.** The GHS stretch now sets its highlight protection from your image, so Alnitak and other big stars, and bright areas like the Flame, keep their gradations instead of turning into hard white disks. Truly clipped star centers still stay white, because the camera recorded no detail there.
- **Fixed dark holes in star cores.** Noise reduction used to fill the saturated centers of bright stars with dark pixels. The flow now keeps the original data in those cores.
- **Strong noise cleanup** for short, moonlit or Alt-Az stacks: `--denoise strong`, or pick it in the launcher.
- **Nights are weighted by total exposure time**, so 40 min of 20 s subs counts the same as 40 min of 10 s subs.
- **Soft stars with StarNet.** When StarNet is set up, the stars go back smaller and softer, with a faint glow around bright ones. See "Soft stars with StarNet" below for the setup.

What you get, in a folder named `<your file>_siril_flow` next to the FITS (or `<first file>_<N>nights_siril_flow` when you combine several nights):

| File | What it is |
| --- | --- |
| `<target>_social_4x5.jpg` | 1080x1350 sRGB JPG, centered 4:5 crop, for Instagram and Facebook. |
| `<target>_print_16bit.tif` | Full-resolution 16-bit sRGB TIFF with lifted shadows, for metal prints. |
| `<target>_linear_calibrated.fit` | Color-calibrated, cleaned linear data, before stretching. Open this in SyQon if you want to edit by hand. |
| `<target>_final.fit` | The finished image as a 32-bit FITS. |
| `<target>_report.md` | Every step and value used, so you can repeat or adjust it. |

## What you need

1. **Siril 1.4.0 or newer** (tested with 1.4.2; 1.4.6 is current). Install it in your Applications folder from siril.org.
2. **Internet** during the run, because plate solving and SPCC download star data. If you would rather work offline, install Siril's local star catalogues once with the catalogue installer script Siril offers in its Scripts menu (its log calls it Catalog_Installer.py). That also makes solving faster.
3. Optional: **GraXpert** in Applications. If it is there, the flow uses its AI gradient removal and AI denoise automatically. If not, it uses Siril's own tools.
4. Optional: **StarNet**. If it is set up (see "Soft stars with StarNet" below), the flow removes the stars, stretches the nebula on its own, and adds the stars back smaller and softer. Without it, the flow keeps the stars in the image and still protects them in the stretch.

The launcher uses your Mac's own python3, not the one inside Siril, because macOS blocks Siril's copy from running on its own. The first time, macOS may offer to install the command line developer tools. Click Install and let it finish.

## One-time setup on your Mac mini

You do this once. After that, you only double-click the launcher.

1. **Install Siril.** Download Siril 1.4 or newer from siril.org and drag it into your Applications folder. Open it once so macOS approves it, then quit it.
2. **Make a folder for Seestar Flow.** It can be anywhere: Documents, the Desktop, or another drive. Name it something like `SirilFlow`. If it's on an external drive, that drive has to be plugged in whenever you run the flow.
3. **Put the two files in that folder.** Copy `seestar_flow.py` and `Seestar Flow.command` into it, side by side. If your browser added `.txt` to either name, remove it: select the file, press Command + I, delete `.txt` under Name & Extension, and choose Use .py or Use .command. You don't need to type the folder's path anywhere, because the launcher finds `seestar_flow.py` next to itself.
4. **Let the launcher run.** Open Terminal (Applications > Utilities > Terminal). Type `chmod +x` followed by one space, and don't press Return yet. Drag `Seestar Flow.command` from Finder into the Terminal window, and its full path appears after what you typed. Press Return. No message means it worked.
5. **Approve it once.** Recent macOS versions block scripts downloaded from the internet. In Terminal, type `xattr -d com.apple.quarantine` and a space, drag `Seestar Flow.command` in again, and press Return. Now a double-click opens it with no warning. (Instead, you can open System Settings > Privacy & Security and click Open Anyway next to the blocked file.)
6. **Optional extras.** Put GraXpert in Applications if you want AI gradient removal and denoise. Set up StarNet as described in "Soft stars with StarNet" if you want soft stars. The flow uses both automatically when it finds them.

Tip: to copy the path of any file or folder, right-click it in Finder, hold the Option key, and choose **Copy "…" as Pathname**.

## Running it

Double-click `Seestar Flow.command`. It asks four things:

1. **Your stacked FITS.** Pick one file. For several nights of the same target and exposure, hold Command and click each night's file in the same window.
2. **A short-exposure stack for the bright core.** If you also shot short subs of the same target (for example 10 s for M42's core), press Pick core stack and choose that file. Otherwise press Skip.
3. **What you shot:**

- **Nebula / LP filter**: emission nebulae such as California, Heart, Flaming Star, M42.
- **Galaxy / no LP filter**: galaxies, clusters, or anything shot without the LP filter.
- **Decide from the file**: reads the FILTER keyword the Seestar writes and picks for you.

4. **Noise cleanup:** **Normal** for most nights. **Strong** for short stacks, moonlit nights or Alt-Az stacks that look grainy or show diagonal streaks.

If you pick one file and press Skip, it runs exactly as before. A Terminal window shows the seven steps. When it finishes, the results folder opens. A typical Seestar file takes under a minute, or a little longer with deconvolution or StarNet.

You can also run it from Terminal, which lets you add options. Type `cd` and a space, drag your SirilFlow folder into Terminal, and press Return. Then run a line like the second one below:

```
cd /path/to/your/SirilFlow
python3 seestar_flow.py ~/Desktop/Stacked_California.fit --preset nebula
```

Several nights, or a core stack, from Terminal:

```
python3 seestar_flow.py night1.fit night2.fit night3.fit --preset nebula
python3 seestar_flow.py Stacked_208_M42_20s.fit --core Stacked_90_M42_10s.fit --preset nebula
```

Useful options:

- `--core FILE` blends a short-exposure stack into the clipped bright core.
- `--equal-weights` gives every night the same weight instead of weighting by total exposure time.
- `--denoise strong` cleans noise harder, for short, moonlit or Alt-Az stacks. `--denoise off` skips noise reduction.
- `--hp 0.6` fixes the stretch's highlight protection at one value instead of setting it from your image. Lower keeps bright cores and stars from turning white.

- `--deconv` adds mild sharpening (Richardson-Lucy deconvolution). Try it on galaxies with good seeing.
- `--saturation 0.2` sets saturation to +20 %, overriding the preset.
- `--background 0.09` makes the background a little darker (0.11 is the nebula default).
- `--flip on` or `--flip off` forces the top-to-bottom flip on or off. By default it flips Seestar stacks so north is up. Use `--flip off` for files you stacked in Siril.
- `--graxpert off` or `--starnet off` skips those tools even if installed.
- `--sensor "ZWO Seestar S50"` if you process files from a regular S50.
- `--keep-work` keeps every intermediate file and Siril log in a `work` folder.

## If you see a Python error

**"Python quit unexpectedly" as soon as you open the launcher.** You have the old launcher, which tried to use the Python inside Siril. macOS on your Mac won't let that copy run outside Siril. Download the new `Seestar Flow.command` (Dec 22 or later), replace the old one in your SirilFlow folder, remove any `.txt` ending, and run the chmod and xattr lines again for the new file:

```
chmod +x /path/to/SirilFlow/Seestar\ Flow.command
xattr -d com.apple.quarantine /path/to/SirilFlow/Seestar\ Flow.command
```

Drag the file into Terminal in place of `/path/to/...` so the path is filled in for you. The new launcher uses your Mac's own python3. The first time, macOS may offer to install the command line developer tools. Click Install, wait for it to finish, then open the launcher again.

**A "Python quit unexpectedly" popup during step 3.** This is harmless. Siril tries to start its own Python during plate solving, and macOS blocks it. Click Ignore or close the popup. The run keeps going, and the Terminal window shows steps 4 to 7 and then "Done".

**The launcher still fails.** Run the flow from Terminal instead, which skips the launcher entirely. Type `python3`, a space, drag `seestar_flow.py` into Terminal, type a space, drag your FITS file in, then type ` --preset nebula` (or `galaxy`) and press Return.

## Several nights of one target

Say you shoot the California Nebula for five nights with 20 s subs, and the Seestar saves one stack per night. Pick all five files at once and the flow:

1. Works out each night's total exposure time: frames times sub length, read from the Seestar file name (`Stacked_<frames>_<target>_<exposure>s_...`). If a file has a different name, it looks in the FITS header (STACKCNT and EXPTIME, or LIVETIME). If the exposure time of any night is unknown, it weighs by frame count, and if that is unknown too, it gives every night the same weight.
2. Lines the nights up on their stars, so small shifts and rotation between nights don't matter. It keeps only the area all nights share.
3. Matches each night's sky brightness, because the moon and haze change from night to night.
4. Averages them, weighted by total exposure time, so a 60-minute night counts more than a 20-minute night, whatever the sub length. With three or more nights it also rejects odd pixels, such as satellite trails, that appear in only one night.
5. Runs the normal seven steps on the combined image.

It warns you, but still runs, if the files have different targets, exposures or filters. Combining the raw frames of every night in Siril is a little better than combining the nightly stacks, but this is close and much simpler.

## A short-exposure stack for a bright core

M42's core (the Trapezium area) is so bright that 20 s subs clip it to flat white. If you also shoot 10 s subs, the flow can use them for the core only:

1. It lines the short stack up with the main stack on the stars.
2. It measures how much brighter the main stack is on pixels that are bright but not clipped (close to 2x for 20 s against 10 s) and scales the short stack to match.
3. It builds a soft mask that is 1 on the clipped core and fades to 0 around it, and uses the scaled short stack only inside that mask. The edge is feathered, so there is no visible seam.
4. Color calibration (SPCC) then runs on the blended image as a whole, so the core and the rest of the nebula get the same color correction.
5. It lowers the stretch's highlight protection to 0.6, so the recovered core keeps its detail instead of turning white. `--hp` overrides this.

The short stack should be the same target with roughly the same framing. Fifteen minutes or so of 10 s subs is plenty, because only the bright core is used. With several nights, the core is blended after the nights are combined.

## What each step does, in plain words

1. **Prepare and trim.** Copies your file, switches to 32-bit precision, and trims the ragged edges that stacking leaves (black strips and rotated corners from alt-az tracking). It always trims at least 1 % per side.
2. **Gradient removal.** Light pollution and the moon make one side of the sky brighter. This models that glow and subtracts it. For nebulae it only removes a straight tilt, so it cannot eat faint nebulosity that fills the frame.
3. **Plate solve and SPCC.** Siril matches your stars to a catalogue to learn exactly where the scope pointed. SPCC (Spectrophotometric Color Calibration) then compares your star colors with the measured spectra of the same stars from the Gaia satellite, using the Seestar S50 Pro's sensor curve and, for nebula shots, the Seestar LP filter's curve. This is what makes the color scientifically true rather than guessed.
4. **Linear clean-up.** Optional green removal (on for galaxies, off for nebulae, where teal OIII is real signal), optional deconvolution, then noise reduction while the data is still linear. The saturated centers of bright stars are kept as they were, because noise reduction would fill them with dark pixels.
5. **StarNet (optional).** Separates the stars from the nebula, so the nebula can be stretched on its own. At the end the stars get their own gentle stretch, a slight softening, and a faint glow, and go back on top.
6. **Stretch and tone.** "Linear" data looks almost black because faint light is packed into the darkest values. The stretch spreads it out. The flow uses GHS (Generalized Hyperbolic Stretch), which lifts faint detail while protecting bright cores and stars. Its highlight protection is set from your image: the brightest 0.2 % of pixels (0.5 % for galaxies), mostly star halos and the brightest nebula, get a gentle straight-line stretch, so they keep their shape instead of piling up at white. It tests several strengths and picks the one that lands the sky at the preset level, then sets a black point and a dark-gray background with the same curve on all three colors, so SPCC's balance stays intact. Last comes a gentle saturation boost that skips the background, so noise does not turn colorful.
7. **Exports.** The print TIFF gets lifted shadows, because metal prints show dark tones darker than a screen. The social JPG is cropped 4:5 around the center (the Seestar centers your target) and resized to 1080x1350.

Before step 1, only when you ask for them, come the night combine and the core blend described above.

If plate solving fails (no internet, or very few stars), the flow does not stop. It neutralizes the background color instead and says clearly in the report that star colors were not calibrated.

## Values to tweak

All the numbers live at the top of `seestar_flow.py`, in `PRESETS`, each with a comment. The ones you will most likely touch:

| Setting | Nebula | Galaxy | Raise it to... | Lower it to... |
| --- | --- | --- | --- | --- |
| `final_bg_target` | 0.11 | 0.10 | lighten the sky | darken the sky |
| `saturation` | 0.30 | 0.25 | add color | keep it subtle |
| `ghs_hp_percentile` | 99.8 | 99.5 | protect fewer pixels, brighter highlights | protect more of the bright areas (softer stars, duller bright nebula) |
| `ghs_HP` | 0.85 | 0.75 | upper limit for the automatic protection | protect a blown core (try 0.6 for M31 or M42) |
| `ghs_B` | 4 | 6 | concentrate contrast near the sky | spread the stretch more evenly |
| `denoise_mod` | 0.75 | 0.7 | smooth more | keep more grain and detail |
| `print_bg_target` | 0.17 | 0.16 | lift print shadows more | lift them less |
| `star_brightness` | 0.85 | 0.9 | stars stand out more (StarNet only) | quieter stars |
| `star_glow` | 0.25 | 0.2 | bigger soft glow on bright stars (StarNet only) | crisper stars |
| `star_soften_px` | 0.8 | 0.7 | softer star edges (StarNet only) | sharper star edges |

When a change works well for a target, tell me, and I will add it to our recipe log so it can become its own preset.

## Grainy or streaky stacks

Short stacks, moonlit nights and Alt-Az sessions without dithering often show grain, or diagonal streaks called walking noise. Pick **Strong** noise cleanup in the launcher, or add `--denoise strong`. It runs GraXpert's AI denoise at 0.8 instead of 0.4 (or Siril's at full strength without GraXpert), puts the background a little darker, and keeps saturation off the background. It smooths grain well. It softens streaks but cannot erase them, because they are a pattern in the data, not random noise. The real fix is at capture: turn on dithering if your Seestar app offers it, use EQ mode with 20 s subs, and combine more nights.

## Soft stars with StarNet

StarNet is a free program that removes stars from an image. Seestar Flow uses it through Siril, which needs the command line version (CLI) of StarNet. This takes about 10 minutes, once.

1. **Download it.** Go to starnetastro.com and download StarNet2 CLI for macOS. Pick the Apple Silicon (ARM) version if there is a choice, because your Mac mini has an M4 chip.
2. **Unzip it into Applications.** Double-click the zip, then drag the folder it makes (for example `StarNetv2CLI_MacOS`) into Applications. Inside it is a file called `starnet++` (some versions call it `starnet2`).
3. **Let macOS run it.** Open Terminal and type `xattr -dr com.apple.quarantine` followed by a space, drag the StarNet folder into the window, and press Return. Then type `chmod +x` and a space, drag the `starnet++` file in, and press Return. If StarNet's folder has a file named `run_starnet.sh` or a readme, it may name other steps; follow those too.
4. **Tell Siril where it is.** Open Siril, go to Preferences > Miscellaneous, and set the StarNet executable location to the `starnet++` file. Click Apply and quit Siril. Instead, you can add `--starnet /Applications/StarNetv2CLI_MacOS/starnet++` to one Terminal run, and the flow saves that path for you.
5. **Run Seestar Flow as usual.** The Terminal window says "Removing stars with StarNet (soft stars)" at step 5. If it says "Soft stars skipped: StarNet isn't set up", Siril can't see StarNet yet, so check step 4. If StarNet is set up but fails, the run carries on with the stars in the image and the report says so.

StarNet works best on nebulae. On galaxies it can eat the galaxy's own bright knots, so use `--starnet off` there if the result looks blotchy.

## Notes

- The SPCC curve for the S50 Pro in Siril's database is a community estimate that has not been checked against real images yet. Colors should still be close. If something looks off, compare a run with `--sensor "ZWO Seestar S50"`.
- `--starnet /path/to/starnet2` saves that path into your Siril preferences, the same as setting it in the Preferences window.
- If you have PixInsight, the same steps map to its SPCC, GraXpert, NoiseXTerminator and GHS tools, and this flow could be ported later.
- You can also send the stacked FITS to me in our chat, including several nights or a core stack. I run the same flow and send back the JPG and TIFF. My copy cannot reach the star catalogues, so for SPCC-accurate color the Mac run is better.
