import * as THREE from "/lib/three.module.js";

import {HongKongShading, OCCLUSION} from "/js/viewer/open3dhk.js";

export function isAtlasScene(scene) {
  return scene?.provider === "globalbuildingatlas"
    || (!scene?.provider && scene?.gba?.dataset === "GlobalBuildingAtlas");
}

// Representative local solar time, not a dated astronomical simulation.
// Limit low-angle shadows near the poles to keep the bake resolution useful.
export function atlasSun(latitude, preset) {
  const hour = THREE.MathUtils.degToRad(({morning: -45, noon: 0, afternoon: 45})[preset]);
  const lat = THREE.MathUtils.degToRad(THREE.MathUtils.clamp(latitude ?? 0, -65, 65));
  const direction = new THREE.Vector3(
    -Math.sin(hour), -Math.sin(lat) * Math.cos(hour), Math.cos(lat) * Math.cos(hour),
  );
  if (latitude == null) direction.x *= 0.32;
  return direction.normalize();
}

export class GroundContacts extends HongKongShading {
  constructor() {
    super(2048);
  }

  get target() {
    return this.targets[0] ?? null;
  }

  apply(material, category) {
    if (category === "BUILDING") {
      material.flatShading = true;
      material.polygonOffset = false;
      material.defines = {...material.defines, ATLAS_LOD1: 1};
      super.apply(material, category);
      return;
    }
    // The draped map uses MeshBasicMaterial. Shade it and the fallback
    // ground from the same height maps as the building facades.
    material.onBeforeCompile = (shader) => {
      Object.assign(shader.uniforms, this.uniforms);
      shader.vertexShader = "varying vec3 groundPoint;\n" + shader.vertexShader.replace(
        "#include <begin_vertex>",
        `#include <begin_vertex>
        groundPoint = (modelMatrix * vec4(position, 1.0)).xyz;`,
      );
      shader.fragmentShader = `varying vec3 groundPoint;
        ${OCCLUSION}
      ` + shader.fragmentShader.replace("#include <map_fragment>", `
        #include <map_fragment>
        #ifdef USE_MAP
          vec3 c = diffuseColor.rgb;
          float water = smoothstep(0.12, 0.28, c.b - c.r);
          float park = smoothstep(0.035, 0.12, c.g - c.r) * (1.0 - water);
          vec3 paving = c * 0.95 - vec3(0.18,0.16,0.14);
          paving = mix(paving, c * vec3(0.54,0.76,0.63), park);
          diffuseColor.rgb = mix(paving, c * vec3(0.25,0.58,0.66), water);
        #endif
        float exposure = hkShade(groundPoint, vec3(0.0,0.0,1.0));
        diffuseColor.rgb *= mix(vec3(0.74,0.85,1.0), vec3(1.0), exposure) * exposure;
      `);
    };
  }
}
