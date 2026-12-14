"""Shape geometry for the wireframe display.

Every 3D mesh is normalised to a bounding radius of 1 and has outward
facing faces wound counter-clockwise when seen from outside.
"""

import math
from dataclasses import dataclass
from functools import lru_cache

PHI = (1 + math.sqrt(5)) / 2

TESSERACT_EYE = 3.0
_TESSERACT_SCALE = 1.1


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _unit(v):
    n = math.sqrt(_dot(v, v))
    return (v[0] / n, v[1] / n, v[2] / n) if n > 1e-12 else (0.0, 0.0, 0.0)


def _centroid(points):
    n = len(points)
    return (sum(p[0] for p in points) / n,
            sum(p[1] for p in points) / n,
            sum(p[2] for p in points) / n)


def face_normal(points):
    """Newell's method: robust for any planar-ish polygon."""
    nx = ny = nz = 0.0
    for i, (x1, y1, z1) in enumerate(points):
        x2, y2, z2 = points[(i + 1) % len(points)]
        nx += (y1 - y2) * (z1 + z2)
        ny += (z1 - z2) * (x1 + x2)
        nz += (x1 - x2) * (y1 + y2)
    return (nx, ny, nz)


@dataclass(frozen=True)
class Shape:
    key: str
    label: str
    color: tuple
    vertices: tuple
    faces: tuple = ()
    edges: tuple = ()
    outline: bool = True
    wire: tuple = ()

    @property
    def wire_edges(self):
        return self.wire or self.edges

    @property
    def solid(self):
        return bool(self.faces)

    @property
    def is_4d(self):
        return len(self.vertices[0]) == 4

    def points(self, xw=0.0, zw=0.0):
        """3D vertex positions; 4D shapes rotate in the XW and ZW planes."""
        if not self.is_4d:
            return self.vertices
        cxw, sxw = math.cos(xw), math.sin(xw)
        czw, szw = math.cos(zw), math.sin(zw)
        out = []
        for x, y, z, w in self.vertices:
            x, w = x * cxw - w * sxw, x * sxw + w * cxw
            z, w = z * czw - w * szw, z * szw + w * czw
            f = _TESSERACT_SCALE / (TESSERACT_EYE - w)
            out.append((x * f, y * f, z * f))
        return out

    def depth4(self, xw=0.0, zw=0.0):
        """Per-vertex W after rotation, used to tint the inner cube."""
        cxw, sxw = math.cos(xw), math.sin(xw)
        czw, szw = math.cos(zw), math.sin(zw)
        out = []
        for x, _y, z, w in self.vertices:
            w = x * sxw + w * cxw
            out.append(z * szw + w * czw)
        return out


def _normalise(vertices):
    r = max(math.sqrt(_dot(v, v)) for v in vertices)
    return tuple((v[0] / r, v[1] / r, v[2] / r) for v in vertices)


def _edges_of(faces):
    edges = set()
    for face in faces:
        for i, a in enumerate(face):
            b = face[(i + 1) % len(face)]
            edges.add((min(a, b), max(a, b)))
    return tuple(sorted(edges))


def hull_faces(vertices, eps=1e-6):
    """Faces of a convex polyhedron, wound CCW seen from outside."""
    n = len(vertices)
    found = {}
    for i in range(n):
        for j in range(i + 1, n):
            for k in range(j + 1, n):
                normal = _cross(_sub(vertices[j], vertices[i]),
                                _sub(vertices[k], vertices[i]))
                if _dot(normal, normal) < eps:
                    continue
                normal = _unit(normal)
                d = _dot(normal, vertices[i])
                sides = [_dot(normal, v) - d for v in vertices]
                if all(s <= eps for s in sides):
                    pass
                elif all(s >= -eps for s in sides):
                    normal = (-normal[0], -normal[1], -normal[2])
                else:
                    continue
                on = frozenset(m for m, s in enumerate(sides) if abs(s) <= eps)
                if on not in found:
                    found[on] = normal
    faces = []
    for on, normal in found.items():
        idx = sorted(on)
        c = _centroid([vertices[m] for m in idx])
        u = _unit(_sub(vertices[idx[0]], c))
        w = _cross(normal, u)
        idx.sort(key=lambda m: math.atan2(_dot(_sub(vertices[m], c), w),
                                          _dot(_sub(vertices[m], c), u)))
        faces.append(tuple(idx))
    faces.sort()
    return tuple(faces)


