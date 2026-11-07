# XIANQI: CHAOS - Technical System Architecture & Game Design Spec

## 1. System Architecture & Dual-Plateau Water Environment

### 1.1 Core Engine Dependencies

* **Runtime Environment:** Python 3.12

* **Render Engine:** `raylib` v6.2.0.0 via `pyray` C-FFI bindings.

* **Networking Engine:** `pyenet` (UDP socket communication with dual reliable/unreliable channels).

* **Shader Pipeline:** GLSL ES 330 core (Multi-pass rendering pipeline via `LoadShader()`).

* **Audio System:** Raylib 3D Spatial Audio (`InitAudioDevice()`, `SetAudioStreamBufferSize()`).

### 1.2 Dual-Plateau Board & Dynamic River Environment

* **Global Base Background:** Deep Obsidian Void `#030305` (`RGBA: 3, 3, 5, 255`).

* **Floating Water Board Structure:**

  * The chess board is split physically into two floating wooden plateaus: **Red Side (Territory A)** and **Black Side (Territory B)**.

  * The two plateaus float on a dynamically animated 3D water mesh (`river_water.fs`).

  * **The River Boundary (楚河 / 漢界):** Occupies the central 2-row gap between grid rows $Y=4$ and $Y=5$. Water flows dynamically along the horizontal $X$-axis with normal-mapped surface displacement.

* **3D Board Lighting Setup:** Direct downward-casting **Spotlight** positioned at $(4.5, 14.0, 4.5)$ targeting grid center $(4.5, 0.0, 4.5)$.

  * Spot Inner Cutoff: $25.0^\circ$, Outer Cutoff: $42.0^\circ$.

  * Dynamic Shadow Map Resolution: $2048 \times 2048$ depth texture.

  * Light Color: Warm Sunlight (`RGBA: 255, 242, 220, 255`) paired with cool aquatic reflections from the river (`RGBA: 10, 40, 60, 255`).

* **Surface Textures:** High-definition PBR Wooden Textures:

  * **Red Side Plateau & Pieces:** Polished Aged Rosewood with golden lacquer wood grain.

  * **Black Side Plateau & Pieces:** Dark Smoked Ebony / Aged Walnut with deep-grain normal mapping.

### 1.3 High-Poly 3D Mesh Smoothing Standards

* Subdivided radial profiles ($N \ge 64$ circumferential segments) with rounded edge beveling ($R = 0.08\text{ units}$) for piece geometry.

* Per-vertex normal smoothing ($N_{\text{smooth}}$) and 4x MSAA + FXAA anti-aliasing passes.

---

## 2. Main UI Engine & Borderless Floating Void Interface

### 2.1 Frameless Overlay Architecture

* **UI Bounding:** No bounding cards, borders, or outer framing boxes. UI elements overlay directly onto the dark floating-disc background.

* **Title Layout:** **XIANQI: CHAOS** in massive, bold typography (`Cinzel-Bold.ttf` or `NotoSerif-ExtraBold.ttf`, font size $96\text{pt}$), featuring emissive golden-red gradient fill with multi-drop shadows.

* **Button Styling:** Minimalist text triggers with dynamic hover scaling ($1.10\times$) and emissive glow line indicators underneath (`#FF2A4B` / `#00E5FF`).

```
================================================================================
                           XIANQI: CHAOS  (Massive Bold Emissive Text)
================================================================================


                             [ START LOBBY ]       <-- Frameless Glowing Text Trigger
                             [ JOIN LOBBY ]
                           [ RULES & TUTORIAL ]
                                 [ QUIT ]


( Background: Dark Cosmic Void + Water Surface with 24 Floating 3D Wooden Xianqi Discs )
================================================================================

```

### 2.2 Dark Cosmic Void & Background Disc Physics

* **Floating Discs:** 16–24 circular 3D Xianqi pieces floating in zero-gravity space above the dark water surface.

* **Shader Separation:** Floating background discs use the **Wood PBR Shader** (Section 9.1).

* **Physics:** 2D bounding plane with elastic collisions ($e = 0.95$) and impulse updates:
  

  $$
  v_1' = v_1 - \frac{2 m_2}{m_1 + m_2} \frac{\langle v_1 - v_2, x_1 - x_2 \rangle}{\Vert{}x_1 - x_2\Vert{}^2} (x_1 - x_2)
  $$

