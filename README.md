# GlanceCam

GlanceCam is a quick-glance camera viewer for your local network, and a service
tool for the cameras on it. Point it at your IP cameras and it shows them all in
one grid you can take in at a glance. Click a camera to fill the screen, click
again to go back.

On a job, the same program commissions new cameras, finds out what is wrong with
old ones, and keeps a record of both.

GlanceCam is not an NVR: it does not record, it has no timeline to scrub, and
nothing leaves your network.

## What you get

- One live grid of all your cameras, sized to fill the screen. Design your own
  layouts by dragging tiles, or let GlanceCam arrange them and give an ultrawide
  camera the room it needs.
- Finds the cameras on your network, works out their streams from the login you
  type, and replaces an old camera with a new one in the same place.
- Click any tile to go fullscreen on that camera, click again to return. In
  fullscreen a speaker button turns the camera's audio on; the grid stays quiet.
- Works in any browser on your LAN, and on a Raspberry Pi wired to a display
  as a dedicated kiosk. On a Pi the web page is at `http://glance.local:9292`,
  and a connected touchscreen is calibrated to the display's rotation.
- Streaming handled for you by a bundled go2rtc engine (RTSP, ONVIF, and HTTP
  cameras in; WebRTC in the browser, with a snapshot fallback).
- Cameras that come to you: a Home Assistant automation can pop the right
  camera up full screen when it sees a person or motion, and the display
  returns to the grid on its own.
- Plug an Elgato Stream Deck into a Pi and every key becomes a live camera
  thumbnail; press one to put that camera on the screen.
- An optional password that locks the setup pages while leaving
  the live grid open.
- Commissioning: a new password, a view-only account, clock, name and address for
  one camera or thirty, with cloud access and other open doors closed.
- A camera port: plug a camera straight into a Raspberry Pi and it is found,
  whatever address it has.
- Diagnostics that measure the network path and the streams and say what to do.

## Quickstart with Docker

You need Docker and the Compose plugin.

```bash
curl -fsSL https://raw.githubusercontent.com/Syracuse3DPrintingOrg/GlanceCam/main/docker-compose.prod.yml -o docker-compose.yml
docker compose up -d
```

Then open `http://YOUR-HOST:9292` in a browser and choose Add Camera. The app runs on port 9292; go2rtc's WebRTC port (8555) is
published so browsers on your LAN can play the streams.

To build and run from a checkout of this repo instead:

```bash
docker compose up -d --build
```

## Cameras

**Add a camera.** Cameras, Add Camera searches the network and lists what it
finds. Choose Set Up, enter the camera's login, check the picture and save. For
a camera on another network, type its address or its stream address. In Docker
the search may see only Docker's own network, so enter your home network's range
(for example `192.168.1.0/24`); it is remembered.

**Replace a camera.** Choose Replace beside the old camera and set up the new
one. It takes over the old one's name, position and place in your layouts.

**A camera that changed address** shows as Moved in the search. Update Address
points the saved camera at the new one.

| Shown in the search | Meaning |
|---|---|
| New | A camera that is not on Live View yet |
| Saved | Already one of your cameras |
| Commissioned | Set up with this GlanceCam before. Its login is known |
| No password | New, and waiting for its first password. Commission it |
| Moved | One of your cameras, at a new address |
| Possible | Answers like a camera might. Set it up if you recognise it |
| No stream | A camera maker's device that offers no local stream |
| Not reachable | Announces itself from an address outside your network, as new cameras do. Use the camera port |

## Service tools

### Networks

Networks lists the ranges a search covers. The networks this device is on are there
already; add others, such as a camera VLAN, or let Find Networks look for them. It
asks the usual router addresses, so a network that is closed off from this one does
not show up. One search covers up to 32 networks the size of a /24.

### Commissioning

1. Under Logins, save the administrator login your cameras should have, and a viewer
   login if you want one. A password of 15 or 16 characters suits every maker.
2. Under Commissioning, Profiles, make a profile: which logins, the time server and
   time zone, and whether cameras keep their address, take one by DHCP, or get fixed
   ones in order from the first you enter.
3. Search the network or enter an address, tick the cameras, and choose Commission.

| Cameras | How they are set up |
|---|---|
| Hikvision, and brands built on it | Activation with the first password, then ISAPI |
| Dahua, Amcrest, Lorex and similar | First password as on the camera's own page, then the HTTP API |
| Axis | First account and settings over VAPIX |
| Reolink | Web port opened first where it is closed, then the camera's API |
| Others | ONVIF, where the camera offers it |

