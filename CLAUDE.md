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

---

## 13. Arena Battle UI, Round Rules & Test Arena

The 3D arena duel lives in `src/xianqi/battle/` (round state, HUD, test arena, duel scene and drivers) and `src/xianqi/combat/` (fighters, clash engine). Online, every capture on the board becomes a networked duel (Section 15).

For development, the same duel also runs in a **sandbox** against a sparring AI. The sandbox is not reachable from the menus, which keeps Section 11.1 (multiplayer only) intact:

```
python main.py --battle-sandbox general:queen [--battlefield sea|sky|lava]
```

* Piece names follow the asset pipeline (`general`, `advisor`, `elephant`, `horse`, `chariot`, `cannon`, `soldier`, `queen`).
* The battlefield defaults to the player's preferred one (Section 12.1).
* The smoke tour (`main.py --smoke DIR`) ends with sandbox shots `15`–`22`.
* Stats come from `game/kits.py` (single source of truth) via `battle/data.py`, and arena selection from `game/arena.py`.

### 13.1 Battle HUD Layout (`battle/hud.py`)

The HUD follows the board HUD's frameless house style (Section 2.1, `ui/widgets.py`): text floats over the scene, the serif title face is used for numbers, labels are spaced capitals in `TEXT` / `TEXT_DIM` / `TEXT_FAINT`, glow lines run crimson → cyan, and gold inlay rings are borrowed from the pieces. The top and bottom rows have **no bar backgrounds**. Wherever there is no HUD element, the 3D arena shows through.

```
+---------------------------------------------------------------------------------+
| [GLYPH NAME ROLE]                                            [ROLE NAME GLYPH]  |
| [HP BAR PLAYER] (Red Gel)            02:45            [HP BAR ENEMY] (Black Gel)|
| [========== 100/100 ==========]   ARENA NAME    [========== 140/140 ==========] |
|                                                                                 |
|                         3D ARENA (transparent HUD regions)                      |
|                                                                                 |
| [ULT ICON]  ULTIMATE                  BASIC    SPECIAL   BLOCK      DASH        |
|   ( Q )     (100/100)                 [LMB]     [E]      [RMB]     [SHIFT]      |
+---------------------------------------------------------------------------------+
```

* **HP Gel Bars:** The player bar uses Red Gel, anchored left. The enemy bar uses Black Gel, anchored right and draining toward the right edge. Both have a gold inlay rim and a team-colored glow. Each bar has a glossy highlight band, drifting suspended bubbles, a bright meniscus at the fill edge and a centered `HP/MAX` readout. Taking damage flashes the bar white and leaves a white "ghost" trail that holds for 0.45s, then drains. Below 30% HP the bar rim pulses.
* **Fighter Header:** Above each bar: piece glyph (兵/卒…), piece name and role (`ATTACKER` / `DEFENDER`).
* **Round Timer (center):** `MM:SS` countdown from `03:00` in the serif title face. Its glow is cyan, turns gold at ≤ 30s, and turns red and pulses at ≤ 10s. A crimson→cyan glow line sits beneath it, followed by the arena title (e.g. `RIVERSIDE ARENA`).
* **Ultimate (bottom-left):** A gold-ringed medallion (styled like a piece) with a charge arc (`points / ult_cost`) and a `pts / cost` readout. When full, the arc turns gold and the medallion glows and pulses. Keybind `[Q]`.
* **Abilities (bottom-right):** `BASIC [LMB]`, `SPECIAL [E]`, `BLOCK [RMB]`, `DASH [SHIFT]`, each a gold-ringed medallion with a line-art icon. Block and dash are reserved (dim, marked *SOON*, Section 15.5).
  * The keybind keycap is **overlaid on top of the icon**.
  * During cooldown the keycap is **replaced by the remaining time `X.X`** (seconds, 1 decimal). A dark radial sweep unwinds clockwise as the cooldown elapses.
  * A ready ability has a glow line underneath. Pressing it flashes the medallion white. Pressing it while still on cooldown flashes a red ring.
* **Toasts and result:** the board's `Toasts` widget (`CLASH`, `JADE ORB`, `+35 HP`). The result overlay matches the board's game-over overlay (`VICTORY` / `DEFEAT` glow text, reason, glow line).
* **Scaling:** `ui_scale()` (1600×900 reference), like the rest of the UI.

### 13.2 Dynamic Low-HP Screen Vignette (`low_hp_vignette.fs`)

* As player HP drops **below 30%**, a full-screen GLSL pass darkens the screen edges with an organic, fbm-noise "dark stain" and pulses red with a heartbeat rhythm.
* Intensity ramps from `0.45` (just below 30%) to `1.0` (near 0 HP) and eases in and out (no popping). The stain creeps inward and the heartbeat speeds up (3.0 → 7.5 rad/s) as HP falls.

### 13.3 Defensive Win Condition & Field Spawns (`battle/state.py`)

* **Defender Win Rule:** If the defending piece survives for **180 seconds (3 minutes)** without dying, the defender wins the combat round. The attacking piece on the board is destroyed and shattered (`BattleResult.DEFENDER_SURVIVED`).
* KO resolution: defender HP 0 → `ATTACKER_WINS`; attacker HP 0 → `DEFENDER_WINS`.
* **Jade Healing Orbs:** One orb spawns every **45.0s** at random arena coordinates $(x, z)$, at least 3m inside the boundary, with at most 3 active at once. Contact restores **+35 HP** instantly. A fighter within 0.9m of an orb (planar distance) collects it via `BattleState.collect_orb()`.
* A result overlay shows VICTORY or DEFEAT with the reason. `[ENTER]` restarts the round and `[ESC]` exits.

### 13.4 Cracking Material Progression (`gel_character.fs`)

Damaged pieces show progressive structural damage on the character gel. It is driven by the `u_hpRatio` uniform and a 3D Voronoi crack network sampled in bind-pose object space, so the cracks stick to the body while it animates:

* $\text{HP} > 75\%$: Clean translucent gel surface.
* $25\% \le \text{HP} \le 75\%$: Procedural hairline fractures applied via fragment shader mask.
* $\text{HP} < 25\%$: Deep glowing magma/energy fissures running through character core.

On death the gel dissolves (`u_shatter` 0→1 discards cells with a glowing edge), team-colored gel fragments burst out, and the weapons drop and clatter onto the floor.

### 13.5 General Test Arena (`battle/arena_view.py`)

Until the three Section 4 arenas are built, every `Arena` renders the **general test arena**, built from the board's own materials so the duel reads as the same world:

