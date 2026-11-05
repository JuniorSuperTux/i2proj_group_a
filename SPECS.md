# XIANQI: CHAOS - Technical System Architecture & Game Design Spec

## 1. System Architecture & Global Environment

### 1.1 Core Runtime Dependencies
- **Runtime:** Python 3.14 (GIL-optimized runtime execution).
- **Render Engine:** `raylib` v6.2.0.0 via `pyray` C-FFI bindings.
- **Networking:** `pyenet` (UDP ENet bindings for low-latency state replication).
- **Shader Pipeline:** GLSL ES 330 core (Custom multi-pass shaders loaded via `LoadShader()`).
- **Audio Pipeline:** Raylib 3D Positional Audio (`InitAudioDevice()`, `SetAudioStreamBufferSize()`).

### 1.2 Global Dark Aesthetic Standard
The entire game enforces a high-contrast **Dark Synthetic Void Aesthetic**:
- **Global Base Clear Color:** Deep Obsidian `#040406` (`RGBA: 4, 4, 6, 255`).
- **UI Container Styling:** Translucent Midnight Glass `#0A0A12` (`RGBA: 10, 10, 18, 220`) with 1px Neon Border Accents.
- **Color Contrast:** Primary UI and entity highlights use high-emissive Crimson Red (`#FF2A4B`) and Cyan/Violet (`#00E5FF` / `#9D00FF`).

### 1.3 System Integration Graph
```
+-------------------------------------------------------------------------------+
|                             MAIN ENGINE CORE (60Hz)                           |
|  +-----------------------+  +-------------------+  +-----------------------+  |
|  |     PyENet Manager    |  | Game State Engine |  | Spatial Debris System |  |
|  | (UDP Rel/Unrel Sync)  |  | (UI/Board/Combat) |  | (Rigid-body Shatters) |  |
|  +-----------+-----------+  +---------+---------+  +-----------+-----------+  |
+--------------|------------------------|------------------------|--------------+
               |                        |                        |
               v                        v                        v
+-------------------------------------------------------------------------------+
|                          GLSL RENDER PIPELINE (330 Core)                      |
|  +-----------------------+  +-------------------+  +-----------------------+  |
|  | Personified Gel SSS   |  | Target Ring Shader|  | Background Void Pass  |  |
|  | (Inner Glow & Emblem) |  | (Flying Duel Hint)|  | (Floating Gel Discs)  |  |
|  +-----------------------+  +-------------------+  +-----------------------+  |
+-------------------------------------------------------------------------------+
```

---

## 2. Main UI Engine & Spatial Void Background

### 2.1 Dark Cosmic Void Background Physics
- **Visual Baseline:** Persistent dark void present behind all UI panels.
- **Floating Gel Discs:** 16–24 circular 3D Xianqi discs floating in zero-gravity space.
- **Physics Engine:** 2D bounding plane with elastic collisions ($e = 0.95$). Trajectories update dynamically via impulse equations:
  $$v_1' = v_1 - \frac{2 m_2}{m_1 + m_2} \frac{\langle v_1 - v_2, x_1 - x_2 \rangle}{\|x_1 - x_2\|^2} (x_1 - x_2)$$
- **Shader Effect:** Uses the global translucent **Gel Shader** (Section 9.2) with internal glowing Xianqi text glyphs.

### 2.2 Screen State Machine
```
[ FRONT PAGE ] ---> [ START LOBBY ] ---> [ BOARD PHASE (3D Grid) ]
      |                 |                       |
      v                 v                       v
[ RULES/TUTORIAL ]  [ JOIN LOBBY ] <-----> [ COMBAT ARENA (3D Fight) ]
```

1. **Front Page:** Dark obsidian backdrop, metallic glowing title **XIANQI: CHAOS**, buttons: `[ START LOBBY ]`, `[ JOIN LOBBY ]`, `[ RULES & TUTORIAL ]`.
2. **Start Lobby Page (Host):** Sets lobby name, broadcasts UDP discovery packets every $1.0\text{s}$ over port `9999`. Shows active local LAN player count. Auto-transitions to Board Phase on connection handshake.
3. **Join Lobby Page (Client):** Listens for UDP broadcasts, renders cards displaying Host IP, Ping, and Lobby Name. Manual IP input override supported.
4. **Rules & Tutorial Page:** Interactive tabbed interface covering board movement, pawn queen promotion, air hover mechanics, and the Flying General duel trigger.

