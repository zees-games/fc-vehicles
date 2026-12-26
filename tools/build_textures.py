#!/usr/bin/env python3
"""Fills the materials of the exported models and writes the five texture tiers.

    python3 -I tools/build_textures.py <downloads> addons/fc_vehicles [ids]

Every tier folder holds the same file names, so a client changes tier by swapping
folders. Models reference "medium". Base models with textures keep them; flat-colour
materials get a shared tiling detail set per surface kind, tinted by the material's own
colour factor. Deterministic: the same inputs give the same pixels.
"""
import json, os, sys, glob, zlib
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

SRC, OUT = sys.argv[1], sys.argv[2]
TIERS = {"low": 256, "medium": 512, "high": 1024, "very_high": 2048, "ultra": 4096}
# Humvee materials that cover little of the vehicle.
SMALL = ("antenna", "exhaust_pipe", "black", "metal_under", "metal_parts_black", "axis_metal", "lights_",
         "metal_lights", "mirrors", "metal_roof", "window", "crate_", "bullet", "m2hb_grips")
# Source material -> the name build_models.py gives it.
ALIAS = {"Main": "crrc_rubber", "Metal": "crrc_metal"}
Image.MAX_IMAGE_PIXELS = 4096 * 4096


def noise(rng, size, cells):
    """Tiling value noise in -0.5..0.5."""
    grid = rng.random((cells, cells)).astype(np.float32)
    at = np.arange(size, dtype=np.float32) * cells / size
    i = at.astype(int)
    f = at - i
    f = f * f * (3 - 2 * f)
    j = (i + 1) % cells
    top = grid[i][:, i] * (1 - f) + grid[i][:, j] * f
    bot = grid[j][:, i] * (1 - f) + grid[j][:, j] * f
    return top * (1 - f[:, None]) + bot * f[:, None] - 0.5


