import * as THREE from "/lib/three.module.js";

// The original Open3Dhk sample predates scene_metadata.json.
export function isHongKongScene(scene, tiles) {
  if (scene?.provider) return scene.provider === "open3dhk";
  return !scene?.source_format && !scene?.gba && Boolean(tiles?.length)
    && tiles.every(({id}) => /^\d+_[NS][EW]_\d+[A-D]$/.test(id));
}

// Only the render mesh gets this attribute. Neither the index nor the
// positions/normals used for picking or by the original PLY files change.
export function addFacadeTints(geometry) {
  const ranges = geometry.userData.oatFacadeRanges;
  const count = geometry.getAttribute("position").count;
  if (!ranges?.length || ranges.at(-1)?.[0] !== count) return;
  const tones = new Uint8Array(count);
  const elevation = new Uint8Array(count);
  const positions = geometry.getAttribute("position");
  let start = 0;
  for (const range of ranges) {
    if (!Array.isArray(range)) return;
    const [end, tone] = range;
    if (!Number.isInteger(end) || end <= start || end > count
        || !Number.isInteger(tone) || tone < 0 || tone > 255) return;
    tones.fill(tone, start, end);
    // A small amount of bounced skylight near the roof, even on hills.
    let low = Infinity, high = -Infinity;
    for (let i = start; i < end; i++) {
      const z = positions.getZ(i);
      low = Math.min(low, z);
      high = Math.max(high, z);
    }
    const scale = 255 / Math.max(12, high - low);
    for (let i = start; i < end; i++) {
      elevation[i] = Math.round((positions.getZ(i) - low) * scale);
    }
    start = end;
  }
  geometry.setAttribute("oatElevation", new THREE.BufferAttribute(elevation, 1, true));
  geometry.setAttribute("oatTone", new THREE.BufferAttribute(tones, 1, true));
}

const COLORS = {
  BUILDING: "#d4d7da",
  GENERIC: "#c0c4c3",
  TERRAIN_TB: "#ccd0c9",
  INFRASTRUCTURE: "#9ca7ad",
  INFRASTRUCTURE_TB: "#87939c",
  VEGETATION_TB: "#789a83",
  WATERBODY: "#70aab9",
};

// Local east, north, up. Representative June solstice daylight in Hong
// Kong, with solar noon near 12:25 HKT. These are visual presets only.
export const DAYLIGHT = {morning: 8.5, noon: 12.5, afternoon: 16.25};

export function sunDirection(preset) {
  const latitude = THREE.MathUtils.degToRad(22.29);
  const declination = THREE.MathUtils.degToRad(23.44);
  const hour = THREE.MathUtils.degToRad((DAYLIGHT[preset] - 12.42) * 15);
  const horizontal = Math.cos(declination) * Math.cos(hour);
  return new THREE.Vector3(
    -Math.cos(declination) * Math.sin(hour),
    Math.cos(latitude) * Math.sin(declination) - Math.sin(latitude) * horizontal,
    Math.sin(latitude) * Math.sin(declination) + Math.cos(latitude) * horizontal,
  );
}

export function lightHongKong(hemisphere, key, fill, rim, preset = "afternoon") {
  const midday = preset === "noon";
  hemisphere.position.set(0, 0, 1);
  hemisphere.color.set(0xd3e6ff);
  hemisphere.groundColor.set(0xb4b7bc);
  hemisphere.intensity = midday ? 1.09 : 0.94;
  key.position.copy(sunDirection(preset));
  key.color.set(midday ? 0xfff9eb : preset === "morning" ? 0xffebd0 : 0xffe8c8);
  key.intensity = midday ? 2.68 : 2.61;
  fill.intensity = 0.22;
  rim.intensity = 0.20;
}