---

## 3. Multiplayer Networking Engine (PyENet Protocol)

### 3.1 Network Topology & Data Channels
- **Host-Authoritative Model:** Host computes physics, hitboxes, hurtboxes, and air-stall vectors at 60Hz.

```
+--------------------------------------------------------------------------+
|                            PyENet PROTOCOL                               |
|                                                                          |
|   BOARD PHASE (Reliable Channel 0)     FIGHTING PHASE (Dual Channel)     |
|   +----------------------------+       +-----------------------------+   |
|   | Move Command (x1,y1->x2,y2)|       | Channel 0 (Unreliable UDP): |   |
|   | Piece Defeat & Shatter     |       | Pos, Vel, Air-Stall State   |   |
|   | Duel Initiation Event      |       +-----------------------------+   |
|   +----------------------------+       | Channel 1 (Reliable UDP):   |   |
|                                        | Cast Skills, Damage, Hits   |   |
|                                        +-----------------------------+   |
+--------------------------------------------------------------------------+
```

### 3.2 Dynamic State Struct Definitions (PyPack Layout)
```python
# Packet Payload Byte Layouts (C-Struct equivalent)
# Frame Sync Packet (Channel 0 - Unreliable) -> 32 Bytes
# Header (4B) | PosXYZ (12B) | VelXYZ (12B) | AirHoverTimer (4B)

# Action Event Packet (Channel 1 - Reliable) -> 16 Bytes
# Header (4B) | EventID (2B) | SkillSlot (2B) | TargetID (4B) | Value (4B)
```

### 3.3 Client Prediction & Reconciliation
- **Local Interpolation:** Clients predict movement local inputs instantly.
- **Server Snapshot Correction:** Every $33.3\text{ms}$ ($30\text{ Hz}$), host sends authoritative state. If client positional delta $\delta > 0.05\text{ units}$, local position LERPs to host state across 3 frames:
  $$P_{\text{client}} = (1 - \alpha) P_{\text{client}} + \alpha P_{\text{server}}, \quad \alpha = 0.35$$
- **Lag-Compensated Hit Detection:** Server keeps a rolling $200\text{ms}$ ring buffer of hurtboxes. Attacks are validated by rewinding time by client RTT.

---

## 4. Board Mechanics, Flying General Duel & Shatter Debris

### 4.1 Piece Rules Matrix & Custom Adjustments

| Piece Code | Traditional Name | Xiangqi Board Movement Rules | Special Custom Adjustments |
| :--- | :--- | :--- | :--- |
| **帥 / 將** | General | 1 step orthogonally inside Palace. | **Targeted Flying Duel:** When LOS to enemy General is clear, enables targeted cross-board capture (Section 4.2). |
| **仕 / 士** | Advisor | 1 step diagonally inside Palace. | **Unbounded Movement:** Can move diagonally across the **entire board** (ignores Palace limits). |
| **相 / 象** | Elephant | 2 steps diagonally; blocked by eye. | **Unbounded River Crossing:** Crosses River freely. Eye blocking (*塞象眼*) still enforced. |
| **俥 / 車** | Chariot | Unlimited steps orthogonally. | Standard Xiangqi movement. |
| **傌 / 馬** | Horse | 1 step orthogonally + 1 step diagonally. | **Leg Hobbling (*拐馬腳*):** Adjacent orthogonal block prevents diagonal leap. |
| **炮 / 包** | Cannon | Orthogonal move; needs 1 screen (*包架*) to capture. | Standard Xiangqi movement. |
| **兵 / 卒** | Pawn / Soldier | 1 step forward. Past River, gains side steps. | **Queen Promotion:** Reaching enemy baseline permanently transforms piece into **Queen** (Western Chess Queen kit). |

### 4.2 Explicit Flying General Duel Mechanics
- **Direct Line-of-Sight (LOS) Detection:** Every turn, the host casts a ray along grid columns between Generals. If no intervening pieces exist:
  1. The duel does **NOT** trigger automatically.
  2. The enemy General is encircled by a pulsing, animated **Red Holographic Target Ring** GLSL Shader (Section 9.3).
  3. The active player gains the explicit option to click/drag their General directly onto the enemy General across the entire column.
  4. Executing this capture initiates the forced **3D General Duel Match**.

