# Changelog

All notable changes to GlanceCam are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html). GlanceCam is
pre-1.0, so it stays in the `0.x` range until the first public release.

## [Unreleased]

### Security

- **Streams play only from your saved cameras.** The stream address the grid
  uses now accepts the main or sub stream of a camera you have added and
  nothing else.
- **Your Home Assistant token stays with your Home Assistant.** The saved token
  is used only for the saved address. Listing cameras from a different address
  needs that address's own token typed in.
- **Logins typed into a camera address stay on the server.** If you entered a
  camera as `rtsp://user:password@...`, or with a `password=` value in a
  snapshot address, the password no longer appears in the camera list, the
  diagnostics page or the edit form. The edit form shows `__set__` in its
  place, and saving the form keeps the stored password.
- **Camera logins are private on disk.** The camera list, saved logins and the
  streaming engine's settings are now readable only by the GlanceCam service,
  and existing files are corrected when GlanceCam starts. On a Raspberry Pi,
  run the installer again to apply this to the streaming engine too.
- **The streaming engine's RTSP port is no longer open to the network** on
  Raspberry Pi and Windows installs. Only GlanceCam itself uses it. Run the
  installer again to apply this.
- **The streaming engine answers only the calls GlanceCam makes.** The rest of
  its own control API and web pages are switched off. Run the installer again
  to apply this, or on Docker download the current `docker/go2rtc/go2rtc.yaml`.
- **Snapshots are always pictures.** A snapshot address that answers with
  anything other than an image, or with an endless stream, is skipped and the
  tile falls back to a frame from the live stream.
- **Settings and cameras are checked when saved.** A camera or setting with a
  value of the wrong kind is refused with a message, so one bad save can no
  longer break the grid or the camera list.

### Fixed

- **Snapshot-only cameras can be edited.** A camera with a snapshot address and
  no stream address now saves from the edit form and from "Add a camera".
- **Reolink cameras added with one tap keep their login.** "Add to grid" on a
  Reolink result now saves the username and password you entered in the
  Reolink form.
- **Trying a Reolink search on another brand of camera** now says the address
  did not answer like a Reolink camera, where it used to show a server error.
- **A password that could never be entered again is refused.** A settings
  password in a form GlanceCam could not check later is now turned down when
  you set it.
- **A camera pop-up from Home Assistant lasts at most a day**, and a duration
  that is not a number falls back to the usual 20 seconds.
- **The Stream Deck keeps running when a camera sends a damaged or oversized
  picture.** That key shows as offline and the rest keep updating.
- **The Raspberry Pi installer finishes on a Pi with no regular user account**,
  where it used to stop without a message when setting up the kiosk.

### Changed

- **The test suite runs on every push.** A new GitHub Actions workflow runs the
  tests and the import check, so a broken change is caught before it ships.
- **Newer streaming engine and player.** go2rtc moves to v1.10.0 on Raspberry
  Pi and Windows installs, along with its matching browser player, which brings
  smoother MSE playback, better keyframe recovery after a dropped packet, and
  fixes for several camera brands.
- **Python 3.15 and current libraries.** The Docker image and the Windows
  installer now run on Python 3.15 with current releases of every library, and
  the web pages use Bootstrap 5.3.9.
- **Tighter service sandbox on the Pi.** The GlanceCam and go2rtc services now
  run with the system folders read-only and home folders hidden. Run the
  installer again to apply it to an existing Pi.
- **Squarer controls.** The toast, menu buttons and layout chips use small
  square corners, and the full screen top bar is a solid dark strip instead of
  a blurred one.

## [0.2.0] - 2026-07-16

### Added

- **Control the wall with a Stream Deck.** Plug an Elgato Stream Deck into a
  Raspberry Pi and each key becomes a live camera thumbnail, refreshing about
  once a second. Press a key and that camera fills the screen; press another to
  switch. More cameras than keys paginate with a "More" key. The Pi installer
  sets it up automatically when a deck is plugged in.
- **Cameras that pop up when something happens.** A Home Assistant automation
  (or anything on your network) can tell GlanceCam to bring a camera full
  screen for a few seconds, so a person at the door or motion in the yard puts
  the right camera on the wall on its own. The display returns to the grid
  afterward.
