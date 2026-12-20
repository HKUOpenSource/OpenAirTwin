import { expect, test } from "@playwright/test";
import { openModulePage } from "./workbench-fixture.js";

test("asset manager loads real uncompressed GLB and PLY fixtures", async ({
  page,
}) => {
  await openModulePage(page);
  const result = await page.evaluate(async () => {
    const { AssetManager } = await import("/js/viewer/asset_manager.js");

    function bytesToDataUrl(bytes, mimeType) {
      let binary = "";
      for (let offset = 0; offset < bytes.length; offset += 0x8000) {
        binary += String.fromCharCode(
          ...bytes.subarray(offset, offset + 0x8000),
        );
      }
      return `data:${mimeType};base64,${btoa(binary)}`;
    }

    function triangleGlbUrl() {
      const gltf = {
        asset: { version: "2.0" },
        buffers: [{ byteLength: 36 }],
        bufferViews: [
          { buffer: 0, byteOffset: 0, byteLength: 36, target: 34962 },
        ],
        accessors: [
          {
            bufferView: 0,
            componentType: 5126,
            count: 3,
            type: "VEC3",
            min: [0, 0, 0],
            max: [1, 1, 0],
          },
        ],
        meshes: [{ primitives: [{ attributes: { POSITION: 0 } }] }],
        nodes: [{ mesh: 0 }],
        scenes: [{ nodes: [0] }],
        scene: 0,
      };
      const encodedJson = new TextEncoder().encode(JSON.stringify(gltf));
      const jsonLength = Math.ceil(encodedJson.length / 4) * 4;
      const binary = new Uint8Array(36);
      new Float32Array(binary.buffer).set([0, 0, 0, 1, 0, 0, 0, 1, 0]);
      const totalLength = 12 + 8 + jsonLength + 8 + binary.length;
      const glb = new Uint8Array(totalLength);
      const view = new DataView(glb.buffer);
      view.setUint32(0, 0x46546c67, true);
      view.setUint32(4, 2, true);
      view.setUint32(8, totalLength, true);
      view.setUint32(12, jsonLength, true);
      view.setUint32(16, 0x4e4f534a, true);
      glb.fill(0x20, 20, 20 + jsonLength);
      glb.set(encodedJson, 20);
      const binaryHeader = 20 + jsonLength;
      view.setUint32(binaryHeader, binary.length, true);
      view.setUint32(binaryHeader + 4, 0x004e4942, true);
      glb.set(binary, binaryHeader + 8);
      return bytesToDataUrl(glb, "model/gltf-binary");
    }

    const plyText = [
      "ply",
      "format ascii 1.0",
      "element vertex 3",
      "property float x",
      "property float y",
      "property float z",
      "element face 1",
      "property list uchar int vertex_indices",
      "end_header",
      "0 0 0",
      "1 0 0",
      "0 1 0",
      "3 0 1 2",
      "",
    ].join("\n");
    const assets = new AssetManager();
    assets.register({
      id: "triangle-glb",
      url: triangleGlbUrl(),
      format: "glb",
      units: 1,
      upAxis: "Z",
      pivot: "origin",
      license: {
        name: "test fixture",
        source: "generated",
        attribution: "OpenAirTwin tests",
      },
    });
    assets.register({
      id: "triangle-ply",
      url: `data:application/octet-stream,${encodeURIComponent(plyText)}`,
      format: "ply",
      material: { color: "#336699", roughness: 0.5, metalness: 0.1 },
    });
    const [glb, ply] = await Promise.all([
      assets.instantiate("triangle-glb", { position: [1, 2, 3] }),
      assets.instantiate("triangle-ply", { scale: [2, 2, 2] }),
    ]);
    let glbVertices = 0;
    let plyVertices = 0;
    let plyColor = null;
    glb.traverse((child) => {
      glbVertices += child.geometry?.getAttribute?.("position")?.count || 0;
    });
    ply.traverse((child) => {
      plyVertices += child.geometry?.getAttribute?.("position")?.count || 0;
      if (child.material?.color) plyColor = child.material.color.getHexString();
    });
    const descriptorLicense = assets.descriptor("triangle-glb").license.name;
    assets.release(glb);
    assets.release(ply);
    assets.clearCache();
    return {
      glbVertices,
      plyVertices,
      plyColor,
      glbPosition: glb.position.toArray(),
      plyScale: ply.scale.toArray(),
      descriptorLicense,
    };
  });
  expect(result).toEqual({
    glbVertices: 3,
    plyVertices: 3,
    plyColor: "336699",
    glbPosition: [1, 2, 3],
    plyScale: [2, 2, 2],
    descriptorLicense: "test fixture",
  });
});

