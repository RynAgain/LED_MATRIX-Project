"""Pixel art for the tank. Every animal faces right."""

from functools import lru_cache

from PIL import Image

EYE = (8, 8, 16)

ART = {
    "clown": {
        "tail": 3,
        "colors": {"o": (255, 104, 8), "O": (205, 66, 0), "w": (255, 245, 235), "k": (40, 14, 10), "e": EYE},
        "rows": (
            ".....OOOO....",
            "O...owoowoo..",
            "ooooowwoowoeo",
            ".kooowwoowwoo",
            "Ooooowwoowoo.",
            "O...owoowoo..",
            ".....OO.O....",
        ),
    },
    "blue_tang": {
        "tail": 3,
        "colors": {"b": (20, 110, 255), "B": (10, 70, 210), "k": (6, 12, 60), "y": (255, 214, 0), "e": (240, 250, 255)},
        "rows": (
            ".....BBBBBB...",
            "yy..bkkkkkbb..",
            ".yybkkbbbkkbb.",
            "..yykbbbbbkbeb",
            "..yykkbbkkbbbb",
            ".yybbkkkkbbbb.",
            "yy..bbbbbbbb..",
            ".....BBBBB....",
        ),
    },
    "yellow_tang": {
        "tail": 2,
        "colors": {"y": (255, 222, 0), "Y": (214, 160, 0), "w": (255, 255, 225), "e": EYE},
        "rows": (
            "....YYYY...",
            "...yyyyyY..",
            "Y.yyyyyyyy.",
            "YYyyyyyyeyy",
            "YYwwyyyyyyy",
            "Y.yyyyyyyy.",
            "...yyyyyY..",
            "....YYYY...",
        ),
    },
    "idol": {
        "tail": 2,
        "colors": {"w": (250, 250, 240), "W": (190, 200, 215), "y": (255, 205, 20), "k": (18, 16, 34),
                   "o": (255, 120, 20), "e": (255, 255, 255)},
        "rows": (
            "..W.........",
            "...W........",
            "...WW.......",
            "....wwk.....",
            "....wykk....",
            "k..ywykkw...",
            "kkyywwkkwk..",
            "kkyywwkkwekw",
            "kkyywwkkwkoo",
            "k..ywykkw...",
            "....wykk....",
            "....wwk.....",
            "...WW.......",
        ),
    },
    "gramma": {
        "tail": 2,
        "colors": {"p": (190, 40, 255), "P": (120, 10, 190), "y": (255, 200, 0), "Y": (220, 140, 0), "e": (255, 255, 255)},
        "rows": (
            "...YPPP..",
            "Y.yypppp.",
            "YyyyyppeP",
            "YyyyypppP",
            "Y..yypp..",
        ),
    },
    "puffer": {
        "tail": 2,
        "colors": {"t": (226, 178, 70), "d": (120, 78, 24), "w": (250, 240, 205), "o": (255, 150, 110), "e": EYE},
        "rows": (
            "....tttt...",
            "t..tdttdtt.",
            "tttttdttteo",
            "t.twwwwwwwo",
            "...wwwwww..",
        ),
    },
    "puffed": {
        "tail": 2,
        "colors": {"t": (236, 188, 76), "d": (120, 78, 24), "w": (255, 246, 214), "s": (255, 232, 160),
                   "o": (255, 150, 110), "e": EYE},
        "rows": (
            "....s..s..s..",
            "..s..tttt....",
            "....ttdttdt.s",
            ".s.tttttttt..",
            "t.tdttdtttet.",
            "tttttttttteto",
            "t.twwwwwwwwwo",
            ".s.wwwwwwww..",
            "....wwwwww..s",
            "..s..wwww....",
            "....s..s..s..",
        ),
    },
    "turtle_up": {
        "tail": 0,
        "colors": {"s": (120, 82, 30), "g": (74, 140, 52), "G": (110, 176, 70), "h": (126, 190, 96),
                   "f": (84, 150, 78), "c": (222, 206, 140), "e": EYE},
        "rows": (
            ".........ff.......",
            "........fff.......",
            ".....sssff........",
            "...ssGGsGGss..hh..",
            "..sGGsggsggGshhhe.",
            ".fsggsggsggsshhhhh",
            "ffcccccccccccch...",
            "f..ff.............",
        ),
    },
    "turtle_down": {
        "tail": 0,
        "colors": {"s": (120, 82, 30), "g": (74, 140, 52), "G": (110, 176, 70), "h": (126, 190, 96),
                   "f": (84, 150, 78), "c": (222, 206, 140), "e": EYE},
        "rows": (
            ".....sssss........",
            "...ssGGsGGss..hh..",
            "..sGGsggsggGshhhe.",
            "..sggsggsggsshhhhh",
            ".fcccccccffccch...",
            "ff......fff.......",
            "f......ff.........",
            ".......f..........",
        ),
    },
    "shark": {
        "tail": 5,
        "colors": {"s": (92, 116, 138), "S": (64, 86, 110), "l": (176, 196, 206), "g": (44, 60, 80), "e": EYE},
        "rows": (
            "S...............SS..............",
            "SS.............SSS..............",
            ".SS...........SSSS..............",
            ".SSS.....SSSSSSSSSSSSSS.........",
            "..SSs.SSSssssssssssssssSSSS.....",
            "...ssssssssssssssssgsgssssssSS..",
            "..sssssssssssssssssgsgsssssesss.",
            ".sss.lllllssssssssssssssssssssss",
            ".ss.....llllllllllllllllllgggl..",
            "ss..........llllllllllllllll....",
            "s............SSS..lll...........",
            "............SSS.................",
        ),
    },
    "crab_a": {
        "tail": 0,
        "colors": {"r": (240, 62, 26), "R": (170, 34, 14), "w": (255, 255, 255)},
        "rows": (
            "r...w.w...r",
            "rr..r.r..rr",
            ".rrrrrrrrr.",
            "..rRrRrRr..",
            ".R.R...R.R.",
        ),
    },
    "crab_b": {
        "tail": 0,
        "colors": {"r": (240, 62, 26), "R": (170, 34, 14), "w": (255, 255, 255)},
        "rows": (
            "rr..w.w..rr",
            "r...r.r...r",
            ".rrrrrrrrr.",
            "..rRrRrRr..",
            "R.R..R..R.R",
        ),
    },
    "seahorse": {
        "tail": 0,
        "colors": {"y": (255, 170, 40), "Y": (210, 110, 20), "e": EYE},
        "rows": (
            "..Y.y..",
            "..yyyy.",
            ".Yyyeyy",
            "..yy..y",
            ".Yyy...",
            ".yyyy..",
            "Yyyyy..",
            "Yyyyy..",
            ".Yyy...",
            "..yy...",
            "..Yy...",
            "...y.y.",
            "...yyy.",
        ),
    },
    "chest_shut": {
        "tail": 0,
        "colors": {"b": (134, 76, 26), "B": (90, 46, 14), "g": (250, 200, 50)},
        "rows": (
            ".bbbbbbbbb.",
            "bbgbbbbbgbb",
            "bbgbbbbbgbb",
            "ggggggggggg",
            "BBgBBgBBgBB",
            "BBgBBBBBgBB",
            "BBgBBBBBgBB",
        ),
    },
    "chest_open": {
        "tail": 0,
        "colors": {"b": (134, 76, 26), "B": (90, 46, 14), "g": (250, 200, 50), "c": (255, 236, 120), "k": (40, 20, 6)},
        "rows": (
            ".bbbbbbbbb.",
            "bbgbbbbbgbb",
            "bkkkkkkkkkb",
            "kkcgkcckgck",
            "gcgccgcgccg",
            "BBgBBgBBgBB",
            "BBgBBBBBgBB",
            "BBgBBBBBgBB",
        ),
    },
}