def _convex(key, label, color, vertices):
    vertices = _normalise(vertices)
    faces = hull_faces(vertices)
    return Shape(key, label, color, vertices, faces, _edges_of(faces))


def _orient(face, vertices, inside):
    """Wind *face* so its normal points away from the *inside* point."""
    pts = [vertices[m] for m in face]
    if _dot(face_normal(pts), _sub(_centroid(pts), inside)) < 0:
        return tuple(reversed(face))
    return tuple(face)


def _tube(centre, radius, sides):
    """Closed tube around a closed polyline, with parallel-transported frames."""
    n = len(centre)
    tangents = [_unit(_sub(centre[(i + 1) % n], centre[i - 1])) for i in range(n)]
    t0 = tangents[0]
    seed = (0.0, 0.0, 1.0) if abs(t0[2]) < 0.9 else (1.0, 0.0, 0.0)
    normal = _unit(_cross(t0, seed))
    normals = [normal]
    for t in tangents[1:]:
        d = _dot(normal, t)
        normal = _unit((normal[0] - d * t[0], normal[1] - d * t[1], normal[2] - d * t[2]))
        normals.append(normal)
    d = _dot(normal, t0)
    closing = _unit((normal[0] - d * t0[0], normal[1] - d * t0[1], normal[2] - d * t0[2]))
    twist = math.atan2(_dot(_cross(normals[0], closing), t0), _dot(normals[0], closing))

    vertices = []
    for i, (c, t, nrm) in enumerate(zip(centre, tangents, normals)):
        b = _cross(t, nrm)
        for j in range(sides):
            a = 2 * math.pi * j / sides - twist * i / n
            ca, sa = math.cos(a), math.sin(a)
            vertices.append(tuple(c[k] + radius * (ca * nrm[k] + sa * b[k]) for k in range(3)))
    faces = []
    for i in range(n):
        for j in range(sides):
            quad = (i * sides + j, ((i + 1) % n) * sides + j,
                    ((i + 1) % n) * sides + (j + 1) % sides, i * sides + (j + 1) % sides)
            faces.append(_orient(quad, vertices, centre[i]))
    return vertices, faces


def _from_tube(key, label, color, centre, radius, sides, ring_step, side_step):
    """Tube shape whose wire mode keeps only some rings and strands, so it reads at 64px."""
    vertices, faces = _tube(centre, radius, sides)
    r = max(math.sqrt(_dot(v, v)) for v in vertices)
    vertices = tuple((v[0] / r, v[1] / r, v[2] / r) for v in vertices)
    faces = tuple(faces)
    n = len(centre)
    wire = set()
    for i in range(n):
        for j in range(sides):
            a = i * sides + j
            if i % ring_step == 0:
                b = i * sides + (j + 1) % sides
                wire.add((min(a, b), max(a, b)))
            if j % side_step == 0:
                b = ((i + 1) % n) * sides + j
                wire.add((min(a, b), max(a, b)))
    return Shape(key, label, color, vertices, faces, _edges_of(faces), outline=False,
                 wire=tuple(sorted(wire)))


def cube():
    v = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    return _convex("cube", "CUBE", (0, 200, 255), v)


def tetrahedron():
    v = [(1, 1, 1), (1, -1, -1), (-1, 1, -1), (-1, -1, 1)]
    return _convex("tetrahedron", "TETRA", (255, 110, 50), v)


def octahedron():
    v = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]
    return _convex("octahedron", "OCTA", (60, 255, 80), v)


def _icosa_vertices():
    v = []
    for a in (-1, 1):
        for b in (-PHI, PHI):
            v += [(0, a, b), (a, b, 0), (b, 0, a)]
    return v


