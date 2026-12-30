# Live verification

Record each run with the Home Assistant version, installation type, provider,
Google Home app version, locale, device profile and actual result.

| Scenario | Expected result |
| --- | --- |
| HACS and Marketplace install | Integration can be added, opens its panel and survives a restart |
| New Link | Select a proxy, verify ON and OFF, expose before linking, then confirm discovery, a Google command and state feedback |
| Existing Link | The wizard skips creating a new account link. Verify exposure, discovery and both control directions |
| Link with YAML filter | The panel directs the user to the existing YAML path |
| Manual onboarding | Follow the in-panel Google Console and HomeGraph instructions, apply the HA configuration and verify linking, discovery, control and state feedback |
| Brightness and RGB | Each app adjustment calls its target and physical feedback updates the proxy |
| Fan percentage | Percentage reaches the native fan; zero uses the mapped OFF action |
| Composite state | Source changes update all/any feedback; missing input makes the proxy unavailable |
| Remove or rename a source | Registry renames preserve binding; removed sources do not bind to unrelated IDs |
| Restart and exposure removal | Stable proxy ID on restart; removed exposure disappears after sync |
| Non-admin panel access | Management calls are denied |
| Advanced profiles | Match actual Core traits for cover, climate, humidifier, select, media player and vacuum; record missing traits |
| Bulk operations | Preview selected IDs, verify only selected devices change and inspect each reported failure |

The isolated Core smoke test covers setup and options, proxy state
propagation, wizard checkpoints, bulk dispatch, and the native exposure
API. Its Link cases use simulated connection status with the actual HA
exposure API. Manual fulfillment uses a local test account with exposure
denied by default and two explicitly listed hidden proxies. It checks
SYNC, QUERY and EXECUTE. It verifies automatic manual exposure preserves
existing YAML and that new manual setup saves a separate local credential file.
It also covers invalid numeric mapping input and
an advanced shade projection becoming unavailable when feedback is lost.

No Google Home app or Link cloud result has been recorded. Unit tests cover
the action policy, the all/any power reducer and the pinned Google catalog.
Run the local smoke test with `python tests/core_smoke.py` in a venv with
one of the supported Home Assistant Core versions installed.
