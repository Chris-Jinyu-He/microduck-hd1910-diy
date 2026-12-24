# Microduck HD1910 · Flat-foot build

**English** · [简体中文](README.zh-CN.md)

I built this two-legged Microduck with 15 Feetech HD1910 servos, a Radxa ZERO 3W and a Bambu Lab P2S. This guide covers the parts I bought, the fit changes I made to the original CAD, and how I got all 15 joints and the IMU reporting live data in Studio.

<p align="center">
  <img src="docs/images/microduck.png" width="30%" alt="Color-coded CAD rendering of the flat-foot Microduck">
  <img src="docs/images/microduck-built.jpg" width="33%" alt="My assembled Microduck with light blue shells and white TPU soles">
</p>

[Shopping list](data/bom.csv) · [Printing](docs/printing.md) · [Illustrated assembly](docs/assembly.md) · [System image](docs/system.md) · [Alignment jig](fixture/HD1910_ZERO.stl) · [Codex skills](#codex-skills)

**Start with plate `00P`.** It uses about 5 g of PLA. With that one test piece you can check both bearing sizes, the camera and board mounting holes, and the shape of your servo cases before printing the legs and head.

The detailed guides and CSV descriptions are in Chinese. This English guide includes the build commands, part choices and first-boot checks. **Verification stops at static feedback in Studio.** Autonomous balance and stable walking remain unverified.

## Hardware I used

| Component | My build |
| --- | --- |
| Mechanical design | [Feetech CAD snapshot by 机械行者 Robo](https://github.com/fanhao375/microduck-replica-cad/tree/da5d495329a463b4399998c994592c418dfb2bbf), 2026-12-16 Bambu Studio layout, flat feet and upper legs with clearance for the rear servo bosses |
| Controller | Radxa ZERO 3W, RK3566, 1 GB RAM, 40-pin header, no eMMC, 64 GB microSD |
| Joints and frame | 15 × HD1910, one seven-piece metal bracket kit |
| Bearings | 11 large (16 × 22 × 4 mm) and 3 small (10 × 15 × 3 mm), listed as bore × outside diameter × width |
| Electronics and power | Robot HAT, HUB with battery contacts, separate `imu_to_dxl` module, NP-F550 battery |
| Head | IMX219 camera with a 160° lens and 15 cm ribbon cable, VL53L5X V2 sensor, 8 Ω 2 W speaker |
| Printer | Bambu Lab P2S, 0.4 mm nozzle, textured PEI plate, PLA and TPU 95A |

Check the [full bill of materials](data/bom.csv) against the contents of your kits. Count the cables, standoffs and screws before ordering extras. Check which IMU your image expects, since the HAT can also carry one. The FE-URT-2 is a bench tool. The flat-foot build skips the wheels, tires and 6 × 12 × 3 mm bearings.

## Rebuild the five plates

I used Python 3.12 on an Apple silicon Mac. Clone or download this repository, then run these commands from its root.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python tools/rebuild.py --download
```

The [rebuild tool](tools/rebuild.py) downloads the pinned 3MF, checks its size and SHA-256, applies the [geometry changes](tools/geometry/) and [plate layouts](data/layout.json), then reopens each export to verify it. It runs locally and never connects to the printer.

If you already have the [original 3MF](https://github.com/fanhao375/microduck-replica-cad/blob/da5d495329a463b4399998c994592c418dfb2bbf/打印/microduck-飞特版-%20机械行者%20拓竹摆盘BambuStudio2026-12-16修改.3mf), save the unchanged file as `FT.3mf` in the repository root. Replace the last command with `python tools/rebuild.py --source ./FT.3mf`. For another build, add `--out build/print-v2` to keep the previous output.

| Plate | Contents | Pieces | Slicer estimate |
| --- | --- | ---: | ---: |
| `00P` | Fit test | 1 | 4.69 g PLA |
| `01P` | Faceplate, head and neck mounts, hip and power brackets | 10 | 61.19 g PLA |
| `02P` | Upper and lower legs, ankle forks and foot frames | 8 | 67.30 g PLA |
| `03P` | Head and body shells, rigid chin and lens ring | 6 | 137.26 g PLA |
| `04` | Two soles, upper beak pad and soft chin | 4 | 25.13 g TPU 95A |

The robot uses **24 PLA parts and 4 TPU parts**. With the test piece, my slicer estimated **270.44 g of PLA and 25.13 g of TPU**. Allow extra for your support settings and reprints.

- **`build/print/plates/`** contains five unsliced 3MF files. Import one at a time into Bambu Studio, keep the relative positions and select your printer and filament profiles.
- **`build/print/parts/`** contains the same 29 pieces as individual STLs for reprints.
- **`build/print/options/`** contains four replacement parts and six optional skating parts. The [STL index](data/parts.csv) lists all 39 files.

On the P2S I used 0.24 mm layers, no supports for `00P` and automatic tree supports for the other four plates. For TPU 95A, I fed the filament directly from an external spool. Review the [slicer settings for each plate](docs/printing.md#切片参数) and preview the first layer before printing.

### Choose the parts that fit

| Check with the cooled test piece | What to print |
| --- | --- |
| Does the servo have a rear boss about 5 mm across and 2.5 mm high? | Keep `27a_pin` and `27b_pin` on `02P`. If your case needs the original hole pattern, swap only those two parts for `27a` and `27b` from `options/02FP/`. |
| Does the fixed lens barrel fit the 17.5 mm test hole but catch on the standard faceplate? | Swap **both** parts. Replace `10.stl` on `01P` with `10_wide.stl` and `2.stl` on `03P` with `2_wide.stl` from `options/07P/`. |

## Assemble the robot

Disconnect the battery, external power and USB before assembly. I sorted left and right parts with the duck facing away from me. Print **one** `P37`. The labels `P30a` and `P30b` identify the soles. Servo ID `30` controls neck pitch.

| Waist and power | Legs | Head and neck | Enclosure |
| :---: | :---: | :---: | :---: |
| ![Battery rail and hub](docs/images/step-03.png) | ![Both legs at the hips](docs/images/step-08.png) | ![Head support and bearings](docs/images/step-10.png) | ![Test fit of the shells](docs/images/step-14.png) |
| Check the switch travel. | Route each harness on its own side. | Leave slack at the neck. | Check the ribbon cable before tightening. |

1. Follow the [illustrated assembly guide](docs/assembly.md) and [3D wiring diagram](https://fanhao375.github.io/microduck-replica/wiring3d/). Four large bearings go in each leg and three in the head and neck. Each ankle takes one small bearing, and the jaw takes the third.
2. **Before closing the head**, prepare the microSD card as described below. Insert it into the metal slot marked `TF` on the back of the unpowered ZERO 3W. Check pin 1 on the HAT and the camera ribbon routing.
3. For a mechanical alignment check, [download the one-piece jig](fixture/HD1910_ZERO.stl) or run `python fixture/build_jig.py`. It prints separately from the five plates. With torque off, [support the duck on its back](docs/assembly.md#调零架怎么放) with both soles against the stops. Keep motion disabled on the jig. Use the separate IMU orientation procedure for your software version.

## First boot and Studio checks

I used the [1104 image for the Feetech replica](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-replica-image-20261104). The image I flashed included software `2026.12.9`. The release can reuse the same filename for newer builds. Compare the compressed image with its matching checksum, or use the [original image fingerprint](docs/system.md#先确定复现目标) to match my build exactly.

```bash
shasum -a 256 microduck-replica-20261104.img.xz
```

Back up the microSD card and check the target drive before flashing. **Flashing erases the selected card.** Verify the write, eject the card and install it with power disconnected. Follow the [first-boot guide](docs/system.md) to connect the duck to Wi-Fi. From another device on the same network, replace `<robot-ip>` in `http://<robot-ip>:8000/` with the duck’s address and open it in a browser.

- [ ] Studio shows the expected board and software version. Supply voltage is stable and no protection warnings are active.
- [ ] With the body and head supported and torque off, all 15 joints report fresh data. Check IDs `10–14` on the right leg, `20–24` on the left, `30–33` on the head and neck, and `34` on the beak.
- [ ] IMU readings update, and the selected sensor and mounting direction match the hardware.
- [ ] Check mechanical zero against the physical build. Use this robot's own calibration values.

## Codex skills

Open the repository in Codex to use the [four project skills](.agents/skills/), or follow the linked checklists by hand. They review information and local files. Printing, flashing and robot motion stay under your control.

| Skill | Example prompt |
| --- | --- |
| [Parts](.agents/skills/microduck-bom/SKILL.md) | `$microduck-bom Compare my cart with the flat-foot BOM. Flag missing parts and overlapping kits.` |
| [Printing](.agents/skills/microduck-print/SKILL.md) | `$microduck-print My lens barrel is fixed. Which two files should I swap and on which plates?` |
| [Assembly](.agents/skills/microduck-assembly/SKILL.md) | `$microduck-assembly Check the left ankle fork and bearing against my photo.` |
| [System image](.agents/skills/microduck-image/SKILL.md) | `$microduck-image Check my image and checksum files and list the first-boot checks.` |

## Credits

[机械行者 Robo](https://github.com/fanhao375/microduck-replica-cad) published the mechanical design, BOM and assembly manual. [fanhao375/microduck-replica](https://github.com/fanhao375/microduck-replica) provides the system image, Studio and wiring diagrams. I added the fit changes, layout data, rebuild tools, alignment jig and build notes. The photo shows my build. The renders use color to distinguish parts.

Get the original CAD, system image and motion models from their upstream projects. Check each project's license before reuse or redistribution.
