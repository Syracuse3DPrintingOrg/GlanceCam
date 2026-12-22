#!/usr/bin/env bash
# Installs GlanceCam from the copy of the repository this script is in, for
# DDT, which sends that copy to the device and runs this as root.
#
# The device's screen, touch panel, hostname and Stream Deck belong to DDT, so
# none of them are changed. Set any of the installer's variables to override
# that (GLANCECAM_KIOSK=true on a device without the DDT launcher, for example).
# Cameras and settings live in /opt/glancecam/data and are kept.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

export DEBIAN_FRONTEND=noninteractive
export GLANCECAM_MODE=native
export GLANCECAM_SOURCE="$here"
export GLANCECAM_KIOSK="${GLANCECAM_KIOSK:-false}"
export GLANCECAM_STREAMDECK="${GLANCECAM_STREAMDECK:-false}"
export GLANCECAM_HOSTNAME="${GLANCECAM_HOSTNAME:-keep}"

exec bash "$here/install.sh" --yes
