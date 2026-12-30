# CPU Control

[Español](README.md)

Monitor and tune **AMD Ryzen** processors on Linux, in the style of Ryzen Master.
Native **Wayland** (GTK4 + libadwaita). It works from Zen 1 to Zen 5 and detects what your processor,
motherboard and BIOS allow.

![CPU Control: home](docs/capturas/en/inicio.png)

| | |
|---|---|
| ![Tuning](docs/capturas/en/ajuste.png) | ![History](docs/capturas/en/historial.png) |
| **Tuning**: modes and profiles calculated for your processor | **History** of 1, 5 and 30 min |
| ![OC Assistant](docs/capturas/en/asistente.png) | ![Diagnostics](docs/capturas/en/diagnostico.png) |
| **OC Assistant** with a voltage cap | **Diagnostics** of what your computer allows |
| ![Fans](docs/capturas/en/ventiladores.png) | ![Changes](docs/capturas/en/cambios.png) |
| **Fans**: one curve for each | **Before applying**: what changes and how it was |

The screenshots use simulated data.

## What it does

- **Home**: temperature, effective clock, power, current (TDC/EDC) and voltage. It shows one card per core, grouped
  by CCD/CCX, with frequency, usage of each thread, watts, °C, voltage and Curve Optimizer. The ★ marks the best core
  (CPPC). It also shows memory/FCLK and which limit is holding the processor back.
- **History**: 1, 5 and 30 minute charts, and CSV recording.
- **Tuning**: Eco / Factory / PBO / Manual modes.
  - PPT, TDC, EDC and temperature limits, and PBO scalar.
  - Curve Optimizer for all cores or per core.
  - Manual OC (fixed frequency and voltage).
  - Boost, EPP, governor, and minimum and maximum frequencies.
  - Saved profiles, which can be applied at startup.
- **Fans**: controls the ones connected to the motherboard. Each one can stay with the BIOS, follow a curve or run at a
  fixed speed.
- **Diagnostics**: lists what is missing (with the exact command), what your motherboard or BIOS does not allow, and
  which features are active on your computer.

## Before applying

When you press “Apply” in Tuning or Fans, the app shows every setting that is going to change, with its current value
and the new one (for example, PPT 88 W → 72 W). If something was moved by accident, you see it before accepting:

- **Apply** accepts the changes.
- **Discard changes** puts the controls back to what is applied.
- **Cancel** goes back to the page without touching anything.

If you loaded a profile and a value no longer matches it, the app points that out too.

## Language

The interface is available in English and Spanish. By default it follows the system language (English unless it is
Spanish). Change it with the **EN** button in the title bar; the choice is saved in `~/.config/cpu-control/config.json`.
`CPU_CONTROL_LANG=en` forces a language for one run. The service log is in Spanish.

## Recommended profiles

