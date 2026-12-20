import { expect, test } from "vitest";
import { GLBGeometryLoader } from "/lib/GLBGeometryLoader.js";

function triangle({ normal = false, overrun = false } = {}) {
  const binary = new ArrayBuffer(44 + (normal ? 36 : 0));
  new Float32Array(binary, 0, 9).set([0, 0, 0, 1, 0, 0, 0, 1, 0]);
  new Uint16Array(binary, 36, 3).set([0, 1, 2]);
  const attributes = { POSITION: 0 };
  const accessors = [
    { bufferView: 0, componentType: 5126, type: "VEC3", count: 3 },
    {
      bufferView: 1,
      componentType: 5123,
      type: "SCALAR",
      count: overrun ? 4 : 3,
    },
  ];
  const bufferViews = [
    { byteOffset: 0, byteLength: 36 },
    { byteOffset: 36, byteLength: 6 },
  ];
  if (normal) {
    attributes.NORMAL = 2;
    bufferViews.push({ byteOffset: 44, byteLength: 36 });
    accessors.push({ ...accessors[0], bufferView: 2 });
    new Float32Array(binary, 44, 9).set([0, 0, 1, 0, 0, 1, 0, 0, 1]);
  }
  const json = JSON.stringify({
    asset: { version: "2.0" },
    buffers: [{ byteLength: binary.byteLength }],
    bufferViews,
    accessors,
    meshes: [{ primitives: [{ attributes, indices: 1 }] }],
  });
  const bytes = new TextEncoder().encode(
    json.padEnd(Math.ceil(json.length / 4) * 4),
  );
  const data = new ArrayBuffer(28 + bytes.length + binary.byteLength);
  new Uint32Array(data, 0, 5).set([
    0x46546c67,
    2,
    data.byteLength,
    bytes.length,
    0x4e4f534a,
  ]);
  new Uint8Array(data, 20, bytes.length).set(bytes);
  new Uint32Array(data, 20 + bytes.length, 2).set([
    binary.byteLength,
    0x004e4942,
  ]);
  new Uint8Array(data, 28 + bytes.length).set(new Uint8Array(binary));
  return data;
}

test.each([true, false])(
  "GLB attributes reference the download buffer (normals %s)",
  (normal) => {
    const data = triangle({ normal });
    const geometry = new GLBGeometryLoader().parse(data);
    expect(geometry.index.array.buffer).toBe(data);
    expect(geometry.index.array).toEqual(new Uint16Array([0, 1, 2]));
    expect(geometry.hasAttribute("normal")).toBe(normal);
    for (const attribute of Object.values(geometry.attributes))
      expect(attribute.array.buffer).toBe(data);
    expect(geometry.boundingBox.max.toArray()).toEqual([1, 1, 0]);
  },
);

test("an index accessor cannot read beyond its own GLB buffer view", () => {
  expect(() =>
    new GLBGeometryLoader().parse(triangle({ overrun: true })),
  ).toThrow(/range/);
});
