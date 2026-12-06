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

The optional HA dark-theme brand PNG uses the same silhouette and alpha channel as the original icon, with white foreground for contrast. It does not change the original icon or the panel artwork.

## Python and browser checks

Use separate virtual environments for Python 3.13.5 with `tests/requirements-engine.txt` and Python 3.14.10 with `tests/requirements-ha.txt`. Run the commands in [CI](../.github/workflows/ci.yml). The Core suite uses Home Assistant 2026.11.1, the pinned frontend, compatible SQLite, Recorder and nine Chromium cases, including French desktop and English mobile setup. Set `ELECONOMY_ONBOARDING_CAPTURES` to an external directory to capture the new forms. Download the requirements and browser first, then run in a loopback-only network namespace with a disposable configuration. Never point the tests at a running personal Home Assistant or Enedis account.

## Beta 1 to beta 2 package replacement

Download the exact `0.1.0-beta.1` source ZIP from its GitHub tag before isolation. In the same loopback-only environment, run `python tests/qualify_upgrade.py /path/to/0.1.0-beta.1.zip /path/to/new-test-directory` with the Core virtual environment. The script starts separate Core processes before and after the file replacement for Local Base, Local peak/off-peak, Tempo, simulated Enedis and simulated Hybrid. It retains each disposable configuration and SQLite v10 database to check continuity. This does not test the Marketplace update mechanism.

Add `--finance-crash` to also exercise recovery after an abrupt stop of a **separate disposable Core process**. It verifies that a mixed rate and budget edit is rejected without writes and that a rate-only commit survives a stop immediately after SQLite commits, without a duplicate revision or a budget change.

For beta.2 to beta.3, pass `--beta2` with the exact beta.2 tag ZIP (`home-assistant-eleconomy-0.1.0-beta.2` as the archive's top-level directory). Check the entry ID, configuration, local epochs, separate gateway credentials, SQLite v10 and stored revisions before and after replacing the component. Use `python tests/benchmark_history.py /absolute/path/to/new-directory` to measure the SQLite write and consolidation part of a 33-source, three-year history replay separately from Recorder. With the HA test environment and loopback isolation, run `python -m pytest -q -s tests/benchmark_recorder.py` to reproduce the end-to-end Recorder run with 17 sensors and the same number of days.

The separate Container qualification of manual installation and backup recovery was run on disposable instances; it is not part of this CI or included as an automated recipe in this repository. [Compatibility](HA-COMPATIBILITY.md) describes the results and limits, and the [recovery guide](SAUVEGARDE.md) describes the user procedures.

See the [architecture notes](ARCHITECTURE.md), [compatibility](HA-COMPATIBILITY.md), and [licenses and notices](../THIRD-PARTY-NOTICES.md).
