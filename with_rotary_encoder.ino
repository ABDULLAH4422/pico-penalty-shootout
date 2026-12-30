const int trigPin = 3;
const int echoPin = 2;

const int buttonPin = 20;

// Rotary encoder
const int clkPin = 6;
const int dtPin  = 7;
const int swPin  = 8;

// ---- Tuning ----
const int  STEP_SLOW  = 3;     // height change per transition when turning slowly (fine control)
const int  DIRECTION  = 1;     // change to -1 if it turns the wrong way
const unsigned long FAST_US   = 4000;   // faster than this = fastest speed
const unsigned long MEDIUM_US = 12000;  // faster than this = medium speed
// ----------------

float lastDist = -1;

volatile int ballHeight = 512;
volatile uint8_t lastState = 0;
volatile unsigned long lastTransition = 0;

// Quadrature decoding table: index = (previous state << 2) | new state
// Invalid jumps (bounce) give 0 and are ignored
const int8_t QDEC[16] = {
   0, -1,  1,  0,
   1,  0,  0, -1,
  -1,  0,  0,  1,
   0,  1, -1,  0
};

void readEncoder() {
  uint8_t state = (digitalRead(clkPin) << 1) | digitalRead(dtPin);
  int8_t move = QDEC[(lastState << 2) | state];
  lastState = state;

  if (move == 0) return;

  // Acceleration based on time since the last valid step
  unsigned long now = micros();
  unsigned long gap = now - lastTransition;
  lastTransition = now;

  int mult = 1;
  if (gap < FAST_US) mult = 5;
  else if (gap < MEDIUM_US) mult = 2;

  ballHeight += move * DIRECTION * STEP_SLOW * mult;

  if (ballHeight > 1023) ballHeight = 1023;
  if (ballHeight < 0) ballHeight = 0;
}

void setup() {
  Serial.begin(115200);

  pinMode(trigPin, OUTPUT);
  pinMode(echoPin, INPUT);

  pinMode(buttonPin, INPUT_PULLUP);

  pinMode(clkPin, INPUT_PULLUP);
  pinMode(dtPin, INPUT_PULLUP);
  pinMode(swPin, INPUT_PULLUP);

  lastState = (digitalRead(clkPin) << 1) | digitalRead(dtPin);

  attachInterrupt(digitalPinToInterrupt(clkPin), readEncoder, CHANGE);
  attachInterrupt(digitalPinToInterrupt(dtPin),  readEncoder, CHANGE);
}

void loop() {
  // Ultrasonic sensor
  digitalWrite(trigPin, LOW);
  delayMicroseconds(5);
  digitalWrite(trigPin, HIGH);
  delayMicroseconds(10);
  digitalWrite(trigPin, LOW);

  long duration = pulseIn(echoPin, HIGH, 25000);
  if (duration > 0) {
    lastDist = duration * 0.0343 / 2;
  }

  int height;
  noInterrupts();
  height = ballHeight;
  interrupts();

  bool originalPressed = (digitalRead(buttonPin) == LOW);
  bool encoderPressed  = (digitalRead(swPin) == LOW);
  int btn = (originalPressed || encoderPressed) ? 1 : 0;

  Serial.print(lastDist, 1);
  Serial.print(",");
  Serial.print(height);
  Serial.print(",");
  Serial.println(btn);

  delay(2);
}
