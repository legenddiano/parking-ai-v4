# Ultrasonic Sensor

The project uses two trigger/echo ultrasonic channels.

Distance is calculated from echo duration approximately as:
`distance_cm = duration_us * 0.034 / 2`

The current `pulseIn()` timeout is 20000 microseconds. A timeout produces 999 in this project.

Possible causes of 999:
- no echo;
- wiring issue;
- target outside useful range;
- sensor power problem;
- timing/interference issue.
