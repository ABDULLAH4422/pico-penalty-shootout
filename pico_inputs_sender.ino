const int trigPin = 3;
const int echoPin = 2;
const int buttonPin = 20;
const int potPin = 26;

float lastDist = -1;

void setup() {
  Serial.begin(115200);
  pinMode(trigPin, OUTPUT);
  pinMode(echoPin, INPUT);
  pinMode(buttonPin, INPUT_PULLUP);
  analogReadResolution(10);
}

void loop() {
  digitalWrite(trigPin, LOW);
  delayMicroseconds(5);
  digitalWrite(trigPin, HIGH);
  delayMicroseconds(10);
  digitalWrite(trigPin, LOW);

  long duration = pulseIn(echoPin, HIGH, 25000);
  if (duration > 0) lastDist = duration * 0.0343 / 2;

  long sum = 0;
  for (int i = 0; i < 4; i++) sum += analogRead(potPin);
  int pot = sum / 4;
  int btn = (digitalRead(buttonPin) == LOW) ? 1 : 0;

  Serial.print(lastDist, 1);
  Serial.print(",");
  Serial.print(pot);
  Serial.print(",");
  Serial.println(btn);
  delay(25);
}