test("radar drone assets load, instantiate, align and release through AssetManager", async ({
  page,
}) => {
  test.setTimeout(120_000);
  await openModulePage(page);
  const result = await page.evaluate(async () => {
    const THREE = await import("/lib/three.module.js");
    const { AssetManager } = await import("/js/viewer/asset_manager.js");
    const response = await fetch("/assets/radar/drones/manifest.json");
    if (!response.ok)
      throw new Error(
        `Radar asset manifest request failed: ${response.status}`,
      );
    const manifest = await response.json();
    const assets = new AssetManager();
    const observations = [];

    for (const descriptor of manifest.assets) {
      assets.register({
        id: descriptor.id,
        url: descriptor.visual.url,
        format: descriptor.visual.format,
        units: 1,
        upAxis: "Z",
        pivot: "origin",
        license: descriptor.license,
      });
      const instance = await assets.instantiate(descriptor.id);
      const bounds = new THREE.Box3().setFromObject(instance);
      const size = bounds.getSize(new THREE.Vector3()).toArray();
      const center = bounds.getCenter(new THREE.Vector3()).toArray();
      let meshCount = 0;
      let texturedMeshCount = 0;
      instance.traverse((child) => {
        if (!child.isMesh) return;
        meshCount += 1;
        const materials = Array.isArray(child.material)
          ? child.material
          : [child.material];
        if (materials.some((material) => material?.map)) texturedMeshCount += 1;
      });
      observations.push({
        id: descriptor.id,
        size,
        expectedSize: descriptor.visual.bounds_m.size,
        center,
        meshCount,
        texturedMeshCount,
        attribution: assets.descriptor(descriptor.id).license.attribution,
        released: assets.release(instance),
      });
    }

    assets.clearCache();
    return {
      schemaVersion: manifest.schema_version,
      releaseStatus: manifest.release_gate.status,
      alignmentToleranceM: manifest.limits.alignment_tolerance_m,
      observations,
      cachedAssets: assets._records.size,
      cachedSources: assets._sourceRecords.size,
    };
  });

  expect(result.schemaVersion).toBe(1);
  expect(result.releaseStatus).toBe("approved");
  expect(result.observations.map((item) => item.id)).toEqual([
    "dji-air-2s",
    "dji-mavic-3-cine",
    "dji-mini-3",
    "dji-mini-3-pro",
  ]);
  for (const observation of result.observations) {
    expect(observation.released).toBe(true);
    expect(observation.meshCount).toBeGreaterThan(0);
    expect(observation.texturedMeshCount).toBeGreaterThan(0);
    expect(observation.attribution.length).toBeGreaterThan(0);
    observation.center.forEach((value) =>
      expect(Math.abs(value)).toBeLessThan(result.alignmentToleranceM),
    );
    observation.size.forEach((value, index) => {
      expect(Math.abs(value - observation.expectedSize[index])).toBeLessThan(
        result.alignmentToleranceM,
      );
    });
  }
  expect(result.cachedAssets).toBe(0);
  expect(result.cachedSources).toBe(0);
});

