# Notices

UIBroker 0.13.0.

The colour palettes in `uibroker.css` are adapted from tweakcn exports
published by these projects:

- [Kiranism/tanstack-start-dashboard](https://github.com/Kiranism/tanstack-start-dashboard) at commit `34c5fc839705a97d9a4ee970ad8b5155e693a18c`. MIT licensed; its licence is in `themes/upstream/LICENSE`.
- [jnsahaj/tweakcn](https://github.com/jnsahaj/tweakcn) at commit `a3b47b37cba97dd637de517aab52c45ec0f83456`. Apache-2.0 licensed; its licence is in `themes/tweakcn/LICENSE`. Presets from its utils/theme-presets.ts, converted to oklch by scripts/import_palettes.py.
- The themes in `themes/house/` are UIBroker's own. The editor colour schemes among them credit their authors on each file's first line: Nord (Arctic Ice Studio), Solarized (Ethan Schoonover), Rosé Pine, Tokyo Night (folke), Catppuccin, Primer (GitHub) and One (Atom).

Changes made for UIBroker: themes named after companies are renamed, the
radius and shadow scale is replaced with the house scale, status colours
are added, and these tokens were adjusted to meet WCAG AA:

### Ink (Kiranism/tanstack-start-dashboard `vercel`)

- light: `--destructive` oklch(0.57 0.19 23.03) to oklch(0.565 0.19 23.03) (destructive on sidebar now 4.54:1)

### Titanium (UIBroker)

- No contrast corrections needed.

### Carbon (UIBroker)

- No contrast corrections needed.

### Slate (UIBroker)

- No contrast corrections needed.

### Primer (UIBroker)

- dark: `--primary` oklch(0.618 0.193 258.3) to oklch(0.573 0.193 258.3) (primary-foreground on primary now 4.52:1)
- dark: `--destructive-foreground` oklch(1.000 0.000 0.0) to oklch(0.145 0 0) (destructive-foreground on destructive now 5.90:1)
- dark: `--sidebar-primary` oklch(0.618 0.193 258.3) to oklch(0.573 0.193 258.3) (sidebar-primary-foreground on sidebar-primary now 4.52:1)

### Fjord (UIBroker)

- No contrast corrections needed.

### Spruce (UIBroker)

- No contrast corrections needed.

### Paper (UIBroker)

- No contrast corrections needed.

### Brass (UIBroker)

- No contrast corrections needed.

### Foundry (UIBroker)

- No contrast corrections needed.

### Ion (UIBroker)

- No contrast corrections needed.

### Helios (UIBroker)

- No contrast corrections needed.

### Phosphor (UIBroker)

- No contrast corrections needed.

### Monolith (UIBroker)

- No contrast corrections needed.

### Nord (UIBroker)

- light: `--destructive` oklch(0.606 0.121 15.3) to oklch(0.546 0.121 15.3) (destructive on background now 4.56:1)
- light: `--destructive` oklch(0.546 0.121 15.3) to oklch(0.536 0.121 15.3) (destructive on muted now 4.50:1)
- light: `--primary` oklch(0.594 0.077 254.0) to oklch(0.564 0.077 254.0) (primary-foreground on primary now 4.57:1)
- light: `--sidebar-primary` oklch(0.594 0.077 254.0) to oklch(0.564 0.077 254.0) (sidebar-primary-foreground on sidebar-primary now 4.57:1)
- light: `--link` oklch(0.594 0.077 254.0) to oklch(0.529 0.077 254.0) (link on background now 4.59:1)
- dark: `--destructive` oklch(0.606 0.121 15.3) to oklch(0.706 0.121 15.3) (destructive on background now 4.53:1)
- dark: `--destructive` oklch(0.706 0.121 15.3) to oklch(0.766 0.121 15.3) (destructive on card now 4.54:1)
- dark: `--destructive` oklch(0.766 0.121 15.3) to oklch(0.821 0.121 15.3) (destructive on muted now 4.55:1)
- dark: `--info` oklch(0.78 0.11 250) to oklch(0.795 0.11 250) (info on muted now 4.55:1)
- dark: `--heat` oklch(0.78 0.13 45) to oklch(0.815 0.13 45) (heat on muted now 4.52:1)
- dark: `--destructive-foreground` oklch(0.951 0.007 260.7) to oklch(0.145 0 0) (destructive-foreground on destructive now 10.45:1)

### Solarized (UIBroker)

- light: `--destructive` oklch(0.586 0.206 27.1) to oklch(0.571 0.206 27.1) (destructive on background now 4.58:1)
- light: `--destructive` oklch(0.571 0.206 27.1) to oklch(0.541 0.206 27.1) (destructive on muted now 4.58:1)
- light: `--muted-foreground` oklch(0.523 0.028 219.1) to oklch(0.513 0.028 219.1) (muted-foreground on muted now 4.59:1)
- light: `--primary` oklch(0.615 0.139 244.9) to oklch(0.565 0.139 244.9) (primary-foreground on primary now 4.52:1)
- light: `--sidebar-primary` oklch(0.615 0.139 244.9) to oklch(0.565 0.139 244.9) (sidebar-primary-foreground on sidebar-primary now 4.52:1)
- light: `--link` oklch(0.615 0.139 244.9) to oklch(0.545 0.139 244.9) (link on background now 4.55:1)
- dark: `--destructive` oklch(0.586 0.206 27.1) to oklch(0.671 0.206 27.1) (destructive on background now 4.58:1)
- dark: `--destructive` oklch(0.671 0.206 27.1) to oklch(0.726 0.206 27.1) (destructive on card now 4.51:1)
- dark: `--destructive` oklch(0.726 0.206 27.1) to oklch(0.786 0.206 27.1) (destructive on muted now 4.52:1)
- dark: `--muted-foreground` oklch(0.698 0.016 196.8) to oklch(0.713 0.016 196.8) (muted-foreground on muted now 4.55:1)
- dark: `--primary` oklch(0.615 0.139 244.9) to oklch(0.565 0.139 244.9) (primary-foreground on primary now 4.52:1)
- dark: `--sidebar-primary` oklch(0.615 0.139 244.9) to oklch(0.565 0.139 244.9) (sidebar-primary-foreground on sidebar-primary now 4.52:1)
- dark: `--link` oklch(0.615 0.139 244.9) to oklch(0.640 0.139 244.9) (link on background now 4.51:1)
- dark: `--link` oklch(0.640 0.139 244.9) to oklch(0.680 0.139 244.9) (link on card now 4.56:1)
- dark: `--destructive-foreground` oklch(1.000 0.000 0.0) to oklch(0.145 0 0) (destructive-foreground on destructive now 7.78:1)

### Tokyo Night (UIBroker)

- No contrast corrections needed.

### One (UIBroker)

- light: `--destructive` oklch(0.639 0.179 28.3) to oklch(0.574 0.179 28.3) (destructive on background now 4.59:1)
- light: `--destructive` oklch(0.574 0.179 28.3) to oklch(0.554 0.179 28.3) (destructive on muted now 4.57:1)
- light: `--primary` oklch(0.602 0.193 263.2) to oklch(0.572 0.193 263.2) (primary-foreground on primary now 4.58:1)
- light: `--sidebar-primary` oklch(0.602 0.193 263.2) to oklch(0.572 0.193 263.2) (sidebar-primary-foreground on sidebar-primary now 4.58:1)
- light: `--link` oklch(0.602 0.193 263.2) to oklch(0.562 0.193 263.2) (link on background now 4.58:1)
- dark: `--destructive` oklch(0.671 0.145 17.0) to oklch(0.681 0.145 17.0) (destructive on background now 4.55:1)
- dark: `--destructive` oklch(0.681 0.145 17.0) to oklch(0.696 0.145 17.0) (destructive on card now 4.50:1)
- dark: `--destructive` oklch(0.696 0.145 17.0) to oklch(0.726 0.145 17.0) (destructive on muted now 4.54:1)

### Catppuccin (UIBroker)

- light: `--destructive` oklch(0.550 0.216 19.8) to oklch(0.545 0.216 19.8) (destructive on muted now 4.56:1)
- light: `--muted-foreground` oklch(0.547 0.034 279.1) to oklch(0.537 0.034 279.1) (muted-foreground on background now 4.56:1)
- light: `--muted-foreground` oklch(0.537 0.034 279.1) to oklch(0.522 0.034 279.1) (muted-foreground on muted now 4.51:1)

### Rosé Pine (UIBroker)

- light: `--destructive` oklch(0.599 0.107 2.7) to oklch(0.559 0.107 2.7) (destructive on background now 4.53:1)
- light: `--destructive` oklch(0.559 0.107 2.7) to oklch(0.534 0.107 2.7) (destructive on muted now 4.59:1)
- light: `--muted-foreground` oklch(0.577 0.046 291.0) to oklch(0.547 0.046 291.0) (muted-foreground on background now 4.56:1)
- light: `--muted-foreground` oklch(0.547 0.046 291.0) to oklch(0.527 0.046 291.0) (muted-foreground on muted now 4.52:1)

### Modern Minimal (jnsahaj/tweakcn)

- light: `--destructive` oklch(0.637 0.208 25.3) to oklch(0.592 0.208 25.3) (destructive on background now 4.52:1)
- light: `--destructive` oklch(0.592 0.208 25.3) to oklch(0.582 0.208 25.3) (destructive on muted now 4.52:1)
- light: `--primary` oklch(0.623 0.188 259.8) to oklch(0.573 0.188 259.8) (primary-foreground on primary now 4.53:1)
- light: `--sidebar-primary` oklch(0.623 0.188 259.8) to oklch(0.573 0.188 259.8) (sidebar-primary-foreground on sidebar-primary now 4.53:1)
- light: `--link` oklch(0.623 0.188 259.8) to oklch(0.573 0.188 259.8) (link on background now 4.53:1)
- dark: `--destructive` oklch(0.637 0.208 25.3) to oklch(0.667 0.208 25.3) (destructive on card now 4.53:1)
- dark: `--primary` oklch(0.623 0.188 259.8) to oklch(0.573 0.188 259.8) (primary-foreground on primary now 4.53:1)
- dark: `--destructive-foreground` oklch(1.000 0.000 0.0) to oklch(0.145 0 0) (destructive-foreground on destructive now 5.93:1)
- dark: `--sidebar-primary` oklch(0.623 0.188 259.8) to oklch(0.573 0.188 259.8) (sidebar-primary-foreground on sidebar-primary now 4.53:1)
- dark: `--link` oklch(0.623 0.188 259.8) to oklch(0.648 0.188 259.8) (link on card now 4.54:1)

### Graphite (jnsahaj/tweakcn)

- light: `--destructive` oklch(0.559 0.190 25.9) to oklch(0.509 0.190 25.9) (destructive on muted now 4.51:1)
- light: `--success` oklch(0.48 0.12 150) to oklch(0.470 0.12 150) (success on muted now 4.57:1)
- light: `--warning` oklch(0.50 0.11 65) to oklch(0.490 0.11 65) (warning on muted now 4.57:1)
- light: `--muted-foreground` oklch(0.510 0.000 0.0) to oklch(0.485 0.000 0.0) (muted-foreground on muted now 4.53:1)
- dark: `--destructive` oklch(0.659 0.153 22.2) to oklch(0.674 0.153 22.2) (destructive on muted now 4.54:1)
- dark: `--muted-foreground` oklch(0.600 0.000 0.0) to oklch(0.610 0.000 0.0) (muted-foreground on background now 4.59:1)
- dark: `--muted-foreground` oklch(0.610 0.000 0.0) to oklch(0.625 0.000 0.0) (muted-foreground on card now 4.56:1)
- dark: `--muted-foreground` oklch(0.625 0.000 0.0) to oklch(0.655 0.000 0.0) (muted-foreground on muted now 4.53:1)
- dark: `--destructive-foreground` oklch(1.000 0.000 0.0) to oklch(0.145 0 0) (destructive-foreground on destructive now 6.26:1)

### Amber Minimal (jnsahaj/tweakcn)

- light: `--destructive` oklch(0.637 0.208 25.3) to oklch(0.592 0.208 25.3) (destructive on background now 4.52:1)
- light: `--destructive` oklch(0.592 0.208 25.3) to oklch(0.582 0.208 25.3) (destructive on muted now 4.52:1)
- light: `--sidebar-primary-foreground` oklch(1.000 0.000 0.0) to oklch(0.145 0 0) (sidebar-primary-foreground on sidebar-primary now 9.23:1)
- light: `--link` oklch(0.769 0.165 70.1) to oklch(0.574 0.165 70.1) (link on background now 4.52:1)
- light: `--ring` oklch(0.769 0.165 70.1) to oklch(0.674 0.165 70.1) (ring on background now 3.04:1)
- dark: `--destructive` oklch(0.637 0.208 25.3) to oklch(0.667 0.208 25.3) (destructive on card now 4.53:1)
- dark: `--destructive-foreground` oklch(1.000 0.000 0.0) to oklch(0.145 0 0) (destructive-foreground on destructive now 5.93:1)
- dark: `--sidebar-primary-foreground` oklch(1.000 0.000 0.0) to oklch(0.145 0 0) (sidebar-primary-foreground on sidebar-primary now 9.23:1)

### Astro Vista (Kiranism/tanstack-start-dashboard)

- light: `--destructive` oklch(0.54 0.2078 25.3313) to oklch(0.525 0.2078 25.3313) (destructive on sidebar now 4.50:1)
- light: `--primary` oklch(0.642 0.1691 38.5815) to oklch(0.582 0.1691 38.5815) (primary-foreground on primary now 4.58:1)
- light: `--link` oklch(0.642 0.1691 38.5815) to oklch(0.542 0.1691 38.5815) (link on background now 4.53:1)
- dark: `--destructive` oklch(0.65 0.2078 25.3313) to oklch(0.680 0.2078 25.3313) (destructive on muted now 4.53:1)
- dark: `--primary` oklch(0.642 0.1691 38.5815) to oklch(0.582 0.1691 38.5815) (primary-foreground on primary now 4.58:1)
- dark: `--destructive-foreground` oklch(1 0 0) to oklch(0.145 0 0) (destructive-foreground on destructive now 6.24:1)
- dark: `--sidebar-primary` oklch(0.6397 0.172 36.4421) to oklch(0.585 0.172 36.4421) (sidebar-primary-foreground on sidebar-primary now 4.54:1)

### Perpetuity (jnsahaj/tweakcn)

- light: `--destructive` oklch(0.573 0.190 25.5) to oklch(0.553 0.190 25.5) (destructive on background now 4.56:1)
- light: `--destructive` oklch(0.553 0.190 25.5) to oklch(0.538 0.190 25.5) (destructive on muted now 4.60:1)
- light: `--muted-foreground` oklch(0.543 0.059 201.6) to oklch(0.523 0.059 201.6) (muted-foreground on background now 4.57:1)
- light: `--muted-foreground` oklch(0.523 0.059 201.6) to oklch(0.513 0.059 201.6) (muted-foreground on muted now 4.51:1)
- light: `--primary` oklch(0.562 0.095 203.3) to oklch(0.557 0.095 203.3) (primary-foreground on primary now 4.52:1)
- light: `--sidebar-primary` oklch(0.562 0.095 203.3) to oklch(0.557 0.095 203.3) (sidebar-primary-foreground on sidebar-primary now 4.52:1)
- light: `--link` oklch(0.562 0.095 203.3) to oklch(0.517 0.095 203.3) (link on background now 4.57:1)
- dark: `--destructive` oklch(0.617 0.209 25.8) to oklch(0.627 0.209 25.8) (destructive on background now 4.53:1)
- dark: `--destructive` oklch(0.627 0.209 25.8) to oklch(0.642 0.209 25.8) (destructive on card now 4.56:1)
- dark: `--destructive` oklch(0.642 0.209 25.8) to oklch(0.692 0.209 25.8) (destructive on muted now 4.50:1)
- dark: `--destructive-foreground` oklch(0.961 0.000 0.0) to oklch(0.145 0 0) (destructive-foreground on destructive now 6.37:1)

### Bold Tech (jnsahaj/tweakcn)

- light: `--destructive` oklch(0.637 0.208 25.3) to oklch(0.592 0.208 25.3) (destructive on background now 4.52:1)
- light: `--destructive` oklch(0.592 0.208 25.3) to oklch(0.567 0.208 25.3) (destructive on muted now 4.58:1)
- light: `--primary` oklch(0.606 0.219 292.7) to oklch(0.591 0.219 292.7) (primary-foreground on primary now 4.50:1)
- light: `--sidebar-primary` oklch(0.606 0.219 292.7) to oklch(0.591 0.219 292.7) (sidebar-primary-foreground on sidebar-primary now 4.50:1)
- light: `--link` oklch(0.606 0.219 292.7) to oklch(0.591 0.219 292.7) (link on background now 4.50:1)
- dark: `--destructive` oklch(0.637 0.208 25.3) to oklch(0.652 0.208 25.3) (destructive on card now 4.52:1)
- dark: `--primary` oklch(0.606 0.219 292.7) to oklch(0.591 0.219 292.7) (primary-foreground on primary now 4.50:1)
- dark: `--destructive-foreground` oklch(1.000 0.000 0.0) to oklch(0.145 0 0) (destructive-foreground on destructive now 5.59:1)
- dark: `--sidebar-primary` oklch(0.606 0.219 292.7) to oklch(0.591 0.219 292.7) (sidebar-primary-foreground on sidebar-primary now 4.50:1)
- dark: `--link` oklch(0.606 0.219 292.7) to oklch(0.626 0.219 292.7) (link on background now 4.59:1)
- dark: `--link` oklch(0.626 0.219 292.7) to oklch(0.656 0.219 292.7) (link on card now 4.56:1)

### Sunset Horizon (jnsahaj/tweakcn)

- light: `--destructive` oklch(0.612 0.208 22.2) to oklch(0.582 0.208 22.2) (destructive on background now 4.53:1)
- light: `--destructive` oklch(0.582 0.208 22.2) to oklch(0.567 0.208 22.2) (destructive on muted now 4.54:1)
- light: `--muted-foreground` oklch(0.553 0.012 58.1) to oklch(0.543 0.012 58.1) (muted-foreground on muted now 4.52:1)
- light: `--primary-foreground` oklch(1.000 0.000 0.0) to oklch(0.145 0 0) (primary-foreground on primary now 7.93:1)
- light: `--secondary-foreground` oklch(0.559 0.129 32.7) to oklch(0.549 0.129 32.7) (secondary-foreground on secondary now 4.58:1)
- light: `--sidebar-primary-foreground` oklch(1.000 0.000 0.0) to oklch(0.145 0 0) (sidebar-primary-foreground on sidebar-primary now 7.93:1)
- light: `--link` oklch(0.736 0.164 34.7) to oklch(0.576 0.164 34.7) (link on background now 4.50:1)
- light: `--ring` oklch(0.736 0.164 34.7) to oklch(0.676 0.164 34.7) (ring on background now 3.01:1)
- dark: `--destructive` oklch(0.612 0.208 22.2) to oklch(0.657 0.208 22.2) (destructive on background now 4.54:1)
- dark: `--destructive` oklch(0.657 0.208 22.2) to oklch(0.737 0.208 22.2) (destructive on card now 4.53:1)
- dark: `--primary-foreground` oklch(1.000 0.000 0.0) to oklch(0.145 0 0) (primary-foreground on primary now 7.93:1)
- dark: `--destructive-foreground` oklch(1.000 0.000 0.0) to oklch(0.145 0 0) (destructive-foreground on destructive now 6.96:1)
- dark: `--sidebar-primary-foreground` oklch(1.000 0.000 0.0) to oklch(0.145 0 0) (sidebar-primary-foreground on sidebar-primary now 7.93:1)

### Starry Night (jnsahaj/tweakcn)

- light: `--accent-foreground` oklch(0.986 0.028 98.1) to oklch(0.145 0 0) (accent-foreground on accent now 7.24:1)
- light: `--ring` oklch(0.857 0.116 81.0) to oklch(0.652 0.116 81.0) (ring on background now 3.02:1)
- dark: `--destructive` oklch(0.528 0.120 357.1) to oklch(0.623 0.120 357.1) (destructive on background now 4.53:1)
- dark: `--destructive` oklch(0.623 0.120 357.1) to oklch(0.658 0.120 357.1) (destructive on card now 4.55:1)
- dark: `--muted-foreground` oklch(0.624 0.041 262.0) to oklch(0.644 0.041 262.0) (muted-foreground on card now 4.58:1)
- dark: `--destructive-foreground` oklch(0.910 0.144 95.1) to oklch(0.145 0 0) (destructive-foreground on destructive now 5.94:1)
- dark: `--link` oklch(0.481 0.118 263.4) to oklch(0.611 0.118 263.4) (link on background now 4.54:1)
- dark: `--link` oklch(0.611 0.118 263.4) to oklch(0.646 0.118 263.4) (link on card now 4.57:1)

### Doom 64 (jnsahaj/tweakcn)

- light: `--destructive` oklch(0.708 0.197 46.5) to oklch(0.473 0.197 46.5) (destructive on background now 4.52:1)
- light: `--destructive` oklch(0.473 0.197 46.5) to oklch(0.383 0.197 46.5) (destructive on card now 4.55:1)
- light: `--success` oklch(0.48 0.12 150) to oklch(0.440 0.12 150) (success on background now 4.57:1)
- light: `--success` oklch(0.440 0.12 150) to oklch(0.365 0.12 150) (success on card now 4.57:1)
- light: `--warning` oklch(0.50 0.11 65) to oklch(0.460 0.11 65) (warning on background now 4.56:1)
- light: `--warning` oklch(0.460 0.11 65) to oklch(0.390 0.11 65) (warning on card now 4.54:1)
- light: `--info` oklch(0.48 0.13 250) to oklch(0.455 0.13 250) (info on background now 4.53:1)
- light: `--info` oklch(0.455 0.13 250) to oklch(0.380 0.13 250) (info on card now 4.56:1)
- light: `--heat` oklch(0.50 0.15 40) to oklch(0.470 0.15 40) (heat on background now 4.55:1)
- light: `--heat` oklch(0.470 0.15 40) to oklch(0.400 0.15 40) (heat on card now 4.52:1)
- light: `--muted-foreground` oklch(0.409 0.000 0.0) to oklch(0.384 0.000 0.0) (muted-foreground on card now 4.54:1)
- light: `--accent-foreground` oklch(1.000 0.000 0.0) to oklch(0.145 0 0) (accent-foreground on accent now 4.82:1)
- light: `--sidebar-accent-foreground` oklch(1.000 0.000 0.0) to oklch(0.145 0 0) (sidebar-accent-foreground on sidebar-accent now 4.82:1)
- light: `--link` oklch(0.502 0.189 27.5) to oklch(0.477 0.189 27.5) (link on background now 4.55:1)
- light: `--link` oklch(0.477 0.189 27.5) to oklch(0.382 0.189 27.5) (link on card now 4.53:1)
- light: `--destructive-foreground` oklch(0.000 0.000 0.0) to oklch(0.985 0 0) (destructive-foreground on destructive now 9.47:1)
- dark: `--primary` oklch(0.608 0.209 27.0) to oklch(0.593 0.209 27.0) (primary-foreground on primary now 4.50:1)
- dark: `--sidebar-primary` oklch(0.608 0.209 27.0) to oklch(0.593 0.209 27.0) (sidebar-primary-foreground on sidebar-primary now 4.50:1)
- dark: `--link` oklch(0.608 0.209 27.0) to oklch(0.633 0.209 27.0) (link on background now 4.55:1)
- dark: `--link` oklch(0.633 0.209 27.0) to oklch(0.683 0.209 27.0) (link on card now 4.55:1)

### Jade (Kiranism/tanstack-start-dashboard `supabase`)

- light: `--link` oklch(0.8348 0.1302 160.908) to oklch(0.540 0.1302 160.908) (link on background now 4.57:1)
- light: `--ring` oklch(0.66 0.1302 160.908) to oklch(0.645 0.1302 160.908) (ring on background now 3.02:1)
- dark: `--destructive-foreground` oklch(0.9368 0.0045 34.3092) to oklch(0.145 0 0) (destructive-foreground on destructive now 6.84:1)
- dark: `--link` oklch(0.4365 0.1044 156.7556) to oklch(0.577 0.1044 156.7556) (link on background now 4.54:1)
- dark: `--link` oklch(0.577 0.1044 156.7556) to oklch(0.587 0.1044 156.7556) (link on card now 4.53:1)

### Teal (Kiranism/tanstack-start-dashboard `whatsapp`)

- light: `--destructive` oklch(0.55 0.2058 29.0773) to oklch(0.545 0.2058 29.0773) (destructive on muted now 4.54:1)
- light: `--ring` oklch(0.64 0.2015 149.7403) to oklch(0.610 0.2015 149.7403) (ring on background now 3.02:1)
- dark: `--destructive-foreground` oklch(0.9436 0.0051 228.8204) to oklch(0.145 0 0) (destructive-foreground on destructive now 6.26:1)

