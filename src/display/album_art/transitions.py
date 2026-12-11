"""Cover-to-cover transitions: ``make(name, a, b, rng)`` returns ``t -> image``."""

from PIL import Image


def _ease(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def fade(a, b, _rng):
    return lambda t: Image.blend(a, b, _ease(t))


def slide(a, b, rng):
    """The new cover pushes the old one off the side."""
    w = a.width
    sign = rng.choice((-1, 1))

    def at(t):
        shift = round(_ease(t) * w)
        out = Image.new("RGB", a.size)
        out.paste(a, (-sign * shift, 0))
        out.paste(b, (sign * (w - shift), 0))
        return out

    return at


def dissolve(a, b, rng):
    """Pixels flip to the new cover in random order."""
    noise = Image.frombytes("L", a.size, bytes(rng.randrange(256) for _ in range(a.width * a.height)))

    def at(t):
        cut = t * 256
        return Image.composite(b, a, noise.point(lambda v: 255 if v < cut else 0))

    return at


def flip(a, b, _rng):
    """A record sleeve turning over: squeeze the old cover, unfold the new."""
    w, h = a.size

    def at(t):
        t = _ease(t)
        face, open_ = (a, 1 - 2 * t) if t < 0.5 else (b, 2 * t - 1)
        out = Image.new("RGB", a.size)
        width = round(open_ * w)
        if width > 0:
            out.paste(face.resize((width, h), Image.BILINEAR), ((w - width) // 2, 0))
        return out

    return at


TRANSITIONS = {"fade": fade, "slide": slide, "dissolve": dissolve, "flip": flip}
MIX = "mix"


def make(name, a, b, rng):
    if name == MIX:
        name = rng.choice(sorted(TRANSITIONS))
    return TRANSITIONS[name](a, b, rng)
