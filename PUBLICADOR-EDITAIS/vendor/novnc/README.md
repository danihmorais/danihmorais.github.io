# noVNC

Vendored from the official noVNC v1.5.0 release so the Publicador serves the VNC client locally from GitHub Pages.

Upstream: https://github.com/novnc/noVNC/tree/v1.5.0
License: MPL-2.0. See `LICENSE.txt` and `docs/LICENSE.MPL-2.0`.

The `core/` directory contains the noVNC JavaScript library. Relative ES module imports are preserved.

The Pako compression dependency is included under `vendor/pako/` and retains its MIT license in `vendor/pako/LICENSE`.
