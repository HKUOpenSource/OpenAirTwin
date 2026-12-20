// Open3Dhk uses local metres, Z up. Keep cells aligned with the 750 x 600 m tiles.
const WIDTH = 125;
const HEIGHT = 120;

function partition(positions, indices) {
  const owners = new Int32Array(positions.length / 3).fill(-1);
  const cells = [];
  const lookup = new Map();
  for (let i = 0; i < indices.length; i += 3) {
    const a = indices[i] * 3, b = indices[i + 1] * 3, c = indices[i + 2] * 3;
    const x = Math.floor((positions[a] + positions[b] + positions[c]) / (3 * WIDTH));
    const y = Math.floor((positions[a+1] + positions[b+1] + positions[c+1]) / (3 * HEIGHT));
    const key = x * 65536 + y;
    let id = lookup.get(key);
    if (id === undefined) {
      id = cells.length;
      lookup.set(key, id);
      cells.push({min: [Infinity, Infinity, Infinity], max: [-Infinity, -Infinity, -Infinity], count: 0, runs: []});
    }
    const cell = cells[id];
    cell.count += 3;
    // Encode consecutive full-resolution triangles as [start, end) pairs.
    // The source index stays in its original order for picking.
    const runs = cell.runs;
    if (runs[runs.length - 1] === i) runs[runs.length - 1] += 3;
    else runs.push(i, i + 3);
    // Include long triangles in their entirety. Shared edges must be identical
    // even when the cells on their two sides choose different detail levels.
    for (let j = i; j < i + 3; ++j) {
      const vertex = indices[j];
      if (owners[vertex] === id) continue;
      owners[vertex] = owners[vertex] === -1 ? id : -2;
      for (let axis = 0; axis < 3; ++axis) {
        const v = positions[vertex * 3 + axis];
        if (v < cell.min[axis]) cell.min[axis] = v;
        if (v > cell.max[axis]) cell.max[axis] = v;
      }
    }
  }

  for (const cell of cells) {
    cell.runs = new Uint32Array(cell.runs);
    cell.counts = [cell.count];
  }
  return {cells, owners};
}

// Reuse the first source vertex in each occupied voxel. Never weld across
// facade ranges, tile seams or partition boundaries. No new positions or normals.
function cluster(positions, owners, ranges, step) {
  const mapping = new Uint32Array(owners.length);
  const representatives = new Map();
  let range = 0;
  for (let i = 0; i < owners.length; ++i) {
    if (i === ranges?.[range]?.[0]) {
      representatives.clear();
      ++range;
    }
    const x = positions[3*i], y = positions[3*i+1], z = positions[3*i+2];
    if (owners[i] < 0 || x % 750 === 0 || y % 600 === 0) {
      mapping[i] = i;
      continue;
    }
    const ix = Math.floor(x / step), iy = Math.floor(y / step), iz = Math.floor(z / step);
    // Grid coordinates are local to a tile. A vertex from another cell
    // cannot replace one here, even if they share a voxel.
    const key = ix + 65536 * iy + 4294967296 * iz;
    const prior = representatives.get(key);
    if (prior === undefined || owners[prior] !== owners[i]) {
      representatives.set(key, i);
      mapping[i] = i;
    } else {
      mapping[i] = prior;
    }
  }
  return mapping;
}

function simplify(indices, cells, mapping) {
  const output = new indices.constructor(indices.length);
  let end = 0;
  for (const cell of cells) {
    const start = end;
    const runs = cell.runs;
    for (let r = 0; r < runs.length; r += 2) {
      for (let i = runs[r]; i < runs[r + 1]; i += 3) {
        const a = mapping[indices[i]], b = mapping[indices[i+1]], c = mapping[indices[i+2]];
        if (a === b || a === c || b === c) continue;
        output[end++] = a;
        output[end++] = b;
        output[end++] = c;
      }
    }
    cell.counts.push(end - start);
  }
  return output.slice(0, end);
}

export function buildGrid({positions, indices, ranges, category, smooth}) {
  const {cells, owners} = partition(positions, indices);
  const levels = [];
  // Imported smooth normals belong to the original topology.
  if (!smooth) {
    const steps = category === "BUILDING" ? [0.6, 1.2, 2] : [1, 2.5, 4];
    for (const step of steps) {
      levels.push(simplify(indices, cells, cluster(positions, owners, ranges, step)));
    }
  }
  return {cells, levels};
}
