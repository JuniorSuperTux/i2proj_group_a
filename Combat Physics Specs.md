# XIANQI: CHAOS - 3D Character Pipeline, Weapon Physics & Combat VFX Spec

---

## 1. Blender MCP Automated Character Rigging & Modular Mesh Architecture

To maintain high visual fidelity across all 16 piece models while maintaining high runtime performance, **XIANQI: CHAOS** utilizes a unified skeletal rig paired with modular skinned meshes and auxiliary decoration bones.

```
+-----------------------------------------------------------------------------------+
|                        BLENDER MCP UNIFIED PIPELINE                               |
+-----------------------------------------------------------------------------------+
| 1. Base Metarig        --> Standard 54-Bone Humanoid Skeleton (glTF 2.0 layout)  |
| 2. Animation Library   --> Clean Animation-only `.glb` files (No mesh data)       |
| 3. Shared Base Mesh    --> Neutral Human Topology with Vertex Weight Skinned Rig  |
| 4. Piece-Specific Mesh --> Custom Geometry Scale + Poly Haven Accessory Attachments|
| 5. Socket Rigs         --> Weapon & Secondary Physics Bones (Cloth/Tassels/Chains) |
+-----------------------------------------------------------------------------------+
```

### 1.1 Unified Base Armature Standard

All combat personifications share an identical core 54-bone armature standard compatible with Blender’s `Rigify` / standard Humanoid layout. This ensures animation clips generated for one armature apply seamlessly across all character models.

* **Core Bone Hierarchy:**
  * `Root` $\rightarrow$ `Hips` $\rightarrow$ `Spine_01` $\rightarrow$ `Spine_02` $\rightarrow$ `Chest` $\rightarrow$ `Neck` $\rightarrow$ `Head`
  * `Chest` $\rightarrow$ `Clavicle_L/R` $\rightarrow$ `UpperArm_L/R` $\rightarrow$ `LowerArm_L/R` $\rightarrow$ `Hand_L/R`
  * `Hand_L/R` $\rightarrow$ `WeaponSocket_L/R` (Attachment sockets for weapons)
  * `Hips` $\rightarrow$ `Thigh_L/R` $\rightarrow$ `Calf_L/R` $\rightarrow$ `Foot_L/R` $\rightarrow$ `Toes_L/R`

### 1.2 Animation-Only glTF/GLB Export Protocol

Animations are authored on the standard skeleton and exported as standalone animation files without embedded geometry or materials:

1. **Blender MCP Exporter Script Settings:**
   * Format: `glTF Binary (.glb)`.
   * Export Options: `Include -> Animations Only = True`, `Include -> Geometry = False`.
   * Transform: $+Y$ Up, Forward $-Z$ (Raylib Native Coordinates).
   * Keyframe Sampling Rate: $60\text{ Hz}$ linear interpolation baking.
2. **Raylib Runtime Loading:**
   * Base character model loaded via `LoadModel("assets/models/character_soldier.glb")`.
   * Animation tracks loaded via `LoadModelAnimations("assets/anims/anim_sabre_attack.glb", &animCount)`.
   * Poses updated frame-by-frame via `UpdateModelAnimation(model, anim, frame)`.

### 1.3 Modular Base Mesh & Piece Morphs

* **Shared Base Human Mesh:** A neutral humanoid topology ($8,500$ polygons) skinned to the standard armature using smooth automatic weights ($4$ bone influences per vertex max).
* **Piece-Specific Mesh Variations:** Derived from the base mesh with structural proportions and Poly Haven PBR accessory meshes:
  * **General ($\text{帥}/\text{將}$):** Enlarged torso scale ($1.15\times$), ornate shoulder Pauldrons, dynamic cape attached to `Bone_Cape_01..04`.
  * **Elephant ($\text{相}/\text{象}$):** Massively scaled frame ($1.35\times$ height, $1.5\times$ width), heavy plate armor attachments.
  * **Horse ($\text{傌}/\text{馬}$):** Lean, agile proportions ($0.95\times$ width), lightweight leather greaves, sash ribbons attached to `Bone_Sash_01..03`.
  * **Advisor ($\text{仕}/\text{士}$):** Slender build, dynamic silk sleeves connected to secondary cloth bones.
  * **Queen ($\text{王}/\text{后}$):** Athletic Valkyrie frame, flaming crown halo parented to `Head` bone, pauldrons and floating fabric sashes.