// Building heights from two directions, baked once per tile selection. The
// vertical view estimates local sky occlusion, the oblique view gives sun
// shadows. Comparing actual elevations keeps both attached to sloping streets.
export const OCCLUSION = `
  uniform sampler2D hkSky;
  uniform sampler2D hkSun;
  uniform vec4 hkBounds;
  uniform vec2 hkHeight;
  uniform vec2 hkSlope;
  uniform float hkPixel;
  uniform bool hkEnabled;

  float hkBlock(sampler2D heights, vec2 uv, float z, float bias) {
    if (any(greaterThan(abs(uv - 0.5), vec2(0.5)))) return 0.0;
    vec2 packedHeight = texture2D(heights, uv).rg;
    if (packedHeight.r == 0.0 && packedHeight.g == 0.0) return 0.0;
    float h = dot(packedHeight, vec2(1.0, 1.0 / 255.0)) * hkHeight.y + hkHeight.x;
    return smoothstep(bias, bias + 1.8, h - z);
  }

  float hkShade(vec3 p, vec3 n) {
    if (!hkEnabled) return 1.0;
    vec2 uv = (p.xy - hkBounds.xy) * hkBounds.zw;
    vec2 stepUV = hkPixel * hkBounds.zw;
    // Look out from the facade to avoid sampling the building's own roof.
    vec2 edge = uv + n.xy * stepUV * 1.6;
    float ao = 0.0;
    for (int i = 0; i < 8; ++i) {
      float a = float(i) * 2.39996;
      vec2 dir = vec2(cos(a), sin(a));
      float r = 0.95 + float(i) * 1.13;
      float weight = smoothstep(-0.25, 0.15, dot(dir, n.xy) + max(0.0, n.z));
      ao += weight * hkBlock(hkSky, edge + stepUV * dir * r, p.z, r * hkPixel * 0.42);
    }
    float ambient = 1.0 - ao * 0.079;
    float facing = smoothstep(0.0, 0.48, dot(n, normalize(vec3(hkSlope, 1.0))));
    if (facing <= 0.0) return ambient;
    vec2 sunUV = uv - hkSlope * p.z * hkBounds.zw;
    sunUV += (n.xy - hkSlope * n.z) * stepUV * 1.25;
    // Broaden the penumbra in metres, independent of tile count.
    vec2 d = stepUV * max(0.88, 0.53 / hkPixel);
    float shadow = hkBlock(hkSun, sunUV + d, p.z, hkPixel)
                 + hkBlock(hkSun, sunUV - d, p.z, hkPixel)
                 + hkBlock(hkSun, sunUV + vec2(d.x, -d.y), p.z, hkPixel)
                 + hkBlock(hkSun, sunUV - vec2(d.x, -d.y), p.z, hkPixel);
    shadow += hkBlock(hkSun, sunUV, p.z, hkPixel)
            + hkBlock(hkSun, sunUV + d * vec2(1.6, 0), p.z, hkPixel)
            + hkBlock(hkSun, sunUV - d * vec2(1.6, 0), p.z, hkPixel)
            + hkBlock(hkSun, sunUV + d * vec2(0, 1.6), p.z, hkPixel)
            + hkBlock(hkSun, sunUV - d * vec2(0, 1.6), p.z, hkPixel);
    return ambient * (1.0 - shadow * facing * 0.065);
  }
`;

export const LANDSCAPE_GLSL = `
    float hkSeed(vec2 cell) {
      vec3 q = fract(cell.xyx * vec3(0.1031, 0.1030, 0.0973));
      q += dot(q, q.yzx + 33.33);
      return fract((q.x + q.y) * q.z);
    }
    float hkGrove(vec2 p) {
      vec2 i = floor(p);
      vec2 f = smoothstep(vec2(0.0), vec2(1.0), fract(p));
      return mix(mix(hkSeed(i), hkSeed(i + vec2(1, 0)), f.x),
                 mix(hkSeed(i + vec2(0, 1)), hkSeed(i + vec2(1, 1)), f.x), f.y);
    }

  vec3 hkWater(vec3 n, vec3 viewDir, vec2 xy) {
    float grazing = 1.0 - abs(dot(n, normalize(viewDir)));
    vec2 p = mat2(0.93, 0.37, -0.37, 0.93) * xy;
    float current = hkGrove(p / vec2(95.0, 36.0));
    float ripple = hkGrove(p / vec2(11.0, 2.2)) - 0.5;
    float fine = 1.0 - smoothstep(1.5, 5.0, length(fwidth(xy)));
    vec3 base = mix(vec3(0.027,0.17,0.25), vec3(0.055,0.26,0.31), current);
    return mix(base, vec3(0.30,0.52,0.70), grazing*grazing) * (1.0 + 0.125*ripple*fine);
  }
`;