test("radar target scene keeps visual transforms and IDs stable while releasing instances", async ({
  page,
}) => {
  test.setTimeout(120_000);
  await openModulePage(page);
  const result = await page.evaluate(async () => {
    const THREE = await import("/lib/three.module.js");
    const { AssetManager } = await import("/js/viewer/asset_manager.js");
    const { RadarTargetScene } =
      await import("/js/features/radar/target_scene.js");
    const manifest = await fetch("/assets/radar/drones/manifest.json").then(
      (response) => response.json(),
    );
    const assets = new AssetManager();
    for (const descriptor of manifest.assets) {
      assets.register({
        id: descriptor.id,
        url: descriptor.visual.url,
        format: descriptor.visual.format,
        units: 1,
        upAxis: "Z",
        pivot: "origin",
        license: descriptor.license,
      });
    }

    const group = new THREE.Group();
    const targets = new RadarTargetScene({ assetManager: assets, group });
    await targets.sync([
      {
        id: "alpha",
        asset_id: "dji-mini-3",
        position: [20, 1, 10],
        orientation: [0, 0, 0],
        velocity: [8, 0, 0],
        rcs_m2: 0.02,
      },
      {
        id: "bravo",
        asset_id: "dji-air-2s",
        position: [50, -2, 15],
        orientation: [0.1, 0.2, 0.3],
        velocity: [0, -4, 1],
        rcs_m2: 0.04,
      },
    ]);
    const firstAlpha = targets.instanceForTarget("alpha");
    const firstBravo = targets.instanceForTarget("bravo");
    const alphaSize = new THREE.Box3()
      .setFromObject(firstAlpha)
      .getSize(new THREE.Vector3())
      .toArray();
    const expectedAlphaSize = manifest.assets.find(
      (item) => item.id === "dji-mini-3",
    ).visual.bounds_m.size;
    const initial = {
      size: targets.size,
      children: group.children.length,
      alphaName: firstAlpha.name,
      alphaPosition: firstAlpha.position.toArray(),
      alphaSize,
      expectedAlphaSize,
      bravoTargetId: targets.targetIdForVisualInstance(
        "radar-target-visual-bravo",
      ),
      bravoSionnaName: firstBravo.userData.radarSionnaObjectName,
      bravoVelocity: firstBravo.userData.radarVelocityMps,
    };

    await targets.sync([
      {
        id: "alpha",
        asset_id: "dji-mini-3",
        position: [20, 1, 10],
        orientation: [0, 0, Math.PI / 2],
        velocity: [0, 8, 0],
        rcs_m2: 0.02,
      },
      {
        id: "bravo",
        asset_id: "dji-air-2s",
        position: [50, -2, 15],
        orientation: [0.1, 0.2, 0.3],
        velocity: [0, -4, 1],
        rcs_m2: 0.04,
      },
    ]);
    const alignedAlpha = targets.instanceForTarget("alpha");
    const alignedHeading = {
      reusedAlpha: alignedAlpha === firstAlpha,
      forward: new THREE.Vector3(1, 0, 0)
        .applyQuaternion(alignedAlpha.quaternion)
        .toArray(),
      velocity: alignedAlpha.userData.radarVelocityMps,
    };

    await targets.sync([
      {
        id: "alpha",
        asset_id: "dji-mini-3",
        position: [80, 3, 20],
        orientation: [0.4, 0.5, 0.6],
        velocity: [-5, 0, 0],
        rcs_m2: 0.03,
      },
      {
        id: "charlie",
        asset_id: "dji-mavic-3-cine",
        position: [100, 0, 30],
        orientation: [0, 0, 0],
        velocity: [0, 0, 0],
        rcs_m2: 0.05,
      },
    ]);
    const updatedAlpha = targets.instanceForTarget("alpha");
    const updated = {
      size: targets.size,
      children: group.children.length,
      reusedAlpha: updatedAlpha === firstAlpha,
      alphaPosition: updatedAlpha.position.toArray(),
      alphaOrientation: [
        updatedAlpha.rotation.x,
        updatedAlpha.rotation.y,
        updatedAlpha.rotation.z,
      ],
      alphaVelocity: updatedAlpha.userData.radarVelocityMps,
      removedBravoParent: firstBravo.parent,
      ids: targets.snapshot().map((target) => ({
        id: target.id,
        visual: target.visualInstanceId,
        sionna: target.sionnaObjectName,
      })),
    };

    const alphaBeforeDispose = targets.instanceForTarget("alpha");
    targets.dispose();
    assets.clearCache();

    let resolveDelayedInstance;
    let delayedReleaseCount = 0;
    const delayedAssets = {
      instantiate: () =>
        new Promise((resolve) => {
          resolveDelayedInstance = resolve;
        }),
      release: (instance) => {
        delayedReleaseCount += 1;
        instance.removeFromParent();
        return true;
      },
    };
    const delayedGroup = new THREE.Group();
    const delayedTargets = new RadarTargetScene({
      assetManager: delayedAssets,
      group: delayedGroup,
    });
    const delayedSync = delayedTargets.sync([
      {
        id: "delayed",
        asset_id: "dji-mini-3",
        position: [20, 0, 10],
        orientation: [0, 0, 0],
        velocity: [0, 0, 0],
        rcs_m2: 0.01,
      },
    ]);
    delayedTargets.dispose();
    resolveDelayedInstance(new THREE.Group());
    await delayedSync;
    return {
      initial,
      alignedHeading,
      updated,
      disposed: {
        size: targets.size,
        children: group.children.length,
        alphaParent: alphaBeforeDispose.parent,
        cachedAssets: assets._records.size,
        cachedSources: assets._sourceRecords.size,
      },
      staleAsyncLoad: {
        size: delayedTargets.size,
        children: delayedGroup.children.length,
        releaseCount: delayedReleaseCount,
      },
      alignmentToleranceM: manifest.limits.alignment_tolerance_m,
    };
  });

  expect(result.initial.size).toBe(2);
  expect(result.initial.children).toBe(2);
  expect(result.initial.alphaName).toBe("radar-target-visual-alpha");
  expect(result.initial.alphaPosition).toEqual([20, 1, 10]);
  expect(result.initial.bravoTargetId).toBe("bravo");
  expect(result.initial.bravoSionnaName).toBe("radar-target-bravo");
  expect(result.initial.bravoVelocity).toEqual([0, -4, 1]);
  result.initial.alphaSize.forEach((value, index) => {
    expect(
      Math.abs(value - result.initial.expectedAlphaSize[index]),
    ).toBeLessThan(result.alignmentToleranceM);
  });
  expect(result.alignedHeading.reusedAlpha).toBe(true);
  expect(result.alignedHeading.velocity).toEqual([0, 8, 0]);
  expect(result.alignedHeading.forward[0]).toBeCloseTo(0, 6);
  expect(result.alignedHeading.forward[1]).toBeCloseTo(1, 6);
  expect(result.alignedHeading.forward[2]).toBeCloseTo(0, 6);
  expect(result.updated.size).toBe(2);
  expect(result.updated.children).toBe(2);
  expect(result.updated.reusedAlpha).toBe(true);
  expect(result.updated.alphaPosition).toEqual([80, 3, 20]);
  expect(result.updated.alphaOrientation).toEqual([0.4, 0.5, 0.6]);
  expect(result.updated.alphaVelocity).toEqual([-5, 0, 0]);
  expect(result.updated.removedBravoParent).toBe(null);
  expect(result.updated.ids).toEqual([
    {
      id: "alpha",
      visual: "radar-target-visual-alpha",
      sionna: "radar-target-alpha",
    },
    {
      id: "charlie",
      visual: "radar-target-visual-charlie",
      sionna: "radar-target-charlie",
    },
  ]);
  expect(result.disposed).toEqual({
    size: 0,
    children: 0,
    alphaParent: null,
    cachedAssets: 0,
    cachedSources: 0,
  });
  expect(result.staleAsyncLoad).toEqual({
    size: 0,
    children: 0,
    releaseCount: 1,
  });
});