---

## 3. 3D Character Avatars & Weapon Specifications

### 3.1 3D Model Asset Pipeline

* **Combat Personification Avatars:** High-poly humanoid 3D models (15,000–35,000 polygons per character) using GLTF 2.0 / OBJ formats with skeletal animation rigs (Mixamo / Synty pipeline compatible).

### 3.2 Individual Piece Weapon Matrix

| Piece | Character Personification Avatar | Weapon Type | Weapon Name & Technical Description | 
| ----- | ----- | ----- | ----- | 
| **帥 / 將** (General) | Imperial Warlord / General | Polearm Sword | **Dragon-Head Guan Dao:** Heavy polearm featuring a curved steel blade with an emissive dragon-mouth hilt. | 
| **仕 / 士** (Advisor) | Court Assassin & Tactician | Dual Daggers & Crossbow | **Twin Jade Daggers & Wrist-Crossbow:** Dual short stilettos for high-speed melee + arm-mounted repeating crossbow. | 
| **相 / 象** (Elephant) | Armored Behemoth Guardian | Heavy Warhammers | **Dual Obsidian Warhammers:** Pair of giant stone/iron blunt hammers capable of shattering ground tiles. | 
| **傌 / 馬** (Horse) | Mobile Cavalry Skirmisher | Dual Scimitars / Lance | **Twin Crescent Scimitars & Charging Lance:** Curved dual blades used for air slashes and dash thrusts. | 
| **俥 / 車** (Chariot) | Heavy Siege Vanguard | Cleaver Glaive | **Heavy Iron Glaive:** Massive two-handed executioner blade built for high-damage wide cleaves. | 
| **炮 / 包** (Cannon) | Bombard Strategist | Hand Mortar Rifle | **Dragon-Mouth Hand Cannon:** Portable siege mortar rifle firing explosive incendiary shells. | 
| **兵 / 卒** (Soldier) | Line Foot Infantry | Dao Sabre & Spear | **Infantry Dao Sabre & Thrust Spear:** Standard steel curved saber paired with a versatile short spear. | 
| **王 / 后** (Queen) | Ignited Valkyrie (Promoted) | Dual Flaming Broadswords | **Blazing Sun Swords:** Dual-wielded broadswords permanently engulfed in dynamic fire/light VFX. | 

---

## 4. Arena Domain Mapping & 3-Map Battle Engine

When two pieces initiate combat on the board, the battle scene dynamically transitions into one of **three custom 3D Fighting Arenas** determined by the engagement grid coordinate $(X, Y)$ (where $X \in [0, 8]$ and $Y \in [0, 9]$):

```
+-------------------------------------------------------------------------------+
|                      BOARD ARENA SELECTION MATRIX                             |
+-------------------------------------------------------------------------------+
| Grid Coordinates                      | Selected Battle Arena                 |
+-------------------------------------------------------------------------------+
| Center Palace Squares:                |                                       |
| Red Palace:   X in [3,5], Y in [0,2]   | --> IMPERIAL PALACE ARENA             |
| Black Palace: X in [3,5], Y in [7,9]   |                                       |
+-------------------------------------------------------------------------------+
| River Boundary Zone:                  |                                       |
| Rows adjacent to/in river: Y in [3,6] | --> RIVERSIDE ARENA                   |
+-------------------------------------------------------------------------------+
| All Other Tiles:                      |                                       |
| Outer flanks, corner rows             | --> BATTLE-SCARRED LAND ARENA         |
+-------------------------------------------------------------------------------+

```

### 4.1 Arena 1: Imperial Palace Arena

* **Trigger Condition:** Battle initiated on any tile within the Red Nine-Palace ($X \in [3,5], Y \in [0,2]$) or Black Nine-Palace ($X \in [3,5], Y \in [7,9]$).

* **Visual Environment:**

  * Grand throne hall with polished black marble floor, red lacquered wooden pillars, and carved dragon motifs.

  * Ambient Lighting: Warm golden torchlight with high reflective gloss on the floor.