---

## 2. Weapon Design, Secondary Physics & Socket System

### 2.1 Piece Weapon Matrix & Blender Poly Haven Base Assets

Every piece carries a specialized 3D weapon model crafted in Blender, enhanced with PBR materials sourced from Poly Haven (metal, worn iron, gold foil, polished wood).

| Piece | Weapon Type | Poly Haven Base Assets / Textures | Secondary Physics Bones | Physics Behavior |
| --- | --- | --- | --- | --- |
| **帥 / 將** | Dragon Guan Dao | `metal_plate_02`, `wood_lacquer` | `GuanDao_Tassel_01..03` | Spring-damper physics for red silk tassel |
| **仕 / 士** | Twin Jade Daggers & Crossbow | `jade_ornament`, `steel_black` | `Dagger_Chain_01..02` | Hinge constraint chain physics |
| **相 / 象** | Dual Obsidian Warhammers | `rock_boulder_01`, `rough_iron` | `Hammer_Ribbon_01..04` | Soft trailing cloth dynamics on hammer handles |
| **傌 / 馬** | Crescent Scimitars & Lance | `damascus_steel`, `leather_straps` | `Lance_Banner_01..03` | Dynamic wind sway during high-speed dashes |
| **俥 / 車** | Heavy Cleaver Glaive | `dark_metal_scratched`, `bronze` | `Glaive_Ring_01..05` | Metal ring-clatter physics along blade spine |
| **炮 / 包** | Hand Mortar Cannon | `cast_iron`, `brass_ornate` | `Cannon_Fuse_01..03` | Spark particle emitters + burning fuse wiggle |
| **兵 / 卒** | Dao Sabre & Thrust Spear | `worn_steel`, `bamboo_wood` | `Spear_Pendant_01..02` | Pendulum motion on spear tip pendant |
| **王 / 后** | Dual Blazing Broadswords | `emissive_lava`, `engraved_gold` | `Blade_Flame_Nodes_01..06` | Particle & flame vertex offset animation |

### 2.2 Secondary Physics Simulation (Socket & Bone Dynamics)

To ensure realistic physical behavior for soft attachments (tassels, sashes, chains, rings) without expensive real-time cloth simulation, secondary bones use a **Runtime Verlet / Spring-Damper Physics System** computed directly in Raylib:

```
                          [ PARENT SOCKET BONE ] (e.g., Hand_R)
                                    |
                                    v
                         [ PRIMARY WEAPON BONE ]
                                    |
                         +----------+----------+
                         |                     |
                         v                     v
                 [ RIGID WEAPON MESH ]   [ SECONDARY BONE ] (Tassel / Chain)
                                               |
                                               v
                                    Verlet Integration:
                                    x(t+dt) = 2x(t) - x(t-dt) + a*dt²
```

$$
\mathbf{x}_{i}(t + \Delta t) = 2\mathbf{x}_{i}(t) - \mathbf{x}_{i}(t - \Delta t) + \mathbf{a}_{\text{gravity}} \cdot \Delta t^2
$$

With dynamic distance constraint restoration toward parent bone:

$$
\mathbf{C}(\mathbf{x}_i, \mathbf{x}_j) = \|\mathbf{x}_i - \mathbf{x}_j\| - L_0 = 0
$$

---

## 3. Animation Clip Architecture & State Machine

Each weapon type features bespoke attack animations engineered to match its mass, reach, center of gravity, and aerial trajectory.

```
                      +-------------------+
                      |   IDLE / WALK     |
                      +---------+---------+
                                |
             +------------------+------------------+
             | (Attack Input)                      | (Jump Input)
             v                                     v
   +-------------------+                 +-------------------+
   | GROUND ATTACK 1-3 |                 |   AIRBORNE JUMP   |
   +---------+---------+                 +---------+---------+
             |                                     |
             | (Launch Skill Trigger)              | (Air Attack Input)
             v                                     v
   +-------------------+                 +-------------------+
   | LAUNCHER UPWARD   |---------------->|  AIR HOVER ATTACK |
   +-------------------+                 +-------------------+
```