def detail(kind, size=4096):
    """(albedo, normal, orm) of one surface kind. One tile is one metre. Seams and rivets
    are laid out in 2048ths of the tile; a larger size adds grain and scratches that
    only its own tier can hold."""
    rng = np.random.default_rng(zlib.crc32(kind.encode()))
    broad = noise(rng, size, 8) + 0.5 * noise(rng, size, 32)
    mid = noise(rng, size, 128)
    fine = noise(rng, size, 512)
    height = np.zeros((size, size), np.float32)
    albedo = 0.93 + broad * 0.10 + mid * 0.04
    rough = 0.88 + broad * 0.20 + fine * 0.08
    k = size // 2048
    if kind == "panel":
        height += fine * 0.03 + mid * 0.14
        albedo += broad * 0.08
        rough += broad * 0.24 + mid * 0.08
        y, x = np.mgrid[0:size, 0:size]
        step = size // 2
        seam = ((x % step) < 4 * k) | ((y % step) < 4 * k) | (((y + step // 2) % step < 3 * k) & (x < step))
        height[seam] -= 1.6
        albedo[seam] *= 0.72
        for off in (16 * k, step - 14 * k):
            gap, half, r2 = 64 * k, 32 * k, (4 * k) ** 2
            rivet = (((x % step - off) ** 2 + (y % gap - half) ** 2) < r2) | (((y % step - off) ** 2 + (x % gap - half) ** 2) < r2)
            height[rivet] += 0.8
            albedo[rivet] *= 0.9
        streak = np.repeat(noise(rng, size, 256)[:1], size, axis=0)
        albedo += streak * 0.04 * (noise(rng, size, 4) + 0.5)
    elif kind == "metal":
        brush = np.repeat(noise(rng, size, 1024)[:, :1], size, axis=1)
        height += brush * 0.14 + fine * 0.05
        rough += brush * 0.22
    elif kind == "rubber":
        height += fine * 0.30 + mid * 0.18
        rough += 0.08
    elif kind == "plastic":
        height += fine * 0.16
    else:  # cast
        height += fine * 0.20 + mid * 0.30
    if k > 1:
        # Smooth at several pixels: per-pixel noise reads as speckle and crinkled foil.
        grain = noise(rng, size, size // 10)
        marks = scratches(rng, size, 0.35 if kind in ("panel", "metal") else 0.1)
        height += grain * 0.04 - marks * 0.08
        albedo += grain * 0.012 + marks * (0.035 if kind in ("panel", "metal") else 0.015)
        rough += grain * 0.02 - marks * 0.08
    dx = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) * 0.5 * k
    dy = (np.roll(height, -1, 0) - np.roll(height, 1, 0)) * 0.5 * k
    n = np.dstack((-dx, dy, np.ones_like(dx)))
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    orm = np.dstack((np.ones_like(rough), rough, np.ones_like(rough)))
    return u8(np.dstack([albedo] * 3)), u8(n * 0.5 + 0.5), u8(orm)


def u8(a):
    return Image.fromarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8))


def scratches(rng, size, density):
    """Thin random scratches, 0..1, tiling."""
    img = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(img)
    for _ in range(int(density * size * size / 12000)):
        x, y = rng.integers(0, size, 2)
        turn, run = rng.uniform(0, 2 * np.pi), rng.uniform(4, 40) * size / 4096
        x1, y1 = x + run * np.cos(turn), y + run * np.sin(turn)
        fill = int(rng.integers(70, 255))
        for ox in (-size, 0, size):
            for oy in (-size, 0, size):
                if -50 < x + ox < size + 50 and -50 < y + oy < size + 50:
                    draw.line((float(x + ox), float(y + oy), float(x1 + ox), float(y1 + oy)), fill=fill)
    return np.asarray(img, np.float32) / 255.0


def enhance(img, edge, filename):
    """A source sheet enlarged to `edge` with surface detail drawn at that size: grain,
    mottling and scratches, the same field in the albedo, normal and ORM of one surface."""
    stem, part = filename.rsplit(".", 1)[0].rsplit("_", 1)
    rng = np.random.default_rng(zlib.crc32(stem.encode()))
    big = img.resize((edge, edge), Image.LANCZOS).filter(ImageFilter.UnsharpMask(2, 60, 2))
    grain = noise(rng, edge, edge // 10) + 0.8 * noise(rng, edge, edge // 32)
    marks = scratches(rng, edge, 0.2)
    a = np.asarray(big, np.float32) / 255.0
    if part == "albedo":
        a = a * (1.0 + grain * 0.045)[..., None] + (marks * 0.03)[..., None]
    elif part == "normal":
        height = grain * 0.06 - marks * 0.1
        n = a * 2.0 - 1.0
        n[..., 0] -= (np.roll(height, -1, 1) - np.roll(height, 1, 1)) * 0.5
        n[..., 1] += (np.roll(height, -1, 0) - np.roll(height, 1, 0)) * 0.5
        a = n / np.linalg.norm(n, axis=2, keepdims=True) * 0.5 + 0.5
    else:
        a[..., 1] += grain * 0.04 - marks * 0.06
    return u8(a)


def weather(img, name, part):
    """A source sheet with sun fade, dust and uneven gloss over it, so large painted
    areas do not read as one flat colour. The same field for a surface's two sheets."""
    rng = np.random.default_rng(zlib.crc32(("weather" + name).encode()))
    size = img.width
    field = noise(rng, size, 7) + 0.6 * noise(rng, size, 24) + 0.35 * noise(rng, size, 90)
    if img.height != size:
        return img
    a = np.asarray(img, np.float32) / 255.0
    if part == "albedo":
        a[..., :3] *= (1.0 + field * 0.13)[..., None]
        dust = np.clip(field - 0.12, 0, 1)[..., None] * 0.22
        a[..., :3] += (np.array((0.42, 0.37, 0.29), np.float32) - a[..., :3]) * dust
    else:
        a[..., 1] += field * 0.2
    return u8(a)


def rubber(orm):
    """The boat's cloth came with no colour sheet: black coated fabric, shaded by the
    source's roughness sheet so its panels and patches read."""
    rough = np.asarray(orm.convert("RGB"), np.float32)[..., 1] / 255.0
    rng = np.random.default_rng(zlib.crc32(b"rubber_boat"))
    size = orm.width
    mottle = noise(rng, size, 24) + 0.5 * noise(rng, size, 160) + 0.35 * noise(rng, size, size // 2)
    value = (0.135 + rough * 0.1) * (1.0 + mottle * 0.22)
    return u8(np.dstack((value * 0.96, value, value * 0.97)))


def airframe(size=4096, metres=18.4):
    """(albedo, normal, orm) of the jet: panels, rivets, hatches, wear and stains, drawn
    here. Layout as airframe_uv() in build_models.py: top, bottom and side view stacked
    from the bottom edge, nose to the right."""
    rng = np.random.default_rng(zlib.crc32(b"airframe"))
    k = size / metres
    tone = np.zeros((size, size), np.float32)
    height = np.zeros((size, size), np.float32)
    groove = np.zeros((size, size), np.float32)
    rough = np.zeros((size, size), np.float32)
    px = lambda m: int(round(m * k))

    def seam(x0, y0, x1, y1, deep, w):
        for a, b, c, d in ((x0, y0, x1, y0 + w), (x0, y0, x0 + w, y1)):
            height[b:d, a:c] = -1.7 * deep
            groove[b:d, a:c] = np.maximum(groove[b:d, a:c], deep)

    def rivets(x0, y0, x1, y1):
        off, step = max(4, px(0.022)), max(5, px(0.045))
        spots = [(x, y) for x in range(x0 + off, x1 - off, step) for y in (y0 + off, y1 - off)]
        spots += [(x, y) for y in range(y0 + off, y1 - off, step) for x in (x0 + off, x1 - off)]
        for x, y in spots:
            height[y - 1:y + 2, x - 1:x + 2] = 0.45
            tone[y - 1:y + 2, x - 1:x + 2] -= 0.035

    def cut(x0, y0, x1, y1, depth):
        w, h = x1 - x0, y1 - y0
        lim = px(rng.uniform(0.6, 1.9))
        if max(w, h) < lim or min(w, h) < px(0.24) or depth > 9:
            tone[y0:y1, x0:x1] += rng.normal(0, 0.018)
            rough[y0:y1, x0:x1] += rng.normal(0, 0.07)
            seam(x0, y0, x1, y1, 1.0, 2)
            if rng.random() < 0.8:
                rivets(x0, y0, x1, y1)
            if rng.random() < 0.35 and min(w, h) > px(0.3):  # a hatch with fasteners
                a, b = px(rng.uniform(0.12, 0.24)), px(rng.uniform(0.1, 0.18))
                cx, cy = rng.integers(x0 + px(0.04), x1 - a - 3), rng.integers(y0 + px(0.04), y1 - b - 3)
                tone[cy:cy + b, cx:cx + a] += rng.normal(0, 0.01)
                seam(cx, cy, cx + a, cy + b, 0.8, 2)
                height[cy + b:cy + b + 2, cx:cx + a] = height[cy:cy + b, cx + a:cx + a + 2] = -1.3
                groove[cy + b:cy + b + 2, cx:cx + a] = groove[cy:cy + b, cx + a:cx + a + 2] = 0.8
                rivets(cx, cy, cx + a, cy + b)
            return
        at = rng.uniform(0.35, 0.65)
        if w * rng.uniform(0.7, 1.4) > h:
            m = x0 + int(w * at)
            cut(x0, y0, m, y1, depth + 1), cut(m, y0, x1, y1, depth + 1)
        else:
            m = y0 + int(h * at)
            cut(x0, y0, x1, m, depth + 1), cut(x0, m, x1, y1, depth + 1)
    radome = px(7.3 + metres / 2)
    for lo, hi in ((0.0, 6.95), (6.95, 13.9), (13.9, metres)):
        cut(0, px(lo), radome, px(hi), 0)
        seam(radome, px(lo), size, px(hi), 1.0, 3)
    y, x = np.mgrid[0:size, 0:size].astype(np.float32) / k
    along = x - metres / 2
    # Distance from the centre line on the plans, height on the side view.
    across = np.where(y < 6.95, y, np.where(y < 13.9, y - 6.95, 9.0))
    up = np.clip((y - 13.95 - 0.7) / 1.0, 0, 1)
    dark = np.where(y < 6.95, 1.0, np.where(y < 13.9, 0.0, up * up * (3 - 2 * up)))
    base = 0.61 - 0.13 * dark
    # The second camouflage grey, in large soft-edged patches.
    patchy = np.clip((noise(rng, size, 6) + 0.35 * noise(rng, size, 14) - 0.04) * 9, 0, 1)
    base = base - 0.085 * patchy
    broad = noise(rng, size, 9) + 0.6 * noise(rng, size, 40)
    mid = noise(rng, size, 160)
    fine = noise(rng, size, 1024)
    # Dirt drawn back by the airflow: noise stretched along the fuselage.
    rows = noise(rng, size, 512)
    streak = np.asarray(Image.fromarray(rows[:, ::16]).resize((size, size), Image.BICUBIC))
    soft = np.asarray(Image.fromarray((groove * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(size / 700))) / 255.0
    value = base + tone + broad * 0.08 + mid * 0.028 + fine * 0.008 + streak * 0.06
    value -= groove * 0.10 + soft * 0.13
    stain = np.clip((-along - 4.6) / 3.2, 0, 1) * np.clip(1.7 - across, 0, 1) * (0.8 + 0.4 * streak)
    value -= stain * 0.2
    walk = (y < 6.95) & (across > 0.75) & (across < 1.25) & (along > -3.0) & (along < 1.6)
    value[walk] -= 0.05
    tip = along > 7.3
    value[tip] = (0.44 + broad * 0.03 + fine * 0.012 - groove * 0.1)[tip]
    height += fine * 0.03 + mid * 0.06
    r = 0.50 + rough + broad * 0.18 + mid * 0.06 + streak * 0.08 + soft * 0.2 + stain * 0.12
    r[walk] += 0.2
    # Row 0 of an image is its top edge.
    value, height, r, groove, stain = (a[::-1] for a in (value, height, r, groove, stain))
    dx = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) * 0.5
    dy = (np.roll(height, -1, 0) - np.roll(height, 1, 0)) * 0.5
    n = np.dstack((-dx, dy, np.ones_like(dx)))
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    rgb = np.dstack((value * 0.965 + stain * 0.012, value * 0.995, value * 1.025 - stain * 0.012))
    return u8(rgb), u8(n * 0.5 + 0.5), u8(np.dstack((1 - groove * 0.35, r, np.zeros_like(r))))


def kind_of(name, metallic):
    low = name.lower()
    if any(w in low for w in ("rubber", "tire", "tyre", "seat", "cable", "fabric")):
        return "rubber"
    if any(w in low for w in ("paint", "grey", "gray", "base_paint", "darker", "material")):
        return "panel" if "gear" not in low else "metal"
    if "plastic" in low:
        return "plastic"
    if metallic > 0.5:
        return "metal"
    return "cast"


def save_tiers(vid, filename, img, cap):
    """One file per tier. Tiers up to the source's size are reductions of it; above that
    they are cut from an enhanced copy, so each one holds detail the tier below lacks."""
    size = max(img.size)
    goal = size
    if filename.endswith(".jpg") and cap > 1024 and img.width == img.height:
        goal = max(size, 2048 if filename.endswith("_orm.jpg") else cap)
    big = None
    for tier, edge in TIERS.items():
        top = min(edge, cap, goal)
        source = img
        if top > size:
            big = big or enhance(img, min(cap, goal), filename)
            source = big
        k = top / max(source.size)
        out = source if k == 1 else source.resize((max(1, round(source.width * k)), max(1, round(source.height * k))), Image.LANCZOS)
        folder = os.path.join(OUT, vid, "textures", tier)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, filename)
        if filename.endswith(".png"):
            out.save(path, optimize=True)
        else:
            quality = 93 if "_normal" in filename else 90
            out.save(path, quality=quality - 6 if top > 2048 else quality, subsampling=0 if "_normal" in filename else 2)


def sources():
    out = {}
    for path in sorted(glob.glob(os.path.join(SRC, "*", "x", "scene.gltf"))):
        doc = json.load(open(path))
        for m in doc.get("materials", []):
            out[ALIAS.get(m["name"], m["name"])] = (m, doc, os.path.dirname(path))
    return out


def main():
    src = sources()
    only = sys.argv[3:]
    for vdir in sorted(glob.glob(os.path.join(OUT, "*", "model"))):
        vid = os.path.basename(os.path.dirname(vdir))
        if only and vid not in only:
            continue
        for f in glob.glob(os.path.join(OUT, vid, "textures", "*", "*")):
            if f.endswith((".jpg", ".png")):
                os.remove(f)
        done = {}
        for path in sorted(glob.glob(os.path.join(vdir, "*.gltf"))):
            patch(vid, path, src, done)
        print(vid, len(done), "textures")


def patch(vid, path, src, done):
    doc = json.load(open(path))
    images, textures = [], []

    def ref(filename):
        uri = "../textures/medium/" + filename
        for i, im in enumerate(images):
            if im["uri"] == uri:
                return {"index": i}
        images.append({"uri": uri})
        textures.append({"source": len(images) - 1, "sampler": 0})
        return {"index": len(images) - 1}

    def put(filename, make, cap):
        if filename not in done:
            save_tiers(vid, filename, make(), cap)
            done[filename] = True
        return ref(filename)

    mats = []
    for mat in doc.get("materials", []):
        name = mat["name"]
        safe = "".join(c if c.isalnum() else "_" for c in name).lower()
        new = {"name": name}
        for key in ("doubleSided", "alphaMode", "emissiveFactor", "alphaCutoff"):
            if key in mat:
                new[key] = mat[key]
        source, sdoc, sdir = src.get(name, (mat, doc, ""))
        sg = source.get("extensions", {}).get("KHR_materials_pbrSpecularGlossiness")
        pbr = dict(source.get("pbrMetallicRoughness", {}))
        if sg:
            gloss = sg.get("glossinessFactor", 0.5)
            pbr = {"baseColorFactor": sg.get("diffuseFactor", [1, 1, 1, 1]), "metallicFactor": 0.35,
                   "roughnessFactor": round(min(0.9, max(0.25, 1.0 - gloss * 0.8)), 3)}
            if "diffuseTexture" in sg:
                pbr["baseColorTexture"] = sg["diffuseTexture"]
        colour = list(pbr.get("baseColorFactor", [1, 1, 1, 1]))
        metallic = pbr.get("metallicFactor", 1.0)
        rough = pbr.get("roughnessFactor", 1.0)
        cap = 4096
        if name.startswith(("bullet", "m2hb_grips")):
            cap = 2048 if vid == "gunboat" else 1024
        if vid == "humvee" and name.startswith(SMALL):
            cap = 1024

        def file_of(tex):
            return os.path.join(sdir, sdoc["images"][sdoc["textures"][tex["index"]]["source"]]["uri"])

        out = {}
        if name == "airframe":
            sets = {}

            def view(i):
                if not sets:
                    sets.update(enumerate(airframe()))
                return sets[i]
            out = {"baseColorTexture": put("airframe_albedo.jpg", lambda: view(0), 4096), "metallicFactor": 0.0,
                   "metallicRoughnessTexture": put("airframe_orm.jpg", lambda: view(2), 4096), "roughnessFactor": 1.0}
            new["normalTexture"] = put("airframe_normal.jpg", lambda: view(1), 4096)
        elif name == "crrc_rubber":
            orm = lambda: Image.open(file_of(pbr["metallicRoughnessTexture"])).convert("RGB")
            out = {"baseColorTexture": put("crrc_rubber_albedo.jpg", lambda: rubber(orm()), cap), "metallicFactor": 0.0,
                   "metallicRoughnessTexture": put("crrc_rubber_orm.jpg", orm, cap), "roughnessFactor": 1.0}
            new["normalTexture"] = put("crrc_rubber_normal.jpg", lambda: Image.open(file_of(source["normalTexture"])).convert("RGB"), cap)
        elif "baseColorTexture" in pbr:
            alpha = source.get("alphaMode") in ("BLEND", "MASK")
            fn = safe + ("_albedo.png" if alpha else "_albedo.jpg")
            def colour_sheet():
                img = Image.open(file_of(pbr["baseColorTexture"])).convert("RGBA" if alpha else "RGB")
                return img if alpha else weather(img, safe, "albedo")

            def orm_sheet():
                img = Image.open(file_of(pbr["metallicRoughnessTexture"])).convert("RGB")
                return img if alpha else weather(img, safe, "orm")
            out["baseColorTexture"] = put(fn, colour_sheet, cap)
            out["baseColorFactor"] = colour
            if "metallicRoughnessTexture" in pbr:
                out["metallicRoughnessTexture"] = put(safe + "_orm.jpg", orm_sheet, cap)
                out["metallicFactor"], out["roughnessFactor"] = metallic, rough
            else:
                out["metallicFactor"], out["roughnessFactor"] = metallic, rough
            if "normalTexture" in source:
                new["normalTexture"] = put(safe + "_normal.jpg", lambda: Image.open(file_of(source["normalTexture"])).convert("RGB"), cap)
        else:
            out = {"baseColorFactor": colour, "metallicFactor": metallic, "roughnessFactor": rough}
            see_through = colour[3] < 1 or any(w in name.lower() for w in ("glass", "screen", "glow", "led", "projector", "fluid"))
            if not see_through and "emissiveFactor" not in mat:
                kind = kind_of(name, metallic)
                sets = {}

                def part(i):
                    if not sets:
                        sets.update(enumerate(detail(kind)))
                    return sets[i]
                out["baseColorTexture"] = put(kind + "_albedo.jpg", lambda: part(0), 4096)
                new["normalTexture"] = put(kind + "_normal.jpg", lambda: part(1), 4096)
                out["metallicRoughnessTexture"] = put(kind + "_orm.jpg", lambda: part(2), 2048)
                # The detail's green channel averages 0.88.
                out["roughnessFactor"] = round(min(1.0, rough / 0.88), 3)
        if name in ("glass", "canopy_glass"):
            out["baseColorFactor"] = [0.12, 0.16, 0.2, 0.35]
            out["metallicFactor"], out["roughnessFactor"] = 0.6, 0.05
            new["alphaMode"] = "BLEND"
        if name.startswith("Glowing"):
            # The head-up display's combiner: a faint green pane the pilot looks through.
            # The source's full emission would paint it solid.
            out = {"baseColorFactor": [0.3, 0.9, 0.4, 0.1], "metallicFactor": 0.0, "roughnessFactor": 0.05}
            new["alphaMode"] = "BLEND"
            new["emissiveFactor"] = [0.03, 0.12, 0.02]
        new["pbrMetallicRoughness"] = out
        mats.append(new)
    doc["materials"] = mats
    if images:
        doc["images"], doc["textures"] = images, textures
        doc["samplers"] = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}]
    for key in ("extensionsUsed", "extensionsRequired"):
        doc.pop(key, None)
    json.dump(doc, open(path, "w"), separators=(",", ":"))


main()