* **Arena Interactive Mechanics:**

  * **Destructible Pillars:** 4 corner palace pillars act as solid cover ($HP = 150$). Shattering a pillar sprays wood splinter debris across the hall.

  * **Boundaries:** Closed spatial boundaries with ornate walls. Pinning enemies against palace walls deals $+20$ bonus pin damage.

### 4.2 Arena 2: Riverside Arena

* **Trigger Condition:** Battle initiated on any tile within 1 row of the river gap ($Y \in [3, 6]$ across all columns $X \in [0, 8]$).

* **Visual Environment:**

  * Shallow riverbed and rocky waterbank surrounded by dynamic flowing water currents, floating driftwood, and misty atmospheric fog.

  * Ambient Lighting: Cold cyan/teal water reflections with dynamic caustics casting onto character models.

* **Arena Interactive Mechanics:**

  * **Shallow Water Drag:** Moving through water zones reduces movement speed by $15\%$, but increases electrical/ice skill radius.

  * **Current Slip Vector:** Smooth continuous ground friction ($f = 0.6$ on river stones), enabling extended slide distances during knockbacks.

### 4.3 Arena 3: Battle-Scarred Land Arena

* **Trigger Condition:** Battle initiated on all remaining open board coordinates (flanks, outer wings, forward lines).

* **Visual Environment:**

  * Rugged earthen fortress plateau with scorched earth, wooden barricades, and war banners floating above the dark obsidian void backdrop.

  * Ambient Lighting: High-contrast directional sunlight with long directional shadows.

* **Arena Interactive Mechanics:**

  * **Open Arena:** Maximum maneuvering room ($32\text{m} \times 32\text{m}$ spatial arena).

  * **Earth Crack Debris:** Heavy ground slams create persistent terrain cracks that emit directional dust particles.

---

## 5. Shader Architecture & Domain Separation

Strict domain mapping ensures precise visual separation across all elements:

```
+-------------------------------------------------------------------------------+
|                             SHADER DOMAIN MAP                                 |
+-------------------------------------------------------------------------------+
| Domain 1: Combat Personifications  --> Gel SSS Shader (Section 9.2)           |
| Domain 2: Board & Board Pieces     --> Wood PBR Shader + Spot Shadows (9.1) |
| Domain 3: River Water Surfaces     --> Dynamic Water Shader (Section 9.4)   |
| Domain 4: Weapons & Armor Plates   --> Metallic Anisotropic Shader         |
| Domain 5: Weapon Swing VFX / Trails--> Emissive Trail Ribbon Shader (9.3)    |
| Domain 6: Void Background / UI     --> Dark Void Cosmic Shader (9.5)        |
+-------------------------------------------------------------------------------+

```

1. **Gel SSS Shader:** Applied **exclusively** to the body meshes of the 3D Combat Personification characters.

2. **Wood PBR Shader:** Applied to the 3D floating board plateaus, traditional cylindrical board pieces, and background floating discs.

3. **River Water Shader:** Applied to the central river mesh and surrounding water plane.

4. **VFX Trail Shader:** Applied to generated ribbon meshes following weapon swings.

---

## 6. Dynamic Air Hover Physics & Launch Mechanics

### 6.1 Non-Static Air Movement Philosophy

Airborne characters are **never static**. While hovering, characters dynamically drift, bob with anti-gravity oscillations, and respond continuously to force vectors.

```
                  [ SELF RECOIL LAUNCH ]                      [ ENEMY JUGGLE LAUNCH ]
               (e.g., Cannon Blast Vault)                 (e.g., Elephant Stomp Slam)
                           |                                           |
                           v                                           v
                   Self Y-Impulse +12.0                      Target Y-Impulse +14.0
                           \                                           /
                            +-------------------+---------------------+
                                                |
                                                v
                                    [ DYNAMIC AIR HOVER PHASE ]
                                    - Anti-gravity drift (Sin bobbing)
                                    - Horizontal inertia decay
                                    - Reduced Gravity: g_air = 2.45 m/s²
                                    - Duration: Tau_hover

```

### 6.2 Launch Physics & Forces

1. **Enemy Hit Launchers (Juggle States):**

   * Heavy attacks apply a vertical launch impulse $\vec{J}_{\text{launch}} = (v_x, +14.0\text{ m/s}, v_z)$, initiating an airborne juggle state.

