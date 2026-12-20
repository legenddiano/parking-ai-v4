# PySerial

Typical connection:

`serial.Serial("COM11", 9600, timeout=1)`

Important failure modes:
- wrong COM port;
- Arduino IDE Serial Monitor still open;
- wrong baud rate;
- missing USB driver;
- device disconnected;
- malformed telemetry.

If Serial Monitor is open, Python may fail to open the same serial port.

Read line-oriented telemetry with `readline()` and decode defensively.