const SURFACE = `
  vec3 hkN = inverseTransformDirection(normal, viewMatrix);
  #ifdef HK_BUILDING
    float top = smoothstep(0.84, 0.97, hkN.z);
    // Matte plaster, limestone and a cool mineral grey. The palette is
    // stable per building, with a separate, lighter finish on roof planes.
    vec3 facade = mix(vec3(0.60,0.69,0.76), vec3(0.79,0.81,0.81), smoothstep(0.0,0.48,hkTint));
    facade = mix(facade, vec3(0.91,0.85,0.73), smoothstep(0.48,1.0,hkTint));
    #ifndef ATLAS_LOD1
      facade *= 0.94 + 0.09 * fract(hkTint * 13.0);
    #endif
    facade *= mix(vec3(0.61,0.67,0.74), vec3(1.05), smoothstep(0.0,1.0,hkElevation));
    float rim = 1.0 - abs(dot(normal, normalize(vViewPosition)));
    facade += vec3(0.095,0.11,0.125) * rim * rim * rim;
    vec3 roof = mix(vec3(0.83,0.86,0.88), vec3(0.98,0.95,0.87), hkTint);
    diffuseColor.rgb = mix(facade, roof, top);
  #elif defined(HK_VEGETATION_TB)
    float canopy = hkGrove(hkPoint.xy / 32.0) + hkGrove(hkPoint.xy / 7.0) - 1.0;
    diffuseColor.rgb *= vec3(1.0 + 0.23 * canopy, 1.0 + 0.16 * canopy, 1.0 - 0.04 * canopy);
    // Reduce high-frequency lighting noise on triangulated foliage.
    normal = normalize(normal + viewMatrix[2].xyz * 0.82);
  #elif defined(HK_TERRAIN_TB) || defined(HK_GENERIC)
    diffuseColor.rgb *= 0.82 + 0.18 * max(hkN.z, 0.0);
    #ifdef HK_TERRAIN_TB
      // Blend the exposed hillside below the canopy into the surrounding relief.
      float hill = smoothstep(60.0, 125.0, hkPoint.z);
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.17,0.29,0.21), hill);
    #endif
    // In the harbour tiles the sea is part of two overlapping ground meshes
    // at approximately 1.30 m. Don't recolour slopes or underground structures.
    float harbour = (1.0 - smoothstep(0.04, 0.08, abs(hkPoint.z - 1.30)))
                  * smoothstep(0.997, 0.999, hkN.z);
    vec3 sea = hkWater(normal, vViewPosition, hkPoint.xy);
    diffuseColor.rgb = mix(diffuseColor.rgb, sea, harbour);
  #elif defined(HK_WATERBODY)
    diffuseColor.rgb = hkWater(normal, vViewPosition, hkPoint.xy);
  #endif
  float exposure = hkShade(hkPoint, hkN);
  diffuseColor.rgb *= mix(vec3(0.73, 0.85, 1.04), vec3(1.0), exposure) * exposure;
`;

export class HongKongShading {
  constructor(maxSide = 4096) {
    this.maxSide = maxSide;
    this.uniforms = {
      hkBounds: {value: new THREE.Vector4()},
      hkHeight: {value: new THREE.Vector2()},
      hkSlope: {value: new THREE.Vector2()},
      hkPixel: {value: 1},
      hkEnabled: {value: false},
      hkSky: {value: null},
      hkSun: {value: null},
    };
    this.targets = [];
    this.setSun(sunDirection("afternoon"));
  }

  setSun(direction) {
    this.uniforms.hkSlope.value.set(direction.x / direction.z, direction.y / direction.z);
  }

