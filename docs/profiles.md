# Google Home compatibility

The wizard checks the entity's domain, device class, attributes and supported features against the installed Home Assistant Google Home implementation. It proposes the original entity when the adapter can export it. A Home Assistant device can provide several entities. Pick the function you want to connect.

## Original entities

| Home Assistant source | Typical Google Home representation | What to check |
| --- | --- | --- |
| Light | Light | On/off, brightness, RGB and Kelvin depend on supported color modes. The app owns the tile and slider layout. |
| Switch or toggle helper | Switch, outlet or class-specific type | On/off. A plug or local integration may report additional data that Google does not display. |
| Fan | Fan | Power, speed or modes if reported by the native entity and exported by Core. |
| Cover | Blind, curtain, shade, door, garage, gate or window | Open/close and position as supported. Access devices keep Google's security checks. |
| Climate, humidifier, water heater | Thermostat or environmental device | Temperature, humidity and modes depend on the native adapter and device features. |
| Media player | Speaker, TV or receiver where supported | Power, volume, inputs and playback depend on the media device class and native support. |
| Vacuum, lawn mower, valve | Device-specific type | Requires a compatible native entity and supported features. |
| Sensor, binary sensor, event | Sensor, detector or doorbell where supported | Class-specific state, units or notifications. Arbitrary sensors and events have no generic equivalent. |
| Script, scene, eligible button | Scene or one-shot action where supported | Script and scene exposure requires actions or targets the Bridge can review. Availability in touch controls varies. Test activation and the actual result. |
| Automation, multiple entities, custom action sequence | Configured virtual representation | Choose an action-only profile or define controls with feedback. |
| Lock, alarm or camera | Protected native type | The native provider handles PIN challenges or streaming support. |
| Select and input select | Enumerated control where supported | Check the actual Google traits and whether the app or automation editor displays it. |

Type and trait availability does not guarantee a particular app control, voice phrase, or Google Home automation starter. See [Home Assistant's supported domains](https://www.home-assistant.io/integrations/google_assistant/#available-domains) and the [Google device inventory](google-device-catalog.json).

## Virtual profiles

| Profile | State source | Command handling | Evidence |
| --- | --- | --- | --- |
| Switch, outlet | Single binary source or all/any feedback | Independently mapped ON and OFF | RC4 switch verified in Google Home on manual setup. RC5 tested locally. |
| Momentary, scene | In-memory pulse or one-shot activation | Approved action sequence | Local implementation only |
| Light | Power from the configured source and adjustment feedback from the bound light entities | Separate power, brightness, RGB and Kelvin bindings | Native light traits exercised against local HA fulfillment. Virtual light controls follow the mapped targets. |
| Fan | Native fan percentage and power feedback | Separate power and percentage bindings | Local implementation only |
| Sensor, contact | Compatible native numeric or binary source | Read-only | Local implementation only |
| Cover | Eligible native shade entity, excluding access covers | Open, close, stop and position where available | Unverified |
| Thermostat | Native climate entity | HVAC mode, single target temperature and supported dual setpoints | Unverified |
| Humidifier | Native humidifier entity | Power, humidity and eligible modes | Unverified |
| Select | Native select entity | Enumerated option | Unverified |
| Media player | Native media player | Eligible power, volume, mute, source and playback actions | Experimental; Google device types can require additional traits |
| Vacuum | Native vacuum | Eligible start, stop, pause, dock and locate | Experimental |

Advanced profiles use an approved native source in the same domain for
device metadata. Individual commands and feedback fields can be overridden
independently using the options described in [the setup guide](setup.md).
For example, a cover can send `open_cover` to a specific shade entity or take positioning feedback from `input_number.living_room_position`. Use the integration's **Edit device** or gear to open the mapping form. **Advanced command targets** accepts a JSON object mapping command names to entity IDs. **Advanced feedback sources** accepts fields such as `{"current_position":"input_number.living_room_position"}`. A reference can use `entity_id:attribute` to read a specific attribute. Missing or invalid mapped feedback makes the device unavailable.

When an entity supports no suitable Google type or trait, choose an explicit virtual representation if it matches the function. A switch can represent Wake-on-LAN with a separately approved OFF action and a power sensor. It does not provide a universal fallback for access devices, arbitrary scripts or opaque service targets.
