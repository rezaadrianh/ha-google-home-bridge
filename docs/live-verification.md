# Live verification

Record each run with the Home Assistant version, installation type, provider,
Google Home app version, locale, device profile and actual result.

| Scenario | Expected result |
| --- | --- |
| HACS and Marketplace install | The integration appears in Integrations. Add service opens the device wizard and the saved record appears on the integration page. |
| Upgrade from RC4 | Desklamp keeps its existing device registry ID, entity ID, provider exposure and matching tests. |
| Optional local test | Select Next without testing and check that no device action runs. Test ON and Test OFF remain available. |
| One-tap button | Add from Integrations and run an inspectable HA automation twice from Google Home. Verify the expected actions each time and the return to OFF. |
| Guided ON/OFF | Add both sequences, review, and test both directions. Restart HA, verify the last position or real-source feedback, and confirm the restart executed no actions. |
| Blocked action and helper | An unresolved Device target gets an action number. Fix it using an explicit supported entity or choose an existing helper. The rest of the form stays filled while correcting the error. |
| Google command evidence | Requesting sync does not mark discovery or control. After a Google command, compare HA reception, Bridge execution, and the physical outcome. |
| New Link | Select a device, expose it before linking, then confirm discovery, a Google command and state feedback |
| Existing Link | The wizard skips creating a new account link. Verify exposure, discovery and both control directions |
| Link with YAML filter | The panel directs the user to the existing YAML path |
| Manual onboarding | Follow the in-panel Google Console and HomeGraph instructions, apply the HA configuration and verify linking, discovery, control and state feedback |
| Native light | A dimmable light appears as Light. Set it to 50% in Google Home, then change the brightness in HA and verify the new value in Google Home. Verify RGB and Kelvin only if the lamp supports them. |
| Virtual light adjustments | App adjustments reach the mapped targets. Feedback follows each mapped light. |
| Fan percentage | Percentage reaches the native fan; zero uses the mapped OFF action |
| Composite state | Source changes update all/any feedback; missing input makes the proxy unavailable |
| Remove or rename a source | Registry renames preserve binding; removed sources do not bind to unrelated IDs |
| Restart and exposure removal | Stable proxy ID on restart; removed exposure disappears after sync |
| Non-admin panel access | Management calls are denied |
| Advanced profiles | Match actual Core traits for cover, climate, humidifier, select, media player and vacuum; record missing traits |
| Bulk operations | Preview selected IDs, verify only selected devices change and inspect each reported failure |

The isolated Core smoke test exercises a native Add service flow, registry migration, proxy state propagation, wizard checkpoints, bulk operations, and the native exposure API. Its Link cases simulate cloud connection status and use the actual HA exposure API. The manual path uses a local HA test account and real fulfillment handlers. It checks SYNC, QUERY and EXECUTE, including brightness, RGB, and Kelvin for an original light, selected YAML changes and a separate local credential file. The JavaScript tests exercise progress, separate setup instructions, and contextual device actions.

The RC4 Desklamp switch passed discovery, app control, and feedback on a user installation with a Google Developer project. Repeat those checks on RC5 for the original dimmable light and for Home Assistant Link. The automated tests do not connect to a Google account or report a live app result.

Run the local smoke test with `python tests/core_smoke.py` in a venv with one of the supported Home Assistant Core versions and the native test dependencies in CI.
