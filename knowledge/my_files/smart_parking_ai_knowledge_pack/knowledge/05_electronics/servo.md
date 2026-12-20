# Servo Notes

The project servo is attached to pin 12.

Current commands:
- `servo.write(0)` = open position in the current project;
- `servo.write(90)` = closed/neutral position in the current project.

These angles are project-specific. A real servo may need different mechanical limits. Avoid forcing the mechanism against a hard stop.