2. **Self-Launch & Recoil Impulses:**

   * Recoil skills apply self-impulse $\vec{J}_{\text{self}} = (-v_x \cdot 0.5, +12.0\text{ m/s}, -v_z \cdot 0.5)$, propelling the attacker upward into air combat.

3. **Air Hover Dynamics & Micro-Oscillations:**

   * Reduced gravity during hover ($\tau_{\text{hover}}$): $g_{\text{air}} = 2.45\text{ m/s}^2$ ($25\%$ of standard gravity).

   * Sinusoidal anti-gravity float offset applied to $Y$-position:
     

     $$
     Y_{\text{float}}(t) = Y_0 + A \cdot \sin(\omega t), \quad A = 0.15\text{ m}, \; \omega = 4.5\text{ rad/s}
     $$

---

## 7. Weapon Visual Effects (VFX) & Trajectory Engine

### 7.1 Ribbon Mesh Trail Engine

* Samples top tip vertex $\mathbf{P}_{\text{tip}}$ and base vertex $\mathbf{P}_{\text{base}}$ every frame ($60\text{ Hz}$).

* Generates continuous ribbon mesh quad strips (12–24 segments) with exponential alpha decay toward the tail.

### 7.2 Weapon Lighting & Attack Arc Geometry

* **Emissive Blade Lighting:** Point lights attached to blade centers ($R = 4.0\text{m}$, dynamic intensity).

* **Slash Arcs & Motion Blur:** High-velocity swings instantiate crescent billboard meshes and write motion vectors to the velocity buffer.

---

## 8. Board Rules, Unbounded General, Duel Hint & Shatter Debris

### 8.1 Expanded Piece Movement Rules

1. **帥 / 將 (General) - Unbounded Movement:**

   * The General is **no longer restricted** to the 3x3 Nine-Palace grid.

   * Moves 1 step orthogonally anywhere on the entire board.

2. **仕 / 士 (Advisor):** Unbounded diagonal movement across the full board.

3. **相 / 象 (Elephant):** Unbounded diagonal 2-step movement; can cross the river onto enemy territory.

4. **兵 / 卒 (Soldier):** Moves forward 1 step before river crossing; moves forward or sideways 1 step after river crossing. Promotes to **Queen** upon reaching the baseline.

5. **俥 / 車 (Chariot) & 傌 / 馬 (Horse) & 炮 / 包 (Cannon):** Standard Chinese Chess movement mechanics.

### 8.2 Targeted Flying General Duel Hint

* When two opposing Generals face each other directly along an unobstructed column:

  1. Duel does **NOT** trigger automatically.

  2. The target enemy General is encircled by a dynamic **Red Target Ring Shader** (Section 9.6) emitting a pulsing red highlight.

  3. Capturing the enemy General directly across the open column triggers an instant **3D Arena Duel**.

### 8.3 Wooden Tile Shatter Debris System

* Upon piece defeat on the 3D board:

  1. The piece shatters into 16–24 physics-driven wooden splinters.

  2. Rigid body impulse equation for splinters:
     

     $$
     \vec{v}_{\text{splinter}} = \vec{F}_{\text{impact}} \times \text{rand}(0.7, 1.3) + \vec{n}_{\text{up}} \cdot \text{rand}(2.5, 6.0)
     $$

---

## 9. Complete Refined GLSL Shader Specifications

### 9.1 Wood PBR & Spotlight Shadow Shader (`wood_pbr.fs`)

