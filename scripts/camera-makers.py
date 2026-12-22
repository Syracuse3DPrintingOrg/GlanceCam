#!/usr/bin/env python3
"""Rebuild service/app/services/discovery/camera_makers.json.

    python3 scripts/camera-makers.py /usr/share/ieee-data/oui.csv

Reads the IEEE list of MAC address prefixes (Debian and Ubuntu carry it in the
ieee-data package) and keeps the makers whose network products are cameras and
recorders. A maker with a mixed range (routers, plugs, phones) stays out: a
match here says "this is a camera" to the person searching.
"""
import csv
import json
import re
import sys
from pathlib import Path

MAKERS = (
    (r"hikvision", "Hikvision"), (r"ezviz", "EZVIZ"), (r"dahua", "Dahua"),
    (r"reolink", "Reolink"), (r"amcrest", "Amcrest"), (r"^axis communications", "Axis"),
    (r"^wyze", "Wyze"), (r"hualai", "Wyze"), (r"^lorex", "Lorex"), (r"vivotek", "Vivotek"),
    (r"hanwha techwin|^samsung techwin", "Hanwha"), (r"uniview", "Uniview"),
    (r"^arlo technology", "Arlo"), (r"^ring llc", "Ring"), (r"^blink by amazon", "Blink"),
    (r"^swann", "Swann"), (r"mobotix", "Mobotix"), (r"geovision", "GeoVision"),
    (r"bosch security", "Bosch"), (r"zmodo", "Zmodo"), (r"xiaoyi", "Yi"), (r"imilab", "Imilab"),
    (r"night owl", "Night Owl"), (r"tiandy", "Tiandy"), (r"verkada", "Verkada"),
    (r"milesight technology", "Milesight"), (r"^i-pro", "i-PRO"), (r"^acti corporation", "ACTi"),
    (r"^tvt co", "TVT"), (r"raysharp", "Raysharp"), (r"sunell", "Sunell"), (r"jovision", "Jovision"),
    (r"^march networks", "March Networks"), (r"arecont", "Arecont Vision"),
)


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    out = {}
    with open(sys.argv[1], encoding="utf-8", newline="") as fh:
        for row in csv.reader(fh):
            if len(row) < 3 or not re.fullmatch(r"[0-9A-F]{6}", row[1]):
                continue
            for pattern, name in MAKERS:
                if re.search(pattern, row[2].strip(), re.I):
                    out[row[1].lower()] = name
                    break
    dest = Path(__file__).resolve().parent.parent / "service/app/services/discovery/camera_makers.json"
    dest.write_text(json.dumps(dict(sorted(out.items())), indent=0) + "\n")
    print(f"{len(out)} prefixes, {len(set(out.values()))} makers -> {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