test("Radar chart renders the maximum bounded matrix without a call-stack overflow", async ({
  page,
}) => {
  await openModulePage(page);
  const rendered = await page.evaluate(async () => {
    const { drawRadarRangeDoppler } =
      await import("/js/features/radar/charts.js");
    const canvas = document.createElement("canvas");
    canvas.style.width = "900px";
    canvas.style.height = "420px";
    document.body.append(canvas);
    const rangeBins = 512;
    const dopplerBins = 256;
    const rangeAxis = Array.from(
      { length: rangeBins },
      (_, index) => index * 1.17,
    );
    const dopplerAxis = Array.from(
      { length: dopplerBins },
      (_, index) => (index - dopplerBins / 2) * 122.1,
    );
    const matrix = Array.from({ length: dopplerBins }, (_, row) =>
      Array.from(
        { length: rangeBins },
        (_, column) => -130 + ((row * 17 + column * 13) % 61),
      ),
    );
    const layout = drawRadarRangeDoppler({
      canvas,
      result: {
        targets: [],
        detections: [],
        radar: { carrier_frequency_hz: 5.8e9 },
      },
      rangeDoppler: {
        equivalent_range_axis_m: rangeAxis,
        doppler_axis_hz: dopplerAxis,
        power_dbm: matrix,
      },
    });
    return {
      width: canvas.width,
      height: canvas.height,
      rangeBins: layout.ranges.length,
      dopplerBins: layout.dopplers.length,
    };
  });
  expect(rendered).toMatchObject({ rangeBins: 512, dopplerBins: 256 });
  expect(rendered.width).toBeGreaterThan(0);
  expect(rendered.height).toBeGreaterThan(0);
});

