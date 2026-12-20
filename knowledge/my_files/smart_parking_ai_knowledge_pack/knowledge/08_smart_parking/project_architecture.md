# Smart Parking Architecture

## Hardware
Arduino + six IR slot sensors + two ultrasonic sensors + servo + motor outputs + buttons + I2C LCD + optional Bluetooth.

## Software
Arduino firmware emits telemetry over USB serial.
Python reads telemetry, maintains live state, retrieves knowledge, sends relevant context to Ollama, and presents a Persian GUI.

## Main data path
Arduino -> COM11 -> Python parser -> live state -> question routing -> knowledge retrieval -> Ollama -> GUI.
