// ===== Hand controller: full component test =====
// Open Serial Monitor at 115200 baud.

// ---- Pins (change to match your wiring) ----
const int trigPin   = 3;
const int echoPin   = 2;
const int ledPin    = 15;
const int buttonPin = 20;
const int potPin    = 26;   // GP26 = ADC0. Change to 27 or 28 if your pot SIG goes there
const int clkPin    = 6;
const int dtPin     = 7;
const int swPin     = 8;
// --------------------------------------------

volatile long encCount = 0;           // raw quadrature transitions
volatile uint8_t lastState = 0;

const int8_t QDEC[16] = {
   0, -1,  1,  0,
   1,  0,  0, -1,
  -1,  0,  0,  1,
   0,  1, -1,  0
};

void readEncoder() {
  uint8_t state = (digitalRead(clkPin) << 1) | digitalRead(dtPin);
  encCount += QDEC[(lastState << 2) | state];
  lastState = state;
}

float readDistance() {
  digitalWrite(trigPin, LOW);
  delayMicroseconds(5);
  digitalWrite(trigPin, HIGH);
  delayMicroseconds(10);
  digitalWrite(trigPin, LOW);
  long duration = pulseIn(echoPin, HIGH, 25000);
  if (duration == 0) return -1;       // no echo
  return duration * 0.0343 / 2;
}

bool lastBtn = false, lastSw = false;
long lastEncShown = 0;
unsigned long lastStatus = 0;
bool ledManual = false;

void setup() {
  Serial.begin(115200);
  while (!Serial && millis() < 3000) {}

  pinMode(trigPin, OUTPUT);
  pinMode(echoPin, INPUT);
  pinMode(ledPin, OUTPUT);
  pinMode(buttonPin, INPUT_PULLUP);
  pinMode(clkPin, INPUT_PULLUP);
  pinMode(dtPin, INPUT_PULLUP);
  pinMode(swPin, INPUT_PULLUP);

  lastState = (digitalRead(clkPin) << 1) | digitalRead(dtPin);
  attachInterrupt(digitalPinToInterrupt(clkPin), readEncoder, CHANGE);
  attachInterrupt(digitalPinToInterrupt(dtPin),  readEncoder, CHANGE);

  Serial.println("=== COMPONENT TEST ===");
  Serial.println("LED blink test: watch the LED...");
  for (int i = 0; i < 3; i++) {
    digitalWrite(ledPin, HIGH); delay(200);
    digitalWrite(ledPin, LOW);  delay(200);
  }
  Serial.println("Try: wave a hand, turn the pot, turn the encoder, press both buttons.");
  Serial.println("Send 'l' to toggle the LED manually, 'r' to reset the encoder count.");
  Serial.println("LED also lights when a hand is closer than 10 cm.");
  Serial.println();
}

void loop() {
  // Serial commands
  while (Serial.available()) {
    char c = Serial.read();
    if (c == 'l') { ledManual = !ledManual; Serial.println(ledManual ? ">> LED manual ON" : ">> LED manual OFF"); }
    if (c == 'r') { noInterrupts(); encCount = 0; interrupts(); lastEncShown = 0; Serial.println(">> Encoder reset"); }
  }

  float dist = readDistance();
  int pot = analogRead(potPin);
  bool btn = (digitalRead(buttonPin) == LOW);
  bool sw  = (digitalRead(swPin) == LOW);

  long enc;
  noInterrupts(); enc = encCount; interrupts();

  // LED: manual toggle OR hand close
  bool handClose = (dist > 0 && dist < 10);
  digitalWrite(ledPin, (ledManual || handClose) ? HIGH : LOW);

  // Instant events
  if (btn != lastBtn) { Serial.println(btn ? ">> BUTTON (GP20) pressed" : ">> BUTTON (GP20) released"); lastBtn = btn; }
  if (sw != lastSw)   { Serial.println(sw  ? ">> ENCODER SW pressed"    : ">> ENCODER SW released");    lastSw = sw; }
  if (enc != lastEncShown) {
    Serial.print(">> ENCODER ");
    Serial.println(enc > lastEncShown ? "direction A (+)" : "direction B (-)");
    lastEncShown = enc;
  }

  // Status line every 200 ms
  if (millis() - lastStatus >= 200) {
    lastStatus = millis();
    Serial.print("Dist: ");
    if (dist < 0) Serial.print("no echo");
    else { Serial.print(dist, 1); Serial.print(" cm"); }
    Serial.print(" | Pot: "); Serial.print(pot);
    Serial.print(" | Enc: "); Serial.print(enc);
    Serial.print(" (clicks ~"); Serial.print(enc / 4); Serial.print(")");
    Serial.print(" | Btn: "); Serial.print(btn ? "ON " : "off");
    Serial.print(" | EncSW: "); Serial.print(sw ? "ON " : "off");
    Serial.print(" | LED: "); Serial.println(digitalRead(ledPin) ? "ON" : "off");
  }

  delay(5);
}
