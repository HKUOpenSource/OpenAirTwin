import * as THREE from "/lib/three.module.js";
import {LANDSCAPE_GLSL, sunDirection} from "/js/viewer/open3dhk.js";

const HORIZON = new THREE.Color(0xdde9ef);
export const MAX_CUTS = 32;

function skyDome(sun) {
  const inverse = new THREE.Matrix4();
  const sky = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({
    depthWrite: false,
    depthTest: false,
    uniforms: {hkInverse: {value: inverse}, sun, horizon: {value: HORIZON}},
    vertexShader: `
      uniform mat4 hkInverse;
      varying vec3 ray;
      void main() {
        gl_Position = vec4(position.xy, 1.0, 1.0);
        ray = (hkInverse * gl_Position).xyz * mat3(viewMatrix);
      }`,
    fragmentShader: `
      varying vec3 ray;
      uniform vec3 horizon, sun;
      void main() {
        vec3 dir = normalize(ray);
        float alignment = clamp(dot(dir, sun), 0.0, 1.0);
        vec3 color = mix(horizon, vec3(0.11,0.37,0.76), pow(max(dir.z,0.0),0.54));
        color += vec3(1.0,0.76,0.45) * (0.38 * pow(alignment,12.0)
              + 0.75 * pow(alignment,500.0) + smoothstep(0.99994,0.99999,alignment));
        gl_FragColor = vec4(color,1.0);
        #include <colorspace_fragment>
      }`,
  }));
  sky.onBeforeRender = (_renderer, _scene, camera) => inverse.copy(camera.projectionMatrixInverse);
  sky.frustumCulled = false;
  sky.renderOrder = -1000;
  return sky;
}

// Discard both terrain and buildings inside the active survey area. This also
// keeps the cutout when users hide a category to inspect simulation results.
function backgroundMaterial(uniforms, map = null) {
  const material = new THREE.MeshLambertMaterial({map});
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = "varying vec3 hkWorld;\n" + shader.vertexShader.replace("#include <project_vertex>", `
      #include <project_vertex>
      vec4 point = vec4(transformed, 1.0);
      #ifdef USE_INSTANCING
        point = instanceMatrix * point;
      #endif
      hkWorld = (modelMatrix * point).xyz;
    `);
    shader.fragmentShader = `
      varying vec3 hkWorld;
      ${LANDSCAPE_GLSL}
      uniform vec4 cuts[${MAX_CUTS}];
      uniform int cutCount;
      uniform vec3 horizon;
      uniform float radius;
      uniform vec2 center;
    ` + shader.fragmentShader.replace("#include <clipping_planes_fragment>", `
      #include <clipping_planes_fragment>
      float separation = radius;
      for (int i=0; i<cutCount; ++i) {
        vec2 delta = max(cuts[i].xy - hkWorld.xy, hkWorld.xy - cuts[i].zw);
        separation = min(separation, max(delta.x, delta.y));
      }
      #ifdef USE_MAP
        // Measure on the outside of the tile union, before discarding any
        // neighbours needed for derivatives. Shared tile edges stay clear.
        // Cap metres per pixel on nearly edge-on terrain triangles.
        float metresPerPixel = length(vec2(dFdx(separation), dFdy(separation)));
        float borderPx = separation / clamp(metresPerPixel, 0.001, 10.0);
      #endif
      if (separation <= 0.0) discard;
    `).replace("#include <normal_fragment_begin>", `
      #include <normal_fragment_begin>
      #ifdef USE_MAP
        // Reserve harbour reflections for the coast. Upland streams should
        // stay in the muted terrain palette, distinct from the teal border.
        float sea = smoothstep(0.08, 0.19, sampledDiffuseColor.b - sampledDiffuseColor.r);
        sea *= 1.0 - smoothstep(5.0, 35.0, hkWorld.z);
        float woods = smoothstep(0.03, 0.08, sampledDiffuseColor.g - sampledDiffuseColor.r);
        diffuseColor.rgb *= 1.0 + 0.16 * woods * (hkGrove(hkWorld.xy / 36.0) - 0.5);
        diffuseColor.rgb = mix(diffuseColor.rgb, hkWater(normal, vViewPosition, hkWorld.xy), sea);
      #else
        // Suggest floors only at distances where each band can be resolved.
        float wall = 1.0 - abs(inverseTransformDirection(normal, viewMatrix).z);
        float floorBand = cos(hkWorld.z * 1.90) * (1.0 - smoothstep(0.5, 1.7, fwidth(hkWorld.z)));
        diffuseColor.rgb *= mix(vec3(1.0), vec3(0.78,0.84,0.89) + floorBand * 0.055, wall);
      #endif
    `).replace("#include <dithering_fragment>", `
      vec2 offset = abs(hkWorld.xy - center);
      float edge = max(offset.x, offset.y) / radius;
      // Compress contrast in display space so even sunlit context buildings
      // read as a pale reference map beside the full-colour survey.
      float luma = dot(gl_FragColor.rgb, vec3(0.213, 0.715, 0.072));
      float air = 1.0 - exp(-0.00034 * min(separation, distance(cameraPosition, hkWorld)));
      #ifdef USE_MAP
        vec3 land = vec3(0.74, 0.805, 0.85) + (luma - 0.6) * 0.40;
        vec3 water = mix(gl_FragColor.rgb, vec3(0.65, 0.78, 0.84), 0.53);
        gl_FragColor.rgb = mix(land, water, sea);
        air = mix(air, air * 0.64, sea);
      #else
        gl_FragColor.rgb = vec3(0.805, 0.855, 0.89) + (luma - 0.62) * 0.31;
      #endif
      gl_FragColor.rgb = mix(gl_FragColor.rgb, linearToOutputTexel(vec4(horizon, 1.0)).rgb,
                            mix(air, 1.0, smoothstep(0.78,1.0,edge)));
      #ifdef USE_MAP
        // Thin teal perimeter with a light keyline over both land and sea.
        gl_FragColor.rgb = mix(gl_FragColor.rgb, vec3(0.94, 0.99, 1.0), 1.0 - smoothstep(2.7, 3.7, borderPx));
        gl_FragColor.rgb = mix(gl_FragColor.rgb, vec3(0.0, 0.52, 0.60), 1.0 - smoothstep(1.6, 2.6, borderPx));
      #endif
      #include <dithering_fragment>
    `);
  };
  return material;
}

async function surfaceTexture(surface, signal) {
  let worker;
  let abort;
  try {
    signal.throwIfAborted();
    worker = new Worker(new URL("./workers/hk_surface_worker.js", import.meta.url), {type: "module"});
    const {width, height, pixels} = await new Promise((resolve, reject) => {
      abort = () => reject(signal.reason);
      signal.addEventListener("abort", abort, {once: true});
      worker.onmessage = ({data}) => data.error ? reject(new Error(data.error)) : resolve(data);
      worker.onerror = reject;
      worker.postMessage(surface);
    });
    const map = new THREE.DataTexture(new Uint8Array(pixels), width, height);
    map.magFilter = THREE.LinearFilter;
    map.minFilter = THREE.LinearMipmapLinearFilter;
    map.generateMipmaps = true;
    map.needsUpdate = true;
    return map;
  } catch (error) {
    if (signal.aborted) throw error;
    return new THREE.TextureLoader().loadAsync("data:image/jpeg;base64," + surface);
  } finally {
    if (abort) signal.removeEventListener("abort", abort);
    worker?.terminate();
  }
}

export class CityContext {
  constructor(scene) {
    this.sun = {value: sunDirection("afternoon")};
    this.uniforms = {
      center: {value: new THREE.Vector2()},
      cuts: {value: Array.from({length: MAX_CUTS}, () => new THREE.Vector4())},
      cutCount: {value: 0}, horizon: {value: HORIZON}, radius: {value: 0},
    };
    this.group = new THREE.Group();
    this.group.renderOrder = -10;
    this.group.visible = false;
    this.group.add(skyDome(this.sun));
    scene.add(this.group);
  }

  attach(plane, map, buildings, elevation = () => 0) {
    const blocks = new THREE.InstancedMesh(new THREE.BoxGeometry(), backgroundMaterial(this.uniforms), buildings.length);
    const box = new THREE.Object3D();
    const color = new THREE.Color();
    buildings.forEach(([x, y, w, d, h, angle], i) => {
      const base = elevation(x, y);
      box.position.set(x, y, base + (h - 10) / 2);
      box.scale.set(w, d, h + 10);
      box.rotation.z = THREE.MathUtils.degToRad(angle);
      box.updateMatrix();
      blocks.setMatrixAt(i, box.matrix);
      blocks.setColorAt(i, color.setHex(i % 3 ? 0xb4c1ca : 0xc6c9c9).multiplyScalar(0.88 + (i % 11) / 65));
    });
    map.colorSpace = THREE.SRGBColorSpace;
    map.anisotropy = 4;
    this.ground = new THREE.Mesh(plane, backgroundMaterial(this.uniforms, map));
    this.blocks = blocks;
    this.group.add(this.ground, blocks);
  }

  dispose() {
    this.controller?.abort();
    this.group.removeFromParent();
    this.blocks?.dispose();
    for (const mesh of this.group.children) {
      mesh.geometry.dispose();
      mesh.material.map?.dispose();
      mesh.material.dispose();
    }
  }
}

export class HongKongContext extends CityContext {
  constructor(scene, available) {
    super(scene);
    this.available = Boolean(available);
  }

  update(tiles, enabled, preset) {
    this.sun.value.copy(sunDirection(preset));
    this.tiles = [...tiles];
    this.group.visible = enabled && this.tiles.length > 0;
    if (!this.group.visible || !this.available) return;
    if (this.bounds) {
      this.updateCuts();
    } else if (!this.pending) {
      this.controller = new AbortController();
      this.pending = this.load(this.controller.signal).catch((error) => {
        if (error.name !== "AbortError") console.warn("Hong Kong background unavailable", error);
      }).finally(() => {this.pending = null;});
    }
  }

  updateCuts() {
    const rects = this.tiles.map((id) => this.bounds[id]);
    const valid = rects.length <= MAX_CUTS && rects.every((r) => r?.length === 4);
    this.ground.visible = this.blocks.visible = valid;
    if (!valid) return;
    rects.forEach((rect, i) => this.uniforms.cuts.value[i].fromArray(rect));
    this.uniforms.cutCount.value = rects.length;
  }

  async load(signal) {
    const response = await fetch("/api/scene/hk-context", {signal});
    if (!response.ok) throw new Error(String(response.status));
    const {bounds, surface, heights, grid, radius, buildings} = await response.json();
    // Build the small reference meshes while the worker decodes the surface.
    const texture = surfaceTexture(surface, signal);
    const plane = new THREE.PlaneGeometry(radius * 2, radius * 2, grid, grid);
    const positions = plane.getAttribute("position");
    heights.forEach((height, i) => positions.setZ(i, height));
    plane.computeVertexNormals();
    this.uniforms.radius.value = radius;
    const map = await texture;
    if (signal.aborted) {map.dispose(); return;}
    const cell = (value) => THREE.MathUtils.clamp(Math.round((value + radius) * grid / (radius * 2)), 0, grid);
    this.attach(plane, map, buildings, (x, y) => heights[cell(-y) * (grid + 1) + cell(x)]);
    this.bounds = bounds;
    this.updateCuts();
  }
}