### 3.1 Master Animation State Clips

1. `Anim_Idle`: Weapon held in neutral stance; subtle secondary bone swaying.
2. `Anim_Run`: Dynamic sprint with weapon angled to minimize wind resistance.
3. `Anim_Attack_Light_01`: High-speed horizontal slash with narrow weapon trail.
4. `Anim_Attack_Light_02`: Fast diagonal follow-through slash.
5. `Anim_Attack_Heavy`: High-damage overhead slam; incorporates full-body rotational momentum.
6. `Anim_Special_Launch`: Upward thrust/upcut that launches both user and target into the air.
7. `Anim_Air_Hover_Attack`: Mid-air flurry strike that stalls gravity ($\mathbf{a}_{\text{net}} \approx -2.45\text{ m/s}^2$).
8. `Anim_Block_Hold`: Guarding pose with weapon angled to deflect incoming force vectors.
9. `Anim_HitStop_Recoil`: Ultra-fast hit-stutter stance played upon weapon collision.
10. `Anim_Shatter_Death`: Character shatters into gel fragments while weapon clatters onto the arena ground.

---

## 4. Weapon Visual Effects (VFX) & Persistent Element Shaders

### 4.1 Queen's Blazing Broadswords & Persistent Ground Burning

When the Pawn promotes to the **Queen (Ignited Valkyrie)**, her dual broadswords trigger continuous dynamic fire effects and leave lingering flame paths across the battle arena floor.

```
  [ BLADE SWING ] ---> [ SAMPLE TIP/BASE POSITIONS ] ---> [ GENERATE QUAD STRIP ]
                                                                   |
                                                                   v
                                                        [ Dynamic Fire Ribbon Shader ]
                                                                   |
                                                                   v
                                                        [ ARENA GROUND INTERSECT ]
                                                                   |
                                                                   v
                                                        [ Spawn Burn Decal Entity ]
                                                        (10 DPS / 3.0s Duration)
```

#### Persistent Ground Burn Logic:
1. **Raycast Detection:** During attacks, a vertical raycast from `Weapon_Tip` checks for intersection with the arena floor ($\text{Dist} < 0.3\text{m}$).
2. **Decal Entity Instantiation:** Spawns a ring decal on the ground at point $\mathbf{P}_{\text{burn}}$ with radius $R = 1.2\text{m}$ lasting $\tau = 3.0\text{s}$.
3. **Persistent Area Damage:** Enemies inside $\|\mathbf{x}_{\text{enemy}} - \mathbf{P}_{\text{burn}}\| < R$ take $10\text{ damage/second}$ and receive a visual burning aura.

### 4.2 Specialized Weapon Shaders & Visual Effects

1. **General (Guan Dao - Dragon Wind Arc):**
   * **VFX:** Swings generate a golden-crimson crescent arc mesh expanding forward ($v = 18.0\text{ m/s}$).
   * **Shader:** Emissive fresnel edge glow with inner dragon scale noise scrolling.
2. **Cannon (Hand Mortar - Muzzle Emittance & Volumetric Smoke):**
   * **VFX:** Firing creates a dynamic point light ($I = 25.0$, color `RGB: 1.0, 0.6, 0.2`) lasting $0.08\text{s}$, combined with volumetric smoke particle bursts.
3. **Horse (Scimitars - Gale Refraction Trail):**
   * **VFX:** Dual sword slashes create screen-space heat refraction / wind distortion ripples along the weapon trajectory.
   * **Shader:** Distorts background UVs using a normal perturbation ripple map (`gale_refraction.fs`).
4. **Elephant (Warhammers - Tectonic Shatter Shockwave):**
   * **VFX:** Ground impacts instantiate expanding ring meshes with procedural terrain displacement and stone splinter particle emission.
