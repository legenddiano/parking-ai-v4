# Live Data Rules

The assistant must treat live Arduino data as observational evidence.

For current status questions:
- count free slots from current IR readings;
- count occupied slots from current IR readings;
- report D1/D2 exactly as parsed;
- explain that 999 means timeout/no echo under the current firmware.

Never invent a sensor value just because the user expects one.
If the serial connection is inactive, explicitly say current hardware status is unavailable.
