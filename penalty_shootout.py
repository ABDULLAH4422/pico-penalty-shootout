# Hand-controlled Penalty Shootout v2 (Raspberry Pi Pico + HC-SR04 + pot + button)
# pip install pygame pyserial
#
# KEEPER mode : hand distance moves the keeper, button = DIVE
# SHOOTER mode: hand distance = aim left/right, pot = shot height,
#               hold button to charge power, release to shoot
import math
import random
import sys
from collections import deque

import pygame
import serial

# ---------------- Settings ----------------
PORT = "COM9"            # your Pico port
BAUD = 115200
NEAR, FAR = 6, 36        # hand range in cm (smaller range = more sensitive)
FILTER_N = 5             # median filter size (removes spikes)
DIST_EMA = 0.4           # distance smoothing (lower = smoother)
POT_EMA = 0.3            # pot smoothing
ROUNDS = 5               # kicks per match

W, H = 800, 600
FPS = 60
GOAL_L, GOAL_R = 220, 580
GOAL_T, GOAL_B = 150, 290
GOAL_W = GOAL_R - GOAL_L
BL, BR, BT, BB = GOAL_L + 24, GOAL_R - 24, GOAL_T + 18, GOAL_B - 8   # back of the net
BALL0 = (400, 500)
# --- simple 3D ball physics (camera behind the penalty spot) ---
D0, D1 = 4.0, 16.0                         # distance camera->ball and camera->goal (m)
G_SPOT = BALL0[1] + 20                     # screen y of the ground under the ball
KG = (G_SPOT - 290) / (1 / D0 - 1 / D1)    # ground perspective
YH = 290 - KG / D1                         # horizon line
KX, KY = 787.0, 918.0                      # metres -> pixels (lateral / vertical)
G_FRAME = 0.45 * 9.81 / 3600               # gravity (m per frame^2), slightly reduced for gameplay


def ball_r(D):
    return 20.0 * (D0 / max(D, 1.5)) ** 0.6


def project(X, Y, D):
    """World (X lateral m, Y height of ball bottom m, D depth m) -> screen x, y, radius, ground y."""
    D = max(D, 1.5)
    r = ball_r(D)
    gy = YH + KG / D
    return 400 + X * KX / D, gy - Y * KY / D - r, r, gy


STRIKER_GROUND = BALL0[1] + 14
KEEPER_GROUND = GOAL_B + 2
ZONE_X = [GOAL_L + 75, 400, GOAL_R - 75]       # where the keeper ends up after a dive
DIVE_FR = 40             # how long a dive lasts (frames)
STRIKE = 9               # frame of the kick animation where the ball leaves

# ---------------- Setup ----------------
pygame.init()
pygame.display.set_caption("Hand Penalty Shootout")
screen = pygame.display.set_mode((W, H))
canvas = pygame.Surface((W, H))
clock = pygame.time.Clock()

font_huge = pygame.font.SysFont("arial", 84, bold=True)
font_big = pygame.font.SysFont("arial", 52, bold=True)
font_mid = pygame.font.SysFont("arial", 30, bold=True)
font_small = pygame.font.SysFont("arial", 18, bold=True)
font_num = pygame.font.SysFont("arial", 22, bold=True)

ser = None
try:
    ser = serial.Serial(PORT, BAUD, timeout=0)
    print("Connected to", PORT)
except Exception as e:
    print("Could not open", PORT, "->", e)
    print("MOUSE mode: move the mouse (x = hand, y = knob), click or SPACE = button.")

buf = ""
dist = (NEAR + FAR) / 2
pot = 0.5
raw_btn = False
window = deque(maxlen=FILTER_N)