5. **Advisor (Daggers/Crossbow - Shadow Blur & Tracer Bolts):**
   * **VFX:** Dagger lunges generate multi-image shadow trail ghosts; crossbow bolts leave glowing cyan energy tracer lines.
6. **Soldier (Spear/Sabre - Piercing Focus Light):**
   * **VFX:** Spear thrusts generate a cone beam light vector focused on the target's weak points.

---

## 5. Weapon Clash Engine, Hit-Stop & Real-World Combat Mechanics

When two active weapon collision boxes intersect during simultaneous attack animations, the game triggers a **Weapon Clash Event** instead of normal damage processing.

```
                   [ ATTACK ANIMATION FRAME ]
                               |
                               v
            [ WEAPON A HITBOX  ∩  WEAPON B HITBOX ]
                               |
               +---------------+---------------+
               | YES                           | NO
               v                               v
    [ WEAPON CLASH TRIGGERED ]        [ NORMAL HIT / BLOCK ]
    - Hit-Stop Freeze: 0.08s
    - Recoil Impulse: F_recoil
    - Spawn Spark Shader Flash
    - Trigger Dynamic Light & Audio Clang
```

### 5.1 Weapon Collision Detection & Math

Every weapon mesh maintains an oriented bounding box (OBB) updated per frame:

$$\text{OBB}_{\text{weapon}} = \{\mathbf{C}, \mathbf{u}_0, \mathbf{u}_1, \mathbf{u}_2, e_0, e_1, e_2\}$$

Where $\mathbf{C}$ is the center, $\mathbf{u}_i$ are the orthonormal orientation axes, and $e_i$ are extent half-lengths.

A **Clash Event** triggers when:
1. Both Character A and Character B are in active hit frames ($\text{Frame}_{\text{active\_start}} \le f \le \text{Frame}_{\text{active\_end}}$).
2. $\text{OBB}_{\text{weaponA}} \cap \text{OBB}_{\text{weaponB}} \neq \emptyset$ (Tested via Separating Axis Theorem).

### 5.2 Hit-Stop (Micro-Stun / Freeze Frame Mechanics)

To replicate realistic weight and impact resistance:

* **Hit-Stop Duration ($\tau_{\text{freeze}}$):** Both character models freeze animation playback for $\tau_{\text{freeze}} = 0.08\text{s}$ ($5\text{ frames}$ at $60\text{ fps}$).
* **Camera Shake:** The camera applies a sudden high-frequency offset:

$$\mathbf{p}_{\text{cam\_offset}} = \mathbf{n}_{\text{random}} \cdot A \cdot e^{-k t}, \quad A = 0.12\text{m}, \; k = 25.0$$

### 5.3 Clash Knockback & Recoil Vectors

Following the hit-stop pause, both characters suffer a slight recoil knockback and play a brief recovery stutter:

$$\mathbf{v}_{\text{recoil\_A}} = -\hat{\mathbf{d}}_{\text{attack\_A}} \cdot 3.5\text{ m/s} + \mathbf{n}_{\text{up}} \cdot 1.0\text{ m/s}$$

$$\mathbf{v}_{\text{recoil\_B}} = -\hat{\mathbf{d}}_{\text{attack\_B}} \cdot 3.5\text{ m/s} + \mathbf{n}_{\text{up}} \cdot 1.0\text{ m/s}$$

* Both players suffer a **$0.15\text{s}$ Stunt Timeout**, preventing immediate spam clicking and favoring deliberate counter-timing.

---

## 6. Complete Weapon & Impact GLSL Shaders

### 6.1 Persistent Ground Burn Decal Shader (`burn_decal.fs`)

