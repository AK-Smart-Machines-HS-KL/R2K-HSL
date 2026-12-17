# K1 MuJoCo WASD Controller

Steuert den Booster K1 (22 DoF, `K1_22dofmu.urdf`) in MuJoCo per Tastatur (WASD).
Unabhängig vom ROS2K-Code – alles liegt in `Yannic_Test/mujoco_wasd/`.

## Dateien

| Datei | Zweck |
|---|---|
| `build_k1.py` | Konvertiert `../K1_22dofmu.urdf` → `k1_wasd.xml` (Free-Joint, 22 Position-Aktuatoren, Boden, Stand-Keyframe) |
| `k1_wasd.py` | Interaktiver Viewer + WASD-Controller |
| `k1_wasd.xml` | Generiertes MJCF (Mesh-Pfade relativ via `meshdir="../"`) |

## Starten (in WSL)

```bash
cd /mnt/c/Users/Yannic/Desktop/R2K-HSL/Yannic_Test/mujoco_wasd
python3 k1_wasd.py
```

Optionen: `--speed 0.6` (Anfangsgeschwindigkeit m/s), `--free` (startet im Free-Physics-Modus), `--xml <pfad>`.
Nach URDF-Änderungen neu bauen: `python3 build_k1.py`.

## Modi

- **HOVER-ASSIST (Default):** Die 22 Gelenke werden per Position-Servo gehalten (Beine gerade), der Floating-Base wird über einen externen Wrench (`data.xfrc_applied`) geregelt: Höhe (Stand + 3 cm), Orientierung (Roll/Pitch = 0, Yaw = Sollwert) und Planar-
  geschwindigkeit. Der Roboter „gleitet" 3 cm über dem Boden.
  **Wichtig:** Das ist kein physisches Laufen – nur ein Assist-/Hover-Modus, um den K1 frei zu bewegen, Kopfposen zu testen usw.
- **FREE-PHYSICS (F):** Wrench aus, Gravitation und Kontakte wirken. Der K1 steht auf seinen Beinen (Position-Servos halten die Standpose). WASD erzeugt in diesem Modus keine Fortbewegung.

## Tasten (einmal drücken, Tasten rasten ein – kein Halten nötig)

| Taste | Funktion |
|---|---|
| `W` / `S` | vorwärts / rückwärts (eingerastet) |
| `A` / `D` | links / rechts drehen (eingerastet, CCW/CW) |
| `Q` | Drehung stoppen (geradeaus weiterfahren) |
| `SPACE` | Vollstopp (Fahrt + Drehung) |
| `[` / `]` | langsamer / schneller (0.1 … 2.0 m/s) |
| `F` | Hover-Assist ↔ Free-Physics umschalten |
| `R` | Reset auf Stand-Keyframe |
| `←` / `→` | Kopf-Yaw (±0.15 rad pro Druck) |
| `↑` / `↓` | Kopf-Pitch (±0.15 rad pro Druck) |
| `N` | Kopfschütteln an/aus |
| `Y` | Nicken an/aus |
| `C` | Kopf zentrieren, Schütteln/Nicken aus |
| `H` | Hilfe drucken |
| `P` | aktuellen Zustand drucken |

Hinweis: MuJoCo `launch_passive(key_callback=...)` liefert nur Tastendruck-Events (GLFW `PRESS`, kein Release/Repeat) – deshalb das Einrast-Design.

## Technik (Kurz)

- **Modell:** `K1_22dofmu.urdf` via `MjSpec` importiert; `trunk` bekommt Free-Joint `root` (qpos: 3 Pos + 4 Quat + 22 Gelenke, nq=29, nv=28).
- **Aktuatoren:** 22 Position-Servos (`<general input="pos" biastype="affine" gainprm="kp" biasprm="0 -kp -kv">`), Gains: Beine kp=250/kv=12, Arme kp=60/kv=4, Kopf kp=15/kv=1.5. `ctrlrange`/`forcerange` aus den URDF-`<limit>`-Werten.
- **Kollision:** Roboter-Geoms `contype=1, conaffinity=0`, Boden `contype=0, conaffinity=1` → nur Roboter↔Boden, keine Selbstkollision.
- **Boden:** 32×32 m Box-Slab (`z=0`), Checker-Textur; 4 farbige Landmarken-Pfosten als Bewegungreferenz (kollisionsfrei).
- **Keyframe `stand`:** `z0 = 0.5519 m` (niedrigster Mesh-Vertex liegt exakt auf `z=0`), Gesamtmasse 19.67 kg.
- **Assist-Regler:** `mj_objectVelocity` (global) liefert Lineargeschwindigkeit und Winkelgeschwindigkeit; Kraft = `m*KV_XY*(v_des - v_xy)` (max 400 N), Höhe = `m*(g + KZ_P*(z_des-z) - KZ_D*vz)`, Drehmoment = `I_EST*(KP_ANG*e + KD_ANG*(ω_des - ω))` (max 120 N·m), `I_EST=0.6`, `KP_ANG=30`, `KD_ANG=10`, `KV_XY=3`.
- **Render-Loop:** eigener `mj_step`-Loop mit Wall-Clock-Pacing und 60 Hz `viewer.sync()`, Tracking-Kamera auf `trunk`.

## Echte Lokomotion (Ausblick)

Hover-Assist ist bewusst kein Laufen. Für physikalisches Gehen im Free-Physics-Modus braucht es entweder:
- einen trainierten RL-Locomotion-Policy (z. B. ONNX/MLP, Obs = Gelenkzustände + Basis-IMU, Aktions = Gelenkziele) – üblich mit `mjx`/Brax oder Stable-Baselines3, oder
- einen klassischen LIPM/MPC-Ganggenerator mit Fußkontakt-Planung.

Der Free-Physics-Modus + Position-Servos ist dafür die Ausgangsbasis (Beine halten die Standpose bereits stabil).
