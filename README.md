# Seestar Flow: one-click Siril processing

Made by pavelscapture.

Seestar Flow takes one stacked Seestar FITS, or several nights of the same target, and gives you finished files, with no Siril menus to click. It runs Siril in the background and follows a standard hand-processing recipe: trim, gradient removal, plate solve, SPCC color calibration, noise reduction, a gentle stretch, a neutral dark-gray background, light saturation, and two exports.

## Before you start

- **macOS only.** Seestar Flow runs on a Mac (tested on Apple Silicon with macOS 26). The launcher is a Mac `.command` file.
- **Install the tools yourself.** Siril is required, and GraXpert and StarNet are optional. None of them is bundled here. "What you need" below says where to get each one.
- **Which Seestar.** The color calibration (SPCC) assumes a **Seestar S50 Pro** by default. Files from an S30 are detected from the FITS header automatically. For a regular **Seestar S50**, run the flow from Terminal with `--sensor "ZWO Seestar S50"`, because the launcher has no sensor question ("Running it" below shows how to start it from Terminal). The sensor names Siril 1.4 knows are `ZWO Seestar S50 Pro`, `ZWO Seestar S50` and `ZWO Seestar S30`. Example:

```
python3 seestar_flow.py ~/Desktop/Stacked_M42.fit --preset nebula --sensor "ZWO Seestar S50"
```

## What's new (Dec 31)

- **Galaxies with an LP stack mixed in.** When the target is a known galaxy (M31, M33, M51, M81, M101 and other common ones, read from the file name or the FITS OBJECT), LP stacks are left out and the galaxy is made from the LP-off stacks with the galaxy preset. The Terminal says which files were left out. `--blend off` averages them in anyway.
- **The same stack picked twice.** The Seestar app can save one session's stack more than once. When two files have the same frame count, sub length and filter and the same pixels, the second is left out, so it doesn't count twice.

- **Cleaner LP plus LP-off runs.** They now use Siril's gradient removal and noise reduction like an LP-only run, turn the teal or blue glow around big bright stars gray, and clean colored speckles from the sky. Runs with one filter are unchanged.

- **LP picture, true star colors.** When you pick LP and LP-off stacks together, the default now keeps the picture from your LP stacks, processed exactly like an LP-only run, and gives only the stars their natural colors from the LP-off stacks. The Dec 30 blend added a boosted copy of the LP light to the LP-off image, which made the red too strong, the image grainy and bright stars harsh. It is still there as `--blend gas` for testing, but it is no longer offered in the launcher.

## Dec 30

- **Mix any nights.** One pick takes every stack of a target: any sub exposure (10 s, 20 s, 30 s or more), EQ and Alt-Az nights, LP on and off. Nights that are turned against each other (Alt-Az next to EQ) no longer stop the run with "The output sequence is too small". All nights are lined up on one night's stars and cropped to the area they all cover.
- **Clearer core question.** The second question in the launcher is only for repairing a burned-out bright core, such as M42's. It is not for adding nights or exposures, which all go in the first pick.

## Earlier (Dec 29)

- **The look is back to Dec 28.** The Dec 28 update made the nebula flat and the background speckled. The default stretch and noise reduction now give the same result as before that update.
- **Fixed dark holes in star cores.** Noise reduction used to fill the saturated centers of bright stars with dark pixels. The flow now keeps the original data in those centers only, right at the clipping level.
- **Strong noise cleanup** for short, moonlit or Alt-Az stacks: `--denoise strong`, or pick it in the launcher. It smooths more and otherwise looks the same as Normal.
- **Nights are weighted by total exposure time**, so 40 min of 20 s subs counts the same as 40 min of 10 s subs.
- **Soft stars with StarNet.** When StarNet is set up, the stars go back smaller and softer, with a faint glow around bright ones. See "Soft stars with StarNet" below for the setup.
- **No false filter warning.** Files named like `DSO_Stacked_372_..._10.0s_20261228_...` have no filter in the name. The flow used to read the date as the filter and warn that your nights had different filters. A missing filter now counts as unknown, with no warning.
- `--hp auto` keeps the Dec 28 experiment (highlight protection set from the image). It is off by default.

What you get, in a folder named `<your file>_siril_flow` next to the FITS (or `<first file>_<N>nights_siril_flow` when you combine several nights, or `<first file>_lp_star_color_siril_flow` when you mix LP and LP-off stacks):