```glsl
#version 330 core
in vec3 fragPosition;
in vec2 fragTexCoord;

out vec4 finalColor;

uniform float u_time;
uniform float u_lifeTime; // 3.0s total countdown
uniform sampler2D u_noiseTex;

void main() {
    vec2 uv = fragTexCoord - vec2(0.5);
    float dist = length(uv) * 2.0;
    if (dist > 1.0) discard;
    
    // Procedural flame noise displacement
    float noise = texture(u_noiseTex, fragTexCoord * 3.0 + vec2(0.0, u_time * 0.5)).r;
    float alphaFade = clamp(u_lifeTime / 3.0, 0.0, 1.0);
    
    float charRim = smoothstep(0.6, 0.9, dist + noise * 0.15);
    vec3 charColor = vec3(0.05, 0.02, 0.01); // Scorched black ground
    
    float fireCore = smoothstep(0.0, 0.5, (1.0 - dist) * noise);
    vec3 fireColor = mix(vec3(1.0, 0.2, 0.0), vec3(1.0, 0.85, 0.1), fireCore * 2.0);
    
    vec3 finalRGB = mix(fireColor * 3.0, charColor, charRim);
    float finalAlpha = (1.0 - charRim) * alphaFade;
    
    finalColor = vec4(finalRGB, finalAlpha);
}
```

### 6.2 Weapon Clash Flash & Spark Shader (`clash_spark.fs`)

```glsl
#version 330 core
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_flashAge; // Ranges from 0.0 (impact) to 0.15 (end)
uniform vec3 u_sparkColor; // Bright Gold/White (1.5, 1.3, 0.8)

void main() {
    vec2 uv = fragTexCoord - vec2(0.5);
    float r = length(uv);
    
    float ageProgress = u_flashAge / 0.15;
    float expandRadius = ageProgress * 0.5;
    
    // Expanding shockwave ring
    float ring = smoothstep(expandRadius - 0.05, expandRadius, r) - 
                 smoothstep(expandRadius, expandRadius + 0.05, r);
                 
    // Bright central starburst core
    float core = smoothstep(0.12 * (1.0 - ageProgress), 0.0, r);
    
    // Radial spark rays
    float angle = atan(uv.y, uv.x);
    float rays = pow(abs(sin(angle * 12.0)), 8.0);
    
    float totalIntensity = (core * 4.0 + ring * 2.0 + rays * (1.0 - ageProgress)) * (1.0 - ageProgress);
    if (totalIntensity < 0.01) discard;
    
    finalColor = vec4(u_sparkColor * totalIntensity, totalIntensity);
}
```

### 6.3 Gale Wind Refraction Distortion Shader (`gale_refraction.fs`)

```glsl
#version 330 core
in vec2 fragTexCoord;
out vec4 finalColor;

uniform sampler2D u_screenBuffer; // Scene render texture
uniform sampler2D u_normalDistort; // Flow normal map
uniform float u_time;
uniform float u_distortionStrength; // e.g. 0.035

void main() {
    vec2 scrollUV = fragTexCoord + vec2(u_time * 1.5, u_time * 0.8);
    vec3 normal = texture(u_normalDistort, scrollUV).rgb * 2.0 - 1.0;
    
    vec2 distortedScreenUV = fragTexCoord + normal.xy * u_distortionStrength;
    vec4 sceneColor = texture(u_screenBuffer, distortedScreenUV);
    
    // Add subtle silver/white wind shimmer at edges
    float edgeShimmer = pow(length(normal.xy), 2.0);
    vec3 shimmerColor = vec3(0.8, 0.95, 1.0) * edgeShimmer * 0.5;
    
    finalColor = vec4(sceneColor.rgb + shimmerColor, 1.0);
}
```

---

## 7. Integration Matrix & Runtime Verification Checklist

```
+-----------------------------------------------------------------------------------+
|                        VERIFICATION & TESTING PROTOCOL                            |
+-----------------------------------------------------------------------------------+
| [✓] Rig Uniformity      : All 16 models load & animate via standard 54-bone rig|
| [✓] Animation Export    : `.glb` animation clips load without mesh data overhead  |
| [✓] Secondary Physics   : Verlet spring-dampers process tassels/cloth smoothly    |
| [✓] Weapon Clash Event  : SAT OBB tests hitboxes, triggers 0.08s hit-stop & sparks |
| [✓] Queen Fire Trail    : Flame ribbons spawn ground decals dealing 10 DPS AoE    |
| [✓] Arena Shaders       : Decals, spark flashes, and wind refraction render 60fps |
+-----------------------------------------------------------------------------------+
```