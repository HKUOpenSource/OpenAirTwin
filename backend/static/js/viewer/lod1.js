import * as THREE from "/lib/three.module.js";

export function isAtlasScene(scene) {
  return scene?.provider === "globalbuildingatlas"
    || (!scene?.provider && scene?.gba?.dataset === "GlobalBuildingAtlas");
}

// Keep the shared, indexed GLB intact. The fragment's geometric normal is
// independent of the smoothed vertex normals in both old and new bundles.
export function styleAtlasBuilding(material) {
  material.flatShading = true;
  // Unlike the HK overlays, these walls meet the roof at its exact edge.
  // A slope bias can pull the wall through adjacent coplanar roofs.
  material.polygonOffset = false;
  material.color.set("#d4d5d3");
  material.onBeforeCompile = (shader) => {
    shader.uniforms.oatRoof = {value: new THREE.Color("#f3f2ed")};
    shader.vertexShader = "varying float oatHeight;\n" + shader.vertexShader.replace(
      "#include <begin_vertex>",
      `#include <begin_vertex>
      oatHeight = position.z;`,
    );
    shader.fragmentShader = "varying float oatHeight;\nuniform vec3 oatRoof;\n" + shader.fragmentShader.replace(
      "#include <normal_fragment_begin>",
      `#include <normal_fragment_begin>
      // Three provides the flat normal in view space. Column 2 is world +Z.
      float roof = step(0.95, dot(normal, viewMatrix[2].xyz));
      float base = mix(0.78, 1.0, smoothstep(0.0, 2.4, oatHeight));
      // A small height-dependent tint stays constant across each flat roof.
      float tint = 0.94 + 0.08 * smoothstep(3.0, 22.0, oatHeight);
      diffuseColor.rgb = mix(diffuseColor.rgb * base, oatRoof * tint, roof);`,
    );
  };
}

const MAX_SIDE = 2048;
const PADDING = 12;

// Bake a short, soft projection once per selection. Reuse the same mask for the
// terrain and map, without adding meshes to picking, scene bounds or RT.
export class GroundContacts {
  constructor() {
    this.target = null;
    this.uniforms = {
      oatContactMap: {value: null},
      oatContactBounds: {value: new THREE.Vector4()},
      oatContactStep: {value: new THREE.Vector2()},
      oatContactStrength: {value: 0},
    };
  }

  apply(material) {
    material.onBeforeCompile = (shader) => {
      Object.assign(shader.uniforms, this.uniforms);
      shader.vertexShader = "varying vec2 oatGround;\n" + shader.vertexShader.replace(
        "#include <begin_vertex>",
        `#include <begin_vertex>
        oatGround = position.xy;`,
      );
      shader.fragmentShader = `
        varying vec2 oatGround;
        uniform sampler2D oatContactMap;
        uniform vec4 oatContactBounds;
        uniform vec2 oatContactStep;
        uniform float oatContactStrength;
      ` + shader.fragmentShader.replace(
        "#include <map_fragment>",
        `#include <map_fragment>
        vec2 uvContact = (oatGround - oatContactBounds.xy) * oatContactBounds.zw;
        if (oatContactStrength > 0.0 && all(lessThan(abs(uvContact - 0.5), vec2(0.5)))) {
          vec2 uv = uvContact;
          vec2 d = oatContactStep;
          float mask = texture2D(oatContactMap, uv + d).r
                     + texture2D(oatContactMap, uv - d).r
                     + texture2D(oatContactMap, uv + vec2(d.x, -d.y)).r
                     + texture2D(oatContactMap, uv - vec2(d.x, -d.y)).r;
          diffuseColor.rgb *= 1.0 - mask * (0.25 * oatContactStrength);
        }`,
      );
    };
  }

  setVisible(visible) {
    this.uniforms.oatContactStrength.value = visible && this.target ? 0.46 : 0;
  }

  clear() {
    this.target?.dispose();
    this.target = null;
    this.uniforms.oatContactMap.value = null;
    this.setVisible(false);
  }

  bake(renderer, entries) {
    this.clear();
    // Single-channel R8 with mipmaps, at most 5.34 MiB. Keep WebGL1 on flat lighting.
    if (!renderer.capabilities.isWebGL2) return;
    const bounds = new THREE.Box3();
    const buildings = [];
    for (const {bundle, object} of entries) {
      if (bundle.category !== "BUILDING") continue;
      buildings.push(object.geometry);
      if (!object.geometry.boundingBox) object.geometry.computeBoundingBox();
      bounds.union(object.geometry.boundingBox);
    }
    if (bounds.isEmpty()) return;
    bounds.expandByScalar(PADDING);
    const {x, y} = bounds.getSize(new THREE.Vector3());
    const limit = Math.min(MAX_SIDE, renderer.capabilities.maxTextureSize);
    const metres = Math.max(0.5, x / limit, y / limit);
    const width = Math.ceil(x / metres);
    const height = Math.ceil(y / metres);
    const area = this.uniforms.oatContactBounds;
    area.value.set(bounds.min.x, bounds.min.y, 1 / x, 1 / y);
    this.uniforms.oatContactStep.value.set(0.55 / x, 0.55 / y);

    // The key light shines from the north-west. Cap the offset for tall
    // buildings so this stays a contact cue, not a long simulated sun shadow.
    const projection = new THREE.ShaderMaterial({
      uniforms: {area},
      vertexShader: `
        uniform vec4 area;
        void main() {
          vec2 xy = position.xy + vec2(0.22, -0.13) * clamp(position.z, 0.0, 14.0);
          vec2 uv = (xy - area.xy) * area.zw;
          gl_Position = vec4(uv * 2.0 - 1.0, 0.0, 1.0);
        }`,
      fragmentShader: "void main() { gl_FragColor = vec4(1.0); }",
      side: THREE.DoubleSide,
      depthTest: false,
      depthWrite: false,
    });
    const mask = new THREE.Scene();
    mask.background = new THREE.Color(0);
    for (const geometry of buildings) {
      const mesh = new THREE.Mesh(geometry, projection);
      mesh.frustumCulled = false;
      mask.add(mesh);
    }
    const previous = renderer.getRenderTarget();
    try {
      this.target = new THREE.WebGLRenderTarget(width, height, {
        format: THREE.RedFormat,
        depthBuffer: false,
        generateMipmaps: true,
        minFilter: THREE.LinearMipmapLinearFilter,
      });
      renderer.setRenderTarget(this.target);
      renderer.render(mask, new THREE.Camera());
      this.uniforms.oatContactMap.value = this.target.texture;
    } catch (error) {
      this.clear();
      console.warn("Ground contact shading unavailable", error);
    } finally {
      renderer.setRenderTarget(previous);
      projection.dispose();
    }
  }
}
