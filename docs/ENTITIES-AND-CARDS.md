# Eleconomy entities and cards

[Français](ENTITES-ET-CARTES.md) · **English**

## Entities

As an administrator, open **Eleconomy → Settings → Eleconomy entities**. Pick a category or select entities individually, then apply. **View values** previews values without publishing Home Assistant states. In **Devices and groups**, start by picking the device or group. Apply at most 36 changes in one batch. The result gives the `sensor.…` IDs to use in Home Assistant.

No new sensor is active after a fresh install or an upgrade. The legacy optional collection status sensor keeps its ID and setting. Disabling a new sensor retains its registry entry; renaming an entity in the registry preserves its unique ID. Devices are tied to their Eleconomy scope, and groups to their type and exact label. A renamed group is a new selection. A removed device or group can leave an inactive registry entry.

### Financial privacy

Activating a financial sensor requires explicit confirmation. Once exposed, its values follow Home Assistant permissions and configuration. They can become available to non-admin users, automations, Recorder and external services. Sensors that do not have financial authorization do not publish prices, amounts or payment details.

To revoke publication, uncheck the sensor and apply in Eleconomy. This also revokes consent: activating it again requires a new confirmation. Disabling a sensor via Home Assistant’s entity registry can suspend an already authorized sensor without revoking that consent. **Stopping publication does not erase values already recorded or sent elsewhere.** See [Recorder filters](https://www.home-assistant.io/integrations/recorder/#configure-filter) and `recorder.purge_entities` for the native Recorder history. Neither affects copies in external services.

The Eleconomy panel and its cards use server-side administrator permissions. On a non-admin dashboard you can use native cards for the entities you have explicitly chosen to expose.

### Recommended (15)

| Category | Entities | Unit / state |
|---|---|---|
| Consumption | Today, yesterday, month, year | `kWh` |
| Spending | Today, yesterday, month, year | `€`, including the known standing charge |
| Spending | Forecast monthly spending | `€` |
| Pricing | Instantaneous cost | `€/h`, active power and applicable price only |
| Pricing | Current tariff | `base`, `hp`, `hc` or a Tempo colour and period |
| Pricing | Current kWh price | `€/kWh` |
| Pricing | Next tariff change | Timestamp if known within today and the next two days |
| Budget | Estimated reconciliation | `€`: positive to pay, negative to recover, zero if balanced |
| Budget | Recommended instalment | `€` when a qualified annual scenario and instalment count exist |

### Additional (8)

| Entity | Unit / state |
|---|---|
| Current active power | `W`; no substitute from VA |
| Next kWh price | `€/kWh`; unknown if the change or price is unknown |
| Forecast cycle cost | `€`; requires a qualified scenario |
| Current instalment | `€`; configured, not confirmation of payment |
| Remaining budget | `€`; follows the quality of observed spending |
| Import status | `enum`; `unknown` when absent, `multiple` when ambiguous |
| Import progress | `%` for a single relevant job; 100% can include a partial result |
| Unavailable sources | Count of unavailable, suspended or unconfirmed sources; unknown if none configured |

Optional device and group sensors expose consumption or energy cost by day, month or year. Group totals require evidence of disjoint roots. Device and group costs exclude the standing charge.

Read `quality` and `evidence` with the value. A calculable partial amount can include just the known standing charge; missing values stay `unknown` or `unavailable`. `period_start` and `period_end_exclusive` define the period, not its coverage. Corrections can lower a cumulative period value. These sensors do not advertise long-term statistics or replace the source meters in the Energy dashboard.

## Lovelace cards

In **Edit dashboard → Add card**, search for Eleconomy. Use the visual editor (French or English), or copy a card from the [tested YAML view](lovelace-51d.yaml) into the YAML editor. Existing `custom:eleconomy-card` configurations are retained. The five cards below work without creating any of the new entities.

| YAML type | Shows | Key options |
|---|---|---|
| `custom:eleconomy-live-card` | Power, instantaneous cost, tariff, price, curve and availability | `minutes`: 15, 30, 60 (default), 180, 360 or 1440; optional `next_tariff` indicator |
| `custom:eleconomy-spending-card` | Overall spending, consumption, comparison and provenance | `periods: [day, month]` by default, or `period` for one; optional `chart`, `breakdown`, `reliability` |
| `custom:eleconomy-history-card` | Historical chart, comparisons and legend | `period: week` by default; `unit: €` or `kWh` |
| `custom:eleconomy-equipment-card` | Device/group totals, chart and reliability | Choose `asset` in the editor; YAML accepts a device scope, `room:Name` or `category:Name`. Default `period: month`; no `billing` |
| `custom:eleconomy-budget-card` | Estimated reconciliation, cycle cost and instalments | Optional `payment_progress`, `next_payment` and `remaining`; read-only |

Periods are `day` (today), `yesterday`, `week`, `month`, `year` and `billing` where applicable. Comparison charts leave gaps where comparable data are missing. The Enedis check mark describes the provenance of consumption for the period; it does not certify spend or a bill.

Set `title`, `icon`, `show_title`, `show_icon`, `show_link`, `layout` (`vertical` or `horizontal`) and `indicators` to fit the dashboard. Use the native **Layout** tab for Sections dimensions (`grid_options` in YAML). Prefer automatic height for dense cards or show fewer indicators in a compact card. Both light and dark themes follow Home Assistant.

`tap_action`, `double_tap_action` and `hold_action` support `none`, `eleconomy`, local `navigate` (`navigation_path`), and `more-info` (`entity`). External URLs and service actions are not supported. The cards refresh when relevant data change.

After updating, restart Home Assistant and refresh the browser if the picker was already open. No manual Lovelace resource registration is required.
