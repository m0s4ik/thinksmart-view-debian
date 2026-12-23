# Wi-Fi setup from a phone

Since v0.6 every image has `thinksmart-setup`: when the device has **no saved Wi-Fi network** at boot (an image built
without `WIFI_SSID`), it opens its own Wi-Fi network, and a phone gives it the real one. It can also be started on
demand on a device that already has a network. An image built with `WIFI_SSID` behaves as before: the boot check
finds the profile and nothing else runs.

**Tested on one device** (Himax panel, an iPhone) with [the guarded test](#testing-on-a-device), on a device that
already had a network: the QR code, the page, a wrong code, a wrong Wi-Fi password and the right one. Not tested: a
first boot without any saved network (the generic image), Android phones, a hidden network, the optional settings.
The logic is also covered by unit tests without Wi-Fi (`image/tests/`).

The idea and the open network with a code on the screen come from
[casdr/thinksmart-view-kiosk](https://github.com/casdr/thinksmart-view-kiosk) (MIT), which has the same setup for its
Firefox kiosk; the code here is our own.

## How it works

1. **Start**. At boot `thinksmart-setup-boot.service` runs `thinksmart-setup-needed`, a few lines of sh that look
   for a Wi-Fi client profile among NetworkManager's keyfiles (`/etc/NetworkManager/system-connections`,
   `/usr/lib/NetworkManager/system-connections`; access point profiles do not count). With one, the unit is skipped
   and that is all (about 15 ms of sh, off the critical chain; Python is not started). Without one, it starts
   `thinksmart-setup.service`.
2. **Access point**. The service waits for the Wi-Fi device, scans the networks around (impossible once the radio is
   an access point), then starts an open network **`thinksmart-setup-xxxxxx`** (the last six hex digits of the Wi-Fi
   MAC) through NetworkManager: an in-memory profile in `/run/NetworkManager/system-connections` (gone at reboot),
   `mode=ap`, band 2.4 GHz, `ipv4.method shared` with the address **10.42.0.1/24** (NetworkManager runs dnsmasq for
   DHCP and DNS: the image has `dnsmasq-base`, the program only), no IPv6.
3. **Code**. A random 6-digit code is shown on the screen only. The page asks for it first; a right code gives the
   browser a random session cookie (`HttpOnly`, `SameSite=Strict`). After **5 wrong codes** the screen shows a new
   code and no code is accepted for 30 s.
4. **Page**. `http://10.42.0.1/` (any other name or path redirects there, and the page answers under that address
   only; with
   `/etc/NetworkManager/dnsmasq-shared.d/thinksmart-setup.conf` every name resolves to the device, so phones that look
   for a captive portal usually open the page by themselves). One self-contained HTML page, English, no external
   resources: the networks found with their signal (strongest first), "Other network" for a name typed by hand with
   "Hidden network", the Wi-Fi password, then **Login**, as when writing a Raspberry Pi card: a **user name** with
   a **password**, and/or a **GitHub user name** whose public SSH keys the device fetches once it is online
   (`https://github.com/<name>.keys`), and/or a pasted SSH public key (easier from a computer that joined the setup
   network). Under "More options": a host name, a time zone. The user is created like a Pi's first user: a home,
   `sudo` without a password prompt, the groups for sound, video and input; a login password also switches on ssh
   logins with a password (`/etc/ssh/sshd_config.d/10-thinksmart-setup.conf`; the firewall lets only the LAN reach
   ssh). Root stays locked. A key pasted without a user name goes to root, as before. On a device that nobody can
   log in to (no password and no key anywhere: a generic image before its setup) the page does not go on without
   the account: without one the only way in later would be writing the image again.
5. **Joining**. The account and the optional settings are applied first (`useradd`, the password through
   `chpasswd`'s input, a pasted key appended to the user's `authorized_keys` unless it is already there; `hostnamectl` and `/etc/hosts`, avahi restarted; `timedatectl`). Then the access point goes
   down and the network is tried with an in-memory profile; the password goes into that keyfile (0600), never on a
   command line. When it connects (60 s at most), `nmcli connection modify` saves it to
   `/etc/NetworkManager/system-connections` as the image's own profile is (autoconnect, priority 100, endless
   retries, the fixed MAC of an older profile if it had one), older profiles of the **same network name** are deleted,
   the screen shows "Connected to … / Address …" for 20 s and the service ends. Other saved networks stay. With a
   GitHub user name the keys are fetched right after connecting; if that fails (no such user, no keys, no internet)
   the network is **not kept** and the setup network comes back with the reason, so nobody is left with a device
   that is online and closed.