test("Atlas shadows follow building visibility without changing the indexed model", async ({ page }) => {
  await openModulePage(page);
  const result = await page.evaluate(async () => {
    const THREE = await import("/lib/three.module.js");
    const { Viewer } = await import("/js/viewer.js");
    const viewer = new Viewer(document.createElement("canvas"), { provider: "globalbuildingatlas" });
    const { renderer } = viewer;
    renderer.debug.checkShaderErrors = true;
    const camera = new THREE.OrthographicCamera(-12, 12, 12, -12, 1, 100);
    camera.position.z = 60;
    const target = new THREE.WebGLRenderTarget(96, 96);
    // A shared, smooth-normal GLB equivalent. Keep both caps and all walls.
    const box = new THREE.BufferGeometry();
    box.setAttribute("position", new THREE.Float32BufferAttribute([
      -4,-4,0, 4,-4,0, 4,4,0, -4,4,0, -4,-4,12, 4,-4,12, 4,4,12, -4,4,12,
    ], 3));
    box.setIndex([
      0,2,1, 0,3,2, 4,5,6, 4,6,7, 0,1,5, 0,5,4, 1,2,6, 1,6,5,
      2,3,7, 2,7,6, 3,0,4, 3,4,7,
    ]);
    box.computeVertexNormals();
    const originalNormals = box.getAttribute("normal");
    const makeBundle = (category) => ({ category, bundle_id: category, tile: "test", mesh_count: 1 });
    const ground = makeBundle("TERRAIN_TB");
    const building = makeBundle("BUILDING");
    viewer.loader.loadAsync = async (url) => url.endsWith("BUILDING")
      ? box : new THREE.PlaneGeometry(24, 24);
    const render = () => {
      renderer.setRenderTarget(target);
      renderer.render(viewer.scene, camera);
      const sample = (x) => {
        const data = new Uint8Array(4);
        renderer.readRenderTargetPixels(target, x, 48, 1, 1, data);
        return data[0];
      };
      const values = [sample(38), sample(58), sample(68), sample(84)];
      renderer.setRenderTarget(null);
      return values;
    };
    await viewer.syncBundles([ground, building]);
    const object = viewer.modelEntries.get("BUILDING").object;
    const first = viewer.contacts.target;
    let released = 0;
    first.addEventListener("dispose", () => released++);
    const modes = [];
    for (const light of [true, false]) {
      viewer.setLightweightMaterials(light);
      const [left, right, shadow, clear] = render();
      viewer.setCategoryVisible("BUILDING", false);
      const hidden = render()[2];
      viewer.setCategoryVisible("BUILDING", true);
      modes.push({
        flat: object.material.flatShading,
        roof: left > 0 && Math.abs(left - right) <= 1,
        contact: clear > shadow + 5 && hidden === clear,
        cached: first === viewer.contacts.target,
      });
    }
    const unchanged = object.geometry === box && box.index.count === 36 &&
      box.attributes.position.count === 8 && originalNormals === box.attributes.normal;
    viewer.setPerformanceMode("fast");
    const [, , nearWall, clear] = render();
    const fast = viewer.contacts.target === null && nearWall === clear;
    viewer.setPerformanceMode("quality");
    const rebuilt = viewer.contacts.target !== null && viewer.contacts.target !== first;
    await viewer.syncBundles([ground]);
    const removed = viewer.contacts.target === null;
    const glError = renderer.getContext().getError();
    target.dispose();
    viewer.clearModels();
    viewer.dispose();
    return { modes, unchanged, released, fast, rebuilt, removed, glError };
  });
  const expected = { flat: true, roof: true, contact: true, cached: true };
  expect(result).toEqual({
    modes: [expected, expected], unchanged: true, released: 1,
    fast: true, rebuilt: true, removed: true, glError: 0,
  });
});

