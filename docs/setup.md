# Install and test the bridge

## 1. Install

### HACS or Marketplace

1. Back up Home Assistant. In **HACS → ⋮ → Custom repositories**, add
   `https://github.com/rezaadrianh/ha-google-home-bridge` as an **Integration**.
   On HA versions with built-in **Marketplace**, add the same URL as a custom
   integration repository there.
2. Open **HA Google Home Bridge** and download **v1.0.0-rc.4**. If the tag is
   hidden, enable pre-release versions for the repository. Leave them enabled
   to receive subsequent release candidates.
3. Restart Home Assistant. Open **Settings → Devices & services → Add
   integration** and select **HA Google Home Bridge**.
4. Open **Google Home Bridge** in the sidebar as an administrator. Use
   **Create a test switch** for a first ON/OFF test.

New versions are distributed as GitHub releases. Apply them through HACS or
Marketplace and restart Home Assistant when prompted.

### Manual ZIP installation

1. Back up Home Assistant. Extract the [release ZIP](https://github.com/rezaadrianh/ha-google-home-bridge/releases/tag/v1.0.0-rc.4) and copy its
   `custom_components/ha_google_home_bridge` folder into the Home Assistant
   configuration directory under `custom_components`.
2. Restart Home Assistant. Open **Settings → Devices & services → Add
   integration** and select **HA Google Home Bridge**.
3. Open **Google Home Bridge** in the sidebar as an administrator. Use the
   integration options to create or edit virtual devices.

## 2. Create your first switch from the sidebar

1. In Home Assistant **Settings → Devices & services → Helpers**, create a
   Toggle named Bridge Test. Note its actual entity ID.
2. Open the **Google Home Bridge** sidebar and find **Create a test switch**.
   Select Bridge Test, give the proxy a name, then select **Create test switch**.
   You can select an available supported light such as a native Tuya lamp
   instead of the Toggle if you want to test that light directly.
3. The bridge creates the ON and OFF actions for the selected entity and uses
   its real state as feedback. Select the new proxy in the wizard and run
   **Test ON** and **Test OFF**. Neither creating nor testing the proxy exposes
   it to Google Home.

Use **Advanced device options** when you need custom actions, separate
feedback sources, or a profile other than an ON/OFF switch.

## 3A. Link with Home Assistant Link

1. Select **Home Assistant Link** in the wizard. Select the bridge proxy as
   the test switch and use **Test ON** and **Test OFF** to verify both
   transitions. If the switch is already in the requested state, test the
   opposite command first.
2. Sign in to Home Assistant Link and enable Google Home under **Settings →
   Voice assistants**. Expose the bridge proxy **before linking in Google
   Home**. Use the panel's exposure button or the native **Expose** tab.
   If Link uses a YAML filter, add the proxy to that filter and apply the
   existing configuration. Expose only the proxy for this test.
3. For a new connection, open **Works with Google Home**, find the Nabu Casa
   service, and link the account. Refresh the bridge panel after linking. An
   already-linked account skips this wizard step.
4. Confirm separately that the proxy appears in Google Home, that a command
   from Google Home changes its source, and that changing the source in HA
   updates Google Home.

[Official Home Assistant Link setup](https://support.nabucasa.com/hc/en-us/articles/25619376817053-Google-Assistant)

## 3B. Use the manual Cloud-to-cloud integration

1. Select **Manual Google Home** in the sidebar wizard. Choose your proxy and
   verify **Test ON** and **Test OFF**. Continue to **Expose the selected proxy**.
2. If Home Assistant already has a manual Google Home integration, click
   **Expose this switch**. The wizard backs up the affected YAML file and
   changes only that proxy's exposure. Existing project, credentials and
   entity settings are preserved. If reload is unavailable, the wizard
   offers a restart.
3. For a first setup, the wizard shows four steps. Open an existing project
   or create one, enter its Project ID and your publicly reachable HA HTTPS
   origin, then copy the Cloud-to-cloud endpoint and account linking values.
   In the same project, enable HomeGraph and download the service account
   JSON. Choose that file in the wizard and click **Apply configuration**.
   The wizard validates and backs up the YAML, stores the key in a dedicated
   local file and configures default-deny exposure. Restart when prompted.
4. In Google Home, link the appropriate **[test]** integration and sign in to
   HA if the service is not already linked. Confirm discovery, control and
   HA-to-Google state feedback separately.

You still complete Google Console and Google Home actions in your own
account. Use the public HTTPS URL for uploading a new key. The wizard
supports normal block-style YAML and a dedicated `!include` for Google
Home or its entity mapping. If Google Home is configured through HA
packages or an unsupported YAML structure, the wizard leaves the file
untouched. Follow the native Google Home documentation for that layout.

After upgrading from RC1, select your provider and test device again. Existing
device definitions and native exposure settings are preserved. The wizard
requires fresh evidence for the new checkpoints.

[Official Home Assistant manual Google Home setup](https://www.home-assistant.io/integrations/google_assistant/#manual-setup-if-you-dont-have-home-assistant-link)

## 4. Configure independent controls

Advanced profiles use one eligible native entity to supply the proxy's device
class and supported features. Optionally override the destination of individual
commands and the source of individual state fields in the integration options.
Unspecified fields continue to use the default source. Example for a shade:

```json
{
  "open_cover": "cover.living_room_open",
  "close_cover": "cover.living_room_close",
  "set_cover_position": "cover.living_room_shade"
}
```

Example for **Advanced feedback sources**:

```json
{
  "state": "sensor.shade_status",
  "current_position": "input_number.shade_position"
}
```

A feedback binding uses `entity_id` for state or `entity_id:attribute`
for a specific attribute. All configured fields are required feedback. Unknown
or invalid values make that proxy unavailable. Numeric mapping values must
be finite numbers or numeric strings. Do not use JSON null or Boolean values
for numeric fields. Thermostat feedback uses
the unit expected by HA. Volume uses 0–1 and position and humidity use 0–100.

For a Gaming Time switch, pick your actual power-state entities as feedback.
Use approved direct actions or a plain HA automation whose current action
sequence can be inspected. The trigger action must set
`skip_condition: false`. Unsupported action graphs fail closed. For
Wake-on-LAN use an existing HA Wake-on-LAN button and a separate online
status entity. Whether shutdown can be exposed depends on its target and
behavior; opaque shutdown scripts are outside the approved action policy.

## 5. Troubleshoot and remove

- If a Google adjustment is absent, verify the proxy's HA supported features,
  source feedback and type in [the profile matrix](profiles.md).
- If manual discovery fails, check external HTTPS, correct test account,
  project ID and exact entity ID in the native YAML. A successful sync request
  does not confirm discovery.
- Before deleting a proxy, unexpose it through the provider. For manual
  installations set `expose: false` or remove its entry from a default-deny
  configuration, validate and reload. Then run the bulk or single delete.
- Export integration diagnostics from Home Assistant for a redacted capability
  and provider overview. Include the Core version and provider when reporting
  a problem. Never attach OAuth tokens, PINs or service-account files.