| File | What it is |
| --- | --- |
| `<target>_social_4x5.jpg` | 1080x1350 sRGB JPG, centered 4:5 crop, for Instagram and Facebook. |
| `<target>_print_16bit.tif` | Full-resolution 16-bit sRGB TIFF with lifted shadows, for metal prints. |
| `<target>_linear_calibrated.fit` | Color-calibrated, cleaned linear data, before stretching. Open this in SyQon if you want to edit by hand. |
| `<target>_final.fit` | The finished image as a 32-bit FITS. |
| `<target>_report.md` | Every step and value used, so you can repeat or adjust it. |

## What you need

This is the one list of every app Seestar Flow uses. Only Siril and python3 are required. The flow finds the optional ones by itself when they are installed, and skips them cleanly when they are not.

| App | Needed? | Where to get it | How the flow finds it |
| --- | --- | --- | --- |
| **Siril 1.4.0 or newer** (tested with 1.4.2; 1.4.6 is current) | Required | siril.org, installed in Applications | It looks for `/Applications/Siril.app` (or `Applications` in your home folder). Use `--siril /path/to/siril-cli` if it lives elsewhere. |
| **python3** | Required | Already on your Mac. The first run may offer to install the command line developer tools: click Install. | The launcher uses Homebrew's python3 if you have it, else the Mac's own `/usr/bin/python3`. |
| **Internet** | Required for color | Your normal connection | Plate solving and SPCC download star data during the run. To work offline, install Siril's local star catalogues once with the catalogue installer script in Siril's Scripts menu (its log calls it Catalog_Installer.py). |
| **StarNet2 CLI** | Optional, for soft stars | starnetastro.com/cli-tools. On Apple Silicon Macs (M1 to M4), StarNet2 2.6.2 macOS ARM64 CoreML CLI is tested and works. The file inside is `starnet++`. | It asks Siril for the StarNet path you set in Siril's Preferences > Miscellaneous, or you pass it once with `--starnet`. See "Soft stars with StarNet" below. |
| **GraXpert** | Optional, for AI gradient removal and AI denoise | Its GitHub releases page (github.com/Steffenhir/GraXpert/releases), or the GraXpert website. Pick the macOS build and drag GraXpert into Applications. | It looks for `/Applications/GraXpert.app` (or `Applications` in your home folder), or a `GraXpert` command in Terminal's path. Use `--graxpert /path/to/GraXpert` if it lives elsewhere, or `--graxpert off` to skip it. |

How to tell what was used: the Terminal window and the report name each tool. "Background: Siril subsky" and "Noise reduction: Siril NL-Bayes" mean GraXpert wasn't found. "Background: GraXpert AI" means it was. "Removing stars with StarNet (soft stars)" means StarNet ran.

The launcher uses your Mac's own python3, not the one inside Siril, because macOS blocks Siril's copy from running on its own. The first time, macOS may offer to install the command line developer tools. Click Install and let it finish.

## One-time setup on your Mac

You do this once. After that, you only double-click the launcher.