test("Hong Kong lighting respects elevation, layer visibility and original geometry", async ({ page }) => {
  await openModulePage(page);
  const errors = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  const result = await page.evaluate(async () => {
    const THREE = await import("/lib/three.module.js");
    const { Viewer } = await import("/js/viewer.js");
    const viewer = new Viewer(document.createElement("canvas"), {}, [{ id: "11_SW_7A" }]);
    const { renderer } = viewer;
    renderer.debug.checkShaderErrors = true;
    const camera = new THREE.OrthographicCamera(-16, 16, 16, -16, 1, 100);
    camera.position.z = 170;
    const ground = new THREE.PlaneGeometry(32, 32).translate(0, 0, 100);
    ground.deleteAttribute("normal"); // compact flat mesh alongside a legacy GLB
    const box = new THREE.BoxGeometry(8, 8, 12).translate(0, 0, 106);
    box.userData.oatFacadeRanges = [[12, 12], [24, 190]];
    const { index, attributes: { position, normal } } = box;
    const bundles = ["TERRAIN_TB", "BUILDING"].map((category) => ({
      category, bundle_id: category, tile: "11_SW_7A", mesh_count: 1,
    }));
    viewer.loader.loadAsync = async (url) => url.endsWith("BUILDING") ? box : ground;
    const previews = [];
    await viewer.syncBundles(bundles, (event) => {
      if (event.previewReady) previews.push([viewer.modelEntries.size, viewer.contacts.targets.length]);
    });
    const target = new THREE.WebGLRenderTarget(128, 128);
    function sample() {
      renderer.setRenderTarget(target);
      renderer.render(viewer.scene, camera);
      const read = (x, y) => {
        const pixel = new Uint8Array(4);
        renderer.readRenderTargetPixels(target, x, y, 1, 1, pixel);
        return pixel[0];
      };
      const values = [read(64, 64), read(92, 48), read(13, 64), read(46, 64)];
      renderer.setRenderTarget(null);
      return values;
    }
    const modes = [];
    for (const lightweight of [true, false]) {
      viewer.setLightweightMaterials(lightweight);
      const [roof, shadow, clear, contact] = sample();
      viewer.setCategoryVisible("BUILDING", false);
      const hidden = sample()[1];
      viewer.setCategoryVisible("BUILDING", true);
      const flat = viewer.modelEntries.get("TERRAIN_TB").object.material.flatShading;
      modes.push({ roof, shadow, clear, contact, hidden, flat });
    }
    const tones = box.getAttribute("oatTone").array;
    const original = box.index === index && box.attributes.normal === normal
      && box.attributes.position === position;
    viewer.setPerformanceMode("fast");
    const fast = sample();
    const released = viewer.contacts.targets.length === 0;
    viewer.setPerformanceMode("quality");
    const quality = sample();
    const error = renderer.getContext().getError();
    target.dispose();
    viewer.clearModels();
    viewer.dispose();
    return { modes, original, tones: [tones[11], tones[12]], fast, quality, released, error, previews };
  });
  expect(errors).toEqual([]);
  expect(result).toMatchObject({ original: true, tones: [12, 190], released: true, error: 0 });
  expect(result.previews).toEqual([[2, 2]]);
  for (const { roof, shadow, clear, contact, hidden, flat } of result.modes) {
    expect(flat).toBe(true);
    expect(roof).toBeGreaterThan(0);
    expect(clear).toBeGreaterThan(shadow + 5);
    expect(clear).toBeGreaterThan(contact + 2);
    expect(hidden).toBeCloseTo(clear, 0);
  }
  expect(result.fast[1]).toBe(result.fast[2]);
  expect(result.quality[1]).toBeLessThan(result.quality[2]);
});

