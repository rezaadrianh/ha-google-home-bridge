# Proxy profiles

| Profile | State source | Command handling | Google evidence |
| --- | --- | --- | --- |
| Switch, outlet | Single binary source or all/any feedback | Independently mapped ON and OFF | Local implementation only |
| Momentary, scene | In-memory pulse or one-shot activation | Approved action sequence | Local implementation only |
| Light | Native light feedback for brightness and RGB | Separate power, brightness and RGB bindings | Local implementation only |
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
Use existing native entities for protected or unsupported remote operations.
[Google device inventory](google-device-catalog.json) records the protocol
catalog independently of the bridge's implementation and live evidence.