A camera that already has a password needs it: choose the login under Current Login.
Factory Login tries what the maker published, at most three times per camera in half
an hour. Makers differ in what can be set over the network. A step a camera does not
offer is reported as skipped, and the rest go on.

### Camera Port

For a camera that is new, has a forgotten address, or came back from a site. It needs
GlanceCam installed directly on a Raspberry Pi or another Debian computer.

1. Connect the camera to the Ethernet port or a USB Ethernet adapter. The Raspberry Pi
   does not power it: use a PoE injector, a PoE switch in between, or the camera's own
   supply.
2. Under Camera Port, choose Use for Camera beside that port.
3. The camera appears within a minute or so. Commission it, diagnose it, or open its
   web page.
4. Choose Give Port Back.

While it is in use the port is separate from everything else on the device: the camera
cannot reach your network, nobody on your network can listen in while it gets its
password, and an address that is also in use there is no problem. If
the port carries the device's own network connection you are asked first, and it cannot
be the one you are connected through; use the device's own screen or Wi-Fi instead. The
port is given back by itself when no page has asked about it for half an hour, and by a
restart.

A camera set to a fixed address joins Live View right away and shows a picture once it
is installed. One set to DHCP is recognised by the next search on its network.

### Diagnostics

Choose a saved camera or enter an address. The login is tried once. The report says what
was found and what to do:

| Check | Looks for |
|---|---|
| Network path, cable link | Lost packets, slow answers, a bad cable |
| Services, ONVIF, clock | RTSP switched off, a clock that is wrong |
| Login, accounts | A refused login, accounts nobody needs |
| Streams | Size, frame rate, bitrate, time between full pictures, lost packets, a camera that ends the stream by itself |
| Open doors | Video without a login, Telnet, FTP or SSH, a factory login that still works |

### Service Log

Every commissioning and diagnosis is recorded, with the camera's serial number, firmware,
MAC address and address. Export CSV gives a spreadsheet file to hand over.

### Before using these on somebody else's network

Set a settings password under Configuration: without one, anyone on that network can open
these pages. If you reach GlanceCam by a public name through a reverse proxy, set the
environment variable `GLANCECAM_HOSTS` to that name, or the service tools refuse it.

## Raspberry Pi native install

GlanceCam can also run directly on a Raspberry Pi, no Docker required. Flash
Raspberry Pi OS Lite (64-bit) with Raspberry Pi Imager, boot it, SSH in, and
run:

```bash
curl -fsSL https://raw.githubusercontent.com/Syracuse3DPrintingOrg/GlanceCam/main/install.sh | sudo bash
```

That one line is the whole install: it fetches GlanceCam, sets up Python, the
app, and its own go2rtc streaming engine as systemd services, and serves the
grid on port 9292, same as the Docker install. If it finds a display attached
to the Pi, it offers to turn the Pi into a dedicated camera kiosk: a
full-screen Chromium window with no address bar, no settings gear, and no way
to leave the grid by accident. Say no (or unplug the display) and the Pi just
runs the server; any browser on the LAN still works.

Prefer to read a script before running it as root, which is always a
reasonable instinct: download it first, then run it locally instead of
piping.

```bash
curl -fsSL https://raw.githubusercontent.com/Syracuse3DPrintingOrg/GlanceCam/main/install.sh -o install.sh
less install.sh
sudo bash install.sh
```

Piping the one-liner never prompts for anything (there is nothing to type
into a pipe); it picks sensible defaults and installs the kiosk automatically
when a display is attached. To choose explicitly instead, set an environment
variable or pass a flag:

```bash
curl -fsSL .../install.sh | sudo GLANCECAM_ROTATION=90 bash
# or, from a local copy:
sudo bash install.sh --rotation 90 --kiosk true
```

See `install.sh --help` for the full list of flags and environment
variables (`GLANCECAM_MODE`, `GLANCECAM_KIOSK`, `GLANCECAM_ROTATION`,
`GLANCECAM_HOSTNAME`, `GLANCECAM_TOUCH`, `GLANCECAM_STREAMDECK`,
`GLANCECAM_CAMERA_PORT`).

The camera port uses a small helper that runs as root, only while it is needed. Leave it
out with `GLANCECAM_CAMERA_PORT=false`.

On a Pi the web page is also reachable by name at `http://glance.local:9292`.
Set up a second GlanceCam Pi and it takes the next free name (`glance-2`,
`glance-3`, and so on) so the two never clash.

### With DDT

DDT (DanForge Dev Tools) is a console that installs tools on Raspberry Pis.
Choose GlanceCam in its catalog to install it on a device. On a Raspberry Pi that shows the DDT launcher, GlanceCam opens as one of
the launcher's tools, and the screen, touch calibration, hostname and Stream
Deck stay as DDT set them. The one-line install above does the same on such a
Pi. On a screen without the launcher, use the one-line install for the kiosk.

