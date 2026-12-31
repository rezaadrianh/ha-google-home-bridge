# Install and set up HA Google Home Bridge

## 1. Install or update the integration

1. Back up Home Assistant.
2. Open **HACS → ⋮ → Custom repositories**. Add `https://github.com/rezaadrianh/ha-google-home-bridge` as an **Integration**. If your Home Assistant version offers custom integration repositories in **Marketplace**, you can also use that route.
3. Open **HA Google Home Bridge** in HACS, select **Download**, and choose **v1.0.0-rc.8**. Show pre-releases if the version is hidden. If HACS offers **Redownload**, open it and select the newer tag.
4. Restart Home Assistant. For a new install, open **Settings → Devices & services → Integrations → Add integration** and search for **HA Google Home Bridge**. For an update, find the existing card in **Integrations** after restarting.
5. Open the **HA Google Home Bridge** card. You can add devices with **Add service**, then open the configuration panel from the same page.

For manual installation, download the ZIP from [GitHub Releases](https://github.com/rezaadrianh/ha-google-home-bridge/releases), then copy its `custom_components/ha_google_home_bridge` directory into your HA configuration directory under `custom_components`. Follow steps 4 and 5.

On RC4 upgrades, the migration attaches existing devices to the integration page using their existing registry identifiers. For example, `switch.desklamp_bridge` keeps its ID and exposure as a switch. To test a new representation, add it separately and choose whether to stop exposing the old switch.

## 2. Add your first device

### Example with a dimmable desk lamp

1. Open **HA Google Home Bridge → Add service**.
2. Under **Entity, automation, script, or helper**, select your lamp. Alternatively choose the **Device**, then pick its light entity. Leave **Setup mode** on **Use original entity (recommended)**.
3. Review the type and capabilities. Select **Use original entity**. For a lamp that supports dimming, the summary includes **Light** and **Brightness**. RGB and color temperature depend on the underlying lamp.
4. After saving, find the lamp under the integration's services. Open the Bridge configuration panel. Select your Google Home connection, choose the lamp under **Device to set up**, and continue.
5. Select **Next** on the optional local test when you are ready to continue. To check the lamp first, use **Test ON** and **Test OFF**, starting with the opposite of the current state.

If you already expose an on/off proxy for that lamp, Google can show both representations. After testing the native lamp, use **Device details → Stop exposure** for the old proxy if you want a single card. This is separate from removing the proxy record.

### Example with one automation

1. Open **Add service**. Select the automation you want to use for ON, such as Gaming Time. Choose **One-tap button** to run once per tap or **ON/OFF switch** to run separate actions for each position.
2. Choose **Run the existing automation** to keep its conditions and call it directly. Choose **Copy and edit its actions** to build a separate sequence. A single compatible entity can be suggested for a Device target in the copy. Review the suggested entity and explicitly select entities for any target that remains unresolved.
3. For an ON/OFF switch, add an explicit **OFF** sequence. Choose **Follow the switch** to keep the last position after a completed call, or **Follow physical devices** to display power feedback. Pick an online-status sensor for a PC or use the all/any rule for a set of devices. Use an existing normal PC shutdown action if available and verify shutdown before cutting power at an outlet.
4. Review the actions, switch on **Enable commands from Home Assistant and linked assistants** if you are ready to use them, and save. Open **Continue with this device in Google Home Bridge**.
5. If Bridge cannot inspect a target or service, use the action number shown to replace it with a supported entity action. To keep an existing Toggle or Input button and its HA automation, choose it under **Use an existing Toggle or Input button instead**, then review the original entity. If you already added that helper, open the link to its existing Bridge device.

### Example with a temperature sensor

1. Open **Add service**, choose a temperature sensor, and review its native recommendation.
2. If supported, choose **Use original entity**. Keep the sensor's device class and unit as reported by Home Assistant.
3. In **Optional test in Home Assistant**, select **Next** or check the sensor value and unit first. To finish setup, confirm discovery and the reported value in Google Home. The wizard skips command tests for a state-only device.

## 3. Choose your existing connection or set up a new one

### I already use Google Home with Home Assistant

1. In the configuration panel, choose the connection you already have, **Home Assistant Link** or **Google Developer project**.
2. Continue past the optional local test. For an already exposed device, the wizard detects exposure and continues. Otherwise choose **Expose through Link** or **Expose this device**. The manual path previews the target, validates the change, and makes a YAML backup. If prompted, restart HA and open the same panel again.
3. Existing linked connections can continue to discovery. Use **Request device sync** in the wizard when available if the device has not appeared.

### I want to use Home Assistant Link

1. Sign in to Home Assistant Link in Home Assistant and enable Google Home under **Settings → Voice assistants**.
2. In the Bridge configuration panel choose **Home Assistant Link**. Continue past the optional test, then select **Expose through Link**. If your Link setup uses a YAML filter, update that filter to allow the exact entity. The Bridge shows why it cannot use the exposure button in that case.
3. In the Google Home app open **Devices → + Add → Works with Google Home**. Find **Home Assistant Cloud by Nabu Casa** and link it. Return to the wizard and select **Check again** if it is still waiting.
4. Continue to the device checks in section 4. [Home Assistant Link instructions](https://support.nabucasa.com/hc/en-us/articles/25619376817053-Google-Assistant)

### I want to use my own Google Developer project

Select **Google Developer project** in the Bridge configuration panel and continue past the optional local test. At the exposure step, the wizard guides you through the following screens.

1. **Check public HTTPS.** Open your HA URL on your phone with Wi-Fi off. Once the HA login page loads, enter that HTTPS origin in the wizard. Select **HTTPS works · Next**.
2. **Create the project.** Open [Google Home Developer Console](https://console.home.google.com/projects), choose **Create a project**, give it a name, and create it. If you already own a project, select **Open**. Copy the **Project ID** displayed below the project name. Paste it into the wizard and select **Next**.
3. **Create the Cloud-to-cloud integration.** Open the project and select **Add Cloud-to-cloud integration → Next: Develop → Next: Setup**. Enter the integration name users will see, select the device types you plan to connect, and upload a **144 × 144 PNG** in **App branding**. Select **Next** in the wizard. [Google Cloud-to-cloud setup](https://developers.home.google.com/cloud-to-cloud/integration/create)
4. **Fill in Account Linking.** Copy the OAuth Client ID, Authorization URL, Token URL, and Cloud fulfillment URL from the wizard into the matching fields in the Google Console. Enter an alphanumeric Client Secret in Google. Add **email** and **name** in two separate scope fields. Keep HTTP Basic auth unchecked and leave App Flip and Local fulfillment unused for this setup.
5. **Save the draft.** Select **Save** in Google and check for the **Draft** status. Select **Draft saved · Next** in the wizard.
6. **Create the service account.** Open the wizard's **Service Accounts** link for your project. Select **Create service account**, name it, and select **Create and Continue**. Choose **Service Account Token Creator**, select **Continue**, then **Done**. The alternate Google Cloud route is **APIs & Services → Credentials → Create credentials → Service account**.
7. **Download the key.** Open the service account and choose **Keys → Add key → Create new key → JSON → Create**. Select **JSON downloaded · Next**.
8. **Enable HomeGraph.** Open the wizard's same-project API link and select **Enable**. If the page shows **Manage**, the API is already enabled. Select **HomeGraph enabled · Next**.
9. **Apply in Home Assistant.** Open the wizard over HTTPS and select the JSON file you downloaded. Review the project and entity shown, then select **Apply configuration**. The wizard backs up the affected YAML, adds the explicit exposure, and stores the credentials locally. Restart when prompted and open the Bridge configuration again.
10. **Link the account.** Open the Google Home app, then **Devices → + Add → Works with Google Home**. Select **[test]** followed by your integration name. Sign in with your Home Assistant account. Use the same Google account that owns the project or has been added to test it.

The wizard supports block-style YAML and supported `!include` layouts. If it reports that your configuration uses packages or another unsupported structure, follow the native instructions for that layout. [Home Assistant Google Home setup](https://www.home-assistant.io/integrations/google_assistant/#google-cloud-platform-configuration)

## 4. Confirm it works

1. **Discovery.** Find the named device in Google Home. If you see an older device with a similar name, open the details and verify that you selected the intended source in the wizard.
2. **Control.** Use the device from Google Home and check the physical result. For a dimmable lamp, set it to **50%** and confirm the brightness in Home Assistant. Google Home chooses where to show the percentage and slider.
3. **Feedback.** Change the source from Home Assistant and check the state or level in Google Home. With a sensor, check the reported reading. With a momentary action, verify the action result rather than looking for a persistent on state.
4. Confirm each observed result and select **Finish**.

## 5. Manage or troubleshoot

- **Something went wrong.** Select **Refresh command status** at the Google Home control step. Compare the most recent command received by HA, the Bridge action result, and the physical device. If needed, check **Settings → System → Logs** for the same time. For a Google Developer project, check the project's [Cloud Logging](https://developers.home.google.com/cloud-to-cloud/analytics/logging). A sync request, an observed command, and successful physical control are separate checks.
- **[test] missing.** Check the Google account, project ID, and draft status. Use **Works with Google Home** on your phone. A sync request is useful after the account has linked.
- **Missing slider or color.** Check the Bridge `Light` type and traits. The source must support each advertised control. An original `switch` entity will behave as a switch unless you select a light representation with matching capabilities.
- **Bulk changes.** Select devices in the Bridge list to show the bulk toolbar. Use **Expose** or **Stop exposure** to change Google access. Use **Remove records** to delete the Bridge entries. Removing a direct record leaves its original HA entity in place. Stop exposure before deleting a virtual device.
- **Report a problem.** Download redacted diagnostics from the integration page, include your HA version and provider, and describe the exact step. Keep service account keys, tokens, and PINs private. See the [live test checklist](live-verification.md).
