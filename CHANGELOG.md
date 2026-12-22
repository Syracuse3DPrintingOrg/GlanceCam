# Changelog

All notable changes to GlanceCam are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html). GlanceCam is
pre-1.0, so it stays in the `0.x` range until the first public release.

## [Unreleased]

## [0.4.0] - 2026-12-22

### Added

- **Commissioning.** Gives one or several new cameras everything they need in one
  run: a first or new administrator password, a view-only account, the clock and
  time zone, RTSP and ONVIF switched on, cloud access, UPnP, Telnet and SSH
  switched off, a name and an address. Each step is reported as it happens. A
  profile keeps these settings for a site, so the next camera takes one press.
  Hikvision, Dahua (with Amcrest and Lorex), Axis and Reolink cameras are set up
  through their own interfaces, and others over ONVIF.
- **Camera Port.** Plug a camera straight into the Raspberry Pi, into the built-in
  Ethernet port or a USB adapter, and GlanceCam finds it whatever address it has.
  The port is kept apart from your network while it is in use, gives an address to
  cameras that ask for one, and goes back to normal afterwards, or by itself after
  half an hour. A port that turns out to be on a network is given back at once.
  The camera's own web page can be opened from your phone or computer.
- **Diagnostics.** Checks a camera's network path, cable, clock, login, streams and
  open service ports, and says what to do about each. Streams are played for a few
  seconds and measured: size, frame rate, bitrate, time between full pictures and
  lost packets. The report can be copied or printed, and the camera restarted.
- **Networks.** A list of the network ranges a search covers, each with a name and a
  switch. Find Networks looks for others behind your router, such as a camera VLAN.
- **Factory logins of 40 makers**, with what first use asks for, the factory address
  and how to reset. Commissioning tries them for you, at most three times per
  camera, because cameras lock their account after a few more. You can add the
  login your supplier sets.
- **Service Log.** What was done to which camera, with serial number, firmware, MAC
  address and address. Export it as a spreadsheet file or print it. It holds no
  passwords.
- **The search finds cameras outside your network.** New Hikvision and Dahua cameras
  still at their factory address are listed, with whether they have a password yet
  and whether several share one address.
- **Commissioned cameras are recognised.** A camera set up on the camera port and
  installed later is found by the search and added with its login already known.

### Changed

- **Saved Logins moved from Configuration to Logins.**
- **A search can cover 32 networks at once**, up from four.

### Fixed

- **Reolink cameras with ONVIF switched off can be set up.** Connect used to end with
  an error for them.
- **Live View stays black in every finish.** With some finishes in light mode its
  empty page was white with white words.
- **One on-screen keyboard on a device with the DDT launcher**, which brings its own.

### Security

- **Other websites cannot send requests to GlanceCam.** A web page opened on your
  network could make a browser change cameras or settings. Such requests are refused
  now. Programs such as Home Assistant are not affected.
- **The service tools answer only to local names and addresses.** If you reach
  GlanceCam by a public name through a proxy, set `GLANCECAM_HOSTS` to that name to
  use them there.
- **The settings password covers the list of saved logins.**
- **Changing the settings password signs everyone else out.**

## [0.3.1] - 2026-12-22

### Fixed

- **Network Search no longer misses cameras on weak Wi-Fi.** It now waits long
  enough for a camera that is slow to answer.

## [0.3.0] - 2026-12-22

### Added

- **Network Search finds every camera at once.** One search checks the whole
  network and lists each camera once, with its maker and model where it gives
  them, and marks the ones you already have. Cameras that offer no stream
  (some battery and cloud-only models) are listed too, so you know they were
  seen. More than one network range can be searched.
- **Guided camera setup.** Pick a camera from the search or type its address,
  enter its login, and GlanceCam works out the streams and shows a picture
  before you save. A recorder's channels are listed together, each with its own
  name. A login can be saved and chosen for the next camera.
- **Replace a camera.** Replace puts a new camera in an old one's place and
  keeps its name, its position and its spot in your layouts.
- **Cameras that changed address are recognised.** When the search finds a saved
  camera at a new address, one button updates it. Its login is sent to the new
  address only when it is the same device.
- **Setup on the Pi's own touchscreen.** An on-screen keyboard opens when you
  touch a text field, and Add Camera shows the address to use from a phone.
- **Installs with DDT, and beside its launcher.** On a Raspberry Pi whose screen
  belongs to the DDT launcher, GlanceCam opens from the launcher and leaves the
  screen, touch calibration, hostname and Stream Deck alone.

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

- **Only network camera addresses are accepted as streams**: `rtsp`, `rtmp`,
  `http` and `https` addresses. Anything else is refused when you save.
- **The settings password covers every setup page**, camera search included.
- **A refused camera login is tried once.** Setup stops at the first refusal, so
  a mistyped password does not lock you out of the camera.

### Fixed

- **An update that cannot download changes nothing.** The Raspberry Pi
  installer used to remove the app before it had the new copy.
- **Updates keep the display's rotation and touch calibration.** Running the
  Raspberry Pi installer again used to reset both.
- **The kiosk no longer gets stuck on an error page** when GlanceCam happens to
  be restarting during the nightly refresh.
- **A pop-up on a paused camera pauses it again afterwards**, and a second
  pop-up no longer closes when the first one ends.
- **"Default" for a camera's full screen stream stays chosen** after saving.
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

- **A new look for setup.** Settings is now five pages: Cameras, Layouts,
  Configuration, Status and Live View. Choose a theme, light or dark, from the
  top of any page; each browser keeps its own choice. Live View stays black.
- **The test suite runs on every push.** A new GitHub Actions workflow runs the
  tests and the import check, so a broken change is caught before it ships.
- **Newer streaming engine and player.** go2rtc moves to v1.10.0 on Raspberry
  Pi and Windows installs, along with its matching browser player, which brings
  smoother MSE playback, better keyframe recovery after a dropped packet, and
  fixes for several camera brands.
- **Python 3.15 and current libraries.** The Docker image and the Windows
  installer now run on Python 3.15 with current releases of every library, and
  the web pages no longer use Bootstrap.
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