```
  [ General Red ] ------------ Line of Sight (Clear) ------------> (( [ General Black ] ))
                                                                     ^
                                                                     |
                                                          Encircling Red Light Ring
                                                          (Capture = Instant Duel)
```

### 4.3 Board Tile Shatter Debris System
- When a combat round finishes and a piece is defeated:
  1. The losing piece model on the 3D board does not simply vanish.
  2. A physical **Shatter Impulse Generator** generates 14–22 convex mesh debris chunks at the piece's grid tile $(X, Z)$.
  3. Debris chunks inherit an initial explosive vector $\vec{v}_{\text{shatter}}$ directed away from the killing blow vector $\vec{F}_{\text{impact}}$:
     $$\vec{v}_{\text{chunk}} = \vec{F}_{\text{impact}} \times \text{rand}(0.8, 1.4) + \vec{n}_{\text{surface}} \cdot \text{rand}(2.0, 5.0)$$
  4. Chunks settle on the board surface using low-cost rigid body simulation and remain permanently as battle remnants throughout the game.

---

## 5. 3D Board UI & Camera Engine

### 5.1 Render Architecture & Environment
- **Camera Configuration:** Raylib `Camera3D` focused at grid center $(4.5, 0.0, 4.5)$, Isometric perspective ($Y = 12.5, Z = 10.5$, FOV $= 45^\circ$).
- **Board Material:** Dark obsidian stone slab with carved metallic river lanes (**楚河** / **漢界**) featuring animated glowing dark fluid shaders.
- **Lighting:** Dynamic point lights emitting red and cyan rim lighting across piece edges.

### 5.2 Input Processing Workflow
```
[ Mouse Motion ] ---> [ Raycast Plane Intersection ] ---> [ Target Tile Grid (X, Z) ]
                                                                 |
   +-------------------------------------------------------------+
   |
   +---> Dragging: Lift Y +0.6u, render dynamic drop shadow below.
   +---> Clicking: Highlight valid destination nodes (Green translucent cylinders).
   +---> Capturing Enemy General (with Flying Duel hint): Initiate Arena Combat.
```

---

## 6. Combat Engine & Personified Gel Mechanics

### 6.1 Personified 3D Character Models & Gel Shader System
- **Character Avatar Aesthetics:** Full 3D humanoid warrior models representing each piece.
- **Translucent Subsurface Gel Material:** Models render using a custom **Gel Shader** (Section 9.2) featuring:
  - Internal volume depth attenuation (thick translucent jelly/crystal appearance).
  - High-intensity Fresnel rim light matching team color (Crimson Red / Cyan Black).
- **Emblem Markings:** Floating glowing 3D Chinese Kanji glyphs (e.g., 帥, 包, 傌, 卒) embedded directly into the character's chest core and back plate.
- **Dynamic Character Aura:** Outer particle field emitting team-colored energy wisps.

```
                  +-----------------------------------+
                  |   Personified Humanoid Model      |
                  |                                   |
                  |      ( 帥 / 包 / 傌 Emblem )      |  <-- Emissive Core Glyph
                  |     /                       \     |
                  |    |  Translucent Gel Body   |    |  <-- SSS Gel Shader Pass
                  |     \                       /     |
                  |      +---------------------+      |
                  |      | Outer Glowing Aura  |      |  <-- Fresnel Rim Light
                  +-----------------------------------+
```

### 6.2 Cracking Material Progression
- Defeated pieces show progressive structural damage via dynamic texture blending:
  - $\text{HP} > 75\%$: Clean translucent gel surface.
  - $25\% \le \text{HP} \le 75\%$: Procedural hairline fractures applied via fragment shader mask.
  - $\text{HP} < 25\%$: Deep glowing magma/energy fissures running through character core.

### 6.3 Defensive Win Condition & Field Spawns
- **Defender Win Rule:** If the defending piece survives for **180 seconds (3 minutes)** without dying, the defender wins the combat round. The attacking piece on the board is destroyed and shattered.
- **Jade Healing Orbs:** Spawns every $45.0\text{s}$ at dynamic arena coordinates $(x, z)$. Contact restores $+35\text{ HP}$ instantly.

### 6.4 Aerial Juggling & Air-Stall Physics Mechanics
- **Gravity Scaling:**
  - Standard Gravity: $g_{\text{ground}} = 9.81\text{ m/s}^2$.
  - Airborne Combat Stall Gravity: $g_{\text{air}} = 1.47\text{ m/s}^2$ ($15\%$ normal gravity).
