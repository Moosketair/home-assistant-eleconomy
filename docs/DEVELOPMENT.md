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

For 5.1.D, run `tests/test_entities_51d.py` and `tests/test_lovelace_51d.py` on real Home Assistant Core with SQLite. The latter uses `ELECONOMY_CAPTURE_DIR` and `CHROMIUM`, loads `docs/lovelace-51d.yaml`, opens the five native editors in Chromium and tests rendering, sizing, authorization, gestures and reconnection. Run the full suite from a Git working tree: the migration tests export older Git objects. Keep synthetic screenshots and the candidate's JUnit, commit and tree together.

For the 5.1.C panel, run `tests/test_ui_51c.py` and the native `tests/test_ui.py::test_real_browser` witness. With `ELECONOMY_51C_GALLERY` set to an external directory, the latter also runs `frontend/test/gallery.mjs`: the installed bundle in Chromium, two themes, six viewport sizes, geometry assertions and interactions on disposable synthetic data. Only distribute selected screenshots and sanitized results, never a HA configuration directory. `compare_series`, `equipment_report` and `annual_trial` use the admin-only UI adapter. The browser does not submit reference prices or forecast totals. Settings use HA's admin options flow, not a second settings store.

Use separate virtual environments for Python 3.13.5 with `tests/requirements-engine.txt` and Python 3.14.10 with `tests/requirements-ha.txt`. Run the commands in [CI](../.github/workflows/ci.yml). The Core suite uses Home Assistant 2026.11.1, the pinned frontend, compatible SQLite, Recorder and thirteen required Chromium witnesses, including French desktop and English mobile setup. The R1 financial witness also exercises Chromium when `CHROMIUM` is set. Set `ELECONOMY_ONBOARDING_CAPTURES` to an external directory to capture the new forms. Download the requirements and browser first, then run in a loopback-only network namespace with a disposable configuration. Never point the tests at a running personal Home Assistant or Enedis account.

## Historical tests through beta.4

The following recipes describe earlier release branches. Use their tagged
source or the corresponding historical commit, not the current beta.5
package. Beta.5 accepts a cold reconstruction from beta.4, not a series
of v10 energy migrations.

### Beta 1 to beta 2 package replacement

Download the exact `0.1.0-beta.1` source ZIP from its GitHub tag before isolation. In the same loopback-only environment, run `python tests/qualify_upgrade.py /path/to/0.1.0-beta.1.zip /path/to/new-test-directory` with the Core virtual environment. The script starts separate Core processes before and after the file replacement for Local Base, Local peak/off-peak, Tempo, simulated Enedis and simulated Hybrid. It retains each disposable configuration and SQLite v10 database to check continuity. This does not test the Marketplace update mechanism.

Add `--finance-crash` to also exercise recovery after an abrupt stop of a **separate disposable Core process**. It verifies that a mixed rate and budget edit is rejected without writes and that a rate-only commit survives a stop immediately after SQLite commits, without a duplicate revision or a budget change.

For beta.2 to beta.3, pass `--beta2` with the exact beta.2 tag ZIP (`home-assistant-eleconomy-0.1.0-beta.2` as the archive's top-level directory). Check the entry ID, configuration, local epochs, separate gateway credentials, SQLite v10 and stored revisions before and after replacing the component. Use `python tests/benchmark_history.py /absolute/path/to/new-directory` to measure the SQLite write and consolidation part of a 33-source, three-year history replay separately from Recorder. With the HA test environment and loopback isolation, run `python -m pytest -q -s tests/benchmark_recorder.py` to reproduce the end-to-end Recorder run with 17 sensors and the same number of days.

For beta.3 → beta.4, export the public commit `c10ba45711d51b8bebb9c682e13378d8b5b625bb` with `git archive` to a disposable directory. Copy only the candidate's `tests/test_ha.py` and `tests/test_beta4_ha.py` into that export. Set `ELECONOMY_UPGRADE_LAB` to a separate, new directory outside the repository. With loopback only, run `tests/test_beta4_ha.py -k 'exact_package or cosmetic or beta3_tariff'` from the public export with `ELECONOMY_UPGRADE_PHASE=before` and `ELECONOMY_PUBLIC_BETA3=1`. Keep the `.storage` and Recorder files, replace only `ha/custom_components/eleconomy` under the disposable directory with the candidate component, then run `tests/test_beta4_ha.py::test_exact_package_replacement_then_repair` from the candidate in a second process with `ELECONOMY_UPGRADE_PHASE=after`. The public export is not a second Git repository. This is a package replacement test, not a HACS rollout or a production procedure.

For the R1 cold-restore scenario, after the `before` process has exited, archive all files under `ha` (including `.storage`, Recorder, and the exact installed component). Continue with `after` on `ha`; export the archive into a distinct empty `restored-ha` directory beneath the same test root. Run the exact test with `ELECONOMY_UPGRADE_PHASE=restore` from the public beta.3 export. The restore check only starts the disposable copy and verifies renewed collection. Keep both test volumes, archives and raw logs outside Git.

The separate Container qualification of manual installation and backup recovery was run on disposable instances; it is not part of this CI or included as an automated recipe in this repository. [Compatibility](HA-COMPATIBILITY.md) describes the results and limits, and the [recovery guide](SAUVEGARDE.md) describes the user procedures.

See the [architecture notes](ARCHITECTURE.md), [compatibility](HA-COMPATIBILITY.md), and [licenses and notices](../THIRD-PARTY-NOTICES.md).

## Beta.5 N4 local qualification

- `ELECONOMY_BETA5_LOAD=1 python -m pytest -q -s tests/benchmark_recorder.py` runs the 302-day, 22-energy-source Recorder workload with live reports in parallel. `python -m tests.benchmark_nucleus_n2` also exercises 1,096 days × 33 sources on the proof store, without Core.
- In the isolated Core browser test set `ELECONOMY_BETA5_CAPTURES` to an external directory. Set `ELECONOMY_TRACEARR_EDITOR` to a read-only export of `custom_components/tracearr_ha/frontend/tracearr-card.js` at `bed667915d60ce2427e5056d37d953b8ada65e73` to also render the comparison. The reference is not required in CI or at runtime. `ELECONOMY_BETA5_FINANCE_CAPTURES` runs the separate fixed-date browser witness with the synthetic December quantities and instalments.
- `python -m pytest tests/test_nucleus_n4.py tests/test_nucleus_n4_ha.py` exercises reconstruction and rollback. Run in the loopback-only Core environment described above. Keep the public commit `96f61e2749015afca1fc9154e83fc4b16a0140b9` available locally: the witness exports it and seeds the laboratory in a separate Python/Core process. Set `ELECONOMY_N4_CAPTURES` to an external directory to include the Repairs and reconstruction Chromium witness.
- The former v10 tests for `work` generations, frozen allocations, `finance_evidence`, v8/v9 initialization and destructive consolidation remain runnable at `2cf0e85`. The current suite tests their product effects on the nucleus: stable evidence on replay and purge, applying dated edits immediately, atomic replacement and publication, no resurrection after a cut, no display before a durable outcome, and intact beta.4 storage on a cancelled or invalid transition. The tariff, forecast, payment, gateway, CSV, view and ACL tests exercise the installed store, not a second valuation implementation. Historic P1 witnesses still assert the admissible results on both retained horizons in `test_nucleus_n2_comparison.py`; use the historical commit for the two-engine comparison.