6. **Failure**. When it does not connect, the in-memory profile is deleted, the networks are scanned again and the
   access point comes back with the reason on the screen and on the page ("wrong password", "not found", "no address
   from DHCP", ...). The code and the session stay the same, so the person only joins the setup network again and
   reloads the page.
7. **Time limit**. With a saved network, the access point gives up after **15 minutes** without changes (a right
   code or a new attempt starts the 15 minutes again) and NetworkManager brings the saved network back. Without one,
   it stays up until a network works.
8. **Leaving**. `systemctl stop thinksmart-setup` at any time: access point and firewall rules gone, back to the saved
   network if there is one. `ExecStopPost` runs `thinksmart-setup cleanup`, so a killed or crashed run leaves no
   access point and no open port either. The service restarts after a crash (10 s).

Nothing runs once it has ended: no daemon stays around.

## Starting it on demand

```bash
systemctl start thinksmart-setup     # the current Wi-Fi connection drops: from ssh, you lose the session
systemctl stop thinksmart-setup      # leave it
thinksmart-setup status              # prints /run/thinksmart-setup/state.json, or "not running"
```

An application starts it the same way (as root, or through its own root helper).

**No key press in the system.** casdr's kiosk starts the setup with Volume Up held for 5 seconds. Here the volume
keys belong to the applications: they already read `gpio-keys` for the volume, sleep and their own gestures, and
a system daemon reading the same input device would run all the time (the image has no daemon that sits idle for this)
and could clash with what an application does with a long press. An application that wants a key, a menu entry or a
gesture for it runs `systemctl start thinksmart-setup`.

**When the saved network stays away** (moved house, new router, new password), the device starts the setup by
itself: `thinksmart-setup-watch.timer` looks once a minute, and after **10 minutes without any network** (Wi-Fi or
Ethernet; `OFFLINE_MINUTES` in `/etc/default/thinksmart-setup`, `0` turns it off) it starts the service. The setup
ends after its 15 minutes without changes and the saved network is tried again, so the two alternate: a router
that was only switched off is found again, at worst 15 minutes after it comes back. Wi-Fi switched off on purpose
(`nmcli radio wifi off`) and time spent suspended do not count. The logic is covered by unit tests; it has not
been watched on a device through a real outage.

## On the screen

The system has no graphical interface, so the instructions go to a text console: **virtual terminal 8** (logind
starts login prompts only on 1-6), turned for the stand: the panel is 800×1280 portrait and the device stands in
landscape. The kernel's console cannot turn here (`CONFIG_FRAMEBUFFER_CONSOLE_ROTATION` is off in the device's
kernel, and writing `fbcon/rotate` does nothing), so the program draws the same grid of characters as pixels on
`/dev/fb0`, turned, with the console's own 8×16 font: **160×50 characters**, about 0.3 s per screen. The colours are
the page's (one blue accent, red for an error, green when connected). Without a framebuffer it falls back to plain
text on the console, not turned (100×80). The service switches to the terminal, and back to the previous one when it
ends.