- **Air Hover Window Mechanics:**
  - Hitting an airborne enemy or casting an air attack applies an **Air-Stall Vector** $\vec{v}_{\text{stall}} = (0, 0.2, 0)$, freezing the character inside their specific **Air Hover Time Limit** ($\tau_{\text{hover}}$).
  - Executing aerial basic/special attacks extends hover duration by $\Delta \tau_{\text{extend}}$ without resetting the Double Jump count.

```
  Ground Level  --->  [ Launcher Attack ] ---> Target Launched (Y-Vel +14)
                                                        |
                                                        v
  Air Hover Phase ---> Attacker Double-Jumps ---> [ Air Combo / Air Stall ]
                                                  - Gravity = 1.47 m/s²
                                                  - Hover Window: Tau_hover
                                                        |
                                                        v
  Landing Phase   ---> Air Hover Timer Expires ---> Target Spikes to Floor
```

---

## 7. Combat Statistics & Air Mobility Specifications

### 7.1 Master Kit & Mobility Overview

| Piece | Role | Base HP | Ult Cost | Block Red. | Hold Limit | Air Hover Time ($\tau_{\text{hover}}$) | Airborne Mobility & Air Features |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Soldier** | Fast Foot | 100 HP | 100 Pts | **75%** | 4.0s | **1.8s** | **Standard:** Dual jump, forward air-dash slash. |
| **Advisor** | Tactician | 140 HP | 100 Pts | **75%** | 4.5s | **2.2s** | **Feather Fall:** Descent speed reduced by $50\%$ while hovering. |
| **Elephant** | Fortress Wall | 200 HP | 100 Pts | **85%** | 6.0s | **0.8s** | **Heavy Striker:** Fast fall speed; ground attacks launch enemies high. |
| **Horse** | Skirmisher | 120 HP | 100 Pts | **85%** | 2.5s | **2.5s** | **Air Skirmisher:** Gains 3rd mid-air leap; high horizontal mobility. |
| **Chariot** | Melee Charger| 180 HP | 100 Pts | **90%** | 5.0s | **1.2s** | **Air Spike:** Aerial heavy attacks slam target down to ground. |
| **Cannon** | Ranged Art. | 110 HP | 100 Pts | **80%/50%**| 3.5s | **3.0s** | **Artillery Float:** Maximum air hang-time; shoots downward mid-air. |
| **General** | Commander | 220 HP | 100 Pts | **95%** | 4.0s | **2.0s** | **Aura Float:** Mid-air block negates launchers; stable hover. |
| **Queen** | Flame Duelist| 150 HP | 100 Pts | **70%** | 3.0s | **2.8s** | **Ignited Glider:** Air basic attacks create flame sweeps that suspend enemies. |

### 7.2 Basic Attack Breakdown (Ground & Air Variants)

| Piece | Ground Attack Name | Ground Dmg | Air Attack Name | Air Dmg | Ult Pts | Hover Extension ($\Delta \tau$) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Soldier** | Dao Sabre Slash | 25 dmg | Airborne Dao Flurry | 20x2 dmg | +10 pts | $+0.4\text{s}$ air hover extension. |
| **Advisor** | Dao Sabre Slash | 25 dmg | Diagonal Fan Cut | 22 dmg | +10 pts | Reduces downward fall speed to 0 for $0.8\text{s}$. |
| **Elephant** | Dao Sabre Slash | 25 dmg | Heavy Iron Down-Smash | 35 dmg | +10 pts | Ground-spikes airborne target instantly. |
| **Horse** | Twin Scimitars | 18 dmg/hit | Dual Sky Cross | 15x2 dmg | +7 pts/hit | Dashes forward $1.5\text{ units}$ in mid-air. |
| **Chariot** | Heavy Glaive Cleave | 35 dmg | Spinning Axe Kick | 40 dmg | +12 pts | Zeroes horizontal air velocity instantly. |
| **Cannon** | Hand-Cannon Shell | 40 dir / 20 sp | Air Mortar Bomb | 35 AoE dmg | +15 direct | Recoil lifts Cannon upward $+1.5\text{ units}$. |
| **General** | Imperial Broadsword | 40 dmg | Skyward Cleave | 45 dmg | +15 pts | Launches enemy higher if hit during upward leap. |
| **Queen** | Flame Blade Slash | 30 + 10 burn | Aerial Ignited Arc | 35 + 10 burn| +12 pts | Suspends target in burning vortex for $1.2\text{s}$. |

