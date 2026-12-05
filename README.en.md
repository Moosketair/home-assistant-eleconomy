# Eleconomy

[Français](README.md) · **English**

![Eleconomy logo](docs/design/logo.png)

Track electricity use, tax-inclusive costs and your budget in Home Assistant. Eleconomy provides a dedicated panel and a Lovelace card, in English and French.

> **First beta `0.1.0-beta.1` is experimental. Install only if Marketplace offers the tag.** Back up Home Assistant before installing. Bugs may remain. Enedis gateways and authentic export files have not been tested with real data, and Home Assistant OS has not been qualified.

- **Consumption:** history and comparisons, an energy calendar, breakdowns by device or group, and estimated baseload.
- **Costs:** flat rate, peak/off-peak and Tempo; tax-inclusive unit prices and standing charges, historical and scheduled rates, budgets and forecasts. Enter your exact prices or supply them from a compatible source. Eleconomy does not provide a universal price catalog or replace an official bill.
- **Privacy:** no telemetry and no Eleconomy account. After installation, Local mode needs neither internet nor Enedis. Detailed costs use Home Assistant administrator permissions.

![Eleconomy overview using synthetic data](docs/design/captures-05a/01-resume.png)

**Local** uses compatible HA entities and is the only mode qualified for the first real pilot. **Enedis** provides history through a gateway you authorize, not live readings. **Hybrid** combines that history with local readings without counting the same energy twice. MyElectricalData and Conso API are optional, experimental and not guaranteed to be available.

**Compatibility:** Home Assistant **2026.11.1** minimum. Local mode was qualified on Linux `amd64` Container at that version; focused checks also passed on Container 2026.12.0. HA OS and other architectures have not been qualified.

## Installation after publication

In **Settings → Marketplace → Add from link**, add `https://github.com/Moosketair/home-assistant-eleconomy` as an integration. Enable pre-releases, install the beta, restart Home Assistant, then add **Eleconomy** and configure your sources. Verify the pre-release version before confirming; there is no catalog listing.

[User guide: setup, sources, rates, card and backups](docs/USER-GUIDE.md) · [Backup and manual fallback (French)](docs/SAUVEGARDE.md) · [Release notes](docs/releases/0.1.0-beta.1.md#english)

[Development](docs/DEVELOPMENT.md) · [MIT license](LICENSE) · [Visuals based on ChatGPT-generated references and third-party notices](THIRD-PARTY-NOTICES.md)
