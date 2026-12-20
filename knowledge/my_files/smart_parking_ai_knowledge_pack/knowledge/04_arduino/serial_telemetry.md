# Serial Telemetry

Current telemetry format:

`SENSORS:1,1,1,1,1,1|D1:26|D2:999`

Meaning:
- six IR digital readings;
- D1 = ultrasonic distance 1 in cm;
- D2 = ultrasonic distance 2 in cm.

`999` is the project's sentinel for ultrasonic timeout/no echo because `pulseIn()` returned zero.

Current Python interpretation assumes IR value 1 = free and 0 = occupied. This must be confirmed against the actual sensor modules because some IR boards use the opposite logic.