- **Sound in full screen.** When a camera is full screen, a speaker button in
  the corner unmutes its audio. The grid itself stays silent, and full screen
  starts muted until you ask for sound.
- **A friendly name on the network.** A new Raspberry Pi install reaches the
  web page at `http://glance.local:9292`, and if you set up more than one, each
  takes the next free name (`glance-2`, `glance-3`, and so on) so they never
  collide.
- **Touchscreens land where you tap.** The Pi installer now calibrates a
  connected touchscreen to the display's rotation, so taps line up with the
  tiles on a rotated panel.

## [0.1.0] - 2026-07-16

### Added

- **Run GlanceCam on a Windows PC.** Download `GlanceCam-Setup.exe` from the
  latest release and run it: GlanceCam installs like any other Windows app,
  with a Start Menu entry, a system tray icon to open, stop, or start it (and
  a "start when I sign in" toggle), and a normal uninstall in Programs and
  Features. No Docker, Raspberry Pi, or server required, and your cameras and
  settings survive updates and uninstalls. A scripted PowerShell install
  remains for headless machines.
- **An on-screen menu on the grid.** Tap the top-left corner of the screen
  (or press m on a keyboard) for a translucent bar with the time, the date,
  and one-tap switching between your saved grid layouts. It tucks itself away
  after a few seconds.
- **Cameras that only speak H265 always show a picture.** If a browser or
  display cannot play a camera's full-quality H265 stream, full screen now
  stays on the stream it can play and says so once, instead of going black.
- **Works without internet.** The web interface no longer loads anything from
  the internet, so a camera wall on an isolated network renders correctly.
- **Grid layouts you design.** A new Grid section in settings lets you arrange
  tiles by hand: drag a camera onto the grid, drag tiles to move them, and
  drag a tile's corner to make it any size, on a mouse or the touchscreen.
  Save as many named layouts as you like and switch the display between them.
  Automatic stays the default and now sizes and places tiles by itself, giving
  ultrawide cameras (like the Reolink Duo) double width so they are not
  squeezed into a single square. Editing a layout updates any open grid right
  away, including the device's own screen.
- **First look at GlanceCam.** A minimalist, LAN-only camera viewer that
  shows all your IP cameras in one grid you can glance at. Add a camera by its
  RTSP or snapshot address, and it appears live on the grid. Click any tile to
  fill the screen with that camera (switching to its full-quality main stream
  by default), click again to return. No recording, no cloud, no accounts.
- **Bundled streaming.** GlanceCam runs go2rtc for you and manages its streams
  automatically, so cameras play in the browser over WebRTC with a snapshot
  fallback when a stream is still warming up. Each camera can carry a main
  and a sub channel, and the grid always plays the lighter sub stream.
- **Find cameras automatically.** Enter your camera login once (or pick a
  saved one), press "Find my cameras", and GlanceCam sweeps your network,
  works out each camera's main and sub streams by itself, and shows a
  thumbnail with a single "Add to grid" button. Cameras already on the grid
  say so instead of offering themselves twice. ONVIF search, Reolink channel
  listing, and Home Assistant cameras sit under "More ways to find cameras",
  and every result can still be previewed and picked by hand.
- **Fits your hardware.** GlanceCam measures what the device showing the grid
  can smoothly decode (a Raspberry Pi 4 handles a few live streams, a desktop
  browser many more) and keeps that many tiles live; the rest show refreshing
  snapshots you can tap to bring live. The System section explains the limit
  and suggests improvements, like adding a sub channel to a camera that lacks
  one.
- **Optional settings password.** Lock the settings and camera list behind a
  password while leaving the live grid open, so the wall display is never in
  your way but changes stay protected. The device's own screen is always
  trusted, and the password can be removed again from the Access section.
- **Install on a server or a Raspberry Pi.** A published container image on
  GHCR plus a one-line installer
  (`curl -fsSL https://raw.githubusercontent.com/Syracuse3DPrintingOrg/GlanceCam/main/install.sh | sudo bash`)
  that sets up either a Docker Compose stack or a native Raspberry Pi install
  with its own go2rtc engine. On a Pi with a display attached, it can also
  turn the screen into a dedicated full-screen camera kiosk with rotation
  support. Re-running the same command later updates the install in place.
