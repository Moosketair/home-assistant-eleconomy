# Using Eleconomy

[Français](UTILISATION.md) · **English**

## Install

1. Check [compatibility](HA-COMPATIBILITY.md) and [back up](#backup-and-restore).
2. In HA 2026.11 or later, go to **Settings → Marketplace → Add from link**. Connect GitHub if prompted. Enter `https://github.com/Moosketair/home-assistant-eleconomy` and select **Integration** if the type is not detected.
3. Open Eleconomy’s Marketplace page and choose **⋮ → Include pre-releases**. Verify the version offered: the setup below is available starting with `0.1.0-beta.2`. A custom repository can be installed from its link even if it has no icon on its Marketplace listing.
4. Install the published version. Restart if Home Assistant asks, then go to **Settings → Devices & services → Add integration → Eleconomy**.

[Built-in Marketplace](https://www.home-assistant.io/integrations/marketplace/) replaces HACS as of 2026.11. Home Assistant **2026.11.1** is the supported minimum. The [manual procedure](SAUVEGARDE.md) remains a fallback. A beta 1 to beta 2 Marketplace update has not been qualified.

## Follow beta 2 guided setup

1. Choose **Local** to use your HA sensors. **Enedis** uses a gateway without requiring a local meter. **Hybrid** combines local readings with available readings for the same meter from the gateway. Both are experimental.
2. To track the bill, choose **Electricity bought from the grid**. **Total household consumption** includes electricity generated and used at home and may not match the bill. Prefer a cumulative meter (kWh). If you do not have one, select an active-power sensor (W).
3. Choose some or all eligible devices from **Energy**, select them manually, or continue without equipment. Eleconomy does not edit your Energy preferences. Sub-meters already identified in Energy are excluded from the import list, and equipment does not add to the main total.
4. Choose **Base**, **peak/off-peak** or **Tempo**. If you have an active tariff sensor, match its exact states to the categories, one per line. Review the suggestions and leave unknown states unmapped. A tariff register is an energy meter, not a price.
5. If known, enter the effective date, tax-inclusive unit prices and standing charge. Use a decimal point or comma (`0.2400` or `0,2400`), not thousands separators. For peak/off-peak, use **Add** to pick each start and end time. A range can cross midnight; if the picker shows seconds, leave them at `00`. You can also add a monthly budget, outdoor temperature or comparison sensors for the same scope. Missing prices never count as zero.
6. **Review setup** shows sensor names, rates and schedules and marks missing details. You can return to an earlier step before creating the entry. In 5.1.C use **Eleconomy → Settings** (gear) for everyday changes. **Devices & services → Eleconomy → Configure** also provides fallback access to the same options.

Open Home to customize cards and follow expenses. Select a spending card to see History. Hover or tap an arrow for the exact comparison dates. The title checkmark refers only to the origin of the entire consumption period, never to a certified cost. Device costs exclude the standing charge. The annual simulator uses the qualified next year projection or the indicated calendar year, independently of remaining instalments. It never changes your schedule. Presentation preferences are stored per user in this browser.

**Auto** fits Home cards into available space using standard widths without reordering them. Select **Day**, **Week**, **Month** or **Year** directly in History and Devices, or use **Custom** for specific dates. History also offers the billing cycle when configured. Dense charts show the unit on the axis. In Devices, expand **Filters** for availability and groups. In Reliability, **L** means a local reading, not a warning. Settings rows open the existing Home Assistant forms; groups and submeters are part of the contract form.

| Quantity | What it means |
|---|---|
| Active power (W / kW) | Rate of use at a given moment; 1 kW = 1,000 W. VA is apparent power, not a measure of active power. |
| Energy (kWh) | Electricity used over time: 1 kW for one hour is 1 kWh. |
| Cumulative use | Total over a period, derived from counter changes when a meter is used; counter breaks and missing readings are not zero usage. |
| Tariff register | A cumulative counter for a tariff period such as off-peak; not the price or the period currently active. |
| Instantaneous cost (€/h) | Rate of energy spending given current active power and unit price; not a full daily charge and not the standing charge. |

ZLinky TIC and clamp meters are examples, not requirements. A TIC `LTARF` label may identify the active tariff; `NTARF` and `EASF` are contract-specific numbers or counters, not automatic category matches. Check units, entity semantics and what the device measures, not the brand. See [collection details](COLLECTION.md) and check sources in **Reliability**.

### With the local beta.3 package

The native wizard asks for the Enedis connection before local sources when needed. It does not check the gateway or save setup before you choose **Create the integration** in the review. Suggested names and readings do not replace confirmation of the measurement scope. The **Energy** list is read-only; select-all and clear-all apply when you submit that page.

For peak/off-peak, choose a sensor, manual hours or both. Fully recognized associations can be approved without entering states manually. Off-peak hours are not prices: enter daily windows, complementary summer and winter periods, or custom periods. Enter the standing charge monthly or annually, separately from any actual supplier debit and billing cycle. Your personal budget remains optional. Changing tariff type means entering the fields specific to that type again, but does not change your equipment.

Optional [Home Assistant history recovery](HISTORY.md) can be run again under **Configure**. To add Enedis without creating a new entry, choose **Add Enedis to this installation**. It is offered for Local grid import using Europe/Paris. [Importing an Enedis file](ENEDIS-IMPORT.md) is a separate offline action and requires no gateway account.

## Rates and dashboard

In **Contract, rates and budget** options, save rates separately from the budget, payment plan and equipment groups. If you need to reconfirm a meter, save the sources on their own first, then open the contract options. A combined submission saves neither the reconfirmation nor the rates.

For peak/off-peak, add daily ranges or seasons, not both. For each season, pick its first day and its ranges; only the month and day recur. To edit a saved schedule, enter its effective date and choose **Load the existing hours at this effective date**. Nothing is saved yet. Edit or remove rows, then submit with the correction option. To remove the entire schedule, select **Clear the existing schedule at this effective date** explicitly. Leaving the hours blank preserves the schedule when correcting rates. Leaving the end date blank also preserves it unless you explicitly choose to remove it.

In the **Contract and budget** panel, preview a dated rate change before publishing it. You can schedule new rates without overwriting historical rates. Forecasts are estimates, not bills, and a missing rate is not zero. See [pricing and forecasts](FINANCE.md).

Add **Eleconomy** from the Home Assistant dashboard card picker. If the card is missing right after adding the integration, reload the Home Assistant page in your browser and open the picker again. The integration supplies `custom:eleconomy-card`; no separate dashboard resource is needed. Choose Consumption, Spending and budget, Current tariff, Equipment, History or Reliability. Home Assistant administrator permissions still govern sensitive functions and detailed data. See [card options](INTERFACE.md#carte-lovelace).

## Backup and restore

- **Replaceable code:** `<config>/custom_components/eleconomy/`. **Persistent data:** `<config>/.storage/eleconomy/<entry_id>.sqlite` (v10) and any companion files, HA-native config entry, registries and dashboards, and a separate credentials Store `.storage/eleconomy.gateway.<reference>`. Browser-local panel preferences are not in the HA backup. Private storage is not a claim of encryption at rest.
- Create a **native HA backup** including configuration and local Recorder history, and a **full cold copy** of `/config` after Home Assistant shuts down cleanly, including hidden files, sidecars and permissions. Protect your copies and keep the emergency key separately. Back up external Recorder separately. Encrypted native restore and gateway credential restore have not been qualified.
- Verify on a **fresh isolated volume** before restoring. Use HA onboarding for a native archive; populate a new volume before starting a compatible container for a cold copy. Compare sources, options, rates, histories, provenance and the card. Do not swap an individual database on a running instance: external simultaneous SQLite and journal replacement is not supported. A live native archive does not guarantee a transaction spanning `.storage`. See the [detailed recovery procedure](SAUVEGARDE.md#sauvegarder-et-restaurer-sans-dissocier-les-données).

## Update, roll back or uninstall

Back up, read the release notes and check the HA minimum, then update via **Settings → Updates** once the version is offered. Restart after updating. Beta 2 preserves the beta 1 entry and SQLite v10: do not uninstall or recreate the entry. Older SQLite prototypes are not supported for migration.

If anything goes wrong, disable the integration first; do not erase SQLite. Keep a separate cold copy of the newer volume. For rollback, restore a verified matching backup on a replacement volume with its corresponding HA and integration versions. Older backups do not contain subsequent data.

To uninstall intentionally, back up, remove any cards from your dashboards, remove the Eleconomy config entry, uninstall files using the manager that installed them, and restart. For a manual package, use the [manual fallback guide](SAUVEGARDE.md#désactiver-désinstaller-et-revenir-en-arrière). The dedicated database remains; a new entry does not automatically adopt that history. Revoke gateway consent separately if applicable.

## Experimental Enedis and limitations

Opt in only for evaluation. Obtain consent and credentials from [MyElectricalData V2](https://www.v2.myelectricaldata.fr/) or [Conso API](https://conso.boris.sh/), then select **Enedis only** or **Hybrid**, choose the gateway, and enter the meter identifier and personal credential directly in HA. In Hybrid mode the local source must measure imports for the same meter. Check **Reliability**, respect quotas and never share credentials or private exports. See [gateways and consent](GATEWAYS.md) and [admin file import with preview](ENEDIS-IMPORT.md).

Real accounts, curves, hybrid reconciliation, authentic files and remotely reported off-peak schedules are still unqualified. There is no universal retail price source, and business notifications are deferred until after V1. An identical HA v1 tariff publication replay after contract replacement is refused rather than reassigned. No Eleconomy account or telemetry.