### 7.3 Special Attack Breakdown

| Piece | Special Attack Name | CD | Dmg | Ult Pts | Mechanic & Secondary Air Effects |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Soldier** | Spear Thrust | 6s | 45 dmg | +20 pts | Shield-piercing forward thrust; usable mid-air as air-dash. |
| **Advisor** | Crossbow Shot | 6s | 40 dmg | +20 pts | Ranged bolt; hitting airborne enemies freezes them in air for $1.0\text{s}$. |
| **Elephant** | Stomp Slam | 7s | 50 dmg | +20 pts | 360° ground slam; launches surrounding enemies into aerial juggle state. |
| **Horse** | Lame Horse Flank | 8s | 40 dmg | +25 pts | Low-profile dash; can be activated in air to sweep diagonally downward. |
| **Chariot** | Iron Charge | 10s| 60 base | +30 pts | Unstoppable forward charge; grabs airborne targets and pins them to walls. |
| **Cannon** | Blast Vault | 9s | 50 trap | +20 pts | Rocket-jumps piece high into air; drops explosive trap on ground. |
| **General** | Command Aura | 12s| 25 dmg | +25 pts | Deflects projectiles; stuns nearby enemies and pops them into air. |
| **Queen** | Dragon's Breath Wave| 7s | 55 dmg | +22 pts | Horizontal flame wave; airborne version sweeps diagonally to floor. |

### 7.4 Ultimate Ability Breakdown

| Piece | Ultimate Name | Cost | Duration | Dmg | Ability Effect & Air Interaction Mechanics |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Soldier** | Fortified Phalanx | 100 | 6s | Buff | +50% Dmg, +30% Move Speed; infinite air hover during combo slashes. |
| **Advisor** | Invincible Barrier | 100 | 4s | Shield | Absolute invulnerability sphere; grants true flight for duration. |
| **Elephant** | Fortress Unbound | 100 | 6s | Buff | Super-armor, taunt aura, +100 HP; ground shockwaves reach infinite height. |
| **Horse** | Galloping Shadow | 100 | 5s | 36 + 30 bleed | High-speed sprint; basic attacks trigger teleporting air strikes. |
| **Chariot** | Siege Engine Overdrive| 100| 4s | 20/tick | Continuous whirlwind charge; pulls airborne enemies into blender zone. |
| **Cannon** | Grand Siege Barrage | 100 | 5s | 75/shell | Anchors in air/ground; fires 3 massive mortar shells breaching all defenses. |
| **General** | Flying General Strike | 100 | Inst. | 110 dmg | Execution dash across arena; ignores blocks, triggers instant screen slice. |
| **Queen** | Infernal Awakening | 100 | 8s | 50 + 20 burn | Flaming sword mode; basic attacks become unblockable 360° air sweeps. |

---

## 8. Battle UI Layout & HUD Architecture

```
+-------------------------------------------------------------------------+
| [HP BAR PLAYER] (Red Gel)                       [HP BAR ENEMY] (Black Gel) |
| [========== 100/100 ==========]  <-- 02:45 -->  [========== 140/140 ==========]|
+-------------------------------------------------------------------------+
|                                                                         |
|                                3D ARENA                                 |
|                                                                         |
|  [AIR HOVER GAUGE: ||||||||  ] (Visible when airborne)                   |
|                                                                         |
+-------------------------------------------------------------------------+
| [ULT ICON] (100/100)                     [BASIC] [SPECIAL] [BLOCK/DASH] |
| Keybind: [R]                              Keybinds: [LMB]   [RMB]   [SHIFT] |
+-------------------------------------------------------------------------+
```
- **Dynamic Low-HP Screen Vignette:** As player HP decreases below $30\%$, a GLSL dark stain vignette overlay darkens screen edges and pulses red.
- **Air Hover Gauge:** Displays floating duration remaining ($\tau_{\text{hover}}$) directly underneath character avatar when airborne.

---

## 9. Complete GLSL Shader Specifications

