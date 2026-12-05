# Development / Développement

The integration is built from `custom_components/eleconomy/` and `frontend/src/`. The version in the Home Assistant manifest is the release version; `ui/version.json` is a bundle fingerprint. User state lives outside the installed directory, in Home Assistant configuration storage. Preserve data provenance and all real user histories upon future updates.

## Frontend

With Node 22.23.5 and npm, from `frontend/`:

```sh
npm ci --no-audit --no-fund --no-bin-links
npm run typecheck
npm test
npm run build -- --check
```

Use `npm run build` only when intentionally regenerating artifacts from source. The build ships its Lit notices. `npm run brand:png` renders the project PNGs from the reconstructed vector sources using Chromium; the existing visual identity does not require the original design boards.

## Python and browser checks

Use separate virtual environments for Python 3.13.5 with `tests/requirements-engine.txt` and Python 3.14.10 with `tests/requirements-ha.txt`. Run the exact test commands in [CI](../.github/workflows/ci.yml). The Core suite uses Home Assistant 2026.11.1 with the pinned frontend, compatible SQLite, an active Recorder and seven Chromium cases. Download the requirements and browser first, then run in a loopback-only network namespace with a disposable configuration. Never point the tests at a running personal Home Assistant or Enedis account.

The separate Container qualification of manual installation and backup recovery was run on disposable instances; it is not part of this CI or included as an automated recipe in this repository. [Compatibility](HA-COMPATIBILITY.md) describes the results and limits, and the [recovery guide](SAUVEGARDE.md) describes the user procedures.

See the [architecture notes](ARCHITECTURE.md), [compatibility](HA-COMPATIBILITY.md), and [licenses and notices](../THIRD-PARTY-NOTICES.md).
