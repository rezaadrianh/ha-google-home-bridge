# HA Google Home Bridge

A Home Assistant custom integration that exposes configurable virtual devices through Home Assistant Link or the manual Google Home integration.

## Install with HACS

[![Open in My Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=rezaadrianh&repository=ha-google-home-bridge&category=integration)

1. In **HACS → ⋮ → Custom repositories**, add `https://github.com/rezaadrianh/ha-google-home-bridge` as an **Integration**. On Home Assistant versions with built-in **Marketplace**, add the same URL as a custom integration repository there.
2. Open **HA Google Home Bridge**, choose **Download**, and select **v1.0.0-rc.4**. Enable pre-release versions for this repository if the RC is not listed or if you want future RC updates.
3. Restart Home Assistant. Open **Settings → Devices & services → Add integration**, add **HA Google Home Bridge**, then open its sidebar panel. Use **Create a test switch** to select a supported light, switch or Toggle helper.

Keep the repository installed through HACS or Marketplace. Future tagged GitHub releases appear through the normal update flow. After applying an update, restart Home Assistant when prompted. For manual installation, use the ZIP on the [RC4 release page](https://github.com/rezaadrianh/ha-google-home-bridge/releases/tag/v1.0.0-rc.4).

Select a state entity and configure the ON and OFF actions independently. A momentary switch or scene needs an activation action. Select **Enable commands** only after reviewing the targets. Saved edits disable commands again. Review the revised mapping and use the enable operation to re-arm it. Native HA entity settings handle area and display name.

Expose the entity through **Settings → Voice assistants** for Home Assistant Link, or explicitly list its entity ID under `google_assistant.entity_config` for a manual connection. Bridge entities are hidden by default. Review existing exposure rules before enabling their commands. Follow the [official Google Home integration guide](https://www.home-assistant.io/integrations/google_assistant/) for linking and sync.

Open **Google Home Bridge** in the sidebar for the device list and resumable setup checklist. The options form supports all-on and any-on feedback and explicit brightness, RGB, and fan percentage targets. Select a source entity that reports each adjustable value. Missing aggregate feedback makes the device unavailable.

This release candidate provides switch, outlet, momentary, scene, light, fan, and direct sensor/contact projections. Advanced profiles support separate command destinations and feedback sources for an eligible native cover, thermostat, humidifier, select, media player or vacuum. Media and vacuum are experimental. Use native exposure for locks, access covers, security systems, cameras, doorbells, valves, water heaters and lawn mowers. Calls to opaque scripts and unreviewed targets are rejected.

The panel supports bulk enable, disable, duplication, area assignment, deletion and Link exposure when Google Home is enabled in Home Assistant Link without a YAML filter. You can expose the first test proxy before linking your Google account. The wizard verifies ON and OFF transitions and native exposure for that proxy. Manual setup guides Google project, account linking and HomeGraph setup. The wizard can apply a backed-up native YAML change for supported layouts. Unexpose before deleting. Google account linking, device discovery and Report State still require an end-to-end test.

Use the [installation and setup guide](docs/setup.md) for the first test, [profile matrix](docs/profiles.md) for projections, and [test checklist](docs/live-verification.md) for both provider paths.