### Stream Deck

Plug an Elgato Stream Deck into the Pi and the installer sets it up on its
own. Each key shows a live thumbnail of one camera, refreshing about once a
second; press a key to bring that camera up full screen on the display. With
more cameras than keys, a "More" key pages through them. Turn it off (or force
it on without a deck plugged in yet) with `GLANCECAM_STREAMDECK=false|true`.

## Run GlanceCam on a Windows PC

A Windows PC can host GlanceCam on its own, no Raspberry Pi and no server.
Download **GlanceCam-Setup.exe** from the
[latest release](https://github.com/Syracuse3DPrintingOrg/GlanceCam/releases),
run it, and GlanceCam appears in your Start Menu and system tray. Right-click
the tray icon to open the camera grid, start or stop GlanceCam, or have it start
when you sign in. When it finishes, open `http://localhost:9292` and add your
first camera. To remove it later, use Programs and Features like any other app.

Your cameras and settings live in `C:\ProgramData\GlanceCam` and are kept when
you uninstall (delete that folder by hand if you want them gone). See
[scripts/windows/README.md](scripts/windows/README.md) for more.

### Headless install (PowerShell)

For a server with no one signed in, or a scripted setup, there is a no-GUI
installer that runs GlanceCam as background Scheduled Tasks instead of a tray
app. Open **Windows PowerShell as administrator** (right-click it and choose
"Run as administrator") and run:

```powershell
irm https://raw.githubusercontent.com/Syracuse3DPrintingOrg/GlanceCam/main/scripts/windows/install.ps1 | iex
```

It sets up the same private Python runtime, app, and go2rtc engine under
`C:\GlanceCam` and serves the grid on port 9292, but with no tray icon. Use this
or the Setup.exe, not both: they bind the same ports, so uninstall one before
installing the other.

### Prefer Docker Desktop

If you already run Docker Desktop, the Docker quickstart above works on Windows
too: download `docker-compose.prod.yml`, then `docker compose up -d`.

### Just want a viewer on this PC

You do not have to install anything to *watch* the cameras. If GlanceCam is
already running somewhere on your network, any desktop is a browser client:
open `http://YOUR-HOST:9292` in Chrome, Edge, or another Chromium-based browser
and you have the grid. This works for any PC on your LAN, not just Windows.

To turn that browser into a dedicated full-screen display, make a shortcut that
launches it in app mode pointed at the server, for example:

```
"C:\Program Files\Google\Chrome\Application\chrome.exe" --kiosk --app=http://YOUR-HOST:9292/?kiosk=1
```

Press Alt+F4 to close it. The kiosk auto-behaviors described above (hiding
the settings gear, blocking navigation away from the grid) are specific to
the Raspberry Pi install; a remote browser like this one always gets the
plain camera grid, which is what you want on a shared desktop anyway.

## Updating

**Docker:** GlanceCam ships with Watchtower turned on by default, so a
running install picks up new releases on its own once a day. To update right
away instead of waiting, or if you turned Watchtower off:

```bash
cd /opt/glancecam   # or wherever you put docker-compose.yml
docker compose pull && docker compose up -d
```

To stop automatic updates, stop the Watchtower service:

```bash
docker compose stop watchtower
```

**Raspberry Pi native install:** re-run the exact same one-liner you used to
install it. It re-fetches the app, updates dependencies, and restarts the
services; your cameras and settings (under `/opt/glancecam/data`), rotation and
touch calibration are kept. An install from DDT is updated from DDT:

```bash
curl -fsSL https://raw.githubusercontent.com/Syracuse3DPrintingOrg/GlanceCam/main/install.sh | sudo bash
```

**Windows (Setup.exe):** download the newer GlanceCam-Setup.exe from the
[latest release](https://github.com/Syracuse3DPrintingOrg/GlanceCam/releases)
and run it. It installs over the existing version in place and keeps your
cameras and settings under `C:\ProgramData\GlanceCam`. The tray app does not
update itself in this release, so check the releases page when you want the
latest.

**Windows (headless PowerShell install):** re-run the same one-liner in an
administrator PowerShell. It refreshes the app, dependencies, and go2rtc, then
restarts the tasks; your cameras and settings (under `C:\GlanceCam\data`) are
never touched:

```powershell
irm https://raw.githubusercontent.com/Syracuse3DPrintingOrg/GlanceCam/main/scripts/windows/install.ps1 | iex
```

## License

MIT. See [LICENSE](LICENSE).