def size(name):
    rows = ART[name]["rows"]
    return len(rows[0]), len(rows)


@lru_cache(maxsize=None)
def base(name, tail_squeeze=0):
    """The sprite facing right; `tail_squeeze` foreshortens the tail by that many columns."""
    art = ART[name]
    rows = art["rows"]
    width, height = size(name)
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    for y, row in enumerate(rows):
        for x, key in enumerate(row):
            if key != ".":
                image.putpixel((x, y), art["colors"][key] + (255,))
    tail = art["tail"]
    squeeze = min(tail_squeeze, tail - 1) if tail else 0
    if squeeze > 0:
        fin = image.crop((0, 0, tail, height)).resize((tail - squeeze, height), Image.NEAREST)
        image.paste((0, 0, 0, 0), (0, 0, tail, height))
        image.paste(fin, (squeeze, 0))
    return image


@lru_cache(maxsize=2048)
def frame(name, tail_squeeze=0, width=None, flip=False, haze=0, water=(0, 40, 80)):
    """A ready-to-paste sprite. `width` narrows it mid-turn, `haze` (0-10) fades it into the water."""
    image = base(name, tail_squeeze)
    if width is not None and width != image.width:
        image = image.resize((max(1, width), image.height), Image.NEAREST)
    if flip:
        image = image.transpose(Image.FLIP_LEFT_RIGHT)
    if haze:
        alpha = image.getchannel("A")
        image = Image.blend(image.convert("RGB"), Image.new("RGB", image.size, water), haze / 10)
        image.putalpha(alpha)
    return image
