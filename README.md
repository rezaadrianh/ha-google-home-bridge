# HA Google Home Bridge

Connect Home Assistant devices to Google Home through Home Assistant Link or your own Google Developer project. The Bridge recommends the original entity when Home Assistant can export its capabilities. Use a virtual device to combine entities or define your own actions.

## Quick start

1. In **HACS → ⋮ → Custom repositories**, add `https://github.com/rezaadrianh/ha-google-home-bridge` as an **Integration**.
2. Open **HA Google Home Bridge**, select **Download**, then select **v1.0.0-rc.8**. Enable pre-releases for the repository if the version is hidden. Restart Home Assistant.
3. Open **Settings → Devices & services → Integrations → Add integration** and search for **HA Google Home Bridge**. If you are updating an existing install, open the configured integration instead.
4. On the integration page, select **Add service**. Choose **Use original entity**, **One-tap button**, or **ON/OFF switch**. Use **Advanced mapping** for other virtual device profiles.
5. Open **Continue with this device in Google Home Bridge**. The wizard reuses a linked connection and guides you through exposure and verification. Local tests are optional.

[![Open in My Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=rezaadrianh&repository=ha-google-home-bridge&category=integration)

## Guides

- [Install and set up Google Home step by step](docs/setup.md) covers both a new project and a connection you already use.
- [Supported representations and mapping examples](docs/profiles.md) covers lamps, fans, automation and other sources.
- [Live verification checklist](docs/live-verification.md) distinguishes local tests from checks in the Google Home app.
- [Release downloads and version history](https://github.com/rezaadrianh/ha-google-home-bridge/releases) cover HACS updates and manual installation.

Use Home Assistant Core **2026.10.4 or later**. Back up Home Assistant before updating a release candidate. Google Home controls vary with the actual device capabilities and the app version.
