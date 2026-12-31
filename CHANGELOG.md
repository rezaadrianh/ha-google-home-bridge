# Changelog

## 1.0.0-rc.8

- Add guided one-tap and ON/OFF devices through **Add service**, including action review and a route to use an existing helper.
- Point mapping errors at the affected action and preserve form values for correction.
- Add persistent switch-position feedback and guided all/any feedback from real devices.
- Reuse linked connections from the new device's setup link. Show exposure, sync requests, Google command observations, and user confirmations separately.
- Simplify device cards and add examples for Gaming Time and existing helpers.

## 1.0.0-rc.7

- Make the Home Assistant device test optional. Select **Next** to continue to exposure without running a device command. Google Home verification remains a separate step.

## 1.0.0-rc.6

- Offer fresh Google Developer project setup after manual Google Home YAML is removed, even when Home Assistant still marks the Google Home component as loaded.

## 1.0.0-rc.5

- Open the Bridge from **Integrations** and use **Add service** to add a native entity or virtual device.
- Prefer original entities when their Google Home type and traits are supported.
  Add brightness, RGB, and Kelvin support for compatible virtual lamps, alongside native light support.
- Migrate existing proxy devices to native subentries while preserving their registry identifiers.
- Guide first-time Google Developer setup one task at a time, with resumable progress and copy buttons.
- Add searchable device cards, contextual bulk actions, and manual bulk exposure changes.
- Rewrite the HACS setup guide and add native light, wizard, exposure, and migration regression tests.

## 1.0.0-rc.4

- Guide first-time manual Google Home setup through project selection, Cloud-to-cloud,
  HomeGraph, and service account creation.
- Apply a validated, backed-up YAML change from the wizard for supported layouts.
  Reuse existing Google Home projects and credentials when exposing a proxy.
- Reduce clutter during onboarding and keep bulk device controls collapsed.

## 1.0.0-rc.3

- Support entity-targeted Tuya lights in light action mappings.
- Preserve all options form inputs when a submission fails validation.
- Create a test switch directly in the sidebar without filling the advanced form.

## 1.0.0-rc.2

- Expose the first test proxy before linking a new Home Assistant Link account.
  Existing Link accounts skip the linking checkpoint.
- Bind onboarding to the selected proxy and verify both local state transitions
  and effective native exposure. Google discovery, control and feedback have
  separate confirmations.
- Convert invalid numeric mappings into form validation errors, including
  JSON null, Boolean values and out-of-range numbers.
- Keep saved proxy definitions when upgrading from RC1. Select the provider
  and test device again to record the new checkpoint evidence.

## 1.0.0-rc.1

- Independent command destinations and feedback fields for advanced profiles.
- Bounded conditional and delayed action sequences, reviewed HA automation
  triggering, and Wake-on-LAN button targeting.
- Explicit last-command feedback for switch and outlet projections.
- Admin switch tests, manual native sync requests, and redacted diagnostics.
- Added isolated Core regression coverage and a complete manual setup guide.

## 0.3.0

- Added cover, climate, humidifier, select, media, and vacuum projections.
- Added bulk operations and the pinned Google device-type inventory.