The Tuning page only shows the profiles your model supports. They come from a table with more than 50 desktop Ryzen
processors (AMD's TDP, Tjmax, boost and socket limits) and are trimmed to a **safe cap**:

| Case | PPT/TDC/EDC cap |
|---|---|
| X3D | same as factory (not raised) |
| A320 / A520 / B350 / A620 motherboard | 120 % of factory |
| B450 motherboard | 130 % of factory |
| Others | 140 % of factory |

The profiles are Quiet, Eco (AMD's official one), Efficient, Factory, Performance, Maximum PBO (only if it fits under
the cap) and Power saving without SMU.

Curve Optimizer in the profiles:
- Zen 3: −10 to −15. Zen 4/5: −20 to −25.
- The two best cores (CPPC) are 5 points less aggressive.
- Every chip is different: test the stability before turning on “Apply at startup”.

For the Ryzen 5 5500 on a B350:

| Profile | PPT / TDC / EDC | CO |
|---|---|---|
| Quiet | 48 W, 80 °C cap | −10 |
| Eco 45 W | 60 / 45 / 65 | — |
| Efficient | 70 W | −15 |
| Factory | 88 / 60 / 90 | — |
| Performance | 101 / 69 / 103 | −10 |

“Maximum PBO” does not appear on that computer because it would exceed the motherboard's cap.

## Fans

The app uses the PWM outputs exposed by the motherboard's sensor module (`nct6775`, `it87`…). If none appears,
`sudo sensors-detect` tells you which module is missing. Graphics card fans are not touched: for NVIDIA there is
[GPU Control](https://github.com/1985a/gpu-control).

- The starting curve is the one in the BIOS, and you choose which sensor each fan follows.
- Ready-made curves: the BIOS one, Quiet, Balanced, Performance and
  [Noctua](https://www.noctua.at/en/support/faqs/how-do-i-optimise-my-fan-settings)'s example (10 % faster on the
  processor fan). “Reset curves to the BIOS ones” brings them all back.
- Short temperature spikes are averaged, and hysteresis is respected when slowing down.
- **Detect what they belong to** works on any motherboard with PWM control. It slows down each output to see which fan
  responds and, with the processor under load, measures which one cools it. It takes about 7 minutes.
- Names from `sensors` (`/etc/sensors.d`) or from the driver are used if present. Without names or detection, the app
  infers them from the chip and marks them as “likely”.
- The ones you leave on “BIOS” are not touched.
- The service maintains the curves, not the window: they stay active with the app closed.

Safeguards:
- The minimum speed is 20 %.
- Within 3 °C of the processor's limit, all configured fans go up to 100 %.
- If one stops spinning, it goes up to 100 % until you apply another configuration.
- If the sensor does not respond, the fan goes back to the BIOS.
- If the service fails or hangs, systemd gives the fans back to the BIOS and restarts the service after 2 seconds; when
  it returns, it resumes the curves.

Do not use it together with `fancontrol` or CoolerControl.

## OC Assistant (michaelnager's guide, r/ryzen)

It implements the “Definitive Guide to Configuring Ryzen CPUs”:
1. In the BIOS: defaults, Vcore and SoC LLC at the 2nd or 3rd level, XMP, and PBO disabled. The app shows the list with
   MSI's menu names when it detects an MSI motherboard.
2. Fixed voltage with a cap: **1.30 V on Zen 2/3** and **1.20 V on Zen 4/5**. You can also choose 0.05 or 0.10 V less to
   prioritize efficiency.
3. It raises the frequency of all cores in 25 MHz steps and tests each one with `stress-ng --verify`. It stops if the
   temperature reaches the limit.
4. Before each step it saves the state to disk. If the computer freezes, after restarting it marks that frequency as
   failed and suggests the last stable one, with a 25 MHz margin.

Nothing is applied at startup during the tests. It requires `sudo pacman -S stress-ng`.

Keep in mind that manual OC disables the automatic boost and the PPT/TDC/EDC limits. It gains multi-core performance and
lowers the temperature, and may lose a little in single-core.

## Requirements

**Computer**
- AMD Ryzen processor (Zen 1 to Zen 5). Designed for desktops (AM4/AM5).
- Linux with systemd and a **Wayland** session (Sway, KDE Plasma, GNOME…). It does not work on X11.

**Required** (on Arch, `makepkg -si` installs it for you)

| Program | Arch package | Purpose |
|---|---|---|
| Python 3.12 or later | `python` | the whole program |
| PyGObject and pycairo | `python-gobject`, `python-cairo` | interface and charts |
| GTK 4 and libadwaita **1.7 or later** | `gtk4`, `libadwaita` | interface |
| librsvg | `librsvg` | icons |
| polkit | `polkit` | asks for the password when applying changes |
| A polkit agent | `polkit-gnome` | shows that window. KDE and GNOME include their own; on Sway you have to install it |

**Depending on what you want to use**

| Feature | Needs | Package |
|---|---|---|
| PBO, Curve Optimizer, manual OC and per-core data | `ryzen_smu` module | `ryzen_smu-dkms-git` (AUR) |
| Voltage and current on Zen 1–3 | `zenpower3` module | `zenpower3-dkms` (AUR) |
| Fan curves | motherboard sensor module ([which one](#fan-module)) | included in the kernel for most motherboards |
| Finding that module and naming the fans | `sensors` | `lm_sensors` |
| OC Assistant tests | `stress-ng` | `stress-ng` |
| Typeface for the numbers | JetBrains Mono | `ttf-jetbrains-mono` |

The AUR modules are built for your kernel: also install its headers (`linux-headers`, `linux-zen-headers`…, whichever
match the kernel you use).

```bash
sudo pacman -S --needed base-devel git lm_sensors stress-ng polkit-gnome ttf-jetbrains-mono
yay -S ryzen_smu-dkms-git zenpower3-dkms
```

Missing items do not prevent the app from opening: **Diagnostics** tells you what they are and how to install them.

## Install (Arch)

```bash
git clone https://github.com/1985a/cpu-control.git
cd cpu-control
makepkg -si
sudo systemctl enable --now cpu-control.service
```

### Kernel modules

| Module | Purpose | Install |
|---|---|---|
| `ryzen_smu` | PBO, Curve Optimizer, manual OC, per-core data, FCLK/memory | `yay -S ryzen_smu-dkms-git` |
| `zenpower3` | SVI2 voltage, current and power (Zen 1–3) | `yay -S zenpower3-dkms` |

```bash
# ryzen_smu: load it now and at every startup
sudo modprobe ryzen_smu
echo ryzen_smu | sudo tee /etc/modules-load.d/ryzen_smu.conf

# zenpower3 needs k10temp not to be loaded
echo 'blacklist k10temp' | sudo tee /etc/modprobe.d/k10temp-blacklist.conf
sudo modprobe -r k10temp && sudo modprobe zenpower
```

Without `ryzen_smu` the app still works as a monitor, with the cpufreq settings and the fans.

### Fan module

It depends on the motherboard's chip. `sudo sensors-detect` finds it and offers to load it at every startup (accept the
default answers). The usual ones are `nct6775` (Nuvoton chips) and `it87` (ITE chips). To load it by hand:

```bash
sudo modprobe nct6775
echo nct6775 | sudo tee /etc/modules-load.d/nct6775.conf
```

Motherboards with the NCT6687 chip, such as some recent MSI ones, need `nct6687d-dkms-git` (AUR); the app has not been
tested with that module. Some motherboards do not allow controlling their fans from Linux.

### Other distributions

It has only been tested on Arch. On another one, install the equivalents of the table and then:

```bash
sudo make install
sudo systemctl daemon-reload
sudo systemctl enable --now cpu-control.service
```

### Sway

```
# password agent (polkit-gnome package)
exec /usr/lib/polkit-gnome/polkit-gnome-authentication-agent-1
# floating window
for_window [app_id="org.cpucontrol.CpuControl"] floating enable, resize set 1280 860, move position center
```

## Support by generation

| Generation | PBO limits | Curve Optimizer | Manual OC |
|---|---|---|---|
| Zen / Zen+ (1000/2000) | experimental (Zen+) | does not exist | experimental |
| Zen 2 (3000, Matisse) | yes | does not exist | yes |
| Zen 2 APU (4000G, Renoir) | yes | does not exist | yes |
| Zen 3 (5000, Vermeer) | yes | yes (±30) | yes |
| Zen 3 APU (5000G, 5500, 5600G…; Cezanne) | yes | yes (±30) | yes |
| Zen 4 (7000, Raphael) | yes | yes (±50) | experimental |
| Zen 4 APU (8000G, Phoenix) | yes | yes (±50) | experimental |
| Zen 5 (9000, Granite Ridge) | yes | yes (±50) | experimental |

“Experimental” means the commands have no public validation. They are enabled in Diagnostics › Experimental features.

**Per-core data and factory values:** they come from the SMU's PM table, which the app knows on Zen 2, Zen 3, Renoir,
Picasso and Cezanne. On Zen 4/5 tuning works the same, but without that data.

## How it works

| Part | Runs as | Purpose |
|---|---|---|
| `cpu-control` | your user | interface; reads /sys, /proc and the service's telemetry |
| `cpu-control-daemon` | root (systemd) | talks to the SMU; publishes RAPL and the PM table; applies profiles |
| `cpu-control-helper` | root via pkexec | validates the profile against the measured limits and passes it to the service |

- **Apply at startup off:** the profile lives in `/run` and disappears when you restart. If a Curve Optimizer that is too
  aggressive freezes the computer, you only need to restart.
- **Apply at startup on:** the profile is saved in `/etc/cpu-control/active.json`.
- **Factory values:** they are captured the first time the service starts on each boot. The frequency ones are read again
  just before the first change, because other services (such as power-profiles-daemon) adjust them later.
  “Reset to factory” only undoes what the app changed.
- **Fans:** they are separate from the profile, in `fans.json` in the same two folders.
- **Suspend:** the profile is applied again when the computer wakes up.
- **Log:** `journalctl -u cpu-control`

## Testing without hardware

`make test` checks fan detection on simulated motherboards with different wiring, and simulates a Ryzen 5 5500 (with and
without ryzen_smu), a 5950X, a 7800X3D and an SMU that rejects Curve Optimizer. `make lint` runs ruff with the
configuration in `pyproject.toml`. `make icons` regenerates the symbolic icons in `data/icons` with
`tools/make-icons.py`.

Visible texts go inside `tr("…")` and their translation in `cpucontrol/i18n/en.json`; a test fails if one is missing.

The interface icons (`cpuc-*-symbolic`) are SVGs made only of fills: GTK recolors them according to the state (green,
amber, red) just like Adwaita's.

The part that runs as root (`helper.py` and `daemon.py`) validates every value against the limits the service measured on
the hardware, ignores the test environment variables and never runs anything through a shell.

## Credits and license

The SMU command IDs, fuse addresses and Curve Optimizer encoding come from
[ZenStates-Core](https://github.com/irusanov/ZenStates-Core). The SMU interface is
[ryzen_smu](https://github.com/amkillam/ryzen_smu)'s. The PM table maps were generated from
[ryzen_monitor_ng](https://github.com/mann1x/ryzen_monitor_ng). They are all GPL-3.0, so CPU Control is also distributed
under **GPL-3.0-or-later** (full text in [LICENSE](LICENSE)). Copyright (C) 2026 Wagner.

Adjusting voltages and limits carries risk. Use moderate values, especially on motherboards with entry-level VRMs
(A320/B350/B450).