```
#version 330 core
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;

out vec4 finalColor;

uniform sampler2D u_albedoMap;   // Wood Grain Texture
uniform sampler2D u_normalMap;   // Wood Normal Map
uniform sampler2D u_shadowMap;   // Spotlight Depth Texture
uniform vec3 u_spotlightPos;     // (4.5, 14.0, 4.5)
uniform vec3 u_viewPos;
uniform vec3 u_tintColor;       // Red Lacquer or Dark Walnut tint

float CalculateShadow(vec4 fragPosLS, vec3 N, vec3 L) {
    vec3 projCoords = fragPosLS.xyz / fragPosLS.w;
    projCoords = projCoords * 0.5 + 0.5;
    if (projCoords.z > 1.0) return 0.0;
    
    float currentDepth = projCoords.z;
    float bias = max(0.005 * (1.0 - dot(N, L)), 0.001);
    
    float shadow = 0.0;
    vec2 texelSize = 1.0 / textureSize(u_shadowMap, 0);
    for(int x = -1; x <= 1; ++x) {
        for(int y = -1; y <= 1; ++y) {
            float pcfDepth = texture(u_shadowMap, projCoords.xy + vec2(x, y) * texelSize).r;
            shadow += currentDepth - bias > pcfDepth ? 1.0 : 0.0;
        }
    }
    return shadow / 9.0;
}

void main() {
    vec3 albedo = texture(u_albedoMap, fragTexCoord).rgb * u_tintColor;
    vec3 N = normalize(fragNormal);
    vec3 L = normalize(u_spotlightPos - fragPosition);
    vec3 V = normalize(u_viewPos - fragPosition);
    
    float diff = max(dot(N, L), 0.0);
    vec3 diffuse = diff * albedo * vec3(1.0, 0.95, 0.85);
    
    vec3 H = normalize(L + V);
    float spec = pow(max(dot(N, H), 0.0), 32.0);
    vec3 specular = vec3(0.4) * spec;
    
    vec3 ambient = albedo * vec3(0.08, 0.06, 0.12);
    
    float shadow = CalculateShadow(fragPosLightSpace, N, L);
    vec3 lighting = ambient + (1.0 - shadow) * (diffuse + specular);
    
    finalColor = vec4(lighting, 1.0);
}

```

### 9.2 Personified Character Gel Subsurface Shader (`gel_character.fs`)

```
#version 330 core
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;

out vec4 finalColor;

uniform vec3 u_viewPos;
uniform vec3 u_teamColor;     // Crimson Red (1.0, 0.16, 0.29) or Cyan (0.0, 0.9, 1.0)
uniform float u_time;
uniform sampler2D u_emblemTex; // Embedded Kanji Glyph Texture

void main() {
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);
    
    float NdotV = max(dot(N, V), 0.0);
    float fresnel = pow(1.0 - NdotV, 3.0);
    
    vec3 innerGlow = u_teamColor * (0.45 + 0.25 * sin(u_time * 3.0));
    vec3 rimGlow = u_teamColor * fresnel * 2.5;
    
    vec4 emblem = texture(u_emblemTex, fragTexCoord);
    vec3 emblemGlow = emblem.rgb * u_teamColor * 4.0 * emblem.a;
    
    vec3 baseGel = mix(vec3(0.02, 0.02, 0.05), u_teamColor * 0.35, fresnel);
    vec3 finalRGB = baseGel + innerGlow * 0.6 + rimGlow + emblemGlow;
    
    finalColor = vec4(finalRGB, 0.85);
}

```

### 9.3 Weapon Trajectory Ribbon Shader (`weapon_trail.fs`)

```
#version 330 core
in vec2 fragTexCoord;
out vec4 finalColor;

uniform vec3 u_trailColor;
uniform float u_intensity;

void main() {
    float headToTailFade = 1.0 - fragTexCoord.x;
    float edgeFade = sin(fragTexCoord.y * 3.14159);
    
    float alpha = pow(headToTailFade, 1.5) * edgeFade;
    vec3 coreGlow = mix(u_trailColor, vec3(1.0), pow(headToTailFade, 4.0));
    
    if (alpha < 0.01) discard;
    finalColor = vec4(coreGlow * u_intensity * 2.0, alpha);
}

```

### 9.4 Dynamic River Water Shader (`river_water.fs`)

