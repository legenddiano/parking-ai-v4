#include <Servo.h>
#include <LiquidCrystal_I2C.h>
#include <Wire.h>
#include <SoftwareSerial.h>

// --- تنظیمات سخت‌افزاری ---
Servo servo;
LiquidCrystal_I2C lcd(0x27, 16, 2);
SoftwareSerial BT(11, 10); // RX, TX

const int irPins[] = {9, 8, 7, 6, 5, 4};
const int numSensors = 6;
const int btnUp = 30;
const int btnDown = 31;
const int motorPin1 = 2;
const int motorPin2 = 3;
const int trig1 = 26;
const int echo1 = 27;
const int trig2 = 28;
const int echo2 = 29;

unsigned long lastUltrasonicTime = 0;
unsigned long lastSensorTime = 0;
const unsigned long ultrasonicInterval = 150;
const unsigned long sensorCheckInterval = 300;
String btState = "";
String serialState = "";
enum ComponentTestStage { TEST_IDLE, TEST_SERVO_OPEN, TEST_SERVO_CLOSE, TEST_MOTOR_UP, TEST_MOTOR_GAP, TEST_MOTOR_DOWN, TEST_LCD };
ComponentTestStage componentTestStage = TEST_IDLE;
unsigned long componentTestDue = 0;
bool manualLcdMode = false;
long latestDistance1 = 999;
long latestDistance2 = 999;

void serviceComponentTest();
void startComponentTest();
void cancelComponentTest();
void stopMotor();

void setup() {
  Serial.begin(9600);
  BT.begin(9600);
  BT.setTimeout(50);
  Serial.setTimeout(50);

  pinMode(btnUp, INPUT);
  pinMode(btnDown, INPUT);
  pinMode(motorPin1, OUTPUT);
  pinMode(motorPin2, OUTPUT);
  for (int i = 0; i < numSensors; i++) pinMode(irPins[i], INPUT);
  pinMode(trig1, OUTPUT); pinMode(echo1, INPUT);
  pinMode(trig2, OUTPUT); pinMode(echo2, INPUT);

  servo.attach(12);
  servo.write(90);
  lcd.init();
  lcd.backlight();
  lcd.setCursor(0, 0);
  lcd.print("parking by sam");
  Serial.println("PARKING_READY");
  Serial.println("COMMANDS: up,down,open,close,stop,test_all,lcd|line1|line2,lcd_clear,lcd_auto,lcd_status");
}

void loop() {
  unsigned long currentTime = millis();
  handleButtons();

  // USB Serial commands from the AI Parking PC application
  if (Serial.available()) {
    serialState = Serial.readStringUntil('\n');
    serialState.trim();
    if (serialState.length() > 0) {
      Serial.print("CMD_RECEIVED:"); Serial.println(serialState);
      handleCommand(serialState);
    }
  }

  // Bluetooth commands use the same command handler
  if (BT.available()) {
    btState = BT.readStringUntil('\n');
    btState.trim();
    if (btState.length() > 0) {
      Serial.print("BT_COMMAND:"); Serial.println(btState);
      btState.toLowerCase();
      if (btState == "test_all") Serial.println("ERR:TEST_REQUIRES_USB");
      else handleCommand(btState);
    }
  }

  serviceComponentTest();

  if (currentTime - lastUltrasonicTime >= ultrasonicInterval) {
    long d1 = getDistance(trig1, echo1);
    long d2 = getDistance(trig2, echo2);
    latestDistance1 = d1;
    latestDistance2 = d2;
    Serial.print("Dist1: "); Serial.print(d1);
    Serial.print("cm | Dist2: "); Serial.print(d2); Serial.println("cm");

    Serial.print("SENSORS:");
    for (int i = 0; i < numSensors; i++) {
      Serial.print(digitalRead(irPins[i]));
      if (i < numSensors - 1) Serial.print(",");
    }
    Serial.print("|D1:"); Serial.print(d1);
    Serial.print("|D2:"); Serial.println(d2);
    Serial.print("BUTTONS:"); Serial.print(digitalRead(btnUp));
    Serial.print(","); Serial.println(digitalRead(btnDown));

    if (componentTestStage == TEST_IDLE && ((d1 > 4 && d1 < 8) || (d2 > 4 && d2 < 8))) {
      Serial.println("OBSTACLE_DETECTED");
      autoOpenDoor();
    }
    lastUltrasonicTime = currentTime;
  }

  if (currentTime - lastSensorTime >= sensorCheckInterval) {
    if (componentTestStage == TEST_IDLE && !manualLcdMode) checkIRAndLCD();
    lastSensorTime = currentTime;
  }
}

void handleButtons() {
  if (componentTestStage != TEST_IDLE) return;
  int b1 = digitalRead(btnUp);
  int b2 = digitalRead(btnDown);
  if (b1 == HIGH) {
    analogWrite(motorPin1, 0); analogWrite(motorPin2, 100);
  } else if (b2 == HIGH) {
    analogWrite(motorPin1, 80); analogWrite(motorPin2, 0);
  }
}

String fitLcdLine(String text) {
  String result = "";
  for (unsigned int i = 0; i < text.length() && result.length() < 16; i++) {
    char ch = text.charAt(i);
    result += (ch >= 32 && ch <= 126) ? ch : '?';
  }
  return result;
}

void showLcdLines(String line1, String line2) {
  lcd.clear();
  lcd.setCursor(0, 0); lcd.print(fitLcdLine(line1));
  lcd.setCursor(0, 1); lcd.print(fitLcdLine(line2));
}