1. **Install Siril.** Download Siril 1.4 or newer from siril.org and drag it into your Applications folder. Open it once so macOS approves it, then quit it.
2. **Make a folder for Seestar Flow.** It can be anywhere: Documents, the Desktop, or another drive. Name it something like `SirilFlow`. If it's on an external drive, that drive has to be plugged in whenever you run the flow.
3. **Put the two files in that folder.** Copy `seestar_flow.py` and `Seestar Flow.command` into it, side by side. If your browser added `.txt` to either name, remove it: select the file, press Command + I, delete `.txt` under Name & Extension, and choose Use .py or Use .command. You don't need to type the folder's path anywhere, because the launcher finds `seestar_flow.py` next to itself.
4. **Let the launcher run.** Open Terminal (Applications > Utilities > Terminal). Type `chmod +x` followed by one space, and don't press Return yet. Drag `Seestar Flow.command` from Finder into the Terminal window, and its full path appears after what you typed. Press Return. No message means it worked.
5. **Approve it once.** Recent macOS versions block scripts downloaded from the internet. In Terminal, type `xattr -d com.apple.quarantine` and then one space (the space matters, because the file's path goes after it). Drag `Seestar Flow.command` in again, so the line reads like `xattr -d com.apple.quarantine /Volumes/MyDrive/SirilFlow/Seestar\ Flow.command`, and press Return. Now a double-click opens it with no warning. (Instead, you can open System Settings > Privacy & Security and click Open Anyway next to the blocked file.)
6. **Optional extras.** GraXpert and StarNet are listed in "What you need" above, with where to get each. The flow uses them automatically when it finds them.

Tip: to copy the path of any file or folder, right-click it in Finder, hold the Option key, and choose **Copy "…" as Pathname**.

## Running it

Double-click `Seestar Flow.command`. It asks four things:

1. **Your stacked FITS.** Pick every stack of the target in this one window: hold Command and click each file. Any nights, any sub exposure, LP on or off, EQ or Alt-Az. The flow sorts them by filter and lines them up itself.
2. **A short stack for a burned-out core.** Only for a target whose bright core clips to flat white, such as M42: press Pick core stack and choose one short-exposure stack (for example 10 s subs) that is used for the core only. Otherwise press No. This is not the place to add nights or exposures.
3. **What you shot:**

- **Nebula / LP filter**: emission nebulae such as California, Heart, Flaming Star, M42.
- **Galaxy / no LP filter**: galaxies, clusters, or anything shot without the LP filter.
- **Decide from the file**: reads the FILTER keyword the Seestar writes and picks for you.

4. **Noise cleanup:** **Normal** for most nights. **Strong** for short stacks, moonlit nights or Alt-Az stacks that look grainy or show diagonal streaks.

If you pick one file and press No, it runs exactly as before. A Terminal window shows the seven steps. When it finishes, the results folder opens. A typical Seestar file takes under a minute, or a little longer with deconvolution or StarNet.

You can also run it from Terminal, which lets you add options. Type `cd` and a space, drag your SirilFlow folder into Terminal, and press Return. Then run a line like the second one below:

```
cd /path/to/your/SirilFlow
python3 seestar_flow.py ~/Desktop/Stacked_California.fit --preset nebula
```

Several nights, LP and LP-off together, or a core stack, from Terminal:

```
python3 seestar_flow.py night1.fit night2.fit night3.fit --preset nebula
python3 seestar_flow.py Stacked_370_X_10.0s_LP_a.fit Stacked_102_X_20.0s_IRCUT_b.fit Stacked_101_X_10.0s_IRCUT_c.fit
python3 seestar_flow.py Stacked_208_M42_20s.fit --core Stacked_90_M42_10s.fit --preset nebula
```

Useful options:

- `--core FILE` blends a short-exposure stack into the clipped bright core.
- `--equal-weights` gives every night the same weight instead of weighting by total exposure time.
- `--blend off` averages LP and LP-off stacks as one, like older versions. The launcher's Average button does the same.
- `--blend gas` and `--lp-strength 0.3` try the experimental gas blend (see "LP and LP-off together").
- `--denoise strong` cleans noise harder, for short, moonlit or Alt-Az stacks. `--denoise off` skips noise reduction.
- `--hp 0.6` sets the stretch's highlight protection. Lower keeps bright cores and stars from turning white. `--hp auto` sets it from the image (experimental: it can make the nebula look flat).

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

Say you shoot the California Nebula for five nights, some with 10 s subs and some with 20 s, some in EQ mode and some in Alt-Az, and the Seestar saves one stack per night. Pick all five files at once and the flow:

1. Works out each night's total exposure time: frames times sub length, read from the Seestar file name (`Stacked_<frames>_<target>_<exposure>s_<filter>_...`). If a file has a different name, it looks in the FITS header (STACKCNT and EXPTIME, or LIVETIME). If the exposure time of any night is unknown, it weighs by frame count, and if that is unknown too, it gives every night the same weight.
2. Lines every night up on the stars of the longest night, with one turn and shift each, so any rotation between nights is fine, even an Alt-Az night next to an EQ night. Then it crops all of them to the upright rectangle every night covers. When the nights are turned a lot against each other, that rectangle is smaller (a night turned about 30 degrees leaves roughly a third of the frame), and the Terminal says which file costs the most frame, in case you'd rather leave it out.
3. Sorts the nights by filter (LP or LP-off) and matches each night's sky brightness, because the moon and haze change from night to night.
4. Averages them, weighted by total exposure time, so a 60-minute night counts more than a 20-minute night, whatever the sub length. With three or more nights it also rejects odd pixels, such as satellite trails, that appear in only one night.
5. Runs the normal seven steps on the combined image.

Different sub exposures are fine: each night is weighted by its total time, not its sub length. It warns you, but still runs, if the files have different targets. LP and LP-off stacks are never averaged together. They get the color blend in the next section. Combining the raw frames of every night in Siril is a little better than combining the nightly stacks, but this is close and much simpler.

## LP and LP-off together

The Seestar LP filter passes mainly two narrow colors of glowing gas: H-alpha (red) and OIII (teal). It shows emission nebulae with much more contrast and less noise, but it shifts star colors, so bright stars often look teal. LP-off (IR-cut) stacks have natural star colors. Pick both kinds in the first window, and the launcher asks how to use them.

**LP picture, true star colors** (the default):

1. All stacks are lined up on the longest LP night and cropped together, as above. Then the LP nights are combined into one image and the LP-off nights into another.
2. The LP image goes through the same steps as an LP-only run: trim, gradient removal and SPCC with the Seestar LP filter curve. The nebula, its noise, its sharpness and the star shapes come only from here. In this mode the flow uses Siril's own gradient removal even when GraXpert is installed, because GraXpert's AI can take faint dust for background when the nebula fills the frame. GraXpert, when installed, still does the noise reduction, which also hides diagonal streaks (walking noise) far better than Siril's. Add `--graxpert on` to use GraXpert for both.
3. The LP-off image gets the same trim, gradient removal and SPCC with the broadband filter curve. It is used for one thing: the color of each star.
4. For each star, the flow takes the LP image's own star light (the star minus the smooth nebula under it) and puts it back with the same brightness, but with the LP-off star's color balance. A star counts only where it shows as a point of light in both images, so noise or streaks in one of them are never taken for stars. Pixels that are not stars are not touched.
5. Around the biggest saturated stars, such as Alnitak, the star and its wide glow are turned gray at the same brightness. Through the LP filter that glow is teal, and through LP-off it is a blue scatter glow, so neither is the star's real color.
6. Then noise reduction, StarNet, stretch and exports run as usual. With StarNet, the starless image also gets a light color-noise cleanup (only the color is blurred, over 2 px), so the sky has no colored speckles.

None of these extra steps run for single-stack, several-night or Average runs, so nebulae and galaxies shot with one filter process exactly as before.

**Average** combines every stack into one, LP and LP-off alike, like older versions. Color is calibrated as LP data.

### Which one to pick?

- **LP picture, true star colors** for emission nebulae shot mostly with LP, such as the Horsehead and Flame, the Soul, the Rosette, the California Nebula or the Heart. The result looks like your LP-only run, with blue-white and orange stars instead of teal ones. Even 20 to 30 minutes of LP-off is enough for star colors.
- **Average** when the LP-off nights carry most of the picture, for example M42 shot mostly without LP, or when you'd like to compare with older results.
- Galaxies, star clusters and reflection nebulae need no LP stacks at all. If you pick an LP stack of a known galaxy together with LP-off stacks, the flow leaves the LP stack out by itself.

More LP nights make the nebula smoother. More LP-off nights only improve star colors, and a little goes a long way. Thin diagonal streaks across the sky (walking noise) come from the capture, when the frames drift slowly in one direction. Noise reduction can hide them only partly. If your Seestar app offers dithering, turn it on, and combine more nights.

If one kind of night was shot in Alt-Az and the other in EQ, the frames are turned against each other and the picture is cropped to the shared area. Shooting every night in EQ with the same framing keeps the full frame.

`--blend gas` (Terminal only, experimental) instead adds the LP's glowing gas to the LP-off image. It can look harsh, with strong red and grain, because the LP light has to be scaled up several times to match.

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
4. **Linear clean-up.** Optional green removal (on for galaxies, off for nebulae, where teal OIII is real signal), optional deconvolution, then noise reduction while the data is still linear. The saturated centers of bright stars (only pixels at 80 % or more of the clipping level) are kept as they were, because noise reduction would fill them with dark pixels.
5. **StarNet (optional).** Separates the stars from the nebula, so the nebula can be stretched on its own. At the end the stars get their own gentle stretch, a slight softening, and a faint glow, and go back on top.
6. **Stretch and tone.** "Linear" data looks almost black because faint light is packed into the darkest values. The stretch spreads it out. The flow uses GHS (Generalized Hyperbolic Stretch), which lifts faint detail while protecting bright cores and stars (highlight protection `ghs_HP`). It tests several strengths and picks the one that lands the sky at the preset level, then sets a black point and a dark-gray background with the same curve on all three colors, so SPCC's balance stays intact. Last comes a gentle saturation boost that skips the background, so noise does not turn colorful.
7. **Exports.** The print TIFF gets lifted shadows, because metal prints show dark tones darker than a screen. The social JPG is cropped 4:5 around the center (the Seestar centers your target) and resized to 1080x1350.

Before step 1, only when you ask for them, come the night combine and the core blend described above. With LP and LP-off stacks together, steps 1 to 3 run for each kind, and the star colors are moved from the LP-off image to the LP image at the end of step 3.

If plate solving fails (no internet, or very few stars), the flow does not stop. It neutralizes the background color instead and says clearly in the report that star colors were not calibrated.

## Values to tweak

All the numbers live at the top of `seestar_flow.py`, in `PRESETS`, each with a comment. The ones you will most likely touch:

| Setting | Nebula | Galaxy | Raise it to... | Lower it to... |
| --- | --- | --- | --- | --- |
| `final_bg_target` | 0.11 | 0.10 | lighten the sky | darken the sky |
| `saturation` | 0.30 | 0.25 | add color | keep it subtle |
| `ghs_HP` | 0.85 | 0.75 | brighten bright areas | protect a blown core (try 0.6 for M31 or M42) |
| `ghs_B` | 4 | 6 | concentrate contrast near the sky | spread the stretch more evenly |
| `denoise_mod` | 0.75 | 0.7 | smooth more | keep more grain and detail |
| `print_bg_target` | 0.17 | 0.16 | lift print shadows more | lift them less |
| `star_brightness` | 0.85 | 0.9 | stars stand out more (StarNet only) | quieter stars |
| `star_glow` | 0.25 | 0.2 | bigger soft glow on bright stars (StarNet only) | crisper stars |
| `star_soften_px` | 0.8 | 0.7 | softer star edges (StarNet only) | sharper star edges |

When a change works well for a target, write the values down. The report in each results folder lists every value used, so you can repeat it next time.

## Grainy or streaky stacks

Short stacks, moonlit nights and Alt-Az sessions without dithering often show grain, or diagonal streaks called walking noise. Pick **Strong** noise cleanup in the launcher, or add `--denoise strong`. It runs GraXpert's AI denoise at 0.6 instead of 0.4 (or Siril's at 0.9 instead of 0.75 without GraXpert), and keeps the background and colors the same as Normal. It smooths grain. It softens streaks but cannot erase them, because they are a pattern in the data, not random noise. The real fix is at capture: turn on dithering if your Seestar app offers it, use EQ mode with 20 s subs, and combine more nights.