```
#version 330 core
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;

out vec4 finalColor;

uniform float u_time;
uniform vec3 u_viewPos;
uniform sampler2D u_waterNormal;

void main() {
    // Dual scroll normal map for flowing current
    vec2 uv1 = fragTexCoord * 4.0 + vec2(u_time * 0.08, u_time * 0.02);
    vec2 uv2 = fragTexCoord * 4.0 - vec2(u_time * 0.04, u_time * 0.06);
    
    vec3 normal1 = texture(u_waterNormal, uv1).rgb * 2.0 - 1.0;
    vec3 normal2 = texture(u_waterNormal, uv2).rgb * 2.0 - 1.0;
    vec3 N = normalize(normal1 + normal2);
    
    vec3 V = normalize(u_viewPos - fragPosition);
    vec3 L = normalize(vec3(0.3, 1.0, 0.4));
    
    // Fresnel reflection term
    float fresnel = pow(1.0 - max(dot(N, V), 0.0), 4.0);
    
    // Water color depth gradient
    vec3 deepWater = vec3(0.02, 0.08, 0.15);
    vec3 shallowWater = vec3(0.05, 0.25, 0.35);
    vec3 waterColor = mix(deepWater, shallowWater, fresnel);
    
    // Specular wave highlights
    vec3 H = normalize(L + V);
    float spec = pow(max(dot(N, H), 0.0), 128.0);
    vec3 specular = vec3(0.8, 0.95, 1.0) * spec;
    
    finalColor = vec4(waterColor + specular, 0.88);
}

```

### 9.5 Dark Cosmic Void Shader (`dark_void.fs`)

```
#version 330 core
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_time;
uniform vec2 u_resolution;

void main() {
    vec2 uv = (gl_FragCoord.xy - 0.5 * u_resolution.xy) / u_resolution.y;
    vec3 color = vec3(0.01, 0.01, 0.018);
    
    float dist = length(uv);
    float pulse = 0.04 * sin(u_time * 1.2 + dist * 6.0);
    color += vec3(0.015, 0.04, 0.08) * (1.0 / (dist + 0.4)) + pulse;
    
    vec2 v_uv = fragTexCoord * (1.0 - fragTexCoord.yx);
    float vig = pow(v_uv.x * v_uv.y * 16.0, 0.22);
    
    finalColor = vec4(color * vig, 1.0);
}

```

### 9.6 Flying General Target Ring Shader (`target_ring.fs`)

```
#version 330 core
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_time;
uniform vec3 u_ringColor;

void main() {
    vec2 uv = fragTexCoord - vec2(0.5);
    float r = length(uv);
    
    float ring1 = smoothstep(0.42, 0.44, r) - smoothstep(0.46, 0.48, r);
    float ring2 = smoothstep(0.36, 0.37, r) - smoothstep(0.38, 0.39, r);
    
    float angle = atan(uv.y, uv.x);
    float rotatingDashes = sin(angle * 10.0 + u_time * 5.0);
    
    float alpha = (ring1 * max(rotatingDashes, 0.3) + ring2 * 0.6);
    if (alpha < 0.02) discard;
    
    finalColor = vec4(u_ringColor * 3.0, alpha);
}

```

---

## 10. Combat Statistics & Air Mobility Specifications

### 10.1 Master Kit & Airborne Launch Specifications

| Piece | Weapon | HP | Ult Cost | Block Red. | Air Hover ($\tau_{\text{hover}}$) | Launch Trigger & Air Physics Mechanics | 
| ----- | ----- | ----- | ----- | ----- | ----- | ----- | 
| **Soldier** | Dao Sabre & Spear | 100 | 100 Pts | **75%** | **1.8s** | **Spear Air Leap:** Special thrust launches self forward-upward $+6\text{ m/s}$. | 
| **Advisor** | Dual Daggers & Crossbow | 140 | 100 Pts | **75%** | **2.2s** | **Feather Float:** Air crossbow hit suspends self and target for $1.0\text{s}$. | 
| **Elephant** | Dual Obsidian Hammers | 200 | 100 Pts | **85%** | **0.8s** | **Ground Launcher:** Stomp slam applies $+14\text{ m/s}$ upward launch impulse to enemies. | 
| **Horse** | Twin Scimitars & Lance | 120 | 100 Pts | **85%** | **2.5s** | **Triple Air Jump:** Can leap 3 times in mid-air; air attacks propel self forward. | 
| **Chariot** | Heavy Cleaver Glaive | 180 | 100 Pts | **90%** | **1.2s** | **Air Spike Slam:** Mid-air heavy strike slams airborne enemies down to floor. | 
| **Cannon** | Hand Mortar Cannon | 110 | 100 Pts | **80%/50%** | **3.0s** | **Blast Vault Recoil:** Cannon blast propels self high into air ($+12\text{ m/s}$ $Y$-impulse). | 
| **General** | Dragon Guan Dao | 220 | 100 Pts | **95%** | **2.0s** | **Skyward Cleave:** Overhead slam launches target into air juggle state. | 
| **Queen** | Dual Blazing Broadswords | 150 | 100 Pts | **70%** | **2.8s** | **Flame Vortex Float:** Air basic attacks generate fire arcs that suspend target in air. | 

