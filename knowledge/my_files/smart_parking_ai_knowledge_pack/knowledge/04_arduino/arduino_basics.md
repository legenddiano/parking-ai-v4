# Arduino Basics

`setup()` runs once. `loop()` repeats continuously.

Use `pinMode()` to configure pins and `digitalRead()`/`digitalWrite()` for digital signals.

`millis()` enables non-blocking periodic work. `delay()` pauses the CPU and can reduce responsiveness.

For this project, periodic telemetry should preferably use elapsed-time checks with `millis()`.
