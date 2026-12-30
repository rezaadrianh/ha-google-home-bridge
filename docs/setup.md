# Install and test the bridge

## 1. Install

### HACS or Marketplace

1. Back up Home Assistant. In **HACS → ⋮ → Custom repositories**, add
   `https://github.com/rezaadrianh/ha-google-home-bridge` as an **Integration**.
   On HA versions with built-in **Marketplace**, add the same URL as a custom
   integration repository there.
2. Open **HA Google Home Bridge** and download **v1.0.0-rc.3**. If the tag is
   hidden, enable pre-release versions for the repository. Leave them enabled
   to receive subsequent release candidates.
3. Restart Home Assistant. Open **Settings → Devices & services → Add
   integration** and select **HA Google Home Bridge**.
4. Open **Google Home Bridge** in the sidebar as an administrator. Use
   **Create a test switch** for a first ON/OFF test.

New versions are distributed as GitHub releases. Apply them through HACS or
Marketplace and restart Home Assistant when prompted.

### Manual ZIP installation

1. Back up Home Assistant. Extract the [release ZIP](https://github.com/rezaadrianh/ha-google-home-bridge/releases/tag/v1.0.0-rc.3) and copy its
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

1. Select the manual route, choose the bridge proxy in the wizard, and use
   **Test ON** and **Test OFF** to verify both transitions. Set up public
   HTTPS with a trusted certificate and check the origin on a
   different network. Keep your HA credentials in HA's own sign-in page.
2. Create a Google Home Developer Console project and Cloud-to-cloud
   integration. Enter its project ID and your origin in the wizard's
   Console-value helper. Copy the generated OAuth client ID, authorization URL,
   token URL and fulfillment URL. Follow the official manual setup for the
   Console-side client secret and scopes.
3. Enable HomeGraph API in the same project. Create its dedicated service
   account and save the JSON credentials in the Home Assistant configuration
   directory. Keep the file out of this repository and out of diagnostics.
4. Merge the following into the existing configuration. Preserve the site's
   existing project ID and includes if Google Home was already configured.

   ```yaml
   google_assistant:
     project_id: your-google-project-id
     service_account: !include google-home-service-account.json
     report_state: true
     expose_by_default: false
     entity_config:
       switch.actual_bridge_entity_id:
         expose: true
   ```

5. Run HA's configuration check. Restart for first setup or credential
   changes. For later exposure changes, use the native reload action when
   available or restart. Use native sync if Google discovery is pending.
6. In Google Home, link the appropriate **[test]** integration and sign in to
   HA. Refresh the panel once Google has completed the initial sync. Confirm
   discovery, the Google command, and HA-to-Google state feedback separately.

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