### 10.2 Basic Attack Breakdown (Ground & Air Trajectory)

| Piece | Ground Attack Name | Air Attack Name | Air Dmg | Self / Enemy Launch Vector | Hover Ext ($\Delta \tau$) | 
| ----- | ----- | ----- | ----- | ----- | ----- | 
| **Soldier** | Sabre Slash | Airborne Flurry | 20x2 dmg | Neutral drift; extends hover window. | $+0.4\text{s}$ | 
| **Advisor** | Dagger Slash | Sky Crossbow Bolt | 22 dmg | Pauses downward gravity for $0.8\text{s}$. | $+0.8\text{s}$ | 
| **Elephant** | Hammer Cleave | Iron Down-Smash | 35 dmg | Enemy Launch: Spikes airborne target down. | $+0.2\text{s}$ | 
| **Horse** | Twin Scimitar Cut | Dual Sky Cross | 15x2 dmg | Self Launch: Forward air dash $+1.5\text{ units}$. | $+0.5\text{s}$ | 
| **Chariot** | Glaive Chop | Spinning Axe Kick | 40 dmg | Halts horizontal momentum instantly. | $+0.3\text{s}$ | 
| **Cannon** | Mortar Shell | Air Mortar Bomb | 35 AoE | Self Launch: Recoil lifts Cannon upward $+1.5\text{u}$. | $+0.9\text{s}$ | 
| **General** | Guan Dao Slam | Skyward Cleave | 45 dmg | Enemy Launch: Pops target $+4.0\text{u}$ higher. | $+0.6\text{s}$ | 
| **Queen** | Flame Blade Slash | Aerial Ignited Arc | 35 + 10 burn | Traps target in floating flame vortex. | $+0.7\text{s}$ | 

---

## 11. Revision 2 — Board Interaction, Sea Drops, Water & Boot Screen

All Revision 1 systems stay as specified above; this section adds/overrides the following.

### 11.1 Multiplayer Only (No Single-Player Mode)

* The game is **LAN multiplayer only**. There is no local hot-seat / practice / single-player entry point in the UI or CLI.
* Main menu triggers: **START LOBBY**, **JOIN LOBBY**, **RULES & TUTORIAL**, **QUIT**.

### 11.2 Piece Input: Drag & Drop + Click-to-Select

* **Click & select** (retained): click an own piece to select it, then click a highlighted target to move.
* **Drag & drop**: press on an own piece and drag (> 6 px) — the piece lifts and follows the cursor above the board while its legal targets stay highlighted.
  * On release **inside the chessboard boundary**, the player is assumed to want to move: the **nearest legal target** to the release point (world-space distance) is executed. If the piece has no legal target it glides back to its square.
* **Chessboard boundary**: the outer rectangle enclosing both plateaus **including the river gap** between them.

### 11.3 Cast Into the Sea (Out-of-Bounds Drops)

* **Click & select**: with a piece selected, clicking **outside** the chessboard boundary (open sea or empty sky) casts that piece into the sea.
* **Drag & drop**: releasing a dragged piece **outside** the boundary casts it into the sea.
* Casting a piece into the sea is a **full turn action**: the piece is removed permanently and the turn passes. It applies to every piece **including the General** — a General cast into the sea loses the game immediately.
* Only the side to move may cast, and only its own pieces. In multiplayer the action is validated by the host like any move (wire code `D<x><y>`, e.g. `D40`).
* **Drop animation**: the piece arcs to the release point (or past the nearest board edge for remote/click casts), falls with gravity and tumble, and **splashes**:
  * 24–36 **water droplets** burst up and outward and fall back under gravity.
  * Expanding **ripple rings** spread across the water surface at the impact point.
  * Droplets that land on a plateau leave short-lived glossy **puddles** that fade out.
  * The piece sinks slowly beneath the surface and disappears.

