# Eleconomy

[Français](README.md) · **English**

![Eleconomy logo](docs/design/logo.png)

Track electricity use, tax-inclusive costs and your budget in Home Assistant. Eleconomy provides a six-page panel, optional entities and Lovelace cards, in English and French.

> **`0.1.0-beta.8` is a pre-release.** Use Marketplace (the successor to HACS on these Home Assistant versions) and back up before updating. Enedis and Hybrid remain experimental.

- **Consumption:** history and comparisons, an energy calendar, breakdowns by device or group, and estimated baseload.
- **Costs:** flat rate, peak/off-peak and Tempo, with known standing charges included in overall spending. See budgets, estimated reconciliation and recommended instalments. Eleconomy does not certify bills.
- **Privacy:** no telemetry and no Eleconomy account. After installation, Local mode needs neither internet nor Enedis. New entities are optional; financial exposure requires confirmation.

![Eleconomy beta.6 Home with demonstration data](docs/design/captures-beta6/accueil.png)

**Local** uses compatible HA entities and is the recommended setup. **Enedis** provides history through a gateway you authorize, not live readings. **Hybrid** combines that history with local readings without counting the same energy twice. MyElectricalData and Conso API are optional, experimental and not guaranteed to be available.

**Compatibility:** Home Assistant **2026.11.1** minimum. See the [test matrix and its limits](docs/HA-COMPATIBILITY.md).

## Installation

In **Settings → Marketplace → Add from link**, add `https://github.com/Moosketair/home-assistant-eleconomy` as an integration. If the repository is already listed, open its page. Include pre-releases, select **`0.1.0-beta.8`**, then restart Home Assistant. For a fresh install, add **Eleconomy** in **Devices & services** and choose **Local**. For an update, keep the existing entry.

[User guide](docs/USER-GUIDE.md) · [Entities and Lovelace cards](docs/ENTITIES-AND-CARDS.md) · [Backup and restore](docs/USER-GUIDE.md#backup-and-restore) · [Beta.8 notes](docs/releases/0.1.0-beta.8.md#english)

[Development](docs/DEVELOPMENT.md) · [MIT license](LICENSE) · [Visuals based on ChatGPT-generated references and third-party notices](THIRD-PARTY-NOTICES.md)
