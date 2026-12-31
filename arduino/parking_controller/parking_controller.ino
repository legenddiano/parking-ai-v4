#include <Servo.h>
#include <LiquidCrystal_I2C.h>
#include <Wire.h>
#include <SoftwareSerial.h>

// --- تنظیمات سخت‌افزاری ---
Servo servo;
LiquidCrystal_I2C lcd(0x27, 16, 2);
SoftwareSerial BT(11, 10); // RX, TX

// پین‌های سنسورهای IR (6 عدد)
const int irPins[] = {9, 8, 7, 6, 5, 4};
const int numSensors = 6;

// پین‌های دکمه و موتور
const int btnUp = 30;
const int btnDown = 31;
const int motorPin1 = 2;
const int motorPin2 = 3;

// پین‌های التراسونیک
const int trig1 = 26;
const int echo1 = 27;
const int trig2 = 28;
const int echo2 = 29;

// --- متغیرهای مدیریت زمان ---
unsigned long lastUltrasonicTime = 0;
unsigned long lastSensorTime = 0;

const unsigned long ultrasonicInterval = 150;
const unsigned long sensorCheckInterval = 300;

String btState = "";

// =====================================================
// SETUP
// =====================================================

void setup() {
  Serial.begin(9600);
  BT.begin(9600);

  pinMode(btnUp, INPUT);
  pinMode(btnDown, INPUT);

  pinMode(motorPin1, OUTPUT);
  pinMode(motorPin2, OUTPUT);

  for (int i = 0; i < numSensors; i++) {
    pinMode(irPins[i], INPUT);
  }

  pinMode(trig1, OUTPUT);
  pinMode(echo1, INPUT);

  pinMode(trig2, OUTPUT);
  pinMode(echo2, INPUT);

  servo.attach(12);
  servo.write(90);

  lcd.init();
  lcd.backlight();

  lcd.setCursor(0, 0);
  lcd.print("parking by sam");

  Serial.println("--- parking System Started ---");
}

// =====================================================
// LOOP
// =====================================================

void loop() {

  unsigned long currentTime = millis();
  serialEvent();

  handleButtons();

  // ---------------- BLUETOOTH ----------------

  if (BT.available()) {

    btState = BT.readStringUntil('\n');
    btState.trim();

    if (btState != "") {

      Serial.print(">> Bluetooth Command: ");
      Serial.println(btState);

      handleBluetooth(btState);
    }
  }

  // ---------------- ULTRASONIC ----------------

  if (currentTime - lastUltrasonicTime >= ultrasonicInterval) {

    long d1 = getDistance(trig1, echo1);
    long d2 = getDistance(trig2, echo2);

    Serial.print("Dist1: ");
    Serial.print(d1);

    Serial.print("cm | Dist2: ");
    Serial.print(d2);

    Serial.println("cm");


    // =================================================
    // اطلاعات مخصوص AI
    // =================================================

    Serial.print("SENSORS:");

    for (int i = 0; i < numSensors; i++) {

      Serial.print(digitalRead(irPins[i]));

      if (i < numSensors - 1) {
        Serial.print(",");
      }
    }

    Serial.print("|D1:");
    Serial.print(d1);

    Serial.print("|D2:");
    Serial.println(d2);


    // ---------------- AUTO OPEN ----------------

    if ((d1 > 4 && d1 < 8) || (d2 > 4 && d2 < 8)) {

      Serial.println("!!! Obstacle Detected by Ultrasonic !!!");

      autoOpenDoor();
    }

    lastUltrasonicTime = currentTime;
  }


  // ---------------- IR + LCD ----------------

  if (currentTime - lastSensorTime >= sensorCheckInterval) {

    checkIRAndLCD();

    lastSensorTime = currentTime;
  }
}

// =====================================================
// BUTTONS
// =====================================================

void handleButtons() {

  int b1 = digitalRead(btnUp);
  int b2 = digitalRead(btnDown);

  if (b1 == HIGH) {

    analogWrite(motorPin1, 0);
    analogWrite(motorPin2, 100);
  }

  else if (b2 == HIGH) {

    analogWrite(motorPin1, 80);
    analogWrite(motorPin2, 0);
  }
}

// =====================================================
// BLUETOOTH
// =====================================================

void handleBluetooth(String state) {

  if (state == "up") {

    analogWrite(motorPin1, 0);
    analogWrite(motorPin2, 80);
  }

  else if (state == "down") {

    analogWrite(motorPin1, 80);
    analogWrite(motorPin2, 0);
  }

  else if (state == "open") {

    servo.write(0);
  }

  else if (state == "close") {

    servo.write(90);
  }

  else if (state == "stop") {

    analogWrite(motorPin1, 0);
    analogWrite(motorPin2, 0);
  }
}

// =====================================================
// ULTRASONIC
// =====================================================

long getDistance(int trig, int echo) {

  digitalWrite(trig, LOW);
  delayMicroseconds(2);

  digitalWrite(trig, HIGH);
  delayMicroseconds(10);

  digitalWrite(trig, LOW);

  long duration = pulseIn(echo, HIGH, 20000);

  if (duration == 0)
    return 999;

  return duration * 0.034 / 2;
}

// =====================================================
// IR + LCD
// =====================================================

void checkIRAndLCD() {

  lcd.setCursor(0, 1);

  lcd.print("IR:");

  for (int i = 0; i < numSensors; i++) {

    int val = digitalRead(irPins[i]);

    lcd.print(val);
  }
}

// =====================================================
// AUTO OPEN DOOR
// =====================================================

void autoOpenDoor() {

  servo.write(0);

  delay(2000);

  servo.write(90);
}

// USB serial commands from the PC application.
void serialEvent() {
  if (!Serial.available()) return;

  String command = Serial.readStringUntil('\n');
  command.trim();
  command.toLowerCase();
  if (command.length() == 0) return;

  Serial.print("CMD_RECEIVED:");
  Serial.println(command);

  if (command == "up" || command == "down" || command == "open" ||
      command == "close" || command == "stop") {
    handleBluetooth(command);
    Serial.print("ACK:");
    Serial.println(command);
  } else {
    Serial.print("ERR:UNKNOWN_COMMAND:");
    Serial.println(command);
  }
}