# 🖥️ ThinkSmart View Debian

Run an **ultra-light Debian 13** on the **Lenovo ThinkSmart View** (CD-18781Y, the 8" Teams/Zoom desk display), with
working **screen, touch, GPU, speaker, microphones, Wi-Fi, sensors and hardware video decoder**. No Android, no
browser: a clean Linux base with no desktop, for whatever you want to build on it — a voice assistant, a smart-home
panel, a clock, a kiosk. Two optional layers add what some applications need: a web engine (WPE WebKit) to show web
pages, and the GStreamer runtime of an AirPlay receiver (UxPlay) for music and screen mirroring; a third one turns on
the front camera.

<p align="center"><img src="docs/images/thinksmart-view.png" width="720" alt="A ThinkSmart View in landscape showing fastfetch: Debian GNU/Linux 13 (trixie) aarch64, kernel 7.1.3-msm8953, GPU freedreno FD506"></p>
<p align="center"><sub>The ThinkSmart View running this system: the real <code>fastfetch</code> output (v0.1, no application
running). This project is not affiliated with or endorsed by Lenovo; ThinkSmart is a trademark of its owner.</sub></p>

[<img src="https://img.shields.io/github/v/release/m0s4ik/thinksmart-view-debian?include_prereleases&logo=github&label=Release">](https://github.com/m0s4ik/thinksmart-view-debian/releases)
[<img src="https://github.com/m0s4ik/thinksmart-view-debian/actions/workflows/ci.yml/badge.svg">](https://github.com/m0s4ik/thinksmart-view-debian/actions/workflows/ci.yml)
[<img src="https://img.shields.io/badge/Debian-13%20trixie-A81D33?logo=debian&logoColor=white">](https://www.debian.org)
[<img src="https://img.shields.io/badge/kernel-postmarketOS%207.1.3-009900?logo=linux&logoColor=white">](docs/kernel.md)
[<img src="https://img.shields.io/badge/arch-arm64-informational">](docs/hardware.md)
[<img src="https://img.shields.io/badge/license-GPL--3.0--or--later-blue">](LICENSE)
[<img src="https://img.shields.io/badge/Buy%20me%20a%20coffee-m0s4ik-FFDD00?logo=buymeacoffee&logoColor=black">](https://buymeacoffee.com/m0s4ik)

<a href="#built-on-it">Built on it</a> | <a href="#installation">Install it 🚀</a> | <a href="docs/hardware.md">Hardware</a> |
<a href="docs/flashing.md">Flashing over EDL</a> | <a href="docs/known-issues.md">Known issues</a>

**⭐ If you have one of these devices gathering dust, give it a second life, and star the repo if it helps!**

If this project saved you some time, you can also
[buy me a coffee ☕](https://buymeacoffee.com/m0s4ik): it keeps the next one coming.

## Why this one

Built to be **as light as possible**, so that the 2 GB of RAM and the eight small Cortex-A53 cores are left to your
application:

| | |
|---|---|
| 🪶 **~190 MB of RAM** | used by the whole system, kernel included, with no application running: ~1.7 GB left for yours |
| 📦 **~220 Debian packages** | ~470 MB on disk with kernel modules and GPU drivers; the compressed image is ~185 MB |
| ⚙️ **A handful of services** | systemd, journald, udev, NetworkManager, wpa_supplicant, ssh, timesyncd, nftables, avahi (mDNS), plus the audio and light sensor setup. No desktop, no display server, no browser |
| ⏱️ **~14 s boot** | 6 s kernel and initramfs, 8 s userspace (`systemd-analyze`; 24 s in v0.3) |
| 🎮 **GPU without the weight** | Mesa built for this GPU only and without LLVM: ~22 MB instead of the ~170 MB of Debian's Mesa |
| 🧱 **Plain Debian** | apt and Debian's security updates, systemd, nothing custom to learn; the whole image comes from one script you can read |

<sub>RAM measured on our device on 2026-11-04, right after flashing v0.1, with no application running (the picture
above; v0.1 had 208 packages, before avahi). Boot time: the same device on 2026-11-11, 13.1-14.1 s over about ten
boots. Packages and disk: a test build of v0.3-rc3 with the optional layers off (the same on test builds of
v0.4).</sub>

## What works

| | |
|---|---|
| 🖥️ **Display** | 800×1280 Himax or FT8201 panel, framebuffer `/dev/fb0`, backlight 0-4095 |
| ✋ **Touch** | Himax touchscreen, or FT8201 multi-touch (evdev) |
| 🎮 **GPU** | Adreno 506 with a reduced Mesa 26.3 (freedreno, OpenGL ES 3.1, EGL/GBM, Wayland platform, no LLVM): 60 fps with vsync |
| 🎞️ **Video decoder** | Venus hardware decoder (H.264, HEVC, VP8, VP9, MPEG-2/4) through V4L2, with a rebuilt `venus-core` module: 1080p30 H.264 with ~5% of one core |
| 🌐 **Web (optional)** | WPE WebKit 2.54 on the GPU with its sandbox, for an application that shows web pages (`WEB=1`) |
| 📡 **AirPlay runtime (optional)** | GStreamer plugins and libraries for an AirPlay receiver built on UxPlay, shipped by the application (`AIRPLAY=1`) |
| 📷 **Front camera (optional)** | Samsung S5KC505A with jethac's driver (plus flip controls) and a patched DTB: raw RAW10 frames up to 2608×1960 through V4L2, libcamera 0.7 with auto exposure and the GPU debayering, upright, ~14 fps at 2560×1600 (`CAMERA=1`, or [by hand](driver/s5kc505a/README.md#installing)) |
| 🔊 **Speaker** | TAS5782M amplifier with the out-of-tree driver, hardware volume (`Speaker Amp Master`), 16-bit playback |
| 🎙️ **Microphones** | two digital microphones, ready for wake word and speech recognition |
| 📶 **Wi-Fi** | QCA9379 (ath10k), NetworkManager profile from the build config, or from a web page through the setup network (v0.6, [what is tested](docs/wifi-setup.md)) |
| 🧭 **Sensors and keys** | BMA253 accelerometer (rotation), VCNL4200 ambient light and proximity, Vol+ / Vol− keys, camera shutter switch |
| 🔒 **Access** | ssh with keys only, nftables firewall open only to your LAN |
| 🌙 **Suspend** | `systemctl suspend`: under 0.5 W, Vol+ / Vol− or an RTC alarm wake it |
| 🚀 **Headless boot** | ready in ~14 s, survives without a keyboard (no emergency-mode dead ends) |
| 🧩 **Your app on top** | a customization hook adds your application to the image at build time |

Not yet: camera tuning. `poweroff` does not stay off with the power supply plugged in (use suspend, or `systemctl
halt` before unplugging). See [known issues](docs/known-issues.md).

## Coming in v0.6

On the `v0.6` branch, tested on one device: as an upgrade in place, and as a generic image written to it and set up from a phone.

- **Faster boot, 14 s → 11 s**: the firmware loader makes the same links with about 60 processes instead of 500
  (2.4 s → 0.3 s before udev can start), and the audio setup waits for the mixer controls instead of a fixed second.
- **lk2nd 23.1, 11 s → 9 s** (optional, tested on one device): `image/build-lk2nd.sh` builds the bootloader's
  current release, which gives the kernel a random seed (no more waiting for one, and KASLR on) and, in our build,
  no longer writes its name over the boot picture ([docs/flashing.md](docs/flashing.md#upgrading-lk2nd)). Images
  work with the lk2nd of the install guide as before.
- **A clean screen while booting**: the boot picture (below), then the login prompt; the initramfs's leftover
  lines are cleared before the display starts.
- **`mesa-freedreno` 26.3.3-2**: Mesa 26.3.3 (26.3.1 corrected the a505/a506/a510 entries and other a5xx details),
  with our GMEM patch and a second one: a WebGL page with several or heavy colour buffers and MSAA no longer hangs
  (tried with Mesa's simulated GPU, not on a device yet). Mesa's main branch still needs both.
- The front camera starts again after an I²C or power error, instead of staying off until a restart (tried with a
  simulated sensor only); its device tree patch states its licence (BSD-3-Clause).
- The speaker driver tries an I²C write that failed again and says so in the log, and the system no longer sleeps in the
  middle of a load (tried on a simulated chip only).
- **Kernel parts without a device**: `image/fetch-parts-mirror.sh` takes kernel, modules, DTBs, firmware and UCM
  from the postmarketOS package mirror (pinned, byte for byte the files of the tested device) and generates the
  initramfs, which is a newer postmarketOS version (3.12): booted on one device
  ([docs/kernel.md](docs/kernel.md#without-a-device)).
- **Generic image** (`GENERIC=1`): no Wi-Fi profile, user, ssh key, password, host keys or machine-id inside; host keys,
  machine-id and a `thinksmart-xxxxxx` host name are made at the first boot. It joins a network with the Wi-Fi setup (below). Booted and set up on one device
  ([image/README.md](image/README.md#generic-image)). **A built generic image is attached to the release**, so
  nobody has to build one to try the system.
- [Licences of a built image](docs/redistribution.md): what each component allows, where the source of the free
  parts is, and which firmware files come with no licence statement.
- **Wi-Fi setup, step by step**: a device without a saved Wi-Fi network opens its own network
  `thinksmart-setup-xxxxxx`; a phone or a computer joins it (QR code on the screen) and enters the code shown on the
  screen at `http://10.42.0.1/`. Then one step at a time, each checked before the next: the real network, tried at once
  while the page stays open; a login as on a Raspberry Pi (user name with a password, the SSH keys of a GitHub account,
  looked up while you type, or a pasted key); a tick box to install
  [home-companion](https://github.com/m0s4ik/home-companion) (or your own application), host name and time zone; then
  the progress, on the page and on the screen. Done from an iPhone on one device, where the two Wi-Fi roles at once
  were measured as well. Also on demand
  (`systemctl start thinksmart-setup`), by itself after 10 minutes without any network when the saved one stays
  away (new router, new password), and readable by applications from a state file
  ([docs/wifi-setup.md](docs/wifi-setup.md)).
- **Your own boot picture**: `thinksmart-splash` replaces the Lenovo logo that the
  first bootloader shows, keeping a copy of the original; a neutral picture comes with the image, and
  `image/tools/make-splash.py` makes one from any picture ([docs/splash.md](docs/splash.md)).

## What's new in v0.5

Tested on one device, as a written `WEB=1 AIRPLAY=1 CAMERA=1` image of this code
([release notes](https://github.com/m0s4ik/thinksmart-view-debian/releases/tag/v0.5)).

- **Sound that restarts after a pause, and dmix**: rebuilt `q6asm` and `q6asm-dai` (optional in the image, built by
  CI). On the stock modules, stopping and restarting a stream or recovering from an underrun stalls playback, and
  drain only ends on its timeout. Two upstream fixes (`Cc: stable`) and one of ours that makes **dmix** work, so
  several programs can share the speaker ([driver/q6asm](driver/q6asm/README.md)).
- **`mesa-freedreno` 26.3.0-2**: freedreno no longer loops forever sizing its tiles for 4x MSAA with depth (WebKit's
  GPU canvas, WebGL, some Home Assistant dashboards). The web engine runs on the GPU's normal path: **drop
  `FD_MESA_DEBUG=sysmem`** from your units after updating ([image/mesa-patches](image/mesa-patches)). Only WebGL pages
  with several or heavy colour buffers and MSAA need it until v0.6.
- **Docs**: the FT8201 panel variant runs the same image ([hardware.md](docs/hardware.md#the-ft8201-panel-variant)),
  `persist` after repartitioning, EDL tips, and the projects built on this system (below).
- Known: a heavy WebGL page hung the GPU once without sysmem (the kernel recovered it); `/etc/asound.conf` does not
  use dmix yet ([known issues](docs/known-issues.md)).

Upgrading a device in place: the Mesa package attached to the release, and the q6asm modules with
`driver/q6asm/install-module.sh` ([image/README.md](image/README.md#from-v04-to-v05)).

v0.4 brought a faster boot (24 s → 14 s), the optional front camera (`CAMERA=1`) and the boot report
([release notes](https://github.com/m0s4ik/thinksmart-view-debian/releases/tag/v0.4)); v0.3 Mesa 26.3.0 in `/usr`, the
optional web layer and AirPlay runtime, application firewall rules, mDNS, the hardware video decoder and 16-bit audio
([release notes](https://github.com/m0s4ik/thinksmart-view-debian/releases/tag/v0.3)).

## Built on it

The system is a base: the application is yours. Projects that run on it:

- **[home-companion](https://github.com/m0s4ik/home-companion)** (ours): a lightweight voice companion for Home
  Assistant with **Alfred**, an elderly butler, on the screen: a wake word heard on the device, local timers and
  alarms, AirPlay music and screen mirroring, the Home Assistant dashboard one tap away; the thinking is done by the AI
  you already set up in Home Assistant. It is what the optional layers are for: `WEB=1` for the dashboard,
  `AIRPLAY=1` and the video decoder for AirPlay, the freedreno fixes for the web engine on the GPU.

<p align="center"><img src="https://raw.githubusercontent.com/m0s4ik/home-companion/main/docs/images/device-home.png" width="560" alt="A ThinkSmart View running home-companion: Alfred's home screen with the clock, the weather, a reminder, a timer and AirPlay music, and the HA, Talk and More buttons"></p>

- **[Thinksmart-Home](https://github.com/rabfulton/Thinksmart-Home)** (by rabfulton): a native Qt Quick dashboard with
  a voice assistant, radio, weather, music (Jellyfin, Navidrome), films, news and chess, in landscape and portrait;
  you choose the modules.

**Built something on this system?** Add it with a pull request: one line in this list, in the same form (name and
link, then one sentence on what it does), at the end. It should be public and run on this image (say which options, if
any: `WEB=1`, `AIRPLAY=1`, `CAMERA=1`). No repository yet? Open an issue with a few screenshots.

## Installation

> [!WARNING]
> Installing rewrites the eMMC. The script first makes a **full backup** on your computer, the only way back to the
> Lenovo firmware: keep it.

You need a ThinkSmart View CD-18781Y with its power supply, a **USB-A to USB-C cable**, and a computer with Linux or
macOS, Python 3.10 or later and about 11 GB free. One line does the rest:

```bash
curl -fsSL https://raw.githubusercontent.com/m0s4ik/thinksmart-view-debian/v0.6/image/tools/install.sh | sh -s -- --release v0.6-rc2
```

1. **Download**: a ready-made image with nobody's data inside, checked against the release's checksums.
2. **Connect**: it shows which buttons to hold, and waits for the device.
3. **Backup**: the whole eMMC, on your computer.
4. **Install**: it asks before writing, and reads back what it has written.
5. **Set up from your phone**: the device opens its own Wi-Fi network and shows a QR code; there you choose the Wi-Fi, a
   login and, if you want, an application such as [home-companion](https://github.com/m0s4ik/home-companion)
   ([docs/wifi-setup.md](docs/wifi-setup.md)).

To see it first, put `--demo` at the end of the line (a made-up device: no cable, nothing touched) or `--dry-run`
(your device, nothing written). `--restore thinksmart-backup` puts back what was there. Everything it does, and every
step by hand: [docs/flashing.md](docs/flashing.md#in-one-command).

> [!NOTE]
> v0.6 is a release candidate, and **the script has not been tried on a real device yet**, only on a file that stands for
> its eMMC. The image and the setup from a phone have. The Himax panel variant is the one we have; two units with the
> FT8201 panel are reported working.

### Build your own image

For other settings or your own application inside, or with your Wi-Fi and ssh keys already there. On Debian or Ubuntu
(or a VM) with root and about 20 GB free, after putting the parts in `image/parts/`:

```bash
git clone -b v0.6 https://github.com/m0s4ik/thinksmart-view-debian.git
cd thinksmart-view-debian
cp image/config.env.example image/config.env && chmod 600 image/config.env   # Wi-Fi, ssh key, time zone, firewall
sudo ./image/build.sh image/config.env                                         # ~10 min, ends with VERIFY OK
```

Every step, from the parts to the flashing: the **[installation guide 📚](docs/install.md)**.

## Documentation

| | |
|---|---|
| [Flashing over EDL](docs/flashing.md) | the installation script; by hand: backup, lk2nd, repartitioning, writing the image, going back |
| [Build and install your own image](docs/install.md) | from a sealed device to Debian over ssh, step by step |
| [Setup from a phone](docs/wifi-setup.md) | Wi-Fi, login and applications at the first start |
| [Kernel and device files](docs/kernel.md) | where kernel, initramfs, firmware and UCM come from, with or without a device |
| [Licences of a built image](docs/redistribution.md) | each component's licence, where its source is, and the firmware without a licence statement (not legal advice) |
| [Boot](docs/boot.md) | image layout, system services, the headless-boot fixes |
| [Boot picture](docs/splash.md) | replacing the logo the bootloader shows, with your own or a neutral one |
| [Hardware](docs/hardware.md) | panel, audio, Wi-Fi, sensors, keys, camera |
| [Known issues](docs/known-issues.md) | what does not work (yet) |
| [`image/`](image/README.md) | the build script, its options (web layer, AirPlay runtime, front camera), customization hook and upgrades in place |
| [`driver/`](driver/) | the speaker driver ([tas5782m](driver/tas5782m/README.md)), the light sensor ([vcnl4000](driver/vcnl4000/README.md)), video decoder ([venus](driver/venus/README.md)), audio stream ([q6asm](driver/q6asm/README.md), v0.5) and front camera ([s5kc505a](driver/s5kc505a/README.md)) modules, the experimental [thinksmart-poweroff](driver/thinksmart-poweroff/README.md) |

## Roadmap

- [x] Debian 13 image on the postmarketOS 7.1.3 kernel, headless boot
- [x] Speaker, microphones, Wi-Fi, touch, accelerometer, light and proximity sensor, keys
- [x] Customization hook for applications
- [x] Hardware volume of the TAS5782M amplifier
- [x] Mesa 26.3 in `/usr` with the Wayland platform; optional web layer (WPE WebKit 2.54)
- [x] Suspend, woken by the volume keys
- [x] Hardware video decoder (Venus); optional AirPlay runtime
- [x] Mesa 26.3.0 final (v0.3), 26.3.3 (v0.6)
- [x] Fixes for the freedreno GMEM loop: no more `FD_MESA_DEBUG=sysmem` (v0.5, the heaviest WebGL pages v0.6)
- [ ] The GMEM fixes proposed to Mesa upstream
- [ ] `poweroff` that stays off with the supply plugged in
- [x] Wi-Fi setup from a web page at the first boot (v0.6)
- [x] Generic image, set up from a phone (v0.6)
- [ ] Installation in one command (v0.6: not tried on a device yet)
- [x] Faster boot: no initramfs framebuffer wait, 24 s → 14 s (v0.4)
- [x] Faster boot, the userspace part: firmware loader and audio setup, 14 s → 11 s (v0.6)
- [x] lk2nd 23.1 with a random seed for the kernel, 11 s → 9 s (v0.6, optional)
- [ ] Faster boot, the initramfs part (entropy wait, `check_keys`, sub-partition mapping)
- [x] Front camera (S5KC505A), optional (`CAMERA=1`): raw frames, upright frames through libcamera 0.7 on the GPU,
  full size (v0.4)
- [x] Playback that restarts after a stop or an underrun, and dmix: rebuilt q6asm modules, optional (v0.5)
- [ ] Camera sensor tuning (colours are acceptable untuned with libcamera 0.7)
- [x] FT8201 panel variant: same image, working on two units ([hardware.md](docs/hardware.md#the-ft8201-panel-variant))

## Credits

This project stands on the work of others:

- **[rickx/ubuntu-thinksmart](https://github.com/rickx/ubuntu-thinksmart)**: the TAS5782M driver, lk2nd and bootstrap
  images, the repartitioning script, and the research that made Linux on this device practical.
- **[jethac/lenovo-thinksmart-view](https://github.com/jethac/lenovo-thinksmart-view)**: mainline work on the device,
  panel drivers and the camera (S5KC505A) analysis, driver and device tree (the driver used here with flip controls
  added, the device tree rewritten for 7.1.3).
- **[Felix Kaechele (FelixKa)](https://github.com/kaechele)**: the device's support in the kernel this image runs
  ([msm8953-mainline/linux](https://github.com/msm8953-mainline/linux)): the ThinkSmart View device tree, the
  FocalTech FT8201 touchscreen (`edt-ft5x06`) and the QCA9379 SDIO Wi-Fi (`ath10k`); the device's postmarketOS port
  and lk2nd builds ([his images](https://felix.kaechele.ca/projects/thinksmart/)), and the community work in the
  [Home Assistant forum thread](https://community.home-assistant.io/t/lenovo-thinksmart-view-rom-os-development/676324).
- **[msm8953-mainline](https://github.com/msm8953-mainline)**: the kernel.
- **[postmarketOS](https://postmarketos.org)**: kernel package, initramfs, firmware packaging, msm-firmware-loader,
  UCM profiles.
- **[lk2nd](https://github.com/msm8916-mainline/lk2nd)** and **[bkerler/edl](https://github.com/bkerler/edl)**.

## License

Copyright (C) 2026 Andrea Mattera.

- **GPL-3.0-or-later** for everything written for this project (`image/`, `docs/`): see [LICENSE](LICENSE). Source
  files carry an `SPDX-License-Identifier: GPL-3.0-or-later` header.
- **GPL-2.0-only** for the kernel code in [`driver/`](driver/): the TAS5782M driver, a modified copy of rickx's
  driver (changes listed in [driver/tas5782m/README.md](driver/tas5782m/README.md#changes-2026-12-25)), its
  `install-module.sh` and the program that tests it (`image/tests/tas5782m-bench.c`); `thinksmart-poweroff`; the build
  files and `hfi_parser.patch` of the venus and vcnl4000 modules, the build files, patches and `install-module.sh` of
  the q6asm modules (they build the kernel's own sources). Like any Linux kernel module they stay under the kernel's
  license (GPL-2.0-only is not compatible with GPL-3.0). See [driver/tas5782m/LICENSE](driver/tas5782m/LICENSE).
- **BSD-3-Clause** for [`driver/s5kc505a/cd-18781y-front-camera.patch`](driver/s5kc505a/cd-18781y-front-camera.patch),
  the front camera's device tree change: the licence of the kernel's device tree file it applies to.
- [`kernel/config-7.1.3-msm8953`](kernel/config-7.1.3-msm8953) is the kernel configuration of the postmarketOS
  package `linux-postmarketos-qcom-msm8953` (GPL-2.0).
- `image/rootfs/usr/local/sbin/msm-firmware-loader.sh` is based on postmarketOS's msm-firmware-loader and stays under
  its MIT license (rewritten in v0.6 to start fewer processes, same result).
- `image/splash/debian.png` and the `debian.splash` made from it show the Debian Open Use Logo, Copyright 1999
  Software in the Public Interest, Inc.: LGPL-3.0-or-later or CC BY-SA 3.0, at your option.
- **Built images** also contain third-party components under their own licenses: Debian packages, Mesa (MIT and
  others), the postmarketOS kernel, initramfs, firmware and UCM profiles. An image **you** build with your settings
  holds your secrets (Wi-Fi password, ssh host keys): never pass it on. The generic image attached to a release holds
  none; some of its firmware files belong to Qualcomm and Lenovo and carry no licence statement. What each component
  allows, and where the source of the free parts is: [docs/redistribution.md](docs/redistribution.md).

This project is not affiliated with or endorsed by Lenovo. Lenovo and ThinkSmart are trademarks of their owner.
