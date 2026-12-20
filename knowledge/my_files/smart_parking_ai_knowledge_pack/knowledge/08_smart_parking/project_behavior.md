# Current Project Behavior

Ultrasonic checks run every 150 ms.
IR/LCD checks run every 300 ms.

If either ultrasonic distance is between 4 and 8 cm under the current condition, `autoOpenDoor()` is called.

The automatic door routine moves the servo to 0, waits about 2 seconds, then moves it to 90.

Button and Bluetooth handlers control the motor outputs.