void showLcdStatus() {
  int freeCount = 0;
  for (int i = 0; i < numSensors; i++) {
    if (digitalRead(irPins[i]) == HIGH) freeCount++;
  }
  String line1 = String("FREE ") + String(freeCount) + "/" + String(numSensors);
  String line2 = String("D1:") + String(latestDistance1) + " D2:" + String(latestDistance2);
  showLcdLines(line1, line2);
}

void handleCommand(String state) {
  state.trim();
  String command = state;
  command.toLowerCase();

  if (command.startsWith("lcd|")) {
    int separator = state.indexOf('|', 4);
    if (separator < 0) {
      Serial.println("ERR:LCD_FORMAT");
      return;
    }
    String line1 = state.substring(4, separator);
    String line2 = state.substring(separator + 1);
    manualLcdMode = true;
    showLcdLines(line1, line2);
    Serial.println("ACK:lcd");
  } else if (command == "lcd_clear") {
    manualLcdMode = true;
    lcd.clear();
    Serial.println("ACK:lcd_clear");
  } else if (command == "lcd_auto") {
    manualLcdMode = false;
    lcd.clear();
    lcd.setCursor(0, 0); lcd.print("parking by sam");
    checkIRAndLCD();
    Serial.println("ACK:lcd_auto");
  } else if (command == "lcd_status") {
    manualLcdMode = true;
    showLcdStatus();
    Serial.println("ACK:lcd_status");
  } else if (command == "up") {
    analogWrite(motorPin1, 0); analogWrite(motorPin2, 80);
    Serial.println("ACK:up");
  } else if (command == "down") {
    analogWrite(motorPin1, 80); analogWrite(motorPin2, 0);
    Serial.println("ACK:down");
  } else if (command == "open") {
    servo.write(0); Serial.println("ACK:open");
  } else if (command == "close") {
    servo.write(90); Serial.println("ACK:close");
  } else if (command == "test_all") {
    startComponentTest();
  } else if (command == "stop") {
    if (componentTestStage != TEST_IDLE) cancelComponentTest();
    else { stopMotor(); Serial.println("ACK:stop"); }
  } else {
    Serial.print("ERR:UNKNOWN_COMMAND:"); Serial.println(command);
  }
}

void stopMotor() {
  analogWrite(motorPin1, 0);
  analogWrite(motorPin2, 0);
}

void startComponentTest() {
  if (componentTestStage != TEST_IDLE) {
    Serial.println("ERR:TEST_BUSY");
    return;
  }
  stopMotor();
  manualLcdMode = false;
  lcd.clear();
  lcd.setCursor(0, 0); lcd.print("PARKING TEST");
  lcd.setCursor(0, 1); lcd.print("GATE SERVO");
  servo.write(0);
  componentTestStage = TEST_SERVO_OPEN;
  componentTestDue = millis() + 450;
  Serial.println("TEST_STARTED:ALL");
  Serial.println("TEST_STAGE:SERVO");
}

void serviceComponentTest() {
  if (componentTestStage == TEST_IDLE || (long)(millis() - componentTestDue) < 0) return;
  unsigned long now = millis();
  switch (componentTestStage) {
    case TEST_SERVO_OPEN:
      servo.write(90);
      componentTestStage = TEST_SERVO_CLOSE;
      componentTestDue = now + 450;
      break;
    case TEST_SERVO_CLOSE:
      lcd.clear(); lcd.setCursor(0, 0); lcd.print("PARKING TEST");
      lcd.setCursor(0, 1); lcd.print("MOTOR UP/DOWN");
      analogWrite(motorPin1, 0); analogWrite(motorPin2, 80);
      componentTestStage = TEST_MOTOR_UP;
      componentTestDue = now + 350;
      Serial.println("TEST_STAGE:MOTOR");
      break;
    case TEST_MOTOR_UP:
      stopMotor();
      componentTestStage = TEST_MOTOR_GAP;
      componentTestDue = now + 150;
      break;
    case TEST_MOTOR_GAP:
      analogWrite(motorPin1, 80); analogWrite(motorPin2, 0);
      componentTestStage = TEST_MOTOR_DOWN;
      componentTestDue = now + 350;
      break;
    case TEST_MOTOR_DOWN:
      stopMotor();
      lcd.clear(); lcd.setCursor(0, 0); lcd.print("PARKING TEST");
      lcd.setCursor(0, 1); lcd.print("LCD I2C CHECK");
      componentTestStage = TEST_LCD;
      componentTestDue = now + 800;
      Serial.println("TEST_STAGE:LCD");
      break;
    case TEST_LCD:
      lcd.clear(); lcd.setCursor(0, 0); lcd.print("parking by sam");
      manualLcdMode = false;
      checkIRAndLCD();
      componentTestStage = TEST_IDLE;
      Serial.println("ACK:TEST_ALL_DONE");
      break;
    default:
      cancelComponentTest();
      break;
  }
}

void cancelComponentTest() {
  componentTestStage = TEST_IDLE;
  manualLcdMode = false;
  stopMotor();
  servo.write(90);
  lcd.clear(); lcd.setCursor(0, 0); lcd.print("parking by sam");
  checkIRAndLCD();
  Serial.println("ACK:TEST_CANCELLED");
}

long getDistance(int trig, int echo) {
  digitalWrite(trig, LOW); delayMicroseconds(2);
  digitalWrite(trig, HIGH); delayMicroseconds(10);
  digitalWrite(trig, LOW);
  long duration = pulseIn(echo, HIGH, 20000);
  if (duration == 0) return 999;
  return duration * 0.034 / 2;
}

void checkIRAndLCD() {
  lcd.setCursor(0, 1); lcd.print("                ");
  lcd.setCursor(0, 1); lcd.print("IR:");
  for (int i = 0; i < numSensors; i++) lcd.print(digitalRead(irPins[i]));
}

void autoOpenDoor() {
  servo.write(0);
  delay(2000);
  servo.write(90);
}