* **Slab:** a 32m × 32m wooden plateau (1.2m thick, bevelled), split like the board into a **rosewood half** (the player's side) and an **ebony half**. It uses the Wood PBR shader with the baked `plateau_red` / `plateau_black` grain (tiled 4×).
* **Gold inlay** (same gold as the board lines):
  * a double border and a seam between the halves;
  * a double duel circle at the centre;
  * the board's position marks every 4m;
  * crimson / cyan spawn rings at $x = \mp 2.2\text{m}$ (close-quarters start);
  * each fighter's piece glyph inlaid in its half;
  * the arena title near the front edge.
* **Battlefield:** the slab floats over the selected battlefield (SEA / SKY / LAVA surface + backdrop, Section 12.1), fading out radially from the arena centre.
* **Light:** the board spotlight is re-centred on the arena and raised to 22m so its cone covers the slab. Fighters, armor and weapons render into its shadow map, so they cast real spotlight shadows; the spotlight is restored when leaving the sandbox.
* **Camera:** third person behind the local fighter (Section 15.5), plus the clash shake offset (Section 14.6).
* **Jade Orbs:** glowing jade spheres with a ground ring.

### 13.6 Placeholder Tuning & Debug Keys

* Placeholder cooldowns until the per-piece kits exist: BASIC 0.6s, SPECIAL 6.0s (DASH 2.0s, reserved). Both fighters start with an empty ultimate gauge.
* Ult gain, per side: +12 per hit dealt, +6 per hit taken.
* Player controls: Section 15.5.
* Sandbox debug keys: `1/2` damage player/enemy (−15), `3/4` heal (+15), `U` +25 ult, `O` spawn orb, `T` skip 30s, `B` toggle the sparring AI, `C` synced clash test (both fighters start Light 1 on the same frame, 1.5m apart), `G` show weapon OBBs and hurt spheres, `F1` toggle the help line, `ENTER` rematch after the result.

### 13.7 Implementation Notes

* **Shader swaps on cffi structs:** a cffi struct field such as `material.shader` is a **live view** into the material, not a copy. When temporarily swapping material shaders (e.g. for the skinned depth pass), keep the `ShaderProgram` objects and restore from them. Storing `material.shader` and writing it back restores nothing.
* **`RL_*` macros:** `raylib.rl` does not expose the `RL_*` rlgl macros (e.g. `RL_QUADS`); take them from `pyray`.
* **Glyph font coverage:** `fonts.glyph` only contains the piece and river characters. Any other CJK text drawn with it falls back to garbage glyphs.

---

## 14. 3D Character Pipeline, Weapon Physics & Combat VFX

*Merged from `Combat Physics Specs.md`. Everything here is implemented. "Impl." notes record where the implementation differs from or extends the original spec.*

### 14.1 Blender MCP Automated Pipeline (`tools/blender/`)

```
+-----------------------------------------------------------------------------------+
|                        BLENDER MCP UNIFIED PIPELINE                               |
+-----------------------------------------------------------------------------------+
| 1. Base Metarig        --> Standard 54-Bone Humanoid Skeleton (glTF 2.0 layout)   |
| 2. Animation Library   --> Clean Animation-only `.glb` files (No mesh data)       |
| 3. Shared Base Mesh    --> Neutral Human Topology with Vertex Weight Skinned Rig  |
| 4. Piece-Specific Mesh --> Custom Geometry Scale + Accessory Attachments          |
| 5. Socket Rigs         --> Weapon Sockets + Secondary Physics Chains              |
+-----------------------------------------------------------------------------------+
```

All assets are generated by scripts, so they can be regenerated at any time:

* **Through the Blender MCP addon** (`addon.py`, socket `localhost:9876`): exec `tools/blender/run_step.py` via the `execute_code` command with `XQ_STEP` set. All work happens in a dedicated `XQ_Pipeline` scene; the user's own scene is never touched.
* **Headless:** `blender -b --python tools/blender/run_step.py -- all`
* **Steps:** `rig` → `bodies` → `anims` → `export` (`all` runs every step).
* **Modules:** `xq_rig.py` (armature), `xq_body.py` (meshes and morphs), `xq_anims.py` (clip authoring and baking), `xq_weapons.py` (weapons and metadata), `xq_export.py` (glTF and manifest).
* **Output:** `assets/blender/xianqi_characters.blend` keeps a saved copy of the generated source scene.

**Blender-side convention:** Z up, characters face −Y, character LEFT = +X, rest pose = T-pose, height ≈ 1.80m. The glTF exporter converts to raylib's +Y up, and **characters face +Z in raylib** (glTF asset convention; the runtime yaws them as needed).

### 14.2 Unified 54-Bone Armature (`xq_rig.py`)

The armature is identical on every piece, so every clip plays on every model (raylib `IsModelAnimationValid` passes for all 8 × 22 combinations).

* `Root → Hips → Spine_01 → Spine_02 → Chest → Neck → Head (→ Jaw)`
* `Chest → Clavicle_L/R → UpperArm_L/R → LowerArm_L/R → Hand_L/R → WeaponSocket_L/R`
* `Hips → Thigh_L/R → Calf_L/R → Foot_L/R → Toes_L/R`
* Fingers per hand: `Thumb_01-03`, `Index_01-03`, `Middle_01-03`, `Ring_01-03`, `Pinky_01-02`
* **Bone budget:** 25 core + 1 Jaw + 2 × 14 finger bones = **54**.
* **Non-deforming bones:** `Root` and the `WeaponSocket` bones.
* **Socket frame:** `WeaponSocket` bones point forward out of the closed fist. A weapon authored with its grip at the origin and its blade along Blender −Y sits correctly in the hand at rest.

### 14.3 Base Mesh & Piece Morphs (`xq_body.py`)

* **Base mesh:** a Skin-modifier body over a joint graph matching the rig, subdivided and decimated to **≈8.5–9.4k faces**, smooth shaded.
* **Skinning:** bone-heat automatic weights, with a deterministic distance-to-bone-segment fallback when bone heat fails (it does on the Elephant's bulky mesh). **4 influences max** per vertex, normalized.
* **Two skinned meshes per character:** `<Piece>_Body` (material `XQ_Gel` → Gel SSS shader) and `<Piece>_Armor` (rigid accessories, each part weighted 100% to one bone, material `XQ_Armor` → metallic shader).
* **Proportions:** set by mesh girth only, so the skeleton never changes. Height differences are a uniform draw-time `model_scale` (`manifest.json`).

| Piece | Girth / torso / limbs | `model_scale` | Accessories | Body chains |
| --- | --- | --- | --- | --- |
| General | torso 1.15× | 1.0 | ornate pauldrons, helm with crest, chest plate | `Bone_Cape_01..04` (Chest) |
| Elephant | 1.11× (1.5/1.35), torso and limbs 1.08× | **1.35** | heavy pauldrons, chest plate, belt plates | — |
| Horse | 0.95× | 1.0 | greaves, bracers | `Bone_Sash_01..03` (Hips) |
| Advisor | 0.88× slender | 1.0 | silk sleeves, scholar cap | `Bone_Sleeve_L/R_01..03` (LowerArm) |
| Queen | 0.95× athletic | 1.0 | pauldrons, crown halo (Head) | `Bone_Sash_L/R_01..03` (Hips) |
| Chariot | 1.06×, torso 1.05× | 1.0 | pauldrons, chest plate | — |
| Cannon / Soldier | base | 1.0 | bandolier + helmet / conical helmet | — |

### 14.4 Animation Library (`xq_anims.py`, Spec §3)

* **Authoring:** clips are authored on an IK control rig and baked (`nla.bake`, visual keying) to plain FK keys. That rig has hand targets (wrist position + blade direction + palm normal), foot targets with poles, and FK hips/spine/chest/head plus a finger-grip curl.
  * Hand targets are authored chest-relative but are **not parented to the Chest bone**. That parenting creates an armature↔empty dependency cycle, and the bake would read stale targets.
* **Export:** one **animation-only GLB per clip**: armature + skin, no mesh, no materials, 60 Hz forced sampling.
  * Paths: `assets/anims/<family>/Anim_*.glb`.
  * raylib 6.2 loads these with `LoadModelAnimations` (54 bones, valid against every character).
* **Two weapon families** share the 10 clip names (Impl.: the spec asks for bespoke clips per weapon; families are the first step toward that):
  * `dual`: one-handed or dual weapons (Soldier, Advisor, Elephant, Horse, Queen).
  * `polearm`: two-handed; `WeaponSocket_R` holds the weapon and the left hand rides the shaft 0.38m behind (General, Chariot, Cannon).

| Clip | Frames (dual / polearm) | Loop | Active hit frames (dual / polearm) |
| --- | --- | --- | --- |
| `Anim_Idle` | 120 | ✓ | — |
| `Anim_Run` | 40 | ✓ | — |
| `Anim_Attack_Light_01` (horizontal slash) | 30 / 32 | | 7–15 / 8–17 |
| `Anim_Attack_Light_02` (diagonal slash / polearm thrust) | 30 | | 8–17 / 9–18 |
| `Anim_Attack_Heavy` (overhead slam) | 54 / 56 | | 18–28 / 20–30 |
| `Anim_Special_Launch` (crouch → upcut, self airborne) | 48 | | 14–22 |
| `Anim_Air_Hover_Attack` (legs tucked flurry) | 40 | ✓ | 3–11, 23–31 / 5–13, 25–33 |
| `Anim_Block_Hold` | 30 | ✓ | — |
| `Anim_HitStop_Recoil` | 16 | | — |
| `Anim_Shatter_Death` | 72 | | — |

### 14.5 Weapons, Sockets & Secondary Physics (`xq_weapons.py`, `character.py`, `verlet.py`)

* **Authoring:** each weapon **part** is a rigid GLB (`assets/models/weapons/W_<piece>_<part>.glb`) authored in its socket's bind frame: grip at the origin, blade along −Y (Blender), and the cutting edge toward −X (right hand). Left-hand parts are X-mirrored.
* **Materials:** procedural PBR stand-ins named after the Poly Haven assets (`PH_metal_plate_02`, …).
  * Impl.: the addon's Poly Haven integration is switched off. Enable it in the *MCP for Blender* panel to swap in real textures.
* **Placement:** at runtime, $M_{\text{part}} = R(\text{steps}) \cdot T(\text{head}+\text{offset}) \cdot (\text{Bind}^{-1}_{\text{bone}} \cdot \text{Pose}_{\text{bone}}) \cdot M_{\text{world}}$.
* **Off-socket parts:** the Advisor's wrist crossbow rides `LowerArm_L` and the Horse's lance is slung on `Chest`.

| Piece | Parts (socket) | Material stand-ins | Secondary chain | Behaviour |
| --- | --- | --- | --- | --- |
| 帥/將 | Guan Dao (R) | `metal_plate_02`, `wood_lacquer`, `engraved_gold` | `GuanDao_Tassel_01..03` | spring-damper silk tassel |
| 仕/士 | Daggers (R, L) + wrist crossbow (`LowerArm_L`) | `jade_ornament`, `steel_black` | `Dagger_Chain_01..02` | hinge chain |
| 相/象 | Warhammers (R, L) | `rock_boulder_01`, `rough_iron`, `leather_straps` | `Hammer_Ribbon_01..04` | soft trailing cloth |
| 傌/馬 | Scimitars (R, L) + lance (`Chest`) | `damascus_steel`, `leather_straps` | `Lance_Banner_01..03` | wind sway |
| 俥/車 | Glaive (R) | `dark_metal_scratched`, `bronze` | `Glaive_Ring_01..05` | ring clatter along blade spine |
| 炮/包 | Hand Mortar (R) | `cast_iron`, `brass_ornate`, `wood_lacquer` | `Cannon_Fuse_01..03` | burning fuse wiggle + spark |
| 兵/卒 | Dao sabre (R) + short spear (L) | `worn_steel`, `bamboo_wood` | `Spear_Pendant_01..02` | pendulum |
| 王/后 | Broadswords (R, L) | `emissive_lava`, `engraved_gold` | `Blade_Flame_Nodes_01..06` | flame particle nodes |

* **Secondary "bones" as Verlet chains:** these are exported as node chains in `manifest.json` (weapon-local, or bind-pose model space for body chains) and simulated at runtime. The rigid weapon meshes need no skinning:

$$
\mathbf{x}_{i}(t + \Delta t) = 2\mathbf{x}_{i}(t) - \mathbf{x}_{i}(t - \Delta t) + \mathbf{a} \cdot \Delta t^2, \qquad \mathbf{C}(\mathbf{x}_i, \mathbf{x}_j) = \|\mathbf{x}_i - \mathbf{x}_j\| - L_0 = 0
$$

  * Node 0 is pinned to the animated anchor each frame.
  * Each behaviour tunes gravity, damping, stiffness toward the rest shape, wind sway (driven by anchor velocity) and jitter.
  * Chains are rendered as ribbons (cape, sash, sleeve, banner, hammer ribbon), segments with a tuft or pendant, rings, a fuse spark, or flame billboards.
* **`assets/models/manifest.json`** (the runtime contract) holds: the bone list and rest heads/tails, the clip table (file, frames, fps, loop), per-piece model, family, `model_scale`, weapon parts and body chains, and per-part attach bone, offset, blade base/tip, OBB, chains and muzzle.

### 14.6 Weapon Clash Engine, Hit-Stop & Hits (`engine.py`, `obb.py`, Spec §5)

```
                   [ ATTACK ANIMATION FRAME ]
                               |
            [ WEAPON A OBB  ∩  WEAPON B OBB ]  (both inside active hit frames)
               +---------------+---------------+
               | YES                           | NO
    [ WEAPON CLASH TRIGGERED ]        [ NORMAL HIT / BLOCK ]
    - Hit-Stop Freeze: 0.08s          - OBB vs hurt spheres (Hips→Chest→Head)
    - Recoil Impulse after freeze     - block: x (1 - block reduction) when facing
    - Spark flash + flash light       - hit-stop 0.045s, spark streaks, small shake
    - Camera shake + synthesized clang
```

* **OBBs:** each weapon OBB $\{\mathbf{C}, \mathbf{u}_0, \mathbf{u}_1, \mathbf{u}_2, e_0, e_1, e_2\}$ is rebuilt every frame from the part matrix. $\mathbf{u}_0$ is the blade axis, $\mathbf{u}_1$ the edge and $\mathbf{u}_2$ the flat. The extents come from the blade segment + 3cm, scaled by `model_scale`.
* **Clash test:** the Separating Axis Theorem over 15 axes. The contact point is the midpoint of the mutual closest points.
* **Clash response:**
  * Hit-stop $\tau_{\text{freeze}} = 0.08\text{s}$ on both fighters (animation and motion frozen).
  * Camera shake $\mathbf{p}_{\text{cam\_offset}} = \mathbf{n}_{\text{random}} \cdot A \cdot e^{-kt}$ with $A = 0.12\text{m}$ and $k = 25$.
  * When the freeze ends: $\mathbf{v}_{\text{recoil}} = -\hat{\mathbf{d}}_{\text{attack}} \cdot 3.5 + \mathbf{n}_{\text{up}} \cdot 1.0$, then a **0.15s stun** (the `Anim_HitStop_Recoil` clip).
  * Only one clash is allowed per attack pair.
* **Clang:** synthesized at startup (inharmonic decaying partials, `audio.py`) because there are no audio assets yet. It is silent when the audio device is unavailable.
* **Launches:**
  * The launcher applies enemy $+14$ m/s and self $+12$ m/s ($\vec{J}_{\text{self}} = (-v_x \cdot 0.5, +12, -v_z \cdot 0.5)$).
  * General and Elephant heavies also launch.
  * Chariot and Elephant air hits spike airborne targets down ($v_y = -12$).
  * Queen air hits extend the target's hover (flame vortex).
  * Advisor bolts suspend the target for 1.0s.
* **Air physics (Section 6):** hover uses $g_{\text{air}} = 2.45$ for the piece's $\tau_{\text{hover}}$, with a sinusoidal float ($A = 0.15$, $\omega = 4.5$) and horizontal inertia decay. Air-attack windows extend the hover by $\Delta\tau/2$ per window. The Horse gets three air jumps; the Advisor's air attacks pause gravity.

### 14.7 Weapon VFX & Persistent Element Shaders (`vfx.py`, Spec §4 / §6)

| Effect | Trigger | Implementation |
| --- | --- | --- |
| Weapon trail ribbons | all socket weapons while attacking | 18-sample tip/base quad strip, `weapon_trail.fs` (§9.3), per-piece color, additive |
| **Queen** blazing swords + ground burn | attacks; vertical tip raycast, $\text{tip}_y < 0.3\text{m}$ | burn decal $R = 1.2\text{m}$, $\tau = 3.0\text{s}$, **10 DPS** to enemies inside (planar, $y < 0.5$), burning aura embers, `burn_decal.fs` with a Perlin noise texture; emissive lava blades + flame nodes |
| **General** dragon wind arc | Light 1/2, Heavy first active frame | crescent quad strip expanding forward at $v = 18\text{ m/s}$ for 0.45s, `dragon_arc.fs` (edge glow + scrolling scale noise) |
| **Cannon** muzzle flash & smoke | each attack's first active frame | flash light $I = 25$, RGB $(1.0, 0.6, 0.2)$, 0.08s; smoke burst; explosive shell projectile (20 m/s, AoE explosion; air bomb 35 dmg) |
| **Horse** gale refraction | while scimitars are in active frames | screen-space ripple quads sampling the scene render texture, `gale_refraction.fs` with a flow normal map generated from noise |
| **Elephant** tectonic shockwave | Heavy / Launch impact | expanding raised ground ring, stone splinters, dust; 3m ground hit radius; camera shake |
| **Advisor** shadow blur & tracers | dagger lunges / air + launch | translucent after-image redraws (`u_ghost`); cyan crossbow bolts (32 m/s, 22 dmg) |
| **Soldier** piercing focus light | Light 2 / Launch | additive cone beam from the spear tip to the target chest + weak-point ring |
| Clash spark | weapon clash | camera-facing quad, `clash_spark.fs` (§6.2), 28 spark streaks |

* **Flash point light:** one dynamic light (the strongest active flash, $R = 4\text{m}$) is fed to the gel and metal shaders as `u_pointPos/u_pointColor/u_pointIntensity`.
* **Render texture only when needed:** the scene renders into a render texture only while gale ripples are alive (refraction needs the scene as a texture). Otherwise it draws straight to the MSAA backbuffer.

### 14.8 Runtime Shaders (Domain map, Section 5)

* **`skinned.vs`:** GPU skinning. raylib 6 uploads `boneMatrices[]` automatically; the shader reads the `vertexBoneIndices`/`vertexBoneWeights` attributes and outputs the bind-pose `fragLocalPos` for stable crack mapping.
* **`skinned_depth.vs`:** the skinned variant of `depth.vs` for the spotlight shadow pass.
* **Shared lighting:** `gel_character.fs` and `metal_aniso.fs` use the **board's lighting model** from `wood_pbr.fs`, so characters and weapons sit in the same light as the wood. That means the warm spotlight cone, 3×3 PCF shadow map and battlefield bounce light, set through `Spotlight.apply()`, plus a soft spot fill so vertical surfaces read under the overhead light.
* **`gel_character.fs`:**
  * Section 9.2 gel + cracking progression (13.4) + hit flash + shatter dissolve + ghost mode + clash flash light.
  * **Emblem:** the piece's own glyph inlay texture (`RenderAssets.glyph_tex`) is projected onto the chest in bind-pose space and glows in the team color.
* **`metal_aniso.fs`:** weapons and armor. Kajiya-Kay-style anisotropic highlight + lacquer clear-coat glint; `u_metallic` comes from the glTF metalness; emissive flicker on lava materials.
* **`weapon_trail.fs` (Section 9.3), `clash_spark.fs`, `burn_decal.fs`, `gale_refraction.fs`:** taken from the specs (the gale shader is masked to soft circular screen ripples).
* **`dragon_arc.fs`, `soft_particle.fs`, `low_hp_vignette.fs`:** additional shaders.
* **House conventions:** all of these use `#version 330`, raylib's default vertex stage for VFX quads, and `render.gl.ShaderProgram`.

### 14.9 Runtime Modules

* **`src/xianqi/render/characters.py`:**
  * `CombatAssets`: manifest, shared clips per family, combat shaders, cached weapon models.
  * `CharacterRig`: per-fighter model, crossfaded playback (`UpdateModelAnimationEx`, 0.12s), bone deltas, weapon matrices, Verlet chains, OBBs, hurt spheres, the shadow depth pass, weapon drop on death.
* **`src/xianqi/render/combat_vfx.py`:** `VFXSystem` (trails, sparks, decals, arcs, smoke, shockwaves, projectiles, ghosts, gale).
* **`src/xianqi/combat/fighter.py`:** `Fighter` state machine (`IDLE/RUN → LIGHT_1 → LIGHT_2`, `HEAVY`, `LAUNCH → AIR_ATTACK`, `AIRBORNE`, `BLOCK`, `RECOIL`, `DEATH`), attack specs (active windows, damage, launches), and launch/hover physics. Players face where the mouse aims; the sparring AI auto-faces its opponent. Also snapshot pack/unpack and the remote-puppet step used by the network client.
* **`src/xianqi/combat/engine.py`:** clash and hit resolution, piece VFX hooks, projectiles, burns, death shatter, `CameraShake`.
* **`src/xianqi/combat/verlet.py`, `obb.py`, `mathx.py`, `audio.py`:** pure helpers.
* **`src/xianqi/battle/scene.py`:** `DuelScene`, a regular `core.scene.Scene` used for both networked duels (`DuelScene.networked`) and the sandbox (`DuelScene.sandbox`). It runs the board's shadow pass (`prepare_world`) and mirrors `render_world`'s pass order. When gale ripples are alive it renders the world offscreen in `prepare_world`, so refraction also works with FXAA on.
* **`src/xianqi/battle/duel.py`, `camera.py`:** the duel simulation and its local / host / client drivers (Section 15.3), and the third-person camera (Section 15.5).
* **Performance:** about 2.5–3.5ms per frame for two fighters with VFX at 1280×720 (median, Windows desktop).

### 14.10 Verification Checklist

```
+-----------------------------------------------------------------------------------+
|                        VERIFICATION & TESTING PROTOCOL                            |
+-----------------------------------------------------------------------------------+
| [x] Rig Uniformity      : All 8 piece models load & animate via the 54-bone rig   |
|                           (16 board pieces = 8 models x 2 team gel colors)        |
| [x] Animation Export    : .glb clips load without mesh data (IsModelAnimationValid)|
| [x] Secondary Physics   : Verlet chains drive tassels / capes / rings / fuses     |
| [x] Weapon Clash Event  : SAT OBB test -> 0.08s hit-stop, sparks, shake, recoil   |
| [x] Queen Fire Trail    : Flame trails spawn ground decals dealing 10 DPS AoE     |
| [x] Arena Shaders       : Decals, spark flashes, gale refraction well within 60fps|
+-----------------------------------------------------------------------------------+
```

---

## 15. Revision 4 — Networked Arena Duels, Third-Person Combat & Fixes

All earlier sections stay as specified; this section adds/overrides the following. The netcode follows the PyENet rules of `SPECS.md` Section 3: a host-authoritative 60 Hz simulation, snapshots on the unreliable channel, skills and hits on the reliable channel, client prediction with reconciliation, and lag-compensated hit checks.

### 15.1 Every Capture Is a Duel

* **Duel trigger:** every legal capture becomes a 3D arena duel, including a Flying General capture. The Section 8.2 target ring stays a hint only: nothing triggers until a player actually makes the capture.
* **Host validation:** the host validates the capture but does **not** apply it. It answers with `DUEL_START`, and both machines suspend the board scene, which keeps the link open, and open `DuelScene`. The guest never predicts captures.
* **Outcome:** the duel decides the capture.
  * Attacker wins: the capture happens. Move code `fxfytxty`.
  * Attacker loses: the attacker is removed, the defender keeps its square, and the move code is `fxfytxtyL`. Replays and state hashes stay deterministic.
* **No board clock:** players take as long as they like.
* **Return:** after the verdict (shown for 3.2 s) both machines return to the board. The capture plays out or the attacker shatters, and **the turn passes to the other side regardless of who won** (the normal alternation).
* **Offline harness:** the offline `LocalLink` test harness still resolves captures instantly.

### 15.2 Fixes

* **Sea through the wood:** the Gerstner sea (amplitude up to about 0.35 m, surface at −0.20 m) used to crest through the plateaus.
  * `water.vs` now has calm zones, `u_calmRect[3]`. Waves fade to flat inside and within 1.4 m around each plateau rectangle (`RenderAssets.set_calm_rects`).
  * The board uses both plateaus; the duel uses the 32 m arena slab.
* **Menu discs spinning ever faster:** collisions added a fixed, unsigned spin kick that never decayed, so idle menus spun discs faster and faster.
  * The kick is now signed by the tangential contact velocity.
  * Spin relaxes back to each disc's own drift (0.6 /s) and is clamped to ±2.5 rad/s.
* **Smoke screenshots:** `App.frame` flushes the 2D batch before `load_image_from_screen()` so captures include the last HUD draws.

### 15.3 Duel Netcode (`battle/duel.py`, `net/link.py`, protocol v3)

| Message | Dir | Channel | Rate | Payload |
| --- | --- | --- | --- | --- |
| `d_start` | h→c | reliable | once (re-sent on resume) | duel id, capture code, ply, seed, battlefield |
| `d_ready` | c→h | reliable | until `d_go` | guest assets loaded |
| `d_go` | h→c | reliable | once | the 3 s countdown starts |
| `d_in` | c→h | unreliable | 60 Hz, every phase | seq, move dir, facing yaw, **cumulative press counters** (basic / special / ultimate / jump / dash), block held |
| `d_snap` | h→c | unreliable | 30 Hz | tick, input ack, round timer, both fighters (pos, vel, yaw, state, state time, clip time, hover, hit-stop, stun, flash), HP, ult gauges, orbs |
| `d_ev` | h→c | reliable | on event | `clash` point, `hit` target / point / blocked, `orb` pickup |
| `d_end` | h→c | reliable | once | winner (attacker / defender), reason, followed by the board `MOVE` |

* **Host (`HostDriver`):** simulates both fighters at frame rate. The guest's fighter is driven by the newest `d_in`. Press counters make button presses survive lost or reordered unsequenced packets. Cooldowns and ultimate cost are enforced per side. Hits by the guest are **lag-compensated**: target hurt spheres are rewound by the guest's RTT using a 200 ms ring buffer.
* **Guest (`ClientDriver`):**
  * **Own fighter:** predicted from local input. On each snapshot the host position is compared with the prediction recorded for the acknowledged input; if they differ by more than 0.05 the error is blended in at α = 0.35 per frame.
  * **Overrides:** authoritative interrupts (recoil, death, launches) or any state disagreement older than 0.3 s are taken from the host.
  * **Opponent:** a puppet following snapshots, extrapolated by velocity.
  * **Effects:** VFX come from local animation events, and clashes and hits from host events.
* **Values off the wire** are clamped with `protocol.finite()`.

### 15.4 Disconnects Mid-Duel

* **Waiting:** a peer silent for 0.75 s (no `d_in` / `d_snap`; `d_in` doubles as the heartbeat) freezes the duel. The HUD shows *OPPONENT CONNECTION LOST* / *RECONNECTING TO HOST* and the seconds left before the forfeit.
* **Reconnecting:** if ENet reports a disconnect, the guest re-dials the host every 1.5 s with `HELLO{resume: token}`. The token comes from the match `START`. The host accepts only the matching token and kicks anyone else. It then re-sends `SYNC` (the board) and `d_start`, and the duel continues from the host's state.
* **10 s timeout:** the silent side loses.
  * **Board channel still open** (the reliable ENet connection): the silent side loses the **duel**. The host commits the capture result and both return to the board.
  * **Board channel closed:** the silent side loses the **game** (`Match.forfeit`, e.g. *BLACK disconnected during a duel*).
  * Each machine judges the peer it can no longer hear; the guest waits for the host's verdict while the board channel still works.
* **Verified with two processes over loopback** (`main.py --net-test host|client DIR --port N`): host capture won, guest capture lost with a mid-duel drop and token resume, and a guest that vanishes and forfeits after 10 s. Both sides end on identical move lists and board hashes.

### 15.5 Third-Person Duel Controls (`battle/camera.py`)

* **Camera:** behind the local fighter's back, 4.9 m (× model scale), over the right shoulder, looking past the fighter. Pitch is −0.35 to 0.85 rad. The camera never dips under the arena floor and carries the clash shake.
* **Controls:**
  * **Mouse:** facing and camera (the cursor is captured; the first frames after capture are ignored).
  * **WASD:** move relative to facing.
  * **SPACE:** jump.
  * **LMB:** basic (light combo; a second press chains Light 2).
  * **E:** special (launcher).
  * **Q:** ultimate (heavy slam, 1.5× damage, needs a full gauge).
  * **RMB block / SHIFT dash:** bound, transmitted in `d_in` and shown on the HUD as *SOON*, but gated off (`fighter.BLOCK_DASH_ENABLED = False`) until their mechanics are designed.
  * **ESC:** releases the mouse (sandbox: a second ESC returns to the menu); click to resume aiming.
* **HUD additions:** a centre reticle, four ability medallions plus the Q ultimate, a 3-2-1-FIGHT countdown, the connection banner, and the result line (*RETURNING TO THE BOARD*).
* **Low-HP post-process (13.2):** besides the dark-corner tunnel vision and the red heartbeat, blood splatters with satellite droplets and running drips appear around the screen borders. Each has its own HP threshold, so the screen gets bloodier as HP drains. The centre stays clear for aiming.

---

## 16. Revision 5 — Combat Feel, Crosshair Aiming & Mouse Capture

All earlier sections stay as specified; this section adds/overrides the following.

### 16.1 Airborne Animation & Air Attacks

* **New clip `Anim_Air_Idle`** (both weapon families, 60 frames, looping): knees drawn up, weapons held ready, slow drift. `AIRBORNE` plays it, so being in the air (jumping, launched, falling) never reads as attacking. The library now has **11 clips per family (22 total)**.
* **Air attacks:** each press plays **one** `Anim_Air_Hover_Attack` flurry (both hit windows), then returns to `AIRBORNE`. They no longer loop until landing.
* **Cooldown:** airborne basic attacks obey the BASIC cooldown like ground attacks; only the Light 1 → Light 2 combo chain skips it.

### 16.2 Gravity (overrides Section 6.3)

* **Gravity:** `G = 24 m/s²`, about 2.4× Earth, for snappy jumps and launches.
* **Hover:** keeps the spec's 25% ratio (`g_air = 6 m/s²`) and never falls faster than 3 m/s.
* **Plain jumps:** `JUMP_VY = 11.5 m/s` (about a 2.75 m apex), at **full gravity with no hover float**. Hover (`τ_hover`) only applies to launches, juggles and the Section 10.2 air-attack extensions.
* **Launches:** the spec values are unchanged (enemy +14 m/s, self +12 m/s).
* **Horse air jumps:** 9 m/s.

### 16.3 Movement While Airborne and Attacking

* **Ground:** full run speed 5.2 m/s. While attacking you still move at **55%** of that (velocity eases toward the input, 12/s), and attack impulses add on top.
* **Air control:** velocity eases toward the input at up to 4.6 m/s (5/s), so jumps and launches can be steered. With no input, the old horizontal inertia decay applies.
* **No control:** during `RECOIL` (stun), `BLOCK` and `DEATH`, and frozen during hit-stop.

### 16.4 Ultimate Recharge

* **Passive recharge:** the gauge refills **2.5 points/s** in the background (about 40 s to full without landing anything) while the fighter is alive.
* **Gains on top:** +4 per attack started, +12 per hit dealt, +6 per hit taken.
* **Who runs it:** the host / sandbox simulation is authoritative, and the guest shows the gauges from snapshots.

### 16.5 Crosshair Aiming (no aim-assist)

* **Aim point:** a ray through the HUD reticle (screen centre, `RETICLE_Y = 0.46` of the height) is cast from the third-person camera. The aim point is the first hit on the opponent's hurt spheres, else the arena floor, else 60 m along the ray (`battle/camera.crosshair_target`).
* **Projectiles fly at the aim point:**
  * Cannon shells, now on a flat trajectory at 24 m/s.
  * Advisor crossbow bolts.
  * The Soldier's focus beam.
  * None of them home in on the opponent any more. Only the sparring AI, which has no crosshair, still aims at its opponent's chest.
* **Network:** the aim point travels in `d_in` (`a: [x, y, z]`, clamped) to the host, and in each `d_snap` fighter record (3 extra numbers; `y = -99` means no aim), so the guest renders the host's shots in the right direction too.

### 16.6 Mouse Capture

* **Duel only:** the mouse is captured only in the 3D duel. Leaving the duel always releases it, and the board scene re-enables the cursor when it resumes.
* **Re-lock:** while aiming, the duel re-locks the cursor every frame it finds it visible (after a focus change, in windowed mode, or a lock attempted while unfocused). Previously a free cursor could pin against the window edge and stop the turning. After every (re)lock the first mouse deltas are ignored.
* **Click to resume aiming:** after ESC, the click that re-captures the mouse does not also swing the weapon.
* **Audio device:** opened once by the first duel and closed only in `App.shutdown()`. Opening and closing the Windows audio device around every duel could stall the whole process (even `EndDrawing`) for minutes. The two-process LAN test caught it with a frame watchdog; `--net-test` dumps all stacks if a frame takes more than 4 s.

### 16.7 Special Attacks (pending)

*Superseded by Section 17:* the kits replace both the shared launcher and the `SPECS.md` 7.3 per-piece specials.

---

## 17. Revision 6 — Duel Kits, Dash & Time-Up Rule

All earlier sections stay as specified; this section adds/overrides the following. It **replaces** the per-piece combat tables of Sections 10.1 / 10.2 and `SPECS.md` 7.1–7.4 for the 3D duel. Hover and block-reduction values from Section 10.1 are kept but are not used yet. Arenas are unchanged (Section 13.5 test arena). All numbers live in `battle/data.py` (`KIT`, constants). The HP column is also written into `game/kits.py`, so the Rules screen agrees.

### 17.1 Time-Up Rule (overrides 13.3)

* If the round is still open after **3:00**, the **attacker wins**: the capture goes through and the defender shatters (`BattleResult.ATTACKER_TIMEOUT`, HUD: *TIME UP · THE ATTACKER TAKES THE SQUARE*).
* KO rules are unchanged: defender at 0 HP → `ATTACKER_WINS`; attacker at 0 HP → `DEFENDER_WINS`.

### 17.2 Shared Rules

* **Four kits.** Pieces that share a kit keep their own model, weapon and VFX.
* **Gravity:** the same for every piece (Section 16.2). The old per-piece air quirks are gone: Horse triple jump, Advisor feather float, Chariot/Elephant spike-down, Queen vortex, launcher specials.
* **Cooldowns:** BASIC 0.6 s and SPECIAL 6.0 s for every piece, DASH 2.0 s.
  * Using a special **resets the basic cooldown**.
  * A press the fighter can't act on (mid-attack, stunned) is refused without spending the cooldown.
  * The 2nd sword-kit combo press is free and still counts if it comes during hit-stop.
* **Melee reach ×2.2:** every socket melee weapon is stretched 2.2× along its blade (×1.2 girth), visual and hit box alike (`WEAPON_REACH`, `WEAPON_GIRTH`, `CharacterRig.weapon_obbs`).
  * Melee hit boxes run from just past the grip to the tip, so a close opponent can still be hit.
  * Hurt volumes now include knees and shins.
* **Special slash** (sword kit and General): the horizontal slash clip played at 0.8× speed with a **1.5× hit box** and a large crescent.
  * The overhead slam drove the 2.2× blades into the floor, so it is no longer used.
* **Move speed** multiplies the ground run speed (5.2 m/s) and the air-control speed.
* **Ultimate (Q):** always a **timed buff** on a full 100-point gauge; the fighter keeps acting while it runs.
  * The gauge rules of 16.4 are unchanged.
  * The HUD shows `ACTIVE x.x` while the buff runs; the remaining time travels in each `d_snap` fighter record.

### 17.3 Dash (SHIFT)

* A burst of `DASH_DISTANCE × dash` (4.0 m at 1.0×) in 0.18 s, along the WASD direction, or facing if no key is held.
* Works on the ground and in the air (it holds height), and cancels attacks.
* Blocked while stunned, in recoil or dead.
* **No invulnerability:** a dashing fighter can be hit.
* Cooldown 2.0 s; the `DASH` HUD medallion is live. RMB block is still reserved.

### 17.4 Kit Table

| Piece | Kit | HP | Move | Dash | Basic dmg (per hit) |
| --- | --- | --- | --- | --- | --- |
| Soldier | sword | 100 | 1.0× | 1.0× | 20 |
| Advisor | sword | 100 | 1.0× | 1.0× | 20 |
| Elephant | sword | 300 | 1.0× | 0.6× | 40 |
| Horse | sword | 150 | 2.0× | 1.5× | 35 |
| Chariot | sword | 200 | 1.5× | 1.5× | 50 |
| Cannon | cannon | 150 | 1.0× | 2.0× | 50 / 25 (blast rings) |
| General | general | 300 | 1.2× | 1.5× | 30 per slice |
| Queen | queen | 400 | 2.0× | 1.75× | 30 per slice (45 during ult) |

### 17.5 Sword Kit (Soldier, Advisor, Elephant, Horse, Chariot)

* **Basic (LMB):** a swing; a second press chains Light 2. Every hit deals the piece's basic damage. In the air, LMB plays the air flurry, which has 2 hit windows.
* **Special (E):** the bigger slash: 1.5× hit box and **1.5× damage** (Soldier 30 … Chariot 75).
* **Ultimate (Q):** for **6.0 s**, BASIC and SPECIAL cooldowns are halved.

### 17.6 Cannon

* **Basic:** a shell flies to the crosshair (Section 16.5) and explodes on a fighter, the floor, the arena edge or after 1.6 s.
  * Damage rings around the blast: within **1.5 m → 50**, within **3.5 m → 25** (distance to the nearest hurt sphere).
  * **The Cannon is hurt by its own blast** when it is inside the rings.
* **Special:** the same shell with **2× radii** (3 m / 7 m) and **1.5× damage** (75 / 37.5).
* **Ultimate:** for **5.0 s**, every basic or special fires **twice** (0.12 s apart).
* The Cannon has no melee hit box.

### 17.7 General & Queen

* **General:**
  * **Basic:** one press plays **three consecutive slices** (Light 1 → Light 2 → Light 1, 1.3× clip speed), 30 per slice; air basics do the same.
  * **Special:** the big slash (30) plus a **wind wave** that flies 20 m at 20 m/s. The wave passes through and hits each fighter once for **30**.
  * **Ultimate:** **invulnerable for 5.0 s**: no damage from any source and no knockback. Weapon clashes still bounce him.
* **Queen:**
  * **Basic:** the General's triple slice, 30 per slice.
  * **Special:** the Cannon special (2× radii, 75 / 37.5), fired from her blade. **She is immune** to her own blasts and flames.
  * **Ultimate:** a **6.5 s buff**. Her slices deal **45** and every slice leaves **flame patches** under the blade tips (2.0 s, **15 DPS**, R = 1.2 m).
  * The old passive Queen ground burn (14.7) only happens during her ultimate now.

### 17.8 Sparring AI & Tests

* **Sparring AI:**
  * Melee pieces close to their (longer) reach; the Cannon keeps 4–7 m and shoots.
  * It dashes to close long gaps and fires Q when its gauge is full.
* **Smoke tour:** shot 18 is the General special (slash + wave), shot 19 the Queen ultimate flames, shot 20 the Elephant special.
* **`--net-test`:** the host keeps both fighters at full HP until its scripted knockouts, so the two-process test still checks netcode rather than balance.

---

## 18. Revision 7 — Two-Handed Weapons, One Forward Swing & Movement Fixes

All earlier sections stay as specified; this section adds/overrides the following. It replaces the weapon tables of 3.2 / 14.5 and the clip library of 14.4 / 16.1.

### 18.1 Movement

* **Dash cooldown:** 1.5 s (2.0 s minus 25 %). Dash works on the ground and in the air; an air dash keeps its height (17.3).
* **Jump buffer:** there is no jump cooldown. A SPACE press up to **0.2 s** before landing is remembered and fires the instant the fighter touches down (`fighter.JUMP_BUFFER`).

### 18.2 One Weapon, Held Two-Handed

Every piece carries exactly **one** weapon. It rides `WeaponSocket_R`, and the left hand grips the same weapon (`xq_anims.left_hand`):

| Piece | Weapon | Family | Left hand |
| --- | --- | --- | --- |
| General | Guan Dao (polearm) | `polearm` | 0.38 m down the shaft |
| Chariot | Glaive (polearm) | `polearm` | 0.38 m down the shaft |
| Cannon | Hand mortar | `cannon` | braced 0.24 m forward, under the barrel |
| Soldier | Dao sabre | `blade` | stacked 0.10 m under the right hand |
| Advisor | Jade dagger | `blade` | stacked under the right hand |
| Elephant | Warhammer | `blade` | stacked under the right hand |
| Horse | Scimitar | `blade` | stacked under the right hand |
| Queen | Flaming broadsword | `blade` | stacked under the right hand |

* **Removed:** the off-hand weapons (second dagger / hammer / scimitar / sword, the Soldier's spear), the Advisor's wrist crossbow and the Horse's slung lance.
* **Weapon parts:** now one per piece (`W_<piece>_<weapon>.glb`).
* **Reach:** the 2.2× stretch of 17.2 still applies to every melee weapon.

### 18.3 Clip Library (overrides 14.4 / 16.1)

Three families, every one two-handed. The `blade` / `polearm` families have 8 clips each and the `cannon` family has 7, so 23 in total.

| Clip | Families | Frames | Loop | Active frames |
| --- | --- | --- | --- | --- |
| `Anim_Idle`, `Anim_Run`, `Anim_Block_Hold`, `Anim_Air_Idle` | all | 120 / 40 / 30 / 60 | ✓ | — |
| `Anim_HitStop_Recoil`, `Anim_Shatter_Death` | all | 16 / 72 | | — |
| `Anim_Attack_Swing` | blade, polearm | 36 | | 9–20 |
| `Anim_Air_Swing` | blade, polearm | 32 | | 6–16 |
| `Anim_Cannon_Fire` | cannon | 40 | | 10–12 (the shot) |

* **The swing (`xq_anims.swing_pose`):**
  * A short wind-up on the right, then one flat two-handed sweep across the front, finishing on the left, with a lunge and a front-foot step (`self_forward` 2.0 m/s).
  * The arc stays **in front of the fighter**: the blade heading runs from about −90° to +80° (about −75° to +77° during the hit frames) and the blade stays at waist to chest height. Earlier clips wrapped around the body or dug into the floor.
  * Air version: the same arc with tucked legs and the blade a little lower, so it reaches grounded opponents.
* **Cannon:** it never swings. It raises the mortar, holds it still, fires on frame 10 with a recoil kick (barrel up, lean back), and settles.

### 18.4 Attacks (overrides 17.5 / 17.7 combos)

* **Sword kit:** one press = **one swing**. The second combo hit is gone.
* **Special:** the same swing at 0.8× speed with the 1.5× hit box (sword kit and General). The Queen's special plays the swing and fires the blast shell from her blade.
* **General / Queen basic:** **three complete swings** per press. The next swing starts only after the previous one finishes its sweep (`combo_from` = frame 24), at 1.3× speed.
* **Cannon:** basic, special and air basic all play `Anim_Cannon_Fire`.
* **Queen ult flames:** overlapping patches **don't stack**. A fighter takes the strongest patch (15 DPS), not the sum.
* **Measured basic reach** (centre to centre, hit lands): Advisor 1.4 m, Soldier 2.2 m, Horse 2.4 m, Elephant 2.8 m, Chariot / Queen 3.2 m, General 3.8 m.

### 18.5 Pipeline Notes

* **Headless:** `blender -b --python tools/blender/run_step.py -- all` now deletes the factory-startup Cube / Camera / Light first; otherwise the default cube is swept into every glTF export.
* **Families:** `xq_anims.FAMILY_CLIPS` lists the clips per family, and `xq_export` exports exactly those.
* **Reference file:** `assets/blender/xianqi_characters.blend` is re-saved with the new clips.

---

## 19. Revision 8 — Unique Kits, Climbing, Statuses, Pickups & Visual Overhaul

All earlier sections stay as specified; this section adds/overrides the following. It replaces the kits of Section 17 and the weapons of Section 18.2. Numbers live in `battle/data.py`, `combat/fighter.py` and `combat/entities.py`.

### 19.1 Movement & Camera

* **Cooldowns:** dash 1.0 s, basic 0.35 s, special 6 s.
* **Double jump:** every piece gets one extra jump in the air (10 m/s). Space presses up to 0.2 s before landing are buffered.
* **Dash:** works on the ground and in the air.
  * Dash pose: crouched forward lean with fast strides (`Anim_Dash`).
  * Neon after-images: cyan, magenta and yellow scanline ghosts (`u_ghostTint` in `gel_character.fs`).
  * While dashing you take **half damage** and **ignore forced movement** (knockbacks, pulls). The Pawn's pull is only reduced to 20%.
* **Camera:**
  * 3.6 m behind the fighter by default.
  * The **mouse wheel** zooms between 1.8 and 9 m.
  * Pitch runs from -1.15 to 1.25 rad, so you can aim at the sky or the floor; the camera looks along the aim.
* **Ultimate gauge:** charges only on **hits that land** (+12 dealt, +6 taken), plus the passive 2.5 points/s. Attacks that miss give nothing.

### 19.2 Terrain & Climbing (`battle/terrain.py`)

* **Layout:** the arena has 4 pillars (5 m tall), 2 long walls (3.5 m) and 2 side walls (3 m). Each is an axis-aligned box drawn in the arena wood.
  * Fighters are pushed out of the sides and can stand on top.
  * Projectiles are blocked by them.
* **Climbing:** walk into any wall to climb it (`CLIMB`, `Anim_Climb`).
  * Push toward the wall to go up, away to go down; A/D move sideways.
  * At the top you step onto it. Space kicks off the wall.
  * The weapon **dissolves away** while climbing and back when you stop. `metal_aniso.fs` `u_dissolve` makes blocky cells blink out with team-coloured burning edges, with glitter sparks along the blade.
* **Watchtowers:** the Elephant's special adds a 2.4 m x 3.25 m watchtower. Towers are permanent for the round (at most 4; the oldest goes) and climbable by both sides.

### 19.3 Statuses & Damage

* **One damage path:** every hit goes through `CombatEngine.damage()`.
  * Multipliers: boost (x1.3 dealt / x0.7 taken) and dash (x0.5 taken).
  * Invulnerability is checked here.
  * Then knockback (`Fighter.knock`, ignored while dashing), stun and burn are applied.
* **Stun** (`STUN`): the pose freezes, no input, gravity only. The piece shakes and twinkling gold glitter surrounds it. HUD badge: `STUNNED x.x`.
* **Burn:** damage per second on the body for a few seconds, with flame particles. HUD badge: `BURNING`.
* **Map burn** (`entities.Zone`): burning ground in the caster's team colour (`ground_fx.fs`, mode 0).
  * Floor burns and body burns **don't stack**: you take the strongest one.
  * Burn marks and stains stay for the round (`engine.marks`).

### 19.4 Basic Combos & Tiers

* **Combo chain:** basics cycle through 3-4 different swings while you keep pressing.
  * A press near the end of a swing queues the next one.
  * If you pause longer than **0.8 s**, the chain restarts at swing 1.
  * The **finisher** does x2.0 damage with a bigger hit box and a knockback.
* **Swings:**
  * Blade / polearm: forehand -> backhand -> rising cut (polearm: thrust) -> wide finisher.
  * Chains: cross -> uncross -> overhead slam.
* **Multipliers:** 1.0 / 1.1 / 1.25 / 2.0 (chains 1.0 / 1.15 / 2.0).
* **Base damage per hit (tier):**

  | Piece | Base dmg |
  | --- | --- |
  | Pawn | 12 |
  | Advisor | 15 |
  | Elephant crossbow | 12-48 (charged) |
  | Horse | 18 |
  | General | 20 |
  | Queen | 20 |
  | Chariot | 22 |
  | Cannon | 50 / 25 (shells) |

* **Stats:** HP, move and dash values are unchanged from 17.4.

### 19.5 Kits

| Piece | Weapon (two-handed) | Basic | Special (E) | Ultimate (Q) |
| --- | --- | --- | --- | --- |
| **General** | two burning chains (Verlet, 3.6 m, drag on the floor) | chains swing and cross; where they strike the floor it burns in his team colour (10 DPS, 3 s) and leaves scorch marks | **Whirl:** spins twice, chains flung out at ~1 m height. Each rotation can hit once for 16, with knockback back+up, 1 s stun and burn 8 DPS x 3 s. Dash or double jump to avoid a rotation. | **Meteors:** 16 across the map, 4 near the enemy. Warning rings, then they drop 1.4-3.2 s later: 30 damage, knockback, a burning crater (12 DPS, 3.5 s) and a scorch mark. |
| **Horse** | long spear | spear combo | **Plunge:** charges ~11 m. A caught enemy is pinned on the spear point and takes up to 3 hits (16, every 0.15 s). Off-centre aim knocks them sideways after one hit. Dodge with a double jump (feet > 1.3 m). | **Boomerang spears:** 8 spinning spears spiral out like a windmill (fast -> slow), hold 0.4 s, then come back (slow -> fast). Each pass hits for 16, stuns 0.8 s and knocks up, so a target can be hit twice. |
| **Chariot** | Guan Dao | wide combo; the finisher sweeps 180+ degrees | **Plant:** drives the Guan Dao into the ground and fires lasers along +-x / +-z across the map. Instant 40 damage within 0.7 m of a beam; jump over it to dodge. | **War chariots:** 8 lanes through the enemy at 45 degree steps. Warning lanes show for 1.6 s, then chariots charge edge to edge at 26 m/s. One hit per cast (55, knockback back+up). Only dodgeable by leaving the lane. |
| **Pawn** | sword + a second sword on the back | sword combo | draws the back sword and swings both, twice (two hit windows), then sends a translucent team-coloured **bubble** that rolls and bounces off walls. It pops on hit (20) or after 5 s and leaves a stain. | **Force field** (R 6 m, 3.5 s): pulls enemies in (dash resists it), then pushes them out at 14 m/s. You can keep attacking during it. |
| **Elephant** | heavy crossbow | **hold LMB to charge** (HUD charge ring), release to fire: 12 + 36 x charge | push field (R 5.5 m, no damage), then a **watchtower** rises underneath and the Elephant stands on top | **Flight**, 6 s: hover, Space to rise, up to 9 m. Every bolt splits into 3, pierces, burns the target and sets the floor alight where it lands. |
| **Cannon** | hand mortar | shell (unchanged) | big shell (unchanged) | **Nuke**, 7 s targeting: invincible while the cursor picks a 6.5 m circle that **the opponent also sees**. LMB drops the bomb (or it drops when time runs out). It lands 2 s later: 80 damage + burn 12 DPS x 4 s, pushed out of the zone horizontally, burning ground and a big scorch mark. |
| **Advisor** | kanabo | club combo | **Upswing:** launches the enemy (13 m/s up) and stuns 1.6 s, then jumps after them into a **helicopter spin** (1.3 s) that hits every 0.15 s for 6 within 2.6 m | **Spike wave:** a band of ground spikes sweeps top -> bottom, then left -> right. 30 damage + 1.2 s stun per sweep (grounded only). |
| **Queen** | flaming broadsword | combo | cannon special shell from the blade (unchanged) | flaming blades (unchanged, 17.7) |

### 19.6 Pickups

* **Heal pill:** green, every **20 s**. +35 HP.
* **Enhancement soda can:** blue, every **15 s**. Damage x1.3 and damage taken x0.7 for **7 s**.
* **Limits:** at most 2 of each at once.
* **Look:** both float, spin slowly and glow, with a glowing ground indicator.
* **On pickup:** a transient glow ring around the character and floating plus signs in the pickup's colour. The boost keeps emitting blue plus signs while it lasts. The jade orbs of 13.3 are replaced.

### 19.7 Models & Animation (Blender pipeline)

* **Families** (`xq_anims.FAMILY_CLIPS`, 68 clips in total):

  | Family | Pieces | Hands |
  | --- | --- | --- |
  | `blade` | Pawn, Advisor, Queen | stacked two-handed |
  | `polearm` | Chariot, Horse | left hand 0.38 m down the shaft |
  | `chains` | General | independent |
  | `crossbow` | Elephant | shoulder aim |
  | `cannon` | Cannon | held still |

* **Clips:**
  * Common to all families: Idle, Run, **Dash**, **Climb**, Block, Recoil, Death, Air Idle, **Ult Cast**.
  * Melee families: **Combo 1-4** and Air Swing.
  * Specials: Dual swing (Pawn), Upswing and Heli Spin (Advisor), Plant and Plunge (polearm), Chain Whirl (General).
  * Crossbow: Aim Hold, Bow Shoot.
* **Polearm grip fix:** the polearm guard was moved forward, so the left hand no longer sinks into the torso (that was the "single arm" bug).
* **Weapons:** long spear, kanabo, arbalest, Pawn sword + back sword. The back sword shows only outside the special and the left-hand sword only during it (`part.meta["show"]`).
* **Props** (`xq_props.py` -> `assets/models/props/*.glb`, `manifest["props"]`): pill, soda can, meteor, atomic bomb, war chariot + wheel (spun at runtime), watchtower.
* **Western chess queen** (`render/assets.build_queen_mesh`): a turned foot, waist, collar and a crown of balls in the same wood shader. It replaces the disc for the promoted Soldier on the board, menu and splash. `ui/miniboard.draw_queen_icon` draws its silhouette on the Rules pages.

### 19.8 Netcode

* **Entities and marks:** the host spawns every skill entity and mark and sends `{"e": "ent", "k", "o", "a"}` / `{"e": "mark", "a"}` on the reliable channel. The guest rebuilds them (`entities.make`) for the visuals; damage only lands on the host.
* **Snapshot additions:** fighter records carry stun / burn / boost time, crossbow charge, combo step and the kit timer. Pickups are sent as `[x, z, t, kind]`.
* **Input:** `d_in` adds `h` (LMB held), for the crossbow charge.
* **Forced states:** `STUN` joins the authoritative interrupt states.

### 19.9 HUD & Screen

* **Low-HP screen** (`low_hp_vignette.fs`): the dimming and blood build up **gradually from full HP** (intensity = 1 - HP ratio, eased) instead of switching on at 30%. The blood is a thin translucent film that stays at the edges.
* **Overlays:**
  * crossbow charge ring and percentage around the reticle;
  * Cannon targeting prompt with the time left;
  * STUNNED / BURNING / BOOST badges under the HP bar.

### 19.10 Background & Skill Visuals

* **Background:** `dark_void.fs` is now a domain-warped **cosmic nebula** (violet / teal clouds tinted by the battlefield glow, dust lanes, two twinkling star layers). It is used by the board, menu and duel.
* **`render/skill_fx.py` draws:**
  * floor effects (`ground_fx.fs`: fire zones, scorch, stains, warning circles, hazard-chevron lanes);
  * props: meteors with fire trails, war chariots with spinning wheels and dust, the falling bomb, watchtowers, spinning spears;
  * lasers, the force-field dome, rock spike bands, bubbles and bolt trails.
* **Nuke blast** (`VFXSystem.nuke`): fireball, mushroom stem and cap, shock ring and debris.

### 19.11 Tests & Tools

* **`tests/test_kits.py`:** entity network round trips, chariot lanes, boomerang timing, the meteor spread, terrain push-out / standing / climbing, the tower cap, pickup timers and the kit table.
* **Smoke tour:** shots `18`-`40` show every kit, plus dash after-images, the crossbow charge, the watchtower, climbing with the weapon dissolved, pickups and the gradual blood.
* **`DuelScene.scripted_hold`:** drives held input (charging, climbing) for tools.
