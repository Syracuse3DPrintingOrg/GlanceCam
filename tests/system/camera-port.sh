#!/usr/bin/env bash
# Runs the camera port helper against a pretend camera on a pretend cable.
#
# Needs root and nothing real: run it in a throwaway container, as CI does.
#   docker run --rm --cap-add NET_ADMIN --cap-add SYS_ADMIN --cap-add NET_RAW \
#     --security-opt apparmor=unconfined --security-opt systempaths=unconfined \
#     -v "$PWD":/repo:ro debian:trixie bash /repo/tests/system/camera-port.sh
#
# The cable is a pair of virtual ports. One end is the device's Ethernet port,
# the other sits in a namespace of its own and plays the camera. A second
# namespace plays the building's network, with a different device at the very
# address the camera has.
#
# "camera" or "network" as an argument runs that half alone.
set -euo pipefail
part="${1:-all}"

[ "$(id -u)" = 0 ] || { echo "run this as root, in a container"; exit 1; }
if ! command -v dnsmasq >/dev/null || ! command -v nft >/dev/null || ! command -v ip >/dev/null; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends \
    python3 iproute2 nftables dnsmasq-base curl busybox iputils-ping >/dev/null
fi

here="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
work="$(mktemp -d)"
export GLANCECAM_PORT_SOCKET="$work/port.sock" GLANCECAM_PORT_TEST=cable0
helper="$here/scripts/pi/camera-port"

ask() {
  python3 - "$GLANCECAM_PORT_SOCKET" "$1" <<'PY'
import socket, sys
s = socket.socket(socket.AF_UNIX)
s.settimeout(40)
s.connect(sys.argv[1])
s.sendall(sys.argv[2].encode() + b"\n")
data = b""
while not data.endswith(b"\n"):
    chunk = s.recv(65536)
    if not chunk:
        break
    data += chunk
print(data.decode().strip())
PY
}
# field EXPRESSION: r is the status reply, s its session, d the first device.
field() {
  ask '{"cmd": "status"}' | python3 -c "
import json, sys
r = json.load(sys.stdin); s = r['session'] or {}; d = (s.get('devices') or [{}])[0]
print($1)"
}
until_is() { # until_is SECONDS EXPRESSION VALUE
  local i got
  for i in $(seq 1 $(($1 * 2))); do
    got="$(field "$2")"
    [ "$got" = "$3" ] && return 0
    sleep 0.5
  done
  echo "expected $2 to be $3, it is $got"; ask '{"cmd": "status"}'; return 1
}
page() { # page NAMESPACE TEXT: a web server that says who it is
  mkdir -p "$work/$1"; echo "$2" > "$work/$1/index.html"
  ip netns exec "$1" python3 -m http.server 80 --directory "$work/$1" >/dev/null 2>&1 &
}

echo "==> The building's network, with a device at 192.168.1.64"
ip netns add building
ip link add lan0 type veth peer name lan1 netns building
ip addr add 192.168.1.20/24 dev lan0; ip link set lan0 up
ip -n building addr add 192.168.1.64/24 dev lan1
ip -n building link set lan1 up; ip -n building link set lo up
page building "the building"

plug_in() {
  ip netns add camera
  ip link add cable0 type veth peer name cam0 netns camera
  ip link set cable0 up
  ip -n camera link set lo up; ip -n camera link set cam0 up
}
unplug() {
  ip netns pids camera | xargs -r kill -9 2>/dev/null || true
  ip netns del camera; sleep 0.5; ip link del cable0 2>/dev/null || true
}

python3 -I "$helper" serve 2> "$work/helper.log" & helper_pid=$!
trap 'cat "$work/helper.log"; kill $helper_pid 2>/dev/null || true' EXIT
sleep 0.7