The QR code (`WIFI:T:nopass;S:thinksmart-setup-xxxxxx;;`, which phone cameras offer to join) comes from `qrencode`
(version 3 at error correction M, 29 modules) and is drawn with two character cells per module, so each module is a
16×16 pixel square: 33×33 modules with the quiet zone = 528 pixels, about 7 cm on the panel. Light modules are white, dark ones black, with 48 pixels of margin from
the screen's edge (on a plain text console: the console's white, grey `#aaaaaa`); the unit test decodes this at both console sizes. The
code is drawn in large digits (3×5 blocks of 16×16 pixels). An example at 160×50 (`thinksmart-setup render --plain`;
`#` = white cell: the QR code's light modules and quiet zone; `+` = coloured cell: its dark modules, the code's digits):

```
      ##################################################################
      ##################################################################
      ####++++++++++++++####++++##++##############++##++++++++++++++####
      ####++##########++####++++####++++++++++##++####++##########++####
      ####++##++++++##++##++##++++++##########++++++##++##++++++##++####
      ####++##++++++##++##++##++##++++##++####++##++##++##++++++##++####    Wi-Fi setup
      ####++##++++++##++##++##++##++##++########++####++##++++++##++####
      ####++##########++##++++####++++##++##++####++##++##########++####    1. Join the Wi-Fi network
      ####++++++++++++++##++##++##++##++##++##++##++##++++++++++++++####       thinksmart-setup-a1b2c3
      ####################++++##++####++##++####++++####################       (scan the code on the left: no password)
      ####++##++++++++++####++++####++##++++++++##++##++++++++++########
      ####++++++++++##################++++####++++####++##++++####++####    2. Open
      ####++++++++##++++++++++##++++++##++++++##++##++##++####++##++####       http://10.42.0.1/
      ####++++##++##++####++##++++##++++########++++##++++++++####++####
      ####++++######++++++++####++++++##++++########++++++####++++++####    3. Enter this code:
      ########++++##++##++++++++++####++++####++++++##++##++++++++++####
      ######++++++++##++####++##++++++##++##++++++######++##############       ++  ++  ++++++  ++++++  ++++++    ++    ++++++
      ####++++++##########++######++++++##++++++++++####++++++##########       ++  ++  ++  ++      ++  ++  ++  ++++    ++
      ########++####++++######++++##++##++++######++++##++++############       ++++++  ++++++  ++++++  ++++++    ++    ++++++
      ####++++##########++++++####++##++++++##########++##++####++++####           ++  ++  ++  ++          ++    ++        ++
      ####++##++##++##++++##++++##++########++##++##++########++++######           ++  ++++++  ++++++  ++++++  ++++++  ++++++
      ####++####++##############++++############++++##++++++######++####
      ####++########++++++++####++######++##++++##++++++++++##++++++####    Without changes the device goes back to its saved Wi-Fi network at 18:14.
      ####################++++##++++++##++########++######++++##########
      ####++++++++++++++######++##++++++++++++####++##++##++##++##++####
      ####++##########++##++##++####++####++##++##++######++++++##++####
      ####++##++++++##++##++++++######++++++####++++++++++++##++++######
      ####++##++++++##++##++##++##++++##++++######++++++##++++##++######
      ####++##++++++##++##++++####++++++++++++##++##++++##++##++++######
      ####++##########++####++####++######++############++##++++++++####
      ####++++++++++++++##++##++##++++++++######++####++++++++++++######
      ##################################################################
      ##################################################################
```

(Characters other than ASCII are never written, so the kernel's built-in font is enough: the image has no console
font package.)