### 11.4 Brighter, Less Uniform Sea

* The sea is brighter (deep `≈ (0.035, 0.17, 0.27)`, shallow `≈ (0.09, 0.40, 0.50)`, sky reflection via Fresnel) and must not read as a tiled texture.
* **Vertex waves**: a sum of 8 Gerstner waves with distinct directions, wavelengths (0.9–9.5 u), amplitudes and phases, with amplitude modulated by low-frequency noise so choppiness varies across the surface.
* **Fragment detail**: three normal-map samples at different scales and rotations scrolling in different directions, crest foam and crest subsurface glow driven by wave height, Fresnel sky reflection, spotlight glints and received shadows; radial fade into the void.

### 11.5 Startup Boot Screen (Shader Precompile)

* On launch, a **boot screen** (void background, title, progress line, current step label) is shown before the main menu.
* It loads/compiles every shader, bakes all procedural textures, builds meshes/materials, then **warms up** each pipeline by rendering the board and menu scenes once offscreen so the driver compiles state before gameplay.
* Steps run incrementally (time-budgeted per frame) so the window stays responsive and the progress line animates.

---

## 12. Revision 3 — Battlefields, Precise Drops & Lasting Residue

All Revision 1–2 systems stay as specified; this section adds/overrides the following.

### 12.1 Selectable Battlefield Backgrounds

The plateaus can float over one of three environments. The **host chooses** in START LOBBY (`‹ SEA / SKY / LAVA ›`); the choice is shown to joiners in the lobby list, sent in the match `START` message and applied on both machines. The main-menu backdrop uses the player's last choice (also selectable from the main menu).

| Battlefield | Surface (`y`) | Backdrop | Bounce light | Surface shader |
| ----- | ----- | ----- | ----- | ----- |
| **SEA** (default) | water, `-0.20` | dark cosmic void | aquatic `(10, 40, 60)` | `river_water.fs` (Section 11.4) |
| **SKY** | cloud deck, `-4.5` | bright sky gradient + sun glow | pale sky blue | `sky_clouds.fs` — billowing volumetric-looking cloud sea |
| **LAVA** | molten lava, `-0.35` | ember-red void | molten orange | `lava.fs` — slow churning crust with glowing cracks |

All surfaces share the Gerstner displacement of `water.vs` with a per-environment amplitude/speed scale.

### 12.2 Per-Battlefield Fall Animations

Pieces cast off the board (Section 11.3) animate according to the battlefield:

* **SEA** — splash: droplets, ripple rings, puddles on plateaus, slow sink (Section 11.3).
* **SKY** — the piece tumbles a long way down to the cloud deck, bursts through it in a ring of expanding cloud puffs, then fades into the clouds below.
* **LAVA** — the piece drops into the lava, flares red-hot (emissive glow ramp), throws glowing ember sparks and rising smoke puffs, spreads orange molten ripples, and sinks while charring; sparks landing on a plateau leave short-lived glowing scorch marks.

### 12.3 Precise Drag & Drop (overrides 11.2 release rule)

* On release **inside** the chessboard boundary, a move is executed **only if** the release point is within the snap radius (`0.42` u, less than half a grid step) of a legal target.
* The piece's **own origin square is also a snap candidate**: releasing nearest to (or on) the origin always returns the piece — it never registers as a move to an adjacent legal square.
* Releasing anywhere else on the board returns the piece to its origin (no move, no turn spent).
* **Landing indicator**: while dragging over the board, a pulsing landing reticle marks the exact square the piece will occupy if released now (a legal target), or a dim return marker on the origin when the drop would return it; nothing is marked when the drop would not snap.
* Outside the boundary the Section 11.3 rule still applies: the piece is cast off the board.

### 12.4 Lasting Shatter Residue

* Splinters from defeated pieces (Section 8.3) that come to rest **on a plateau stay there for the rest of the round** (until a new match/rematch resets the board).
* Splinters that fly **off the board** fall into the battlefield and disappear (sink in sea/lava, fall into the clouds).
* Resting residue is merged into one static batched mesh per wood type, so lingering debris does not cost per-splinter draw calls.
