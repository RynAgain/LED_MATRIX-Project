"""Rasterising shapes: shaded solids, glowing wireframes and point morphs."""

import math
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .shapes import face_normal

WIDTH, HEIGHT = 64, 64
CX, CY = 32.0, 31.0
EYE = 4.0
SCALE = 96.0
BACKGROUND = (2, 2, 6)

AMBIENT = 0.22
LIGHT = (-0.45, -0.6, -0.66)  # towards the light: up, left, at the viewer
MORPH_POINTS = 140
GLOW_RADIUS = 1.4


def _norm(v):
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return (v[0] / n, v[1] / n, v[2] / n)


_LIGHT = _norm(LIGHT)
# Blinn half vector between the light and a viewer looking down +Z.
_HALF = _norm((_LIGHT[0], _LIGHT[1], _LIGHT[2] - 1.0))


def rotation(ax, ay, az):
    cx, sx = math.cos(ax), math.sin(ax)
    cy, sy = math.cos(ay), math.sin(ay)
    cz, sz = math.cos(az), math.sin(az)
    return ((cy * cz, -cz * sx * sy - cx * sz, sx * sz - cx * cz * sy),
            (cy * sz, cx * cz - sx * sy * sz, -cz * sx - cx * sy * sz),
            (sy, cy * sx, cx * cy))


def transform(points, m):
    (a, b, c), (d, e, f), (g, h, i) = m
    return [(a * x + b * y + c * z, d * x + e * y + f * z, g * x + h * y + i * z)
            for x, y, z in points]


def project(points):
    out = []
    for x, y, z in points:
        f = SCALE / max(EYE + z, 0.5)
        out.append((CX + x * f, CY + y * f))
    return out


def scaled(color, k):
    return (min(255, int(color[0] * k)), min(255, int(color[1] * k)),
            min(255, int(color[2] * k)))


def _depth_light(z):
    return max(0.35, min(1.0, 0.72 - z * 0.3))


def _glow(layer, strength):
    halo = layer.filter(ImageFilter.GaussianBlur(GLOW_RADIUS))
    return halo.point(lambda v: min(255, int(v * strength)))


def visible_faces(shape, points):
    """Front-facing faces, far to near, as (face, diffuse light, specular)."""
    visible = []
    for face in shape.faces:
        pts = [points[i] for i in face]
        n = face_normal(pts)
        length = math.sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2])
        if length < 1e-12:
            continue
        n = (n[0] / length, n[1] / length, n[2] / length)
        c = [sum(p[k] for p in pts) / len(pts) for k in range(3)]
        if n[0] * c[0] + n[1] * c[1] + n[2] * (c[2] + EYE) >= 0:
            continue
        diffuse = max(0.0, n[0] * _LIGHT[0] + n[1] * _LIGHT[1] + n[2] * _LIGHT[2])
        spec = max(0.0, n[0] * _HALF[0] + n[1] * _HALF[1] + n[2] * _HALF[2]) ** 24
        visible.append((c[2], face, AMBIENT + (1 - AMBIENT) * diffuse, spec))
    visible.sort(key=lambda item: -item[0])
    return [item[1:] for item in visible]


def draw_solid(shape, points, brightness=1.0):
    """Lit, back-face-culled faces painted back to front, with glowing outlines."""
    image = Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND)
    draw = ImageDraw.Draw(image)
    screen = project(points)
    edges = Image.new("RGB", (WIDTH, HEIGHT)) if shape.outline else None
    edge_draw = ImageDraw.Draw(edges) if edges else None
    for face, light, spec in visible_faces(shape, points):
        k = light * brightness
        color = tuple(min(255, int(ch * k + 200 * spec * brightness)) for ch in shape.color)
        poly = [screen[i] for i in face]
        draw.polygon(poly, fill=color)
        if edge_draw:
            edge_draw.line(poly + [poly[0]], fill=scaled(shape.color, 0.55 + 0.6 * brightness))

    if edges is None:
        return ImageChops.lighter(image, _glow(image, 0.55))
    image = ImageChops.lighter(image, _glow(edges, 1.3 * brightness))
    return ImageChops.lighter(image, edges.point(lambda v: int(v * brightness)))


def draw_wire(shape, points, brightness=1.0, tint=None):
    """All edges, dimmed by depth, over a blurred copy of themselves."""
    layer = Image.new("RGB", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(layer)
    screen = project(points)
    order = sorted(shape.wire_edges, key=lambda e: -(points[e[0]][2] + points[e[1]][2]))
    for i, j in order:
        k = _depth_light((points[i][2] + points[j][2]) / 2) * brightness
        color = shape.color if tint is None else tint((i, j))
        draw.line([screen[i], screen[j]], fill=scaled(color, k))
    for idx in range(len(points)) if len(points) <= 40 else ():
        x, y = screen[idx]
        draw.point((x, y), fill=scaled((255, 255, 255), 0.6 * brightness
                                       * _depth_light(points[idx][2])))
    image = Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND)
    image = ImageChops.add(image, _glow(layer, 1.5))
    return ImageChops.lighter(image, layer)


def edge_samples(shape, points, count=MORPH_POINTS, seed=0):
    """(edge, fraction) pairs spread evenly along the shape's edges by length."""
    lengths = []
    for i, j in shape.edges:
        a, b = points[i], points[j]
        lengths.append(math.dist(a, b))
    total = sum(lengths)
    samples = []
    rng = random.Random(seed)
    edge, walked = 0, 0.0
    for n in range(count):
        target = (n + rng.random() * 0.5) * total / count
        while walked + lengths[edge] < target and edge < len(lengths) - 1:
            walked += lengths[edge]
            edge += 1
        frac = (target - walked) / lengths[edge] if lengths[edge] else 0.0
        samples.append((shape.edges[edge], min(1.0, max(0.0, frac))))
    return samples


def sample_points(samples, points):
    out = []
    for (i, j), f in samples:
        a, b = points[i], points[j]
        out.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f,
                    a[2] + (b[2] - a[2]) * f))
    return out


def match(src, dst):
    """Greedy nearest pairing so each point travels a short, coherent path."""
    free = list(range(len(dst)))
    order = sorted(range(len(src)), key=lambda i: -math.dist(src[i], (0, 0, 0)))
    pairing = [0] * len(src)
    for i in order:
        best = min(free, key=lambda j: math.dist(src[i], dst[j]))
        free.remove(best)
        pairing[i] = best
    return pairing


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def draw_morph(src, dst, src_color, dst_color, t, base=None):
    """Glowing particles flying from *src* to *dst* (already paired by index)."""
    k = ease(t)
    lift = math.sin(math.pi * k)
    layer = Image.new("RGB", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(layer)
    color = tuple(int(a + (b - a) * k) for a, b in zip(src_color, dst_color))
    pts = []
    for a, b in zip(src, dst):
        p = tuple(a[n] + (b[n] - a[n]) * k for n in range(3))
        r = 1 + 0.35 * lift
        pts.append((p[0] * r, p[1] * r, p[2] * r))
    screen = project(pts)
    for (x, y), p in sorted(zip(screen, pts), key=lambda item: -item[1][2]):
        draw.point((x, y), fill=scaled(color, _depth_light(p[2]) * (1 + 0.4 * lift)))
    image = base if base is not None else Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND)
    image = ImageChops.add(image, _glow(layer, 1.8))
    return ImageChops.lighter(image, layer)