def icosahedron():
    return _convex("icosahedron", "ICOSA", (255, 60, 255), _icosa_vertices())


def dodecahedron():
    v = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    for a in (-1 / PHI, 1 / PHI):
        for b in (-PHI, PHI):
            v += [(0, a, b), (a, b, 0), (b, 0, a)]
    return _convex("dodecahedron", "DODECA", (255, 150, 40), v)


def diamond():
    v = [(0, 1.5, 0), (0, -1.5, 0), (1, 0, 0), (-1, 0, 0), (0, 0, 1), (0, 0, -1)]
    return _convex("diamond", "DIAMOND", (255, 240, 60), v)


def pyramid():
    v = [(0, -1.2, 0), (-1, 0.8, -1), (1, 0.8, -1), (1, 0.8, 1), (-1, 0.8, 1)]
    return _convex("pyramid", "PYRAMID", (100, 190, 255), v)


def star():
    """Five-pointed star: a zig-zag rim joined to a front and a back apex."""
    rim = []
    for i in range(10):
        r = 1.0 if i % 2 == 0 else 0.42
        a = math.radians(i * 36 - 90)
        rim.append((r * math.cos(a), r * math.sin(a), 0.0))
    vertices = rim + [(0.0, 0.0, 0.38), (0.0, 0.0, -0.38)]
    faces = []
    for i in range(10):
        j = (i + 1) % 10
        faces.append(_orient((10, i, j), vertices, (0.0, 0.0, -1.0)))
        faces.append(_orient((11, i, j), vertices, (0.0, 0.0, 1.0)))
    vertices = _normalise(vertices)
    faces = tuple(faces)
    return Shape("star", "STAR", (255, 200, 0), vertices, faces, _edges_of(faces))


def torus():
    ring = [(math.cos(2 * math.pi * i / 20), 0.0, math.sin(2 * math.pi * i / 20))
            for i in range(20)]
    return _from_tube("torus", "TORUS", (255, 100, 200), ring, 0.42, 8, 2, 2)


def knot():
    curve = []
    for i in range(48):
        t = 2 * math.pi * i / 48
        curve.append((math.sin(t) + 2 * math.sin(2 * t),
                      math.cos(t) - 2 * math.cos(2 * t),
                      -math.sin(3 * t)))
    return _from_tube("knot", "KNOT", (80, 255, 200), curve, 0.55, 6, 4, 2)


def sphere():
    """Icosphere: each icosahedron face split into four."""
    base = _convex("x", "", (0, 0, 0), _icosa_vertices())
    vertices = list(base.vertices)
    midpoints = {}

    def mid(a, b):
        key = (min(a, b), max(a, b))
        if key not in midpoints:
            midpoints[key] = len(vertices)
            vertices.append(_unit(_centroid([vertices[a], vertices[b]])))
        return midpoints[key]

    faces = []
    for a, b, c in base.faces:
        ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
        faces += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
    faces = tuple(faces)
    return Shape("sphere", "SPHERE", (90, 140, 255), tuple(vertices), faces,
                 _edges_of(faces), outline=False)


def tesseract():
    v = tuple((x, y, z, w) for x in (-1, 1) for y in (-1, 1)
              for z in (-1, 1) for w in (-1, 1))
    edges = tuple((i, j) for i in range(16) for j in range(i + 1, 16)
                  if sum(a != b for a, b in zip(v[i], v[j])) == 1)
    return Shape("tesseract", "TESSERACT", (160, 120, 255), v, (), edges)


_BUILDERS = {
    "cube": cube,
    "tetrahedron": tetrahedron,
    "octahedron": octahedron,
    "icosahedron": icosahedron,
    "dodecahedron": dodecahedron,
    "diamond": diamond,
    "pyramid": pyramid,
    "star": star,
    "torus": torus,
    "sphere": sphere,
    "knot": knot,
    "tesseract": tesseract,
}

ORDER = tuple(_BUILDERS)


@lru_cache(maxsize=None)
def get(key):
    return _BUILDERS[key]()