test("Hong Kong daylight and background controls preserve clay materials and survey positions", async ({ page }) => {
  await openModulePage(page);
  const errors = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  const state = await page.evaluate(async () => {
    const THREE = await import("/lib/three.module.js");
    const { Viewer } = await import("/js/viewer.js");
    const tile = "11_SW_7C";
    const viewer = new Viewer(document.createElement("canvas"), {}, [{ id: tile }]);
    viewer.renderer.debug.checkShaderErrors = true;
    const geometry = new THREE.BoxGeometry(40, 40, 80);
    let disposed = false;
    geometry.addEventListener("dispose", () => { disposed = true; });
    viewer.loader.loadAsync = async () => geometry;
    await viewer.syncBundles([{ category: "BUILDING", bundle_id: "tower", tile, mesh_count: 1 }]);
    const mesh = viewer.modelEntries.get("tower").object;
    const before = mesh.geometry.attributes.position;
    const clay = mesh.material.map === null;
    const states = [];
    for (const sun of ["morning", "noon", "afternoon"]) {
      const enable = sun !== "noon";
      viewer.setHongKongAppearance({ sun, context: enable });
      viewer.setLightweightMaterials(enable);
      viewer.renderer.render(viewer.scene, viewer.camera);
      states.push([
        Math.sign(viewer.contacts.uniforms.hkSlope.value.x),
        mesh.material.map === null,
        viewer.hkAppearance.group.visible,
        mesh.geometry.attributes.position === before,
      ]);
    }
    const independent = viewer.hkAppearance.group.parent === viewer.scene;
    viewer.clearModels();
    const hidden = !viewer.hkAppearance.group.visible;
    viewer.dispose();
    return { states, clay, independent, hidden, disposed };
  });
  expect(errors).toEqual([]);
  expect(state).toEqual({
    states: [[1, true, true, true], [-1, true, false, true], [-1, true, true, true]],
    clay: true, independent: true, hidden: true, disposed: true,
  });
});

test("Hong Kong credits collapse and stay accessible when the background changes", async ({ page }) => {
  await openModulePage(page);
  await page.clock.install();
  await page.mouse.move(600, 400);
  await page.evaluate(async () => {
    const { Viewer } = await import("/js/viewer.js");
    const viewer = new Viewer(document.createElement("canvas"), {}, [{ id: "11_SW_7C" }]);
    window.creditViewer = viewer;
    viewer.basemap.setHongKongCredits(true, true);
    viewer.setBasemapAttributionVisible(true);
  });
  const info = page.getByLabel("Data sources");
  const survey = page.getByRole("link", { name: "Open3Dhk" });
  const background = page.getByRole("link", { name: "OpenStreetMap" });
  await expect(background).toBeVisible();
  await page.clock.fastForward(5100);
  await expect(survey).toBeHidden();
  await info.click();
  await expect(background).toBeVisible();
  await page.evaluate(() => window.creditViewer.basemap.setHongKongCredits(true, false));
  await expect(background).toBeHidden();
  await expect(survey).toBeVisible();
  await info.press("Escape");
  await expect(survey).toBeHidden();
  await expect(info).toBeFocused();
  await page.evaluate(() => window.creditViewer.dispose());
  await expect(info).toHaveCount(0);
});

test("Hong Kong background outlines only the exterior of loaded tiles", async ({ page }) => {
  await openModulePage(page);
  const surface = await page.evaluate(() =>
    document.createElement("canvas").toDataURL("image/jpeg").split(",")[1],
  );
  await page.route("**/api/scene/hk-context", (route) => route.fulfill({
    json: {
      surface, grid: 1, radius: 64, heights: [0, 0, 0, 0], buildings: [],
      bounds: { west: [-32, -16, 0, 16], east: [0, -16, 32, 16] },
    },
  }));
  const result = await page.evaluate(async () => {
    const THREE = await import("/lib/three.module.js");
    const { Viewer } = await import("/js/viewer.js");
    const viewer = new Viewer(document.createElement("canvas"), { provider: "open3dhk", hk_context: true }, []);
    const { renderer, hkAppearance } = viewer;
    const camera = new THREE.OrthographicCamera(-64, 64, 64, -64, 1, 200);
    camera.position.z = 100;
    renderer.setPixelRatio(1);
    renderer.setSize(128, 128);
    const gl = renderer.getContext();
    const row = new Uint8Array(128 * 4);
    const render = (tiles, enabled = true) => {
      hkAppearance.update(tiles, enabled, "afternoon");
      renderer.render(hkAppearance.group, camera);
      gl.readPixels(0, 64, 128, 1, gl.RGBA, gl.UNSIGNED_BYTE, row);
      // One pixel per metre. Probe just outside each possible perimeter.
      return [31, 64, 96].map((x) => row[x * 4 + 1] - row[x * 4] > 80);
    };
    hkAppearance.update(["west"], true, "afternoon");
    await hkAppearance.pending;
    const single = render(["west"]);
    const joined = render(["west", "east"]);
    const hidden = render(["west", "east"], false);
    viewer.dispose();
    return { single, joined, hidden };
  });
  expect(result).toEqual({
    single: [true, true, false],
    joined: [true, false, true],
    hidden: [false, false, false],
  });
});