  apply(material, category) {
    if (!Object.hasOwn(COLORS, category)) return;
    material.color.set(COLORS[category]);
    material.defines = {...material.defines, [`HK_${category}`]: 1};
    material.onBeforeCompile = (shader) => {
      Object.assign(shader.uniforms, this.uniforms);
      shader.vertexShader = `
        varying vec3 hkPoint;
        #ifdef HK_BUILDING
          #ifndef ATLAS_LOD1
            attribute float oatTone, oatElevation;
          #endif
          varying float hkElevation;
          varying float hkTint;
        #endif
      ` + shader.vertexShader.replace("#include <begin_vertex>", `
        #include <begin_vertex>
        hkPoint = position;
        #ifdef HK_BUILDING
          #ifdef ATLAS_LOD1
            // LoD1 roofs have a constant elevation. Tint them by height
            // without splitting the shared wall and roof vertices.
            hkTint = 0.3 + 0.43 * fract(position.z * 0.127);
            hkElevation = smoothstep(0.0, 35.0, position.z);
          #else
            hkTint = oatTone;
            hkElevation = oatElevation;
          #endif
        #endif
      `);
      shader.fragmentShader = `
        varying vec3 hkPoint;
        #ifdef HK_BUILDING
          varying float hkTint, hkElevation;
        #endif
        ${OCCLUSION}
        ${LANDSCAPE_GLSL}
      ` + shader.fragmentShader.replace("#include <normal_fragment_begin>",
        "#include <normal_fragment_begin>\n" + SURFACE);
    };
    // Old cached bundles without per-building ranges get a neutral facade.
    material.defaultAttributeValues = {oatTone: [0.5], oatElevation: [0.5]};
  }

  setVisible(visible) {
    this.uniforms.hkEnabled.value = Boolean(visible && this.targets.length === 2);
  }

  clear() {
    this.setVisible(false);
    for (const target of this.targets) target.dispose();
    this.targets = [];
    this.uniforms.hkSky.value = this.uniforms.hkSun.value = null;
  }

  bake(renderer, entries) {
    this.clear();
    if (!renderer.capabilities.isWebGL2) return;
    const bounds = new THREE.Box3();
    const buildings = [];
    for (const {bundle, object} of entries) {
      if (bundle.category !== "BUILDING") continue;
      const geometry = object.geometry;
      if (!geometry.boundingBox) geometry.computeBoundingBox();
      bounds.union(geometry.boundingBox);
      buildings.push(geometry);
    }
    if (bounds.isEmpty()) return;
    const u = this.uniforms;
    const slope = u.hkSlope.value;
    const {min, max} = bounds;
    // Union the vertical and projected extents, including below-datum geometry.
    for (const axis of ["x", "y"]) {
      min[axis] -= Math.max(0, slope[axis] * min.z, slope[axis] * max.z);
      max[axis] -= Math.min(0, slope[axis] * min.z, slope[axis] * max.z);
    }
    bounds.expandByScalar(10);
    const {x, y, z} = bounds.getSize(new THREE.Vector3());
    const limit = Math.min(this.maxSide, renderer.capabilities.maxTextureSize);
    const pixel = Math.max(0.32, x / limit, y / limit);
    u.hkPixel.value = pixel;
    u.hkBounds.value.set(min.x, min.y, 1 / x, 1 / y);
    u.hkHeight.value.set(min.z, z);
    const projection = new THREE.ShaderMaterial({
      side: THREE.DoubleSide,
      uniforms: {area: u.hkBounds, heightRange: u.hkHeight, slope: {value: new THREE.Vector2()}},
      vertexShader: `
        uniform vec4 area;
        uniform vec2 heightRange, slope;
        varying float height;
        void main() {
          height = (position.z - heightRange.x) / heightRange.y;
          vec2 uv = (position.xy - slope * position.z - area.xy) * area.zw;
          gl_Position = vec4(uv * 2.0 - 1.0, 1.0 - 2.0 * height, 1.0);
        }`,
      fragmentShader: `
        varying float height;
        void main() {
          float h = height * 255.0;
          gl_FragColor = vec4(floor(h) / 255.0, fract(h), 0.0, 1.0);
        }`,
    });
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0);
    for (const geometry of buildings) {
      const mesh = new THREE.Mesh(geometry, projection);
      mesh.frustumCulled = false;
      scene.add(mesh);
    }
    const previous = renderer.getRenderTarget();
    try {
      for (const map of [u.hkSky, u.hkSun]) {
        if (map === u.hkSun) projection.uniforms.slope.value.copy(slope);
        const target = new THREE.WebGLRenderTarget(Math.ceil(x / pixel), Math.ceil(y / pixel), {
          format: THREE.RGFormat,
        });
        this.targets.push(target);
        renderer.setRenderTarget(target);
        renderer.render(scene, new THREE.Camera());
        map.value = target.texture;
      }
    } catch (error) {
      this.clear();
      console.warn("Building lighting unavailable", error);
    } finally {
      renderer.setRenderTarget(previous);
      projection.dispose();
    }
  }
}