**An application that shows its own picture keeps the screen.** With `CONSOLE=auto` (the default) the console is
used only when no program is DRM master (`/sys/kernel/debug/dri/*/clients`; KMS programs often leave the terminal in
text mode, so that alone does not tell) and the terminal is not in graphics mode. Otherwise, and with `CONSOLE=off`,
the application shows the setup itself from the state file. Settings in `/etc/default/thinksmart-setup`: `CONSOLE`
(`auto`, `off`, `force`), `CONSOLE_VT`, `CONSOLE_ROTATE` (`3`: the panel's top at the person's right, as on the
ThinkSmart View's stand; `1`: at the left; `0`: plain text, not turned), `FALLBACK_MINUTES`.

## State file (for applications)

`/run/thinksmart-setup/state.json` (mode 0644) exists while the service runs and is replaced atomically on every
change; it is removed when the service ends. The fields are stable (`version` changes if they ever do not):

| Field | |
|---|---|
| `version` | `1` |
| `state` | `starting` (waiting for the Wi-Fi device, scanning), `waiting` (access point up: show `ssid`, `wifi_qr`, `url`, `code`), `connecting` (trying the network the person chose: the access point is down), `installing` (connected, and an application chosen on the page is being installed: `app`, `step`), `connected` (shown for 20 s, or 2 minutes with an `install_error`, then the service ends), `error` (the access point did not start: `error` says why, retried every 30 s), `stopped` (the last state written before the file is removed) |
| `ssid` | name of the setup network (empty when it is not up) |
| `address` | `10.42.0.1` while it is up |
| `url` | `http://10.42.0.1/` while it is up |
| `wifi_qr` | the text to put in a QR code to join the setup network |
| `code` | the 6 digits to show (empty when the access point is not up) |
| `error` | why the last attempt failed, or why the access point did not start; `""` otherwise |
| `network` | the network being joined or joined (`connecting`, `connected`) |
| `network_address` | the device's IPv4 address on it once `connected` |
| `app`, `step` | while `installing`: the application's name and what is being done |
| `install_error` | why an application was not installed; `""` otherwise |
| `fallback_at` | Unix time when the device goes back to its saved network, `null` without one |
| `updated` | Unix time of this version of the file |

The file holds the code: any local user can read it. The code protects against people within radio range, not
against programs on the device.

## Applications

Below the login the page lists the applications the image knows, each with a tick box, none ticked: the system does
not need any. A ticked one is installed once the device is online: the screen shows "Installing ..." with the step,
and the application takes the screen when it is ready (home-companion then asks for the language and Home Assistant
there). If it fails, the reason stays on the screen for two minutes and the device is still set up; try again with
`sudo thinksmart-app-install install <id>`.

An application is a file `/etc/thinksmart-setup/apps.d/<id>.json`; the image has one, `home-companion.json`:

```json
{
  "name": "home-companion",
  "description": "A voice assistant and smart display for Home Assistant, with Alfred the butler.",
  "url": "https://github.com/m0s4ik/home-companion",
  "repo": "m0s4ik/home-companion",
  "asset": "home-companion-*-arm64.tar.gz",
  "sums": "SHA256SUMS",
  "run": ["./install.sh", "--yes"],
  "installed": "/opt/home-companion/VERSION"
}
```

`thinksmart-app-install` (root, started by the setup as `thinksmart-app-install.service`, outside the setup's
sandbox) takes the **latest release** of `repo` from GitHub over HTTPS, checks the one file named like `asset`
against its SHA-256 in the release's `sums` file, unpacks it under `/var/tmp` (it must hold one directory) and runs
`run` there as root; the installer's output goes to `/var/log/thinksmart-app-install-<id>.log`. The checksum comes
from the same release as the bundle: it catches a broken download, not a taken-over repository. **An application
listed in `apps.d` is trusted like the image itself**; only root writes that directory, and the page can only choose
among its ids. Remove a file to stop offering it; add one to offer your own. `APPS_TICKED` in `/etc/default/thinksmart-setup` (and in
`config.env` when building) names the ones whose box starts ticked, for an image made for one application. `thinksmart-app-install list` shows
them.

Not tried on a device yet: the download and the checksum were run against the real home-companion release on the
build machine, the rest with made-up releases in the tests.

## Firewall

The image's policy drops inbound traffic except ssh and mDNS from the LAN. `/etc/nftables.conf` has an **empty chain
`setup`** that the input chain jumps to before its rules for the LAN (the default LAN ranges contain the access
point's 10.42.0.0/24). Only while the access point is up does the service put its rules there, all bound to the
access point's interface: replies, DHCP (UDP 67), DNS (UDP/TCP 53 to 10.42.0.1) and the page (TCP 80 to 10.42.0.1)
are accepted, **everything else from the access point's clients is dropped**: no ssh, no mDNS, no application
port. The rules are flushed before the access point goes down, by `cleanup` after a crash, and by any reload of
nftables (the service notices within 10 s that they or the access point are gone and starts both again). On the normal network nothing new is open; the web server is also bound to 10.42.0.1 only. The forward
chain drops everything, so the setup network does not route anywhere (NetworkManager's shared mode turns IP forwarding
on and adds a masquerade table: both are harmless with that policy). On an image whose `nftables.conf` has no `setup`
chain (before v0.6), the service adds the chain and puts the jump at the top of the input chain at run time.

## Privileges

`thinksmart-setup run` is root for NetworkManager, nftables and the console, under a systemd sandbox (capabilities
limited to `CAP_NET_ADMIN`, `CAP_NET_BIND_SERVICE`, `CAP_SETUID`, `CAP_SETGID`, `CAP_SYS_TTY_CONFIG`; `/usr` and
`/boot` read-only). The web server is a child process that binds port 80, then drops to `nobody` with no groups
before it reads a single request; it asks the root process for everything (status, code check, submit) over a socket
pair, and the root process validates every field before using it. The separation is thin: the state file with the
code is world-readable (applications show it), so a flaw in the web child would still reach the code. The page
serves at most 32 connections at once. Python standard library only.

## Threats

The setup network is **open**, because casdr found that this device's Wi-Fi firmware (QCA9379, `ath10k_sdio`)
cannot install WPA keys in access point mode. That is their finding, **not verified by us**. Within radio range,
while the setup runs:

- **Anyone can join the setup network** and see the page, but cannot do anything without the code. Guessing is slow:
  5 tries per code, then 30 s with no tries at all and a new code; on average about two months of continuous guessing, and with
  a saved network the setup ends after 15 minutes. The same lockout lets someone in range **block the setup for as long as they
  keep sending wrong codes** (five every 30 s change the code each time), and so does filling the access point's
  address pool; neither gets them in.
- **Everything on the setup network travels in clear** (plain HTTP on an open network): someone recording the radio
  traffic learns **the Wi-Fi password the person types**, the code and the session cookie, and with the cookie could
  send their own network before the person does. This is the real cost of an open setup network. Prefer a quiet
  moment, change the password afterwards if this matters to you, or bake the profile into the image with `WIFI_SSID`
  (as before v0.6), which never opens a setup network.
- **An impostor network** with the same name could show a copy of the page and collect the password; the real code
  is only on the device's screen, but a copy of the page does not need it to ask for a password.
- What a person with the code can do is limited to what the page offers: join a network, make a user with sudo (password or
  keys), add an ssh key for root, set the host name and the time zone, have an application of `apps.d` installed. The login password crosses the open setup
  network in clear like the Wi-Fi password does; keys (pasted or from GitHub) are public and do not matter. That is root access by design: whoever stands at the device and reads its
  screen owns it.

## Testing on a device

`image/tools/setup-device-test.sh root@<device> [minutes] --i-am-at-the-device`, from the build machine, by someone
next to the device with a phone, on a device that **has** a saved network. It installs nothing: the program runs from
`/run` as a transient unit, and before it starts, two transient timers are scheduled in systemd, independent of the
program: after `minutes` (default 10) they stop the test, remove the access point and its rules and bring the saved
connection back; 5 minutes later, if the Wi-Fi is still not connected, they reboot the device. The code is printed in
the terminal before the access point starts (the screen may belong to an application). The device needs `dnsmasq`
(package `dnsmasq-base`; images before v0.6 do not have it).

## Open points

- The access point stays **open** (decided for v0.6: simplest for the person, and the code on the screen is the
  protection). WPA2 on it remains worth trying on a device (`802-11-wireless-security.key-mgmt wpa-psk` on the
  access point profile, the key shown in the QR code): if the firmware can do it, the password would no longer
  cross the air in clear.
