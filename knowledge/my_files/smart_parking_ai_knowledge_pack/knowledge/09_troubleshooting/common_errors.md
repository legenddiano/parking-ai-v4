# Common Errors

## COM port busy
Close Arduino Serial Monitor and other serial applications.

## Arduino not detected
Check USB cable, Device Manager, board selection, and COM number.

## Wrong sensor status
Verify the sensor's active HIGH/LOW logic.

## Ultrasonic shows 999
Treat as timeout/no echo first; inspect wiring and sensor conditions.

## AI repeats project information
Reduce retrieved context and ask the model for the direct answer first.

## GUI freezes
Move serial polling and Ollama requests out of the Tkinter UI thread.
