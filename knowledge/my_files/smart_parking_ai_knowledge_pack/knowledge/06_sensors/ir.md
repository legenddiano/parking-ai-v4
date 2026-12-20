# IR Parking Sensors

Each parking slot has one digital IR sensor.

The logical meaning of HIGH/LOW depends on the sensor module. The current software assumes:
- 1 = free;
- 0 = occupied.

To verify, observe the telemetry while the slot is definitely empty and while an object is placed in the sensing zone.
