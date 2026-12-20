# I2C LCD

Current LCD:
- address: 0x27
- size: 16x2

Initialization uses `lcd.init()` and `lcd.backlight()`.

If the LCD is blank:
1. check power and ground;
2. check SDA/SCL wiring;
3. verify I2C address;
4. run an I2C scanner if necessary.
