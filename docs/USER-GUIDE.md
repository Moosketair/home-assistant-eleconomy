# Using Eleconomy — first beta

[Français](UTILISATION.md) · **English**

## Install after publication

1. Check [compatibility](HA-COMPATIBILITY.md) and [back up](#backup-and-restore). This route is not available until the public repository and pre-release are published.
2. In HA 2026.11 or later, go to **Settings → Marketplace → Add from link**. Connect GitHub if prompted. Enter `https://github.com/Moosketair/home-assistant-eleconomy` and select **Integration** if the type is not detected.
3. Open Eleconomy’s Marketplace page, choose **⋮ → Include pre-releases**, and confirm. Check that `0.1.0-beta.1` is offered. If it is not, do not install a default-branch revision instead. For an already installed integration, the Marketplace device also has a **Pre-release** switch (the entity is disabled by default). The first installation path has not been tested end to end.
4. Install, restart Home Assistant, then go to **Settings → Devices & services → Add integration → Eleconomy**. Start in **Local** mode.

[Built-in Marketplace](https://www.home-assistant.io/integrations/marketplace/) replaces HACS as of 2026.11. In [legacy HACS](https://www.hacs.xyz/docs/faq/custom_repositories/), the equivalent is **⋮ → Custom repositories → URL → Integration**, then opt in via the [beta switch](https://www.hacs.xyz/docs/use/entities/switch/). **That generation of HA is below this beta’s minimum**; it is not an alternative supported installation path. The [manual procedure](SAUVEGARDE.md) is the fallback tested in isolation. No Marketplace/HACS download has been tested.

## Choose local sources

Choose a compatible HA entity measuring **total electricity imported** in the area you want to track. Prefer an energy meter; a compatible active-power entity can also be integrated over time to estimate energy. You can add tariff registers, an active tariff period sensor, appliance sources, a comparison source that measures the same scope, or outdoor temperature. Do not add appliance use to a total that already includes it. The optional HA Energy preview reads settings without changing them; you can always select sources manually.

| Quantity | What it means |
|---|---|
| Active power (W / kW) | Rate of use at a given moment; 1 kW = 1,000 W. VA is apparent power, not a measure of active power. |
| Energy (kWh) | Electricity used over time: 1 kW for one hour is 1 kWh. |
| Cumulative use | Total over a period, derived from counter changes when a meter is used; counter breaks and missing readings are not zero usage. |
| Tariff register | A cumulative counter for a tariff period such as off-peak; not the price or the period currently active. |
| Instantaneous cost (€/h) | Rate of energy spending given current active power and unit price; not a full daily charge and not the standing charge. |

ZLinky TIC and clamp meters are examples, not requirements. Check units, entity semantics and what the device measures, not the brand. See [collection details](COLLECTION.md) and check sources in **Reliability**.

## Rates and dashboard

In options and **Contract and budget**, select **Base (flat rate)**, **peak/off-peak** or **Tempo**. Enter tax-inclusive prices per kWh and the monthly standing charge. Check the applicable off-peak schedules or Tempo colors and periods. For a price change, set the effective date and review the preview before publishing; you can schedule a change without overwriting historical rates. Set the budget you want to track. Forecasts are estimates, not bills, and a missing rate is not zero. See [pricing and forecasts](FINANCE.md).

Add **Eleconomy** from the Home Assistant dashboard card picker. If the card is missing right after adding the integration, reload the Home Assistant page in your browser and open the picker again. The integration supplies `custom:eleconomy-card`; no separate dashboard resource is needed. Choose Consumption, Spending and budget, Current tariff, Equipment, History or Reliability. Home Assistant administrator permissions still govern sensitive functions and detailed data. See [card options](INTERFACE.md#carte-lovelace).

## Backup and restore

- **Replaceable code:** `<config>/custom_components/eleconomy/`. **Persistent data:** `<config>/.storage/eleconomy/<entry_id>.sqlite` (v10) and any companion files, HA-native config entry, registries and dashboards, and a separate credentials Store `.storage/eleconomy.gateway.<reference>`. Browser-local panel preferences are not in the HA backup. Private storage is not a claim of encryption at rest.
- Create a **native HA backup** including configuration and local Recorder history, and a **full cold copy** of `/config` after Home Assistant shuts down cleanly, including hidden files, sidecars and permissions. Protect your copies and keep the emergency key separately. Back up external Recorder separately. Encrypted native restore and gateway credential restore have not been qualified.
- Verify on a **fresh isolated volume** before restoring. Use HA onboarding for a native archive; populate a new volume before starting a compatible container for a cold copy. Compare sources, options, rates, histories, provenance and the card. Do not swap an individual database on a running instance: external simultaneous SQLite and journal replacement is not supported. A live native archive does not guarantee a transaction spanning `.storage`. See the [detailed recovery procedure](SAUVEGARDE.md#sauvegarder-et-restaurer-sans-dissocier-les-données).

## Update, roll back or uninstall

Back up, read release notes and check the HA minimum, then update via **Settings → Updates** and restart. A normal update replaces program files without deleting the config entry or SQLite. From the first installation with real data, future releases must preserve the complete user history. The initial reference is v10; older SQLite prototypes are not supported for migration.

If anything goes wrong, disable the integration first; do not erase SQLite. Keep a separate cold copy of the newer volume. For rollback, restore a verified matching backup on a replacement volume with its corresponding HA and integration versions. Older backups do not contain subsequent data.

To uninstall intentionally, back up, remove any cards from your dashboards, remove the Eleconomy config entry, uninstall files using the manager that installed them, and restart. For a manual package, use the [manual fallback guide](SAUVEGARDE.md#désactiver-désinstaller-et-revenir-en-arrière). The dedicated database remains; a new entry does not automatically adopt that history. Revoke gateway consent separately if applicable.

## Experimental Enedis and limitations

Opt in only for evaluation. Obtain consent and credentials from [MyElectricalData V2](https://www.v2.myelectricaldata.fr/) or [Conso API](https://conso.boris.sh/), then select **Enedis only** or **Hybrid**, choose the gateway, and enter the meter identifier and personal credential directly in HA. In Hybrid mode the local source must measure imports for the same meter. Check **Reliability**, respect quotas and never share credentials or private exports. See [gateways and consent](GATEWAYS.md) and [admin file import with preview](ENEDIS-IMPORT.md).

Real accounts, curves, hybrid reconciliation, authentic files and remotely reported off-peak schedules are still unqualified. There is no universal retail price source, and business notifications are deferred until after V1. An identical HA v1 tariff publication replay after contract replacement is refused rather than reassigned. No Eleconomy account or telemetry.