### 9.1 Shader 1: Dark Cosmic Void Background (`dark_void.fs`)
```glsl
#version 330 core
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_time;
uniform vec2 u_resolution;

void main() {
    vec2 uv = (gl_FragCoord.xy - 0.5 * u_resolution.xy) / u_resolution.y;
    
    // Deep obsidian space base
    vec3 color = vec3(0.015, 0.015, 0.025);
    
    // Ambient floating particle glow
    float dist = length(uv);
    float pulse = 0.05 * sin(u_time * 1.5 + dist * 8.0);
    color += vec3(0.02, 0.05, 0.1) * (1.0 / (dist + 0.5)) + pulse;
    
    // Dark vignette
    vec2 v_uv = fragTexCoord * (1.0 - fragTexCoord.yx);
    float vig = v_uv.x * v_uv.y * 15.0;
    vig = clamp(pow(vig, 0.25), 0.0, 1.0);
    
    finalColor = vec4(color * vig, 1.0);
}
```

### 9.2 Shader 2: Personified Character Subsurface Gel (`gel_character.fs`)
```glsl
#version 330 core
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;

out vec4 finalColor;

uniform vec3 u_viewPos;
uniform vec3 u_teamColor;  // Red (1.0, 0.16, 0.29) or Blue/Cyan (0.0, 0.9, 1.0)
uniform float u_time;
uniform sampler2D u_emblemTexture; // Embedded Xianqi Kanji Glyph Texture

void main() {
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);
    
    // Translucent Gel Subsurface Scattering (SSS) Approximation
    float fresnel = pow(1.0 - max(dot(N, V), 0.0), 2.5);
    vec3 innerGlow = u_teamColor * (0.4 + 0.3 * sin(u_time * 2.0));
    vec3 rimColor = u_teamColor * fresnel * 2.0;
    
    // Sample Embedded Kanji Emblem Glyph
    vec4 emblem = texture(u_emblemTexture, fragTexCoord);
    vec3 emblemGlow = emblem.rgb * u_teamColor * 3.0 * emblem.a;
    
    // Combine translucent gel body + inner SSS + emblem + rim glow
    vec3 baseGel = mix(vec3(0.02, 0.02, 0.04), u_teamColor * 0.3, fresnel);
    vec3 finalRGB = baseGel + innerGlow * 0.5 + rimColor + emblemGlow;
    
    finalColor = vec4(finalRGB, 0.85); // 85% alpha for jelly translucency
}
```

### 9.3 Shader 3: Encircling Flying Duel Target Ring (`target_ring.fs`)
```glsl
#version 330 core
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_time;
uniform vec3 u_ringColor; // Bright Emissive Red (1.0, 0.0, 0.1)

void main() {
    vec2 uv = fragTexCoord - vec2(0.5);
    float r = length(uv);
    
    // Animated dual ring highlight
    float ring1 = smoothstep(0.42, 0.44, r) - smoothstep(0.46, 0.48, r);
    float ring2 = smoothstep(0.36, 0.37, r) - smoothstep(0.38, 0.39, r);
    
    // Rotating dash pattern
    float angle = atan(uv.y, uv.x);
    float pattern = sin(angle * 12.0 + u_time * 6.0);
    
    float alpha = (ring1 * max(pattern, 0.2) + ring2 * 0.5);
    if (alpha < 0.05) discard;
    
    finalColor = vec4(u_ringColor * 2.5, alpha);
}
```

### 9.4 Shader 4: Procedural Fissure Dynamic Damage Shader (`crack_damage.fs`)
```glsl
#version 330 core
in vec2 fragTexCoord;
in vec3 fragPosition;
out vec4 finalColor;

uniform float u_damageRatio; // 0.0 = Intact, 1.0 = Destroyed
uniform sampler2D u_crackNoise;

void main() {
    float noise = texture(u_crackNoise, fragTexCoord * 4.0).r;
    
    // Calculate fissure threshold based on damage ratio
    float crackThreshold = 1.0 - u_damageRatio;
    
    if (noise > crackThreshold) {
        // Glowing magma/energy fissure interior
        float intensity = (noise - crackThreshold) / (1.0 - crackThreshold);
        vec3 glowColor = mix(vec3(1.0, 0.2, 0.0), vec3(1.0, 0.8, 0.0), intensity);
        finalColor = vec4(glowColor * 3.0, 1.0);
    } else {
        discard; // Base gel shader renders underneath
    }
}
```