"""Bounded changes to GBA prisms in the same float32 ENU frame as the PLY.

Only imported while building an Atlas scene. Source references are one-based
(feature, polygon) pairs in the retained merged GeoJSON, not provider IDs.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import math

import numpy as np
import shapely
from shapely.errors import GEOSException

from backend.scene.lod1_layers import (
    MAX_MEMBERS, SLIVER, KeepOriginal, Shell, build_shell, components, minimum_angle_sine,
)
from backend.scene.lod1_overlap import (
    AREA_EPSILON, SNAP_M, compatible, corner_candidates, covers,
    shared_corner, shared_wall, union_area, wall_candidates,
)

MAX_SHIFT = 0.15
MAX_AREA_FRACTION = 0.005
SHORT_EDGE = 0.20
NEAR_STRAIGHT = math.sin(math.radians(1))
NEAR_RIGHT = math.radians(3)
MAX_EXAMPLES = 100
CLEARANCE = 2 * MAX_SHIFT + 0.01
MAX_PAIRS = 1_000_000
MAX_OVERLAP_M2 = 1.0
MAX_OVERLAP_FRACTION = 0.01


@dataclass
class Building:
    ref: tuple[int, int]
    cells: tuple
    height: float
    shape: shapely.Geometry
    solids: list
    lengths: list
    repaired: bool
    height_kind: str
    source: shapely.Polygon
    source_id: str | int | None
    members: int = 1
    shell: Shell | None = None


def _turn(a, b, c):
    ab = complex(b[0] - a[0], b[1] - a[1])
    bc = complex(c[0] - b[0], c[1] - b[1])
    return (ab.conjugate() * bc).imag / (abs(ab) * abs(bc))


def _prune(points):
    """Remove isolated shallow kinks, preserving returns and sampled curves."""
    if len(points) < 4:
        return points
    turns = [_turn(points[i-1], b, points[(i+1) % len(points)]) for i, b in enumerate(points)]
    result = []
    for i, b in enumerate(points):
        a = result[-1] if result else points[-1]
        c = points[(i + 1) % len(points)]
        ab, bc, ac = math.dist(a, b), math.dist(b, c), math.dist(a, c)
        if ac >= max(ab, bc) and min(ab, bc) > 0:
            turn = abs(_turn(a, b, c))
            tiny = min(ab, bc) < SHORT_EDGE and turn <= math.sin(math.radians(15))
            # Successive shallow turns in the same direction may trace an arc.
            curved = any(0 < t * turns[i] and abs(t) <= math.sin(math.radians(15))
                         for t in (turns[i-1], turns[(i+1) % len(points)]))
            if not curved and (tiny or turn <= NEAR_STRAIGHT) and turn * ab * bc <= 0.05 * ac:
                continue
        result.append(b)
    return result if len(result) >= 3 else points


def _rectangle(points):
    """Fit only four near-perpendicular walls, keeping the building's bearing."""
    if len(points) != 4:
        return points
    edges = [complex(b[0]-a[0], b[1]-a[1]) for a, b in zip(points, points[1:]+points[:1])]
    if min(map(abs, edges)) < 1:
        return points
    axis = edges[0] / abs(edges[0])
    if any(abs((edge / edges[i-1]).real) > abs(edge / edges[i-1]) * math.sin(NEAR_RIGHT)
           for i, edge in enumerate(edges)):
        return points
    # Opposite edges have the same direction after undoing the quarter turns.
    sign = 1j if (edges[1] / axis).imag > 0 else -1j
    direction = sum(edge / sign**i for i, edge in enumerate(edges))
    if not direction:
        return points
    axis = direction / abs(direction)
    a, b, c, d = [complex(x, y) / axis for x, y in points]
    x0, x1 = (a.real + d.real)/2, (b.real + c.real)/2
    y0, y1 = (a.imag + b.imag)/2, (c.imag + d.imag)/2
    fitted = [axis * p for p in (complex(x0, y0), complex(x1, y0), complex(x1, y1), complex(x0, y1))]
    result = [(p.real, p.imag) for p in fitted]
    return result if 0.002 < max(map(math.dist, points, result)) <= MAX_SHIFT else points


def _candidate(shape):
    outline = list(shape.exterior.coords)[:-1]
    pruned = _prune(outline)
    fitted = _rectangle(pruned)
    # If straightening fails the budget, still try removing the small spurs.
    if fitted != pruned:
        yield fitted, "squared"
    if pruned != outline:
        yield pruned, "simplified"


def _float_ring(points):
    return np.asarray(points, dtype=np.float32).tolist()


def _checked_change(original, proposed):
    if (proposed.geom_type != "Polygon" or not proposed.is_valid or proposed.is_empty or not proposed.boundary.is_simple
            or proposed.area < 0.25 or len(original.interiors) != len(proposed.interiors)):
        return None
    # Symmetric difference also catches a shift with zero net area change.
    fraction = original.symmetric_difference(proposed).area / original.area
    if fraction > MAX_AREA_FRACTION:
        return None
    shift = original.boundary.hausdorff_distance(proposed.boundary)
    # Discrete Hausdorff checks vertices. Check the segments between them too.
    if (shift > MAX_SHIFT or not original.boundary.buffer(MAX_SHIFT).covers(proposed.boundary)
            or not proposed.boundary.buffer(MAX_SHIFT).covers(original.boundary)):
        return None
    return shift, fraction


def _surface(vertices, faces, holes):
    """Validate a closed orientable surface and its Euler characteristic."""
    count = len(vertices)
    if (vertices.ndim != 2 or vertices.shape[1] != 3 or not count
            or faces.ndim != 2 or faces.shape[1] != 3 or not len(faces) or len(faces) % 2
            or not np.issubdtype(faces.dtype, np.integer) or faces.min() < 0 or faces.max() >= count
            or not np.isfinite(vertices).all()
            or count - len(faces) // 2 != 2 - 2 * holes):
        raise ValueError("Invalid LoD1 mesh dimensions")
    # Each undirected edge must occur twice, once in each direction.
    edges = faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2).astype(np.int64)
    keys = edges.min(axis=1) * count + edges.max(axis=1)
    order = keys.argsort()
    pairs = edges[order].reshape(-1, 2, 2)
    if (not np.array_equal(pairs[:, 0], pairs[:, 1, ::-1])
            or np.any(keys[order[1:-1:2]] == keys[order[2::2]])):
        raise ValueError("Open or non-manifold LoD1 mesh")
    triangles = vertices[faces].astype(np.float64)
    a, b, c = triangles.transpose(1, 0, 2)
    normal = np.cross(b-a, c-a)
    if np.any(~normal.any(axis=1)):
        raise ValueError("Degenerate LoD1 face")
    return triangles, normal[:, 2]


def check_solid(vertices, faces, area, holes):
    """Fail closed before publishing a prism whose caps or volume disagree."""
    triangles, nz = _surface(vertices, faces, holes)
    roof = nz > 0
    height = float(vertices[-1, 2])
    volume = np.dot(nz, triangles[:, 0, 2]) / 2
    base, top = np.split(vertices, 2)
    if (height <= 0
            or not np.array_equal(base[:, :2], top[:, :2])
            or np.any(base[:, 2] != 0) or np.any(top[:, 2] != height)
            or np.any(triangles[roof, :, 2] != height)
            or np.any(triangles[nz < 0, :, 2] != 0)
            or not math.isclose(volume, area * height, rel_tol=1e-6, abs_tol=1e-6)):
        raise ValueError("Invalid LoD1 orientation or volume")
    return int(np.count_nonzero(minimum_angle_sine(triangles[roof, :, :2]) < SLIVER))


def check_shell(shell):
    """Validate a stepped envelope independently of the roof construction."""
    from backend.scene.tile_bundles import _deduplicate_triangles

    vertices, faces = shell.vertices, shell.faces
    try:
        triangles, nz = _surface(vertices, faces, len(shell.footprint.interiors))
    except ValueError as exc:
        raise KeepOriginal("topology") from exc
    roof = nz > 0
    floor = nz < 0
    levels = triangles[roof, :, 2]
    a, b, c = triangles[nz == 0].transpose(1, 0, 2)
    wall_area = np.linalg.norm(np.cross(b-a, c-a), axis=1).sum() / 2
    if (not np.all(levels == levels[:, :1]) or np.any(triangles[floor, :, 2] != 0)
            or set(levels[:, 0]) != set(shell.levels)
            or not math.isclose(nz[roof].sum()/2, shell.footprint.area, rel_tol=1e-6)
            or not math.isclose(-nz[floor].sum()/2, shell.footprint.area, rel_tol=1e-6)
            or not math.isclose(np.dot(nz[roof], levels[:, 0])/2, shell.volume, rel_tol=1e-4)
            or not math.isclose(wall_area, shell.wall_area, rel_tol=1e-4)
            or len(_deduplicate_triangles(vertices, faces)) != len(faces)):
        raise KeepOriginal("surface")
    return int(np.count_nonzero(minimum_angle_sine(triangles[roof, :, :2]) < SLIVER))


def _check_render_contact(shell, neighbour):
    """A new wall must survive GLB deduplication with adjacent solids."""
    from backend.scene.tile_bundles import _deduplicate_triangles

    for vertices, faces in neighbour.solids:
        combined = np.concatenate((vertices, shell.vertices))
        indices = np.concatenate((faces, shell.faces + len(vertices)))
        if len(_deduplicate_triangles(combined, indices)) != len(indices):
            raise KeepOriginal("neighbour")


def _trial_pair(pair, candidates, rebuild):
    """Rebuild on copies, leaving both original meshes intact on rejection."""
    trials = []
    for item, candidate in zip(pair, candidates, strict=True):
        trial = replace(item)
        if not rebuild(trial, candidate):
            return None
        # A new junction near a corner can introduce needle triangles in
        # either roof even if both plan views look correct.
        before = check_solid(*item.solids[0], item.shape.area, 0)
        try:
            after = check_solid(*trial.solids[0], trial.shape.area, 0)
        except ValueError:
            return None
        if after > before:
            return None
        trials.append(trial)
    return trials


class AtlasQuality:
    def __init__(self, refine):
        self.buildings = []
        self.changes = []
        self.examples = []
        self.height_examples = []
        self.summary = dict(
            version=3, layered_groups=0, layered_buildings=0, hidden_roof_m2=0.0,
            checked_meshes=0, retained_reasons={},
            covered_solids=0, aligned_pairs=0, snapped_corners=0,
            resolved_overlaps=0, overlap_area_m2=0.0,
            refined=refine, adjusted=0, squared=0, vertices_removed=0,
            duplicates=0, merged=0, overlaps=0, contained=0, shared_walls=0,
            low=0, fallback=0, clamped=0, solids=0, courtyards=0, thin_roofs=0,
            max_shift_m=0.0, max_area_fraction=0.0,
        )

    def add(self, ref, cells, parts, solids, height, raw_height, repaired, source, source_id):
        polygons = [shapely.Polygon(p[0], p[1:]) for p in parts]
        shape = polygons[0] if len(parts) == 1 else shapely.MultiPolygon(polygons)
        try:
            value = float(raw_height)
        except (ValueError, TypeError):
            value = 0
        if not math.isfinite(value) or value <= 0:
            kind = "fallback"
        elif height != value:
            kind = "clamped"
        else:
            kind = "source"
        lengths = [[len(r) for r in rings] for rings in parts]
        original = shapely.Polygon(source[0], source[1:])
        self.buildings.append(Building(ref, cells, height, shape, solids, lengths, repaired, kind,
                                       original, source_id))

    def _deduplicate(self):
        seen = {}
        kept = []
        for item in self.buildings:
            key = (item.cells, item.height, item.shape.normalize().wkb, item.source.normalize().wkb)
            if item.height_kind == "source" and key in seen:
                self.summary["duplicates"] += 1
                self.changes.append(dict(action="duplicate", source=item.ref, kept=seen[key]))
                continue
            if item.height_kind == "source":
                seen[key] = item.ref
            kept.append(item)
        self.buildings = kept

    def _adjust(self, item, rebuild):
        original = item.shape
        for outline, action in _candidate(original):
            candidate = shapely.Polygon(_float_ring(outline), original.interiors)
            change = _checked_change(original, candidate)
            if not change or candidate.equals_exact(original, 0) or not rebuild(item, candidate):
                continue
            shift, fraction = change
            summary = self.summary
            summary["adjusted"] += 1
            summary["squared"] += int(action == "squared")
            summary["vertices_removed"] += len(original.exterior.coords) - len(candidate.exterior.coords)
            summary["max_shift_m"] = max(summary["max_shift_m"], shift)
            summary["max_area_fraction"] = max(summary["max_area_fraction"], fraction)
            self.changes.append(dict(action=action, source=item.ref, shift_m=shift,
                                     area_fraction=fraction, area_before_m2=original.area,
                                     area_after_m2=candidate.area))
            return

    def _merge(self, a, b, overlap, rebuild):
        union = a.shape.union(b.shape)
        if union.geom_type != "Polygon" or union.interiors:
            return False
        candidate = shapely.Polygon(_float_ring(union.exterior.coords)).simplify(0)
        change = _checked_change(union, candidate)
        if not change or change[0] > 0.002 or change[1] > 1e-5 or not rebuild(a, candidate):
            return False
        self.summary["merged"] += 1
        self.changes.append(dict(action="union", source=b.ref, kept=a.ref, overlap_m2=overlap,
                                 area_before_m2=union.area, area_after_m2=candidate.area,
                                 shift_m=change[0], area_fraction=change[1]))
        return True

    def _align(self, low, high, overlap, rebuild, *, corner):
        """Commit neither participant until both replacement meshes pass."""
        original = low.shape.union(high.shape)
        candidates = corner_candidates if corner else wall_candidates
        for left, right in candidates(low.shape, high.shape):
            changes = [_checked_change(low.shape, left), _checked_change(high.shape, right)]
            if not all(changes):
                continue
            if corner:
                if (not shared_corner(left, right) or max(c[0] for c in changes) > SNAP_M
                        or left.union(right).symmetric_difference(original).area > MAX_AREA_FRACTION * original.area):
                    continue
                length = 0.0
            else:
                length = shared_wall(left, right)
                if not length:
                    continue
                # A party wall is internal. Protect the occupied exterior too.
                outline = _checked_change(original, left.union(right))
                if not outline or outline[0] > 0.002 or outline[1] > 1e-5:
                    continue
            trials = _trial_pair((low, high), (left, right), rebuild)
            if trials:
                break
        else:
            return False

        for old, new in zip((low, high), trials, strict=True):
            old.shape, old.solids, old.lengths = new.shape, new.solids, new.lengths
        shift = max(c[0] for c in changes)
        fraction = max(c[1] for c in changes)
        self.summary["snapped_corners" if corner else "aligned_pairs"] += 1
        self.summary["max_shift_m"] = max(self.summary["max_shift_m"], shift)
        self.summary["max_area_fraction"] = max(self.summary["max_area_fraction"], fraction)
        self.changes.append(dict(action="corner" if corner else "align", sources=[low.ref, high.ref],
                                 source_ids=[low.source_id, high.source_id],
                                 overlap_m2=overlap, shared_length_m=length,
                                 shift_m=shift, area_fraction=fraction))
        return True

    def _relationships(self, rebuild, progress):
        """Inspect the original neighbourhood before modifying either participant."""
        items = self.buildings
        tree = shapely.STRtree([b.shape for b in items])
        degrees = np.zeros(len(items), dtype=np.int64)
        overlaps, contacts, covered = [], [], {}
        refine = self.summary["refined"]
        pairs = 0

        def priority(index):
            b = items[index]
            return b.shape.area, b.height, b.source.area, -index

        for i, item in enumerate(items):
            if i % 250 == 0:
                progress(i, len(items))
            shape = item.shape
            near = tree.query(shape, predicate="dwithin", distance=CLEARANCE)
            degrees[i] = len(near) - 1
            pairs += np.count_nonzero(near > i)
            if pairs > MAX_PAIRS:
                raise ValueError("Too many neighbouring building pairs. Select a smaller area.")
            # The clearance exceeds two displacement budgets. A covered
            # building's survivor also stays fixed, even if it becomes isolated.
            if len(near) == 1 and refine and not item.repaired and shape.geom_type == "Polygon":
                try:
                    self._adjust(item, rebuild)
                except GEOSException:
                    pass
            for j in sorted(near[near > i].tolist()):
                other = items[j]
                intersection = shape.intersection(other.shape)
                area = intersection.area
                if area <= AREA_EPSILON:
                    if intersection.length > 0.01 and shape.touches(other.shape):
                        contacts.append((i, j))
                    continue
                overlaps.append((i, j, area))
                if not refine or not compatible(item, other):
                    continue
                inner, outer = sorted((i, j), key=priority)
                if covers(items[outer], items[inner]):
                    # Choose the outermost cover directly, including nested
                    # chains. Both coverage predicates are transitive.
                    covered[inner] = max(outer, covered.get(inner, outer), key=priority)
        for index, keeper in sorted(covered.items()):
            lost, kept = items[index], items[keeper]
            self.changes.append(dict(action="covered", source=lost.ref, kept=kept.ref,
                                     source_id=lost.source_id, kept_id=kept.source_id,
                                     heights_m=[lost.height, kept.height], overlap_m2=lost.shape.area))
        self.summary["covered_solids"] = len(covered)
        return degrees, overlaps, set(covered), contacts

    def _resolve(self, degrees, overlaps, removed, rebuild, progress):
        items = self.buildings
        for index, (i, j, area) in enumerate(overlaps):
            if index % 250 == 0:
                progress(len(items), len(items))
            if i in removed or j in removed:
                continue
            a, b = items[i], items[j]
            smaller = min(a.shape.area, b.shape.area)
            contained = area >= smaller - AREA_EPSILON
            if (self.summary["refined"] and not contained and degrees[i] == degrees[j] == 1
                    and area <= min(MAX_OVERLAP_M2, MAX_OVERLAP_FRACTION * smaller)
                    and compatible(a, b) and not a.shape.interiors and not b.shape.interiors):
                try:
                    if a.height == b.height:
                        if a.source.intersection(b.source).area > 0 and self._merge(a, b, area, rebuild):
                            removed.add(j)
                            continue
                    elif a.source.intersects(b.source):
                        low, high = sorted((a, b), key=lambda item: item.height)
                        if self._align(low, high, area, rebuild, corner=True):
                            continue
                        if self._align(low, high, area, rebuild, corner=False):
                            self.summary["shared_walls"] += 1
                            continue
                except GEOSException:
                    pass  # Keep and report the original pair.
            yield i, j, area

    def _height_flag(self, item):
        self.summary["low"] += int(item.height < 1)
        if (item.height_kind != "source" or item.height < 1) and len(self.height_examples) < MAX_EXAMPLES:
            self.height_examples.append(dict(source=item.ref, height_m=item.height, kind=item.height_kind))

    def _compose(self, members, pairs, accepts, tree, owners):
        if len(members) > MAX_MEMBERS:
            raise KeepOriginal("complexity")
        items = self.buildings
        parts = [items[i] for i in members]
        if (len(parts) == 2 and pairs[0][2] <= min(MAX_OVERLAP_M2,
                MAX_OVERLAP_FRACTION * min(b.shape.area for b in parts))):
            raise KeepOriginal("small_seam")
        if any(not items[i].source.is_valid or not items[j].source.is_valid
               or items[i].source.intersection(items[j].source).area <= 0 for i, j, _ in pairs):
            raise KeepOriginal("source")
        shell = build_shell(parts)
        before = sum(check_solid(*p.solids[0], p.shape.area, len(p.shape.interiors)) for p in parts)
        if check_shell(shell) > before:
            shell = build_shell(parts, balance=True)
            if check_shell(shell) > before:
                raise KeepOriginal("thin_roofs")
        if not accepts(parts[0].cells, shell.footprint):
            raise KeepOriginal("tile_membership")
        # A rounded junction must not open, close or alter a contact outside
        # this component. Check previously accepted neighbours as well.
        occupied = shapely.union_all([p.shape for p in parts])
        nearby = tree.query(occupied, predicate="dwithin", distance=0.01)
        for index in {owners.get(i, i) for i in nearby}.difference(members):
            neighbour = items[index]
            if not occupied.intersection(neighbour.shape).equals(shell.footprint.intersection(neighbour.shape)):
                raise KeepOriginal("neighbour")
            if neighbour.cells == parts[0].cells:
                _check_render_contact(shell, neighbour)
        self.changes.append(dict(action="layer", sources=[p.ref for p in parts],
                                 source_ids=[p.source_id for p in parts], heights_m=[p.height for p in parts],
                                 roof_levels_m=shell.levels, hidden_roof_m2=shell.hidden_roof_m2,
                                 volume_m3=shell.volume, pairs=len(pairs)))
        self.summary["layered_groups"] += 1
        self.summary["layered_buildings"] += len(members)
        self.summary["hidden_roof_m2"] += shell.hidden_roof_m2
        for part in parts[1:]:
            self._height_flag(part)
        items[members[0]] = replace(parts[0], shape=shell.footprint, members=len(parts), shell=shell,
                                     solids=[(shell.vertices, shell.faces)], lengths=[shell.lengths])

    def _layers(self, pairs, removed, contacts, accepts, progress):
        items = self.buildings
        owners = {}
        tree = shapely.STRtree([None if i in removed else b.shape for i, b in enumerate(items)])
        for n, (members, group) in enumerate(components(pairs)):
            if n % 25 == 0:
                progress(len(items), len(items))
            reason = "original"
            if self.summary["refined"]:
                try:
                    self._compose(members, group, accepts, tree, owners)
                except KeepOriginal as exc:
                    reason = str(exc)
                except GEOSException:
                    reason = "topology"
                else:
                    removed.update(members[1:])
                    owners.update((i, members[0]) for i in members[1:])
                    continue
            reasons = self.summary["retained_reasons"]
            reasons[reason] = reasons.get(reason, 0) + len(group)
            for i, j, area in group:
                a, b = items[i], items[j]
                contained = area >= min(a.shape.area, b.shape.area) - AREA_EPSILON
                self.summary["overlaps"] += 1
                self.summary["contained"] += int(contained)
                if len(self.examples) < MAX_EXAMPLES:
                    self.examples.append(dict(sources=[a.ref, b.ref], area_m2=area, reason=reason,
                                              heights_m=[a.height, b.height], contained=contained))
                yield a.shape.intersection(b.shape)
        walls = set()
        for i, j in contacts:
            a, b = owners.get(i, i), owners.get(j, j)
            if a != b and a not in removed and b not in removed:
                walls.add(tuple(sorted((a, b))))
        self.summary["shared_walls"] += len(walls)

    def finish(self, rebuild, progress, accepts):
        if self.summary["refined"]:
            self._deduplicate()
        items = self.buildings
        degrees, overlaps, removed, contacts = self._relationships(rebuild, progress)
        pairs = list(self._resolve(degrees, overlaps, removed, rebuild, progress))
        residual = self._layers(pairs, removed, contacts, accepts, progress)
        self.summary["overlap_area_m2"] = union_area(residual)
        self.summary["resolved_overlaps"] = len(overlaps) - self.summary["overlaps"]

        for i, item in enumerate(items):
            if i in removed:
                continue
            if i % 250 == 0:
                progress(len(items)+i, len(items))
            if item.height_kind != "source":
                self.summary[item.height_kind] += 1
            self._height_flag(item)
            polygons = shapely.get_parts(item.shape) if item.repaired else [item.shape]
            for poly, (vertices, faces) in zip(polygons, item.solids, strict=True):
                self.summary["solids"] += 1
                self.summary["courtyards"] += len(poly.interiors)
                self.summary["thin_roofs"] += (check_shell(item.shell) if item.shell else
                                               check_solid(vertices, faces, poly.area, len(poly.interiors)))
            yield item