camera_part() {
echo "==> A camera with a fixed factory address that is also in use in the building"
plug_in
ip -n camera addr add 192.168.1.64/24 dev cam0
page camera "the camera"
[ "$(field "[p['name'] for p in r['ports']]")" = "['cable0']" ]
ask '{"cmd": "start", "port": "cable0"}' >/dev/null
until_is 15 "s['state']" ready
until_is 15 "d.get('ip')" 192.168.1.64
alias="$(field "d['alias']")"
[ "$(curl -s -m 5 "http://$alias/")" = "the camera" ]
[ "$(curl -s -m 5 http://192.168.1.64/)" = "the building" ]
[ ! -e /sys/class/net/cable0 ]

echo "==> The camera cannot reach this device"
python3 -m http.server 8088 --directory "$work/building" >/dev/null 2>&1 & web=$!
sleep 0.5
curl -s -m 3 http://198.18.92.1:8088/ >/dev/null
gate="$(ip netns exec camera ip neigh | awk '{print $1; exit}')"
ip -n camera route add default via "$gate"
if ip netns exec camera curl -s -m 3 http://198.18.92.1:8088/ >/dev/null; then
  echo "the camera reached this device"; exit 1
fi
kill $web

echo "==> The camera changes address and keeps its stand-in"
ip -n camera addr flush dev cam0
ip -n camera addr add 10.20.30.40/24 dev cam0
ask '{"cmd": "look", "ip": "10.20.30.40"}' >/dev/null
until_is 20 "d.get('ip')" 10.20.30.40
[ "$(field "d['alias']")" = "$alias" ]
[ "$(curl -s -m 5 "http://$alias/")" = "the camera" ]

echo "==> A camera that asks for an address gets one, and no way out"
ip -n camera addr flush dev cam0
cat > "$work/udhcpc" <<'SH'
#!/bin/sh
[ "$1" = bound ] || exit 0
echo "router=[$router] dns=[$dns]" > "$OUT"
ip addr add "$ip/24" dev "$interface"
SH
chmod +x "$work/udhcpc"
OUT="$work/lease" ip netns exec camera busybox udhcpc -i cam0 -n -q -t 5 -s "$work/udhcpc" \
  -x hostname:FrontDoor >/dev/null 2>&1
grep -q 'router=\[\] dns=\[\]' "$work/lease"
until_is 15 "d.get('dhcp')" True
[ "$(field "d['hostname']")" = FrontDoor ]
[ "$(curl -s -m 5 "http://$alias/")" = "the camera" ]

echo "==> Stopping gives the port back"
ask '{"cmd": "stop"}' >/dev/null
[ -e /sys/class/net/cable0 ] && [ ! -e /sys/class/net/gcam0 ]
[ "$(field "r['session']")" = None ]
[ -z "$(ip route show 198.18.92.0/24)" ]
unplug

}

network_part() {
echo "==> A port on a real network is given back at once, and gets no addresses from here"
plug_in
ip -n camera addr add 192.168.50.1/24 dev cam0
ip netns exec camera dnsmasq --conf-file=/dev/null --port=0 --pid-file= --leasefile-ro \
  --interface=cam0 --bind-interfaces --dhcp-range=192.168.50.10,192.168.50.20,1h
ask '{"cmd": "start", "port": "cable0"}' >/dev/null
until_is 15 "s['state']" failed
[ "$(field "s['code']")" = network ]
[ -e /sys/class/net/cable0 ]
ask '{"cmd": "stop"}' >/dev/null

echo "==> A port that carries a network is not taken without being told to"
ip addr add 192.168.60.2/24 dev cable0
ask '{"cmd": "start", "port": "cable0"}' | grep -q '"code": "in_use"'
ask '{"cmd": "start", "port": "lan0"}' | grep -q '"code": "unknown"'
ask '{"cmd": "start", "port": "../eth0"}' | grep -q '"code": "unknown"'
unplug

echo "==> Other accounts are not answered"
chmod 666 "$GLANCECAM_PORT_SOCKET"; chmod 711 "$work"
out="$(setpriv --reuid=65534 --clear-groups python3 -c "
import socket
s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect('$GLANCECAM_PORT_SOCKET')
s.sendall(b'{\"cmd\": \"status\"}\n'); print(s.recv(100))" 2>&1 || true)"
case "$out" in *ports*) echo "answered another account"; exit 1 ;; esac

}

[ "$part" = network ] || camera_part
[ "$part" = camera ] || network_part
trap - EXIT
kill $helper_pid
echo "==> The camera port helper works"
