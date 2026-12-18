# Pico Penalty Shootout

Play a penalty shootout with your hand. A Raspberry Pi Pico reads an HC-SR04 ultrasonic sensor, a potentiometer and a push button, and sends them to a Python (pygame) game over USB serial. Choose **Keeper** or **Shooter** mode.





## Game modes
<img width="987" height="742" alt="image" src="https://github.com/user-attachments/assets/ce907d5c-d8d9-4c5d-9a42-51bed5ea3867" />

### Keeper
- Move your **hand** to move the keeper across the goal.
- Press the **button** to dive and reach the corners.
- Press too early and the dive runs out before the ball arrives, so timing matters.
<img width="992" height="747" alt="image" src="https://github.com/user-attachments/assets/1fab0297-98d4-4dbb-ae26-935b32590a60" />

### Shooter
- **Hand distance** aims left to right.
- **Knob** sets the shot height.
- **Hold the button** to charge power, **release** to shoot.
- Too weak and the keeper has time to save it. Too hard and the shot flies over the bar and is less accurate.
- The AI keeper has reaction time and limited reach, and he sometimes reads your aim.

Each match is 5 kicks, with a score screen and best score at the end.

## Features
- Animated characters: run-up, kick, dive, celebrations
- 3D-style ball physics: perspective, gravity arcs, curl, bounces
- Net that ripples, post hits, parried saves
- Animated crowd, camera zoom and slow motion on results
- Sensor filtering (median filter and smoothing) for stable control
- Mouse fallback when the Pico is not connected, for testing

## How it works
```
Hand ─► HC-SR04 ┐
Knob ─► ADC     ├─► Raspberry Pi Pico ──USB serial──► Python (pygame)
Button ─► GPIO  ┘        "distance,pot,button"
```
1. The Pico prints a line like `23.4,512,0` about every 25 ms.
2. The game reads it, removes spikes with a median filter, then smooths the result.
3. The values control the keeper, the aim, or the power, depending on the mode.

## Components
- Raspberry Pi Pico
- HC-SR04 ultrasonic sensor
- potentiometer
- Push button
- 2 × 2.2 kΩ resistors (voltage divider for Echo)
- Breadboard and jumper wires
- USB cable and a computer with Python 3

## Wiring

| Part | Pico pin |
|---|---|
| HC-SR04 VCC | Pin 40 (VBUS, 5V) |
| HC-SR04 GND | GND |
| HC-SR04 Trig | GP3 |
| HC-SR04 Echo | GP2 (through voltage divider) |
| Potentiometer left leg | 3V3 (pin 36) |
| Potentiometer middle leg | GP26 (pin 31) |
| Potentiometer right leg | GND |
| Push button | GP20 (pin 26) and GND |

**Voltage divider:** Echo outputs 5V but the Pico GPIO is 3.3V only, so Echo goes through two resistors in series to GND, and GP2 connects to the middle point.

<img width="605" height="638" alt="image" src="https://github.com/user-attachments/assets/25f4256a-5d93-441c-b30d-506409a1af0b" />


## Setup

### 1. Pico
1. Install Arduino IDE and add this URL in Preferences, Additional Boards Manager URLs:
   `https://github.com/earlephilhower/arduino-pico/releases/download/global/package_rp2040_index.json`
2. Install **Raspberry Pi Pico/RP2040** in Boards Manager.
3. Select **Raspberry Pi Pico**, open `pico_inputs_sender/pico_inputs_sender.ino`, and upload.
4. **Close the Serial Monitor** (only one program can use the port).

### 2. Game
```
pip install -r requirements.txt
```
Set `PORT` at the top of `game/penalty_shootout.py` to your Pico's port (for example `COM9`, or `/dev/ttyACM0` on Linux), then run:
```
python game/penalty_shootout.py
```

## Controls
- Move your hand **6 to 36 cm** above the sensor
- **Button** (or SPACE): start, dive, charge and shoot
- **1 / 2**: choose a mode in the menu
- **M**: back to the menu, **ESC**: quit
- **Mouse mode** (no Pico): mouse X = hand, mouse Y = knob, click = button

## Settings (top of `penalty_shootout.py`)

| Setting | Effect |
|---|---|
| `NEAR, FAR` | Hand range in cm. A smaller range is more sensitive |
| `FILTER_N` | Median filter size, which removes spikes |
| `DIST_EMA` | Distance smoothing. Lower is smoother |
| `ROUNDS` | Kicks per match |

## Troubleshooting
- **Access is denied on the COM port:** close the Arduino Serial Monitor.
- **Game shows MOUSE MODE:** the Pico was not found. Check `PORT` and the upload.
- **Knob works backwards:** swap the potentiometer's outer legs.
- **Keeper or aim jitters:** use a flat palm, keep the area clear, raise `FILTER_N`.

## What I learned
- Reading an ultrasonic sensor, an ADC input and a button on a Pico
- Reducing 5V to 3.3V safely with a voltage divider
- Serial communication between a microcontroller and Python
- Filtering noisy sensor data
- Game loops, character animation, simple 3D projection and ball physics in pygame

## Future improvements
- Sound effects
- Two-player mode
- Difficulty settings
- Wireless version with a Pico W

## Related projects
- [Pico hand-controlled Flappy Bird](https://github.com/<your-username>/pico-hand-controlled-flappy-bird)
- [Pico adjustable distance alert](https://github.com/<your-username>/pico-adjustable-distance-alert)