def read_inputs():
    """Reads 'distance,pot,button' lines from the Pico (or the mouse as fallback)."""
    global buf, dist, pot, raw_btn
    if ser is not None:
        try:
            buf += ser.read(ser.in_waiting or 1).decode(errors="ignore")
        except Exception:
            return
        lines = buf.split("\n")
        buf = lines[-1]
        for ln in lines[:-1]:
            parts = ln.strip().split(",")
            if len(parts) != 3:
                continue
            try:
                d, p, b = float(parts[0]), int(parts[1]), int(parts[2])
            except ValueError:
                continue
            if 2 <= d <= 150:                       # ignore impossible distances
                window.append(d)
                med = sorted(window)[len(window) // 2]   # median removes spikes
                dist += (med - dist) * DIST_EMA
            pot += (min(max(p, 0), 1023) / 1023 - pot) * POT_EMA
            raw_btn = (b == 1)
    else:
        mx, my = pygame.mouse.get_pos()
        dist = NEAR + min(max(mx / W, 0), 1) * (FAR - NEAR)
        pot = 1 - min(max(my / H, 0), 1)


def hand_t():
    return min(max((dist - NEAR) / (FAR - NEAR), 0), 1)


def button_down():
    keys = pygame.key.get_pressed()
    return bool(raw_btn or keys[pygame.K_SPACE] or pygame.mouse.get_pressed()[0])


# ---------------- Small math helpers ----------------
def lerpf(a, b, t):
    return a + (b - a) * t


def lerp2(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def lerpc(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def smooth(e):
    e = max(0.0, min(1.0, e))
    return e * e * (3 - 2 * e)


def ease_out_back(t):
    t = max(0.0, min(1.0, t))
    c1 = 1.70158
    return 1 + (c1 + 1) * (t - 1) ** 3 + c1 * (t - 1) ** 2


def keyframe(kfs, t):
    """kfs = [(time, (x, y)), ...] -> smooth interpolation."""
    if t <= kfs[0][0]:
        return kfs[0][1]
    for i in range(len(kfs) - 1):
        t0, p0 = kfs[i]
        t1, p1 = kfs[i + 1]
        if t <= t1:
            return lerp2(p0, p1, smooth((t - t0) / (t1 - t0)))
    return kfs[-1][1]


# ---------------- Pre-rendered art ----------------
def make_crowd():
    s = pygame.Surface((W, 190))
    s.fill((30, 30, 45))
    rnd = random.Random(7)
    palette = [(200, 60, 60), (230, 200, 60), (70, 120, 220), (240, 240, 240),
               (90, 90, 110), (60, 180, 90)]
    for row in range(14):
        y = 8 + row * 13
        shade = 0.5 + 0.035 * row
        for x in range(-10, W + 10, 11):
            col = tuple(int(c * shade) for c in rnd.choice(palette))
            ox = x + (row % 2) * 5
            pygame.draw.rect(s, tuple(int(c * 0.7) for c in col), (ox - 4, y + 4, 9, 8))
            pygame.draw.circle(s, col, (ox, y), 5)
    return s


def make_background():
    s = pygame.Surface((W, H))
    s.fill((30, 30, 45))
    # advertising boards with a little depth
    pygame.draw.rect(s, (15, 22, 55), (0, 190, W, 35))
    cols = [(255, 255, 255), (255, 200, 0), (220, 40, 40), (40, 150, 230)]
    for i in range(0, W, 100):
        pygame.draw.rect(s, cols[(i // 100) % 4], (i + 6, 196, 88, 22), border_radius=4)
        pygame.draw.rect(s, tuple(int(c * 0.7) for c in cols[(i // 100) % 4]), (i + 6, 214, 88, 4))
    pygame.draw.line(s, (90, 110, 160), (0, 190), (W, 190), 2)
    # mown grass stripes in perspective
    y, h, i = 225.0, 10.0, 0
    while y < H:
        col = (44, 136, 58) if i % 2 == 0 else (58, 162, 72)
        pygame.draw.rect(s, col, (0, int(y), W, int(h) + 1))
        y += h
        h *= 1.14
        i += 1
    # grass texture
    rnd = random.Random(3)
    for _ in range(5000):
        x, yy = rnd.randint(0, W - 1), rnd.randint(226, H - 1)
        c = s.get_at((x, yy))
        k = rnd.choice((-10, -6, 7, 11))
        n = (max(0, min(255, c[0] + k)), max(0, min(255, c[1] + k * 2)), max(0, min(255, c[2] + k)))
        w = 1 + (yy - 225) // 120
        pygame.draw.rect(s, n, (x, yy, w, 1 + w // 2))
    white = (238, 242, 238)
    pygame.draw.line(s, white, (0, GOAL_B), (W, GOAL_B), 4)
    pygame.draw.lines(s, white, False, [(300, GOAL_B), (278, 335), (522, 335), (500, GOAL_B)], 3)
    pygame.draw.ellipse(s, white, (BALL0[0] - 14, BALL0[1] + 12, 28, 12))
    return s


def make_vignette():
    sw, sh = 100, 75
    s = pygame.Surface((sw, sh), pygame.SRCALPHA)
    for y in range(sh):
        for x in range(sw):
            dx, dy = (x / sw - 0.5) * 2, (y / sh - 0.5) * 2
            d = math.hypot(dx * 0.9, dy)
            a = int(max(0.0, min(1.0, (d - 0.55) / 0.9)) ** 1.5 * 175)
            s.set_at((x, y), (0, 0, 0, a))
    return pygame.transform.smoothscale(s, (W, H))


def make_glow(sz, col):
    s = pygame.Surface((sz, sz))
    c = sz / 2
    for y in range(sz):
        for x in range(sz):
            k = max(0.0, 1 - math.hypot(x - c, y - c) / c) ** 2
            s.set_at((x, y), (int(col[0] * k), int(col[1] * k), int(col[2] * k)))
    return pygame.transform.smoothscale(s, (sz * 4, sz * 4))


def make_lights():
    s = pygame.Surface((W, H), pygame.SRCALPHA)
    pygame.draw.polygon(s, (255, 255, 240, 12), [(10, 0), (110, 0), (470, 300), (300, 300)])
    pygame.draw.polygon(s, (255, 255, 240, 12), [(W - 10, 0), (W - 110, 0), (W - 470, 300), (W - 300, 300)])
    return s


def make_goal_dark():
    s = pygame.Surface((W, H), pygame.SRCALPHA)
    pygame.draw.rect(s, (0, 0, 0, 45), (GOAL_L, GOAL_T, GOAL_W, GOAL_B - GOAL_T))
    pygame.draw.polygon(s, (0, 0, 0, 55), [(GOAL_L, GOAL_T), (BL, BT), (BL, BB), (GOAL_L, GOAL_B)])
    pygame.draw.polygon(s, (0, 0, 0, 55), [(GOAL_R, GOAL_T), (BR, BT), (BR, BB), (GOAL_R, GOAL_B)])
    pygame.draw.polygon(s, (0, 0, 0, 70), [(GOAL_L, GOAL_T), (GOAL_R, GOAL_T), (BR, BT), (BL, BT)])
    pygame.draw.rect(s, (0, 0, 0, 80), (BL, BT, BR - BL, BB - BT))
    return s


def draw_net(s, disp):
    col = (255, 255, 255, 95)
    ys = list(range(BT, BB, 12)) + [BB]
    xs = list(range(BL, BR, 12)) + [BR]
    for x in xs:
        pygame.draw.lines(s, col, False, [disp(x, y) for y in ys])
    for y in ys:
        pygame.draw.lines(s, col, False, [disp(x, y) for x in xs])
    for k in range(9):
        yf = GOAL_T + k * (GOAL_B - GOAL_T) / 8
        yb = BT + k * (BB - BT) / 8
        pygame.draw.line(s, col, (GOAL_L, yf), disp(BL, yb))
        pygame.draw.line(s, col, (GOAL_R, yf), disp(BR, yb))
    for k in range(11):
        xf = GOAL_L + k * GOAL_W / 10
        xb = BL + k * (BR - BL) / 10
        pygame.draw.line(s, col, (xf, GOAL_T), disp(xb, BT))
    frame = (255, 255, 255, 170)
    pts = [disp(BL, BT), disp(BR, BT), disp(BR, BB), disp(BL, BB), disp(BL, BT)]
    pygame.draw.lines(s, frame, False, pts, 2)


def make_disp(ix, iy, amp):
    def disp(x, y):
        dx, dy = x - ix, y - iy
        d2 = dx * dx + dy * dy
        w = math.exp(-d2 / (2 * 65 * 65))
        d = math.sqrt(d2) + 1e-3
        return (x + dx / d * amp * w, y + dy / d * amp * w)
    return disp


def make_goal_front():
    s = pygame.Surface((W, H), pygame.SRCALPHA)
    post, shade = (248, 248, 248), (200, 205, 210)
    for gx in (GOAL_L, GOAL_R):                       # frame going back into the goal
        pygame.draw.line(s, shade, (gx, GOAL_T), (BL if gx == GOAL_L else BR, BT), 4)
        pygame.draw.line(s, shade, (gx, GOAL_B), (BL if gx == GOAL_L else BR, BB), 3)
    pygame.draw.rect(s, (0, 0, 0, 60), (GOAL_L - 2, GOAL_T - 2, 12, GOAL_B - GOAL_T + 4))
    for gx in (GOAL_L, GOAL_R):
        pygame.draw.rect(s, post, (gx - 5, GOAL_T - 5, 10, GOAL_B - GOAL_T + 5), border_radius=4)
        pygame.draw.rect(s, shade, (gx + 1, GOAL_T - 5, 4, GOAL_B - GOAL_T + 5), border_radius=2)
    pygame.draw.rect(s, post, (GOAL_L - 5, GOAL_T - 5, GOAL_W + 10, 10), border_radius=4)
    pygame.draw.rect(s, shade, (GOAL_L - 5, GOAL_T + 1, GOAL_W + 10, 4), border_radius=2)
    return s


CROWD = make_crowd()
STRIPS = []
for _i in range(7):
    _h = min(27, 190 - _i * 27)
    STRIPS.append((_i * 27, CROWD.subsurface((0, _i * 27, W, _h)).copy()))
BG = make_background()
VIGNETTE = make_vignette()
GLOW = make_glow(48, (120, 115, 85))
LIGHTS = make_lights()
GOAL_DARK = make_goal_dark()
GOAL_FRONT = make_goal_front()
NET_STATIC = pygame.Surface((W, H), pygame.SRCALPHA)
draw_net(NET_STATIC, lambda x, y: (x, y))


# ---------------- Drawing helpers ----------------
def text_surf(text, font, color, outline=(20, 20, 20), off=2):
    base = font.render(text, True, outline)
    img = font.render(text, True, color)
    w, h = img.get_size()
    s = pygame.Surface((w + 2 * off, h + 2 * off), pygame.SRCALPHA)
    for dx in (-off, 0, off):
        for dy in (-off, 0, off):
            if dx or dy:
                s.blit(base, (off + dx, off + dy))
    s.blit(img, (off, off))
    return s


def draw_text(surf, text, font, color, center, off=2):
    s = text_surf(text, font, color, off=off)
    surf.blit(s, s.get_rect(center=(int(center[0]), int(center[1]))))


def star_points(cx, cy, R, r):
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rad = R if i % 2 == 0 else r
        pts.append((cx + math.cos(a) * rad, cy + math.sin(a) * rad))
    return pts


# ----- character rig (2-bone IK limbs, drawn procedurally every frame) -----
FIG_S = 200
KEEPER_KIT = dict(jersey=(255, 140, 0), shorts=(35, 35, 48), socks=(255, 140, 0),
                  skin=(238, 196, 156), hair=(60, 40, 25), glove=(250, 250, 250),
                  boots=(25, 25, 25), face=True, number=None)
STRIKER_KIT = dict(jersey=(45, 95, 225), shorts=(245, 245, 245), socks=(45, 95, 225),
                   skin=(238, 196, 156), hair=(40, 28, 20), glove=None,
                   boots=(25, 25, 25), face=False, number="10")
NUMBER_IMG = font_num.render("10", True, (255, 255, 255))


def ik(ax, ay, tx, ty, l1, l2, bend):
    dx, dy = tx - ax, ty - ay
    dist_ = math.hypot(dx, dy) or 0.001
    d = min(dist_, l1 + l2 - 0.5)
    a = math.atan2(dy, dx)
    c = (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d)
    ang = a + bend * math.acos(max(-1.0, min(1.0, c)))
    return ((ax + l1 * math.cos(ang), ay + l1 * math.sin(ang)),
            (ax + math.cos(a) * d, ay + math.sin(a) * d))


def draw_figure(surf, cx, ground_y, scale, pose, kit):
    S = FIG_S
    hx = hy = S // 2
    s = pygame.Surface((S, S), pygame.SRCALPHA)
    out = (20, 20, 28)
    lean = pose.get("lean", 0)
    lift = pose.get("lift", 0)

    def limb(a, k, e, w, c1, c2):
        for p, q in ((a, k), (k, e)):
            pygame.draw.line(s, out, p, q, w + 4)
            pygame.draw.circle(s, out, (int(q[0]), int(q[1])), (w + 4) // 2)
        for p, q, c in ((a, k, c1), (k, e, c2)):
            pygame.draw.line(s, c, p, q, w)
            pygame.draw.circle(s, c, (int(q[0]), int(q[1])), w // 2)

    # legs
    for side, (fx, fy) in zip((-1, 1), pose["feet"]):
        ax, ay = hx + side * 9, hy
        k, e = ik(ax, ay, hx + fx, hy + fy, 28, 28, 1 if side < 0 else -1)
        limb((ax, ay), k, e, 11, kit["skin"], kit["socks"])
        pygame.draw.ellipse(s, kit["boots"], (int(e[0] - 8), int(e[1] - 4), 17, 9))
        pygame.draw.ellipse(s, out, (int(e[0] - 8), int(e[1] - 4), 17, 9), 1)
    # shorts
    shorts = [(hx - 15, hy - 8), (hx + 15, hy - 8), (hx + 17, hy + 14), (hx + 1, hy + 10),
              (hx - 1, hy + 10), (hx - 17, hy + 14)]
    pygame.draw.polygon(s, kit["shorts"], shorts)
    pygame.draw.polygon(s, out, shorts, 2)
    # torso
    ny = hy - 46
    torso = [(hx - 21 + lean, ny + 4), (hx + 21 + lean, ny + 4), (hx + 13, hy - 4), (hx - 13, hy - 4)]
    pygame.draw.polygon(s, kit["jersey"], torso)
    pygame.draw.polygon(s, tuple(int(c * 0.78) for c in kit["jersey"]),
                        [(hx + 4 + lean * 0.5, ny + 4), (hx + 21 + lean, ny + 4), (hx + 13, hy - 4), (hx + 3, hy - 4)])
    pygame.draw.polygon(s, out, torso, 2)
    if kit["number"]:
        s.blit(NUMBER_IMG, (int(hx - NUMBER_IMG.get_width() / 2 + lean * 0.5), int(hy - 36)))
    # arms
    for side, (ox, oy) in zip((-1, 1), pose["hands"]):
        ax, ay = hx + side * 21 + lean, hy - 38
        k, e = ik(ax, ay, hx + ox, hy + oy, 24, 22, -1 if side < 0 else 1)
        limb((ax, ay), k, e, 9, kit["jersey"], kit["jersey"] if kit["glove"] else kit["skin"])
        if kit["glove"]:
            pygame.draw.circle(s, out, (int(e[0]), int(e[1])), 9)
            pygame.draw.circle(s, kit["glove"], (int(e[0]), int(e[1])), 7)
        else:
            pygame.draw.circle(s, kit["skin"], (int(e[0]), int(e[1])), 5)
    # head
    cxh, cyh = int(hx + lean * 1.2), int(hy - 59)
    pygame.draw.rect(s, kit["skin"], (cxh - 4, cyh + 8, 8, 10))
    pygame.draw.circle(s, out, (cxh, cyh), 16)
    if kit["face"]:
        pygame.draw.circle(s, kit["skin"], (cxh, cyh), 14)
        pygame.draw.ellipse(s, kit["hair"], (cxh - 14, cyh - 15, 28, 14))
        for ex in (-5, 5):
            pygame.draw.circle(s, (255, 255, 255), (cxh + ex, cyh), 3)
            pygame.draw.circle(s, (20, 20, 20), (cxh + ex, cyh + 1), 2)
        mood = pose.get("mood", 0)
        if mood > 0:
            pygame.draw.ellipse(s, (120, 30, 30), (cxh - 5, cyh + 4, 10, 6))
        elif mood < 0:
            pygame.draw.lines(s, (60, 30, 30), False,
                              [(cxh - 4, cyh + 9), (cxh, cyh + 6), (cxh + 4, cyh + 9)], 2)
        else:
            pygame.draw.line(s, (90, 40, 40), (cxh - 3, cyh + 7), (cxh + 3, cyh + 7), 2)
    else:
        pygame.draw.circle(s, kit["hair"], (cxh, cyh), 14)
        pygame.draw.ellipse(s, kit["skin"], (cxh - 6, cyh + 7, 12, 6))
        for ex in (-14, 14):
            pygame.draw.circle(s, kit["skin"], (cxh + ex, cyh + 1), 3)

    # ground shadow, then the rotated figure
    sh_w = int(70 * scale * max(0.5, 1 - lift / 90))
    sh = pygame.Surface((sh_w, max(6, sh_w // 4)), pygame.SRCALPHA)
    pygame.draw.ellipse(sh, (0, 0, 0, 70), sh.get_rect())
    surf.blit(sh, sh.get_rect(center=(int(cx), int(ground_y))))
    img = pygame.transform.rotozoom(s, pose.get("rot", 0), scale)
    hip_y = ground_y - (pose["hip_h"] + lift) * scale
    surf.blit(img, img.get_rect(center=(int(cx), int(hip_y))))


def draw_ball(surf, x, y, r, spin):
    x, y, r = int(x), int(y), max(3, int(r))
    pygame.draw.circle(surf, (250, 250, 250), (x, y), r)
    for k in range(5):
        a = spin + k * 2 * math.pi / 5
        pygame.draw.circle(surf, (35, 35, 40),
                           (int(x + math.cos(a) * r * 0.62), int(y + math.sin(a) * r * 0.62)),
                           max(2, int(r * 0.21)))
    pygame.draw.circle(surf, (35, 35, 40), (x, y), max(2, int(r * 0.26)))
    pygame.draw.circle(surf, (70, 70, 80), (x, y), r, max(1, r // 9))
    pygame.draw.circle(surf, (255, 255, 255), (x - r // 3, y - r // 3), max(1, r // 5))


def draw_hand_meter(surf, t):
    x, y0, h = W - 34, 250, 200
    pygame.draw.rect(surf, (15, 15, 22), (x - 3, y0 - 3, 20, h + 6), border_radius=9)
    for i in range(h):
        pygame.draw.line(surf, lerpc((70, 205, 100), (230, 80, 70), i / h), (x, y0 + i), (x + 13, y0 + i))
    for k in range(0, h + 1, 40):
        pygame.draw.line(surf, (255, 255, 255), (x - 6, y0 + k), (x, y0 + k), 2)
    ky = y0 + h - int(t * h)
    pygame.draw.circle(surf, (255, 255, 255), (x + 6, ky), 11)
    pygame.draw.circle(surf, (255, 90, 60), (x + 6, ky), 8)
    label = "mouse" if ser is None else f"{dist:4.1f}cm"
    img = font_small.render(label, True, (255, 255, 255))
    surf.blit(img, (W - img.get_width() - 8, y0 + h + 10))


def draw_power(surf, p, tick):
    x0, y0, w, h = 250, 546, 300, 22
    pygame.draw.rect(surf, (20, 20, 28), (x0 - 4, y0 - 4, w + 8, h + 8), border_radius=10)
    zones = ((0, 0.35, (200, 60, 60)), (0.35, 0.85, (70, 190, 80)), (0.85, 1.0, (200, 60, 60)))
    for a, b, c in zones:
        pygame.draw.rect(surf, tuple(int(v * 0.4) for v in c), (x0 + int(a * w), y0, int((b - a) * w) + 1, h))
    surf.set_clip(pygame.Rect(x0, y0, int(p * w), h))
    for a, b, c in zones:
        glow = 1.0 + (0.25 * math.sin(tick * 0.3) if 0.35 <= p <= 0.85 else 0)
        pygame.draw.rect(surf, tuple(min(255, int(v * glow)) for v in c), (x0 + int(a * w), y0, int((b - a) * w) + 1, h))
    surf.set_clip(None)
    mx = x0 + int(p * w)
    pygame.draw.polygon(surf, (255, 255, 255), [(mx, y0 - 2), (mx - 7, y0 - 12), (mx + 7, y0 - 12)])
    draw_text(surf, "POWER", font_small, (255, 255, 255), (W // 2, y0 - 22))


# ---------------- Game ----------------
class Game:
    def __init__(self):
        self.scene = pygame.Surface((W, H))
        self.netsurf = pygame.Surface((W, H), pygame.SRCALPHA)
        self.state = "menu"
        self.mode = "keeper"
        self.sel = 0
        self.best = {"keeper": 0, "shooter": 0}
        self.prev_btn = False
        self.tick = 0
        self.shake = 0
        self.excite = 0.0
        self.flashes = []
        self.parts = []
        self.rings = []
        self.zoom = 0.0
        self.step_phase = 0.0
        self.kx_vel = 0.0
        self.net_age = -1
        self.net_imp = (400, 220)
        self.reset_match()

    # ----- setup -----
    def reset_match(self):
        self.round = 0
        self.results = []
        self.kx = 400.0
        self.reset_round()

    def reset_round(self):
        self.ball = [float(BALL0[0]), float(BALL0[1])]
        self.ball_r = 20.0
        self.ball_v = [0.0, 0.0]
        self.bw = [0.0, 0.0, D0]               # ball world position X, Y, D
        self.bv = [0.0, 0.0, 0.0]              # ball world velocity (per frame)
        self.Xt, self.Yt, self.curl = 0.0, 0.0, 0.0
        self.ai_delay, self.ai_jump, self.ai_x0 = 9, False, 400.0
        self.spin = 0.0
        self.trail = []
        self.f, self.N = 0, 50
        self.clock = 0
        self.target = (400, 220)
        self.dive_t, self.dive_dir, self.dive_cd = 0, 0, 0
        self.timer = 75
        self.power = 0.0
        self.need_release = True
        self.outcome = None
        self.over = False
        self.ai_zone = 1
        self.striker_x = 250.0 if self.mode == "keeper" else 330.0
        self.popup = ("", (255, 255, 255))
        self.popup_t = 0
        self.aim_x, self.aim_y = 400.0, 220.0
        self.net_age = -1

    def start_match(self, idx):
        self.mode = "keeper" if idx == 0 else "shooter"
        self.reset_match()
        self.state = "ready" if self.mode == "keeper" else "aim"

    def score(self):
        if self.mode == "keeper":
            return sum(1 for r in self.results if r in ("save", "miss", "post"))
        return sum(1 for r in self.results if r == "goal")

    # ----- keeper -----
    def ai_e(self):
        if self.state in ("flight", "result") and self.mode == "shooter":
            return smooth((self.f - self.ai_delay) / 44)       # reaction delay, then a 44-frame dive
        return 0.0

    def keeper_state(self):
        """-> x, e (0..1 dive amount), dir (-1/0/1), kind ('idle', 'dive', 'jump')"""
        if self.state in ("menu", "aim") or (self.mode == "shooter" and self.state == "windup"):
            return 400 + math.sin(self.tick / 30) * 25, 0.0, 0, "idle"
        if self.mode == "keeper":
            if self.dive_t > 0:
                e = min(1.0, (DIVE_FR - self.dive_t) / 8)
                kind = "jump" if self.dive_dir == 0 else "dive"
                return self.kx + self.dive_dir * 70 * e, e, self.dive_dir, kind
            return self.kx, 0.0, 0, "idle"
        e = self.ai_e()
        z = self.ai_zone
        x = self.ai_x0 + (ZONE_X[z] - self.ai_x0) * e
        if z == 1:
            return x, e, 0, ("jump" if self.ai_jump else "idle")
        return x, e, (1 if z == 2 else -1), "dive"

    def keeper_hits(self):
        tx, ty = self.target
        x, e, d, kind = self.keeper_state()
        if self.mode == "keeper":                      # you are the keeper: generous reach
            diving = kind in ("dive", "jump") and self.dive_t > 0
            stand = abs(tx - x) < 38 and ty > GOAL_B - 105
            dive = diving and abs(tx - x) < 62 and GOAL_T <= ty <= GOAL_B
            return stand or dive
        # AI keeper: limited reach, reaction time and dive speed
        body = abs(tx - x) < 30 and ty > GOAL_B - 95
        if kind == "idle":
            return abs(tx - x) < 38 and ty > GOAL_B - 100
        if kind == "jump":
            return (abs(tx - x) < 46 and ty > GOAL_T + 28 and e > 0.5) or body
        if e < 0.35:                                   # reacted too late
            return body
        hx = x + d * 22                                # gloves reach beyond the body
        reach_h = lerpf(70, 112, e)                    # top corners are out of reach
        dx = abs(tx - hx)
        if ty > GOAL_B - reach_h:
            if dx < 40:
                return True
            if dx < 54 and e > 0.75:                   # fingertip save, sometimes
                return random.random() < 0.3
        return body

    def keeper_pose(self):
        x, e, d, kind = self.keeper_state()
        tk = self.tick
        landing = smooth(self.popup_t / 18) if self.state == "result" else 0.0
        pose = {"mood": 0, "lean": 0, "rot": 0, "lift": 0}
        if kind == "dive":
            fl = lerp2((22, 50), (6, 54), e)
            hd = lerp2((40, -20), (16, -84), e)
            pose.update(rot=-d * 72 * e, hip_h=lerpf(50, 24, e), lift=24 * e * (1 - landing),
                        feet=[(-fl[0], fl[1]), (fl[0], fl[1])], hands=[(-hd[0], hd[1]), (hd[0], hd[1])])
        elif kind == "jump":
            fl = lerp2((22, 50), (10, 52), e)
            hd = lerp2((40, -20), (16, -84), e)
            pose.update(hip_h=50 + 2 * e, lift=22 * e * (1 - landing),
                        feet=[(-fl[0], 50 + 2 * e), (fl[0], 50 + 2 * e)], hands=[(-hd[0], hd[1]), (hd[0], hd[1])])
        else:
            m = min(1.0, abs(self.kx_vel) / 3) if self.mode == "keeper" else 0.0
            sp = self.step_phase
            hh = 50 + math.sin(tk * 0.12) * 1.5
            pose.update(hip_h=hh, lean=max(-5, min(5, self.kx_vel * 0.6)),
                        feet=[(-22, hh - max(0, math.sin(sp)) * 5 * m), (22, hh - max(0, -math.sin(sp)) * 5 * m)],
                        hands=[(-40, -20 + math.sin(tk * 0.1) * 3), (40, -20 - math.sin(tk * 0.1) * 3)])
            if self.state == "result":
                if self.outcome == "save":
                    pose.update(hands=[(-38, -84 + math.sin(tk * 0.4) * 5), (38, -84 - math.sin(tk * 0.4) * 5)],
                                lift=abs(math.sin(self.popup_t * 0.22)) * 9, mood=1)
                elif self.outcome == "goal":
                    pose.update(hands=[(-30, 12), (30, 12)], hip_h=46, mood=-1, lean=-3,
                                feet=[(-20, 46), (20, 46)])
        return x, pose

    # ----- striker -----
    def striker_pose(self):
        tk, st = self.tick, self.state
        hh = 56 + math.sin(tk * 0.08) * 1.2
        pose = {"hip_h": hh, "lean": 0, "rot": 0, "lift": 0, "mood": 0,
                "feet": [(-16, hh), (16, hh)], "hands": [(-34, -2), (34, -2)]}
        if self.mode == "keeper" and st == "ready" and self.timer < 45:
            ph = (45 - self.timer) * 0.55
            sn = math.sin(ph)
            hh = 56 - abs(sn) * 2.5
            pose.update(hip_h=hh, lean=3,
                        feet=[(-16 + 5 * sn, hh - max(0, sn) * 14), (16 - 5 * sn, hh - max(0, -sn) * 14)],
                        hands=[(-34, -2 + 8 * sn), (34, -2 - 8 * sn)])
        elif st == "aim":
            p = self.power
            pose.update(hip_h=hh - 4 * p, lean=-4 * p,
                        feet=[(-16, hh - 4 * p), (16 + 8 * p, hh - 4 * p - 10 * p)],
                        hands=[(-34 - 10 * p, -2 - 6 * p), (34 + 10 * p, -2 - 6 * p)])
        elif st in ("windup", "flight", "result"):
            c = self.clock
            foot = keyframe([(0, (16, 56)), (STRIKE - 3, (27, 16)), (STRIKE, (10, 40)),
                             (STRIKE + 8, (4, 2)), (STRIKE + 28, (16, 54))], c)
            lh = keyframe([(0, (-34, -2)), (STRIKE - 3, (-48, -16)), (STRIKE + 10, (-40, -10)),
                           (STRIKE + 28, (-34, -2))], c)
            rh = keyframe([(0, (34, -2)), (STRIKE - 3, (26, -30)), (STRIKE + 10, (38, -20)),
                           (STRIKE + 28, (34, -2))], c)
            hh = 56 - 4 * math.sin(math.pi * min(1.0, c / (STRIKE + 12)))
            lean = lerpf(-5, 6, smooth(c / (STRIKE + 6))) if c < STRIKE + 20 else lerpf(6, 0, smooth((c - STRIKE - 20) / 20))
            pose.update(hip_h=hh, lean=lean, feet=[(-16, hh), foot], hands=[lh, rh])
            if st == "result" and c > STRIKE + 24:
                if self.outcome == "goal":
                    wv = math.sin(tk * 0.4) * 6
                    pose.update(hands=[(-40, -84 + wv), (40, -84 - wv)], hip_h=56, lean=0,
                                lift=abs(math.sin(self.popup_t * 0.2)) * 12,
                                feet=[(-16, 56), (16, 56)])
                else:
                    pose.update(hands=[(-14, -80), (14, -80)], hip_h=52, lean=-4,
                                feet=[(-16, 52), (16, 52)])
        return pose

    # ----- effects -----
    def burst(self, x, y, n, colors, spread=2.5, up=2.5, size=(4, 9), life=(22, 40), grav=0.06, kind=0):
        for _ in range(n):
            lf = random.randint(*life)
            self.parts.append([x + random.uniform(-6, 6), y, random.uniform(-spread, spread),
                               random.uniform(-up, -0.3), lf, lf, random.choice(colors),
                               random.uniform(*size), grav, kind])
        self.parts = self.parts[-450:]

    # ----- kicks and ball physics -----
    def set_target(self, tx, ty):
        self.target = (tx, ty)
        r1 = ball_r(D1)
        self.Xt = (tx - 400) * D1 / KX                       # metres from the centre of the goal
        self.Yt = max(0.0, (GOAL_B - r1 - ty) * D1 / KY)     # height of the ball bottom at the goal line

    def ai_kick(self):
        zone = random.choices([0, 1, 2], [0.4, 0.2, 0.4])[0]
        lo, hi = [(0.04, 0.22), (0.4, 0.6), (0.78, 0.96)][zone]
        tx = GOAL_L + random.uniform(lo, hi) * GOAL_W
        ty = random.uniform(GOAL_T + 12, GOAL_B - 10)
        if random.random() < 0.12:                       # sometimes the AI misses
            if random.random() < 0.5:
                tx = random.choice([GOAL_L - 30, GOAL_R + 30])
            else:
                ty = GOAL_T - 35
        self.set_target(tx, ty)
        self.curl = random.uniform(-0.15, 0.15)
        self.N = max(34, 54 - self.round * 2 + random.randint(-2, 2))
        self.clock = 0
        self.striker_x = 330.0
        self.state = "windup"

    def shoot(self):
        p = self.power
        wob = 6 + 20 * p                                  # harder shots are less accurate
        tx = self.aim_x + random.uniform(-1, 1) * wob
        ty = self.aim_y + random.uniform(-1, 1) * wob * 0.6
        if p > 0.85:                                      # too much power: over the bar
            ty = GOAL_T - 40 - (p - 0.85) * 300
            self.over = True
        self.set_target(tx, ty)
        self.curl = random.uniform(-0.35, 0.35) * p       # a little swerve on hard shots
        self.N = int(lerpf(75, 30, min(1.0, p)))
        goals = sum(1 for r in self.results if r == "goal")
        read = min(0.4, 0.12 + 0.03 * goals + (0.25 if p < 0.35 else 0))   # keeper reads your aim sometimes
        if random.random() < read:
            rel = (self.aim_x - GOAL_L) / GOAL_W
            self.ai_zone = 0 if rel < 0.35 else (2 if rel > 0.65 else 1)
        else:
            self.ai_zone = random.choices([0, 1, 2], [0.42, 0.16, 0.42])[0]
        self.ai_delay = random.randint(7, 12)             # keeper reaction time (frames)
        self.ai_jump = random.random() < 0.5
        self.clock = 0
        self.state = "windup"

    def launch(self):
        self.f = 0
        self.state = "flight"
        self.trail = []
        self.bw = [0.0, 0.0, D0]
        self.ai_x0 = 400 + math.sin(self.tick / 30) * 25
        self.shake = max(self.shake, 3)
        self.burst(BALL0[0], BALL0[1] + 8, 18, [(70, 150, 60), (110, 170, 70), (120, 90, 50)],
                   spread=3.4, up=3.4, size=(2, 5), life=(14, 28), grav=0.15)

    def flight_pos(self, tau):
        """Ball position along the shot: constant speed towards the goal, gravity arc, optional curl."""
        gN = G_FRAME * self.N * self.N
        vy = self.Yt + 0.5 * gN
        X = self.Xt * tau + self.curl * 4 * tau * (1 - tau)
        Y = max(0.0, vy * tau - 0.5 * gN * tau * tau)
        return X, Y, D0 + (D1 - D0) * tau

    def advance_ball(self):
        self.f += 1
        self.bw = list(self.flight_pos(self.f / self.N))
        sx, sy, r, _ = project(*self.bw)
        self.ball, self.ball_r = [sx, sy], r
        self.spin += 0.35 + 0.2 * (1 - self.f / self.N)
        self.trail.append((sx, sy, r))
        self.trail = self.trail[-9:]
        if self.f >= self.N:
            self.resolve()

    def resolve(self):
        tx, ty = self.target
        inside = GOAL_L <= tx <= GOAL_R and GOAL_T <= ty <= GOAL_B
        post = ((GOAL_T - 6 <= ty <= GOAL_B and (abs(tx - GOAL_L) < 9 or abs(tx - GOAL_R) < 9)) or
                (GOAL_L <= tx <= GOAL_R and abs(ty - GOAL_T) < 9))
        if post:
            self.outcome = "post"
        elif not inside:
            self.outcome = "miss"
        elif self.keeper_hits():
            self.outcome = "save"
        else:
            self.outcome = "goal"
        self.results.append(self.outcome)
        # velocity of the ball at the goal line (m per frame)
        gN = G_FRAME * self.N * self.N
        VD = (D1 - D0) / self.N
        VX = (self.Xt - 4 * self.curl) / self.N
        VY = (self.Yt + 0.5 * gN - gN) / self.N
        self.bw = [self.Xt, self.Yt, D1]
        spark = [(255, 255, 255), (255, 235, 140)]
        if self.outcome == "goal":
            self.popup = ("GOAL!", (255, 220, 60))
            self.shake, self.excite = 14, 1.0
            self.bv = [VX * 0.5, VY * 0.3, VD * 0.5]        # the net slows the ball
            self.net_imp, self.net_age = (tx, ty), 0
            if self.mode == "shooter":
                self.burst(400, 210, 110, [(255, 80, 80), (255, 220, 60), (90, 200, 255), (120, 255, 120)],
                           spread=6, up=9, size=(5, 8), life=(50, 95), grav=0.3, kind=1)
        elif self.outcome == "save":
            self.popup = ("SAVED!", (110, 200, 255))
            self.excite = 0.6
            self.bv = [random.choice([-1, 1]) * random.uniform(0.05, 0.12) + VX * 0.15,
                       0.04 + abs(VY) * 0.2, -VD * 0.28]    # parried back into play
            self.rings.append([tx, ty, 6, 18])
            self.burst(tx, ty, 14, spark, spread=4, up=4, size=(2, 4), life=(12, 22), grav=0.2, kind=1)
        elif self.outcome == "post":
            self.popup = ("POST!", (255, 180, 70))
            self.shake, self.excite = 10, 0.5
            self.bv = [random.choice([-1, 1]) * random.uniform(0.05, 0.1),
                       0.03 + random.uniform(0, 0.04), -VD * 0.4]   # bounces off the frame
            self.rings.append([tx, ty, 6, 18])
            self.burst(tx, ty, 20, spark, spread=5, up=5, size=(2, 4), life=(12, 24), grav=0.2, kind=1)
        else:
            self.popup = ("OVER THE BAR!" if self.over else "MISS!", (230, 230, 230))
            self.excite = 0.15
            self.bv = [VX, VY, VD]
        sx, sy, r, _ = project(*self.bw)
        self.ball, self.ball_r = [sx, sy], r
        self.popup_t = 0
        self.timer = 105
        self.state = "result"

    def run_result(self):
        self.timer -= 1
        self.popup_t += 1
        X, Y, D = self.bw
        vx, vy, vd = self.bv
        vy -= G_FRAME
        X, Y, D = X + vx, Y + vy, D + vd
        if Y < 0:                                         # bounce and roll on the grass
            Y = 0.0
            vy = -vy * 0.5 if vy < -0.004 else 0.0
            vx *= 0.9
            vd *= 0.9
        if D < 2.0:
            D, vd = 2.0, abs(vd) * 0.3
        if self.outcome == "goal":
            if D > D1:                                    # inside the net
                vd *= 0.88
                vx *= 0.92
                vy *= 0.97
            if D > D1 + 1.7:                              # back of the net
                D, vd = D1 + 1.7, -abs(vd) * 0.25
            if abs(X) > 3.4:
                X, vx = math.copysign(3.4, X), -vx * 0.2
            if Y > 2.3:
                Y, vy = 2.3, -abs(vy) * 0.2
        else:
            vx *= 0.995
            vd *= 0.995
        self.bw, self.bv = [X, Y, D], [vx, vy, vd]
        sx, sy, r, _ = project(X, Y, D)
        self.ball, self.ball_r = [sx, sy], r
        self.spin += 0.1 + abs(vd) * 2
        if self.popup_t == 12:                            # keeper lands -> dust
            kx, _, _, kind = self.keeper_state()
            if kind in ("dive", "jump"):
                self.burst(kx, KEEPER_GROUND, 12, [(150, 130, 90), (110, 150, 80)],
                           spread=2.5, up=2.2, size=(4, 8), life=(20, 34))
        if self.timer <= 0:
            self.round += 1
            if self.round >= ROUNDS:
                self.best[self.mode] = max(self.best[self.mode], self.score())
                self.state = "final"
            else:
                self.reset_round()
                self.state = "ready" if self.mode == "keeper" else "aim"

    # ----- per-frame update -----
    def update(self, t, held, edge):
        self.tick += 1
        self.excite *= 0.985
        if random.random() < 0.06 + 0.35 * self.excite:
            self.flashes.append([random.randint(10, W - 10), random.randint(6, 175), random.randint(3, 6)])
        self.flashes = [[x, y, l - 1] for x, y, l in self.flashes if l > 1]
        for p in self.parts:
            p[0] += p[2]
            p[1] += p[3]
            p[3] += p[8]
            p[4] -= 1
        self.parts = [p for p in self.parts if p[4] > 0]
        for r in self.rings:
            r[2] += 3.2
            r[3] -= 1
        self.rings = [r for r in self.rings if r[3] > 0]
        if self.shake > 0:
            self.shake -= 1
        if self.net_age >= 0:
            self.net_age += 1
            if self.net_age > 150:
                self.net_age = -1
        ztarget = 1.0 if self.state in ("windup", "flight") else \
            (0.35 if self.state == "result" and self.popup_t < 60 else 0.0)
        self.zoom += (ztarget - self.zoom) * 0.07

        if self.state == "menu":
            if t > 0.62:
                self.sel = 1
            elif t < 0.38:
                self.sel = 0
            if edge:
                self.start_match(self.sel)
            return
        if self.state == "final":
            if edge:
                self.state = "menu"
            return
        if self.state in ("flight", "result"):
            self.clock = min(self.clock + 1, 200)

        if self.mode == "keeper":
            if self.state in ("ready", "windup", "flight"):
                prev = self.kx
                self.kx += (GOAL_L + 30 + t * (GOAL_W - 60) - self.kx) * 0.35
                self.kx_vel = self.kx - prev
                self.step_phase += abs(self.kx_vel) * 0.35
            if self.state == "ready":
                self.timer -= 1
                if self.timer < 45:
                    self.striker_x = lerpf(250, 330, (45 - self.timer) / 45)
                if self.timer <= 0:
                    self.ai_kick()
            elif self.state == "windup":
                self.clock += 1
                if self.clock >= STRIKE:
                    self.launch()
            elif self.state == "flight":
                if self.dive_t > 0:
                    self.dive_t -= 1
                if self.dive_cd > 0:
                    self.dive_cd -= 1
                if edge and self.dive_cd == 0 and self.dive_t == 0:
                    self.dive_t, self.dive_cd = DIVE_FR, 80
                    dx = self.target[0] - self.kx
                    self.dive_dir = 0 if abs(dx) < 25 else (1 if dx > 0 else -1)
                self.advance_ball()
            elif self.state == "result":
                if not (self.popup_t < 30 and self.tick % 2):      # slow motion
                    self.run_result()
        else:
            if self.state == "aim":
                self.aim_x = GOAL_L + t * GOAL_W
                self.aim_y = GOAL_B - 10 - pot * (GOAL_B - GOAL_T - 30)
                if self.need_release and not held:
                    self.need_release = False
                if not self.need_release:
                    if held:
                        self.power = min(1.0, self.power + 1 / 80)
                    elif self.power > 0.04:
                        self.shoot()
                    else:
                        self.power = 0.0
            elif self.state == "windup":
                self.clock += 1
                if self.clock >= STRIKE:
                    self.launch()
            elif self.state == "flight":
                self.advance_ball()
            elif self.state == "result":
                if not (self.popup_t < 30 and self.tick % 2):
                    self.run_result()

    # ----- drawing -----
    def draw_ball_full(self, s):
        if self.state == "flight":
            for i, (x, y, r) in enumerate(self.trail[:-1]):
                a = int(110 * (i + 1) / len(self.trail))
                tmp = pygame.Surface((int(r * 2) + 2, int(r * 2) + 2), pygame.SRCALPHA)
                pygame.draw.circle(tmp, (255, 255, 255, a), (tmp.get_width() // 2, tmp.get_height() // 2), int(r))
                s.blit(tmp, (int(x - r), int(y - r)))
        X, Y, D = self.bw
        sx, _, r, gy = project(X, 0.0, D)                  # shadow sits on the ground under the ball
        w = max(8, int(r * 2.4))
        shadow = pygame.Surface((w, max(3, int(r * 0.7))), pygame.SRCALPHA)
        pygame.draw.ellipse(shadow, (0, 0, 0, int(90 * max(0.25, 1 - Y * 0.6))), shadow.get_rect())
        s.blit(shadow, shadow.get_rect(center=(int(sx), int(gy))))
        draw_ball(s, self.ball[0], self.ball[1], self.ball_r, self.spin)

    def draw_scene(self, s):
        s.blit(BG, (0, 0))
        amp = 0.6 + 5 * self.excite
        for i, (y0, strip) in enumerate(STRIPS):
            s.blit(strip, (0, y0 + int(math.sin(self.tick * 0.13 + i * 0.8) * amp)))
        for x, y, l in self.flashes:
            pygame.draw.circle(s, (255, 255, 235), (x, y), 2)
            pygame.draw.line(s, (255, 255, 235), (x - 5, y), (x + 5, y))
            pygame.draw.line(s, (255, 255, 235), (x, y - 5), (x, y + 5))

        s.blit(GOAL_DARK, (0, 0))
        if self.net_age >= 0:
            ns = self.netsurf
            ns.fill((0, 0, 0, 0))
            amp_n = 16 * math.exp(-self.net_age / 20) * math.cos(self.net_age * 0.45)
            draw_net(ns, make_disp(self.net_imp[0], self.net_imp[1], amp_n))
            s.blit(ns, (0, 0))
        else:
            s.blit(NET_STATIC, (0, 0))

        ball_in_goal = self.state == "result" and self.bw[2] > D1 + 0.02
        if ball_in_goal:
            self.draw_ball_full(s)
        kx, kpose = self.keeper_pose()
        draw_figure(s, kx, KEEPER_GROUND, 0.8, kpose, KEEPER_KIT)
        s.blit(GOAL_FRONT, (0, 0))
        draw_figure(s, self.striker_x, STRIKER_GROUND, 1.5, self.striker_pose(), STRIKER_KIT)
        if not ball_in_goal:
            self.draw_ball_full(s)

        if self.mode == "shooter" and self.state == "aim":
            for i in range(1, 12):
                p = i / 12
                pygame.draw.circle(s, (255, 255, 255), (int(lerpf(BALL0[0], self.aim_x, p)),
                                                         int(lerpf(BALL0[1] - 20, self.aim_y, p))), 2)
            ax, ay = int(self.aim_x), int(self.aim_y)
            pulse = 2 * math.sin(self.tick / 6)
            pygame.draw.circle(s, (255, 235, 90), (ax, ay), int(8 + 28 * self.power), 1)
            pygame.draw.circle(s, (255, 70, 70), (ax, ay), int(16 + pulse), 3)
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                pygame.draw.line(s, (255, 70, 70), (ax + dx * 10, ay + dy * 10), (ax + dx * 24, ay + dy * 24), 3)

        for p in self.parts:
            k = p[4] / p[5]
            if p[9] == 1:
                pygame.draw.rect(s, p[6], (int(p[0]), int(p[1]), max(2, int(p[7])), max(2, int(p[7] * 0.7))))
            else:
                r = max(1, int(p[7] * (0.4 + 0.6 * k)))
                tmp = pygame.Surface((r * 2 + 2, r * 2 + 2), pygame.SRCALPHA)
                pygame.draw.circle(tmp, (*p[6], int(190 * k)), (r + 1, r + 1), r)
                s.blit(tmp, (int(p[0]) - r, int(p[1]) - r))
        for x, y, r, life in self.rings:
            c = int(255 * life / 18)
            pygame.draw.circle(s, (c, c, c), (int(x), int(y)), int(r), 3)

        # stadium lighting
        s.blit(GLOW, (60 - 96, 30 - 96), special_flags=pygame.BLEND_RGB_ADD)
        s.blit(GLOW, (W - 60 - 96, 30 - 96), special_flags=pygame.BLEND_RGB_ADD)
        s.blit(LIGHTS, (0, 0))
        s.blit(VIGNETTE, (0, 0))

    def draw(self, surf, t):
        self.draw_scene(self.scene)
        z = 1 + 0.07 * smooth(self.zoom)
        if z > 1.003:
            fx, fy = 400, 250
            r = pygame.Rect(int(fx * (1 - 1 / z)), int(fy * (1 - 1 / z)), int(W / z), int(H / z))
            surf.blit(pygame.transform.smoothscale(self.scene.subsurface(r), (W, H)), (0, 0))
        else:
            surf.blit(self.scene, (0, 0))
        self.draw_ui(surf, t)

    # ----- UI -----
    def draw_scoreboard(self, surf):
        panel = pygame.Surface((340, 66), pygame.SRCALPHA)
        pygame.draw.rect(panel, (12, 18, 34, 215), (0, 0, 340, 66), border_radius=14)
        pygame.draw.rect(panel, (255, 255, 255, 60), (0, 0, 340, 66), 2, border_radius=14)
        surf.blit(panel, (W // 2 - 170, 8))
        name = "KEEPER" if self.mode == "keeper" else "SHOOTER"
        draw_text(surf, f"{name}  -  Kick {min(self.round + 1, ROUNDS)}/{ROUNDS}",
                  font_small, (255, 255, 255), (W // 2, 26), off=1)
        for i in range(ROUNDS):
            cx, cy = W // 2 - 80 + i * 40, 49
            if i < len(self.results):
                r = self.results[i]
                good = (r in ("save", "miss", "post")) if self.mode == "keeper" else (r == "goal")
                pygame.draw.circle(surf, (70, 200, 90) if good else (220, 70, 70), (cx, cy), 11)
                if good:
                    pygame.draw.lines(surf, (255, 255, 255), False, [(cx - 5, cy), (cx - 1, cy + 4), (cx + 5, cy - 4)], 3)
                else:
                    pygame.draw.line(surf, (255, 255, 255), (cx - 4, cy - 4), (cx + 4, cy + 4), 3)
                    pygame.draw.line(surf, (255, 255, 255), (cx - 4, cy + 4), (cx + 4, cy - 4), 3)
            elif i == len(self.results):
                pygame.draw.circle(surf, (255, 225, 80), (cx, cy), int(11 + math.sin(self.tick / 6)), 3)
            else:
                pygame.draw.circle(surf, (150, 160, 180), (cx, cy), 11, 2)

    def draw_popup(self, surf):
        text, color = self.popup
        pt = self.popup_t
        bh = int(120 * smooth(pt / 8))
        if bh > 2:
            band = pygame.Surface((W, bh), pygame.SRCALPHA)
            band.fill((10, 15, 30, 175))
            y = 350 - bh // 2
            surf.blit(band, (0, y))
            pygame.draw.rect(surf, color, (0, y, W, 3))
            pygame.draw.rect(surf, color, (0, y + bh - 3, W, 3))
        k = max(0.05, ease_out_back(pt / 14))
        img = text_surf(text, font_huge, color, off=4)
        img = pygame.transform.rotozoom(img, math.sin(pt * 0.3) * 2.5 * max(0, 1 - pt / 30), k)
        surf.blit(img, img.get_rect(center=(W // 2, 350)))

    def draw_ui(self, surf, t):
        if self.state == "menu":
            self.draw_menu(surf)
            return
        if self.mode == "shooter" and self.state == "aim":
            draw_power(surf, self.power, self.tick)
            draw_text(surf, "Hand = aim  |  Knob = height  |  Hold button, release to shoot",
                      font_small, (255, 255, 255), (W // 2, 590), off=1)
        if self.mode == "keeper":
            if self.state == "ready" and self.timer > 25:
                k = 1 + 0.05 * math.sin(self.tick / 5)
                img = pygame.transform.rotozoom(text_surf("GET READY...", font_big, (255, 255, 255), off=3), 0, k)
                surf.blit(img, img.get_rect(center=(W // 2, 390)))
            if self.state in ("ready", "windup", "flight"):
                msg = "Move your hand to guard the goal  |  Press the button to DIVE"
                col = (255, 235, 90) if (self.state == "flight" and self.dive_cd == 0 and self.tick % 20 < 12) else (255, 255, 255)
                draw_text(surf, msg, font_small, col, (W // 2, 590), off=1)
        self.draw_scoreboard(surf)
        draw_hand_meter(surf, t)
        if self.state == "result":
            self.draw_popup(surf)
        if self.state == "final":
            self.draw_final(surf)

    def draw_menu(self, surf):
        dark = pygame.Surface((W, H), pygame.SRCALPHA)
        dark.fill((8, 12, 28, 150))
        surf.blit(dark, (0, 0))
        pulse = 0.5 + 0.5 * math.sin(self.tick / 20)
        draw_text(surf, "PENALTY SHOOTOUT", font_big, lerpc((255, 215, 60), (255, 245, 150), pulse), (W // 2, 80), off=3)
        bounce = abs(math.sin(self.tick / 14)) * 26
        draw_ball(surf, W // 2, 150 - bounce, 16, self.tick * 0.1)
        draw_text(surf, "Choose with your hand", font_mid, (255, 255, 255), (W // 2, 188))
        cards = [("KEEPER", ["Move your hand to", "guard the goal.", "Press the button", "to DIVE."]),
                 ("SHOOTER", ["Hand = aim", "Knob = height", "Hold button to charge,", "release to shoot."])]
        for i, (title, lines) in enumerate(cards):
            on = (i == self.sel)
            x = 110 + i * 330
            y = 235 + int(math.sin(self.tick / 25 + i * 2) * (5 if on else 2)) - (10 if on else 0)
            r = pygame.Rect(x, y, 260, 235 if on else 220)
            card = pygame.Surface(r.size, pygame.SRCALPHA)
            pygame.draw.rect(card, (30, 48, 90, 235) if on else (22, 28, 48, 215), card.get_rect(), border_radius=16)
            surf.blit(card, r)
            pygame.draw.rect(surf, (255, 220, 60) if on else (120, 130, 150), r, 4 if on else 2, border_radius=16)
            draw_text(surf, title, font_mid, (255, 220, 60) if on else (200, 200, 200), (r.centerx, r.y + 35))
            for j, ln in enumerate(lines):
                draw_text(surf, ln, font_small, (255, 255, 255), (r.centerx, r.y + 85 + j * 26), off=1)
            draw_text(surf, f"Best: {self.best['keeper' if i == 0 else 'shooter']}/{ROUNDS}",
                      font_small, (160, 225, 160), (r.centerx, r.bottom - 22), off=1)
        draw_text(surf, "Press the button (or SPACE) to start   |   keys 1 / 2 also work",
                  font_small, (255, 255, 255), (W // 2, 525))
        if ser is None:
            draw_text(surf, "MOUSE MODE: x = hand, y = knob, click/SPACE = button",
                      font_small, (255, 180, 100), (W // 2, 556))

    def draw_final(self, surf):
        dark = pygame.Surface((W, H), pygame.SRCALPHA)
        dark.fill((8, 12, 28, 130))
        surf.blit(dark, (0, 0))
        panel = pygame.Surface((440, 320), pygame.SRCALPHA)
        pygame.draw.rect(panel, (14, 20, 38, 235), (0, 0, 440, 320), border_radius=22)
        pygame.draw.rect(panel, (255, 255, 255, 230), (0, 0, 440, 320), 3, border_radius=22)
        surf.blit(panel, (W // 2 - 220, 140))
        sc = self.score()
        verb = "saved" if self.mode == "keeper" else "scored"
        draw_text(surf, "FULL TIME", font_big, (255, 230, 80), (W // 2, 195), off=3)
        for i in range(ROUNDS):
            on = i < sc
            bob = math.sin(self.tick / 10 + i) * 3 if on else 0
            pts = star_points(W // 2 - 100 + i * 50, 262 + bob, 21, 9)
            pygame.draw.polygon(surf, (255, 215, 50) if on else (70, 78, 100), pts)
            pygame.draw.polygon(surf, (20, 20, 25), pts, 2)
        draw_text(surf, f"You {verb} {sc} / {ROUNDS}", font_mid, (255, 255, 255), (W // 2, 318))
        tier = "PERFECT!" if sc == ROUNDS else ("Great job!" if sc >= 3 else "Keep practicing!")
        draw_text(surf, tier, font_mid, (110, 225, 140), (W // 2, 360))
        draw_text(surf, f"Best: {self.best[self.mode]} / {ROUNDS}", font_small, (200, 200, 200), (W // 2, 400))
        draw_text(surf, "Press the button for the menu", font_small, (255, 255, 255), (W // 2, 435))


# ---------------- Main loop ----------------
game = Game()
running = True
while running:
    for e in pygame.event.get():
        if e.type == pygame.QUIT:
            running = False
        elif e.type == pygame.KEYDOWN:
            if e.key == pygame.K_ESCAPE:
                running = False
            elif e.key == pygame.K_m:
                game.state = "menu"
            elif e.key == pygame.K_1 and game.state == "menu":
                game.start_match(0)
            elif e.key == pygame.K_2 and game.state == "menu":
                game.start_match(1)

    read_inputs()
    held = button_down()
    edge = held and not game.prev_btn
    game.prev_btn = held
    t = hand_t()
    game.update(t, held, edge)
    game.draw(canvas, t)

    sx = sy = 0
    if game.shake > 0:
        sx, sy = random.randint(-game.shake, game.shake) // 2, random.randint(-game.shake, game.shake) // 2
    screen.fill((0, 0, 0))
    screen.blit(canvas, (sx, sy))
    pygame.display.flip()
    clock.tick(FPS)

if ser:
    ser.close()
pygame.quit()
sys.exit()