## Soft stars with StarNet

StarNet is a free program that removes stars from an image. Seestar Flow uses it through Siril, which needs the command line version (CLI) of StarNet. This takes about 10 minutes, once.

1. **Download it.** On starnetastro.com, open the CLI tools page (starnetastro.com/cli-tools) and download StarNet2 2.6.2, macOS ARM64 CoreML CLI. That is the Apple Silicon build (M1 to M4 Macs). On an older Intel Mac, pick the Intel build instead.
2. **Put the folder anywhere.** Double-click the zip. The folder it makes can live in Applications or on another drive, such as an external SSD. If it's on an external drive, that drive has to be plugged in whenever you run the flow. Inside the folder is the file `starnet++`.
3. **Let macOS run it.** In Terminal, type `xattr -dr com.apple.quarantine` and then one space, drag the StarNet folder into the window, and press Return. The line reads like `xattr -dr com.apple.quarantine /Volumes/MyDrive/StarNet2`. Then type `chmod +x` and one space, drag the `starnet++` file in, and press Return.
4. **Tell Siril where it is.** Open Siril, go to Preferences > Miscellaneous, and set the StarNet executable location to the `starnet++` file. Click Apply and quit Siril. Instead, you can add `--starnet` and the path to `starnet++` to one Terminal run, and the flow saves that path in Siril for you.
5. **Run Seestar Flow as usual.** The Terminal window says "Removing stars with StarNet (soft stars)" at step 5. If it says "Soft stars skipped: StarNet isn't set up", Siril can't see StarNet yet, so check step 4. If StarNet is set up but fails, the run carries on with the stars in the image and the report says so.

StarNet works best on nebulae. On galaxies it can eat the galaxy's own bright knots, so use `--starnet off` there if the result looks blotchy.

## Notes

- The SPCC curve for the S50 Pro in Siril's database is a community estimate that has not been checked against real images yet. Colors should still be close. If something looks off, compare a run with `--sensor "ZWO Seestar S50"`.
- `--starnet /path/to/starnet2` saves that path into your Siril preferences, the same as setting it in the Preferences window.
- If you have PixInsight, the same steps map to its SPCC, GraXpert, NoiseXTerminator and GHS tools, and this flow could be ported later.

## License

Seestar Flow is released under the MIT License (see `LICENSE`). Siril, GraXpert and StarNet are separate programs with their own licenses.
