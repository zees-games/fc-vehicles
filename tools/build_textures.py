#!/usr/bin/env python3
"""Fills the materials of the exported models and writes the five texture tiers.

    python3 -I tools/build_textures.py <downloads> addons/fc_vehicles

Every tier folder holds the same file names, so a client changes tier by swapping
folders. Models reference "medium". Base models with textures keep them; flat-colour
materials get a shared tiling detail set per surface kind, tinted by the material's own
colour factor. Deterministic: the same inputs give the same pixels.
"""
import json, os, sys, glob, zlib
import numpy as np
from PIL import Image

SRC, OUT = sys.argv[1], sys.argv[2]
TIERS = {"low": 256, "medium": 512, "high": 1024, "very_high": 2048, "ultra": 4096}
# Humvee materials that cover little of the vehicle.
SMALL = ("antenna", "exhaust_pipe", "black", "metal_under", "metal_parts_black", "axis_metal", "lights_",
         "metal_lights", "mirrors", "metal_roof", "window", "crate_", "bullet", "m2hb_grips")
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


def detail(kind, size=2048):
    """(albedo, normal, orm) of one surface kind. One tile is one metre."""
    rng = np.random.default_rng(zlib.crc32(kind.encode()))
    broad = noise(rng, size, 8) + 0.5 * noise(rng, size, 32)
    mid = noise(rng, size, 128)
    fine = noise(rng, size, 512)
    height = np.zeros((size, size), np.float32)
    albedo = 0.93 + broad * 0.10 + mid * 0.04
    rough = 0.88 + broad * 0.20 + fine * 0.08
    if kind == "panel":
        height += fine * 0.12 + mid * 0.2
        y, x = np.mgrid[0:size, 0:size]
        step = size // 2
        seam = ((x % step) < 4) | ((y % step) < 4) | (((y + step // 2) % step < 3) & (x < step))
        height[seam] -= 1.6
        albedo[seam] *= 0.72
        for off in (16, step - 14):
            rivet = (((x % step - off) ** 2 + (y % 64 - 32) ** 2) < 16) | (((y % step - off) ** 2 + (x % 64 - 32) ** 2) < 16)
            height[rivet] += 0.8
            albedo[rivet] *= 0.9
        streak = np.repeat(noise(rng, size, 256)[:1], size, axis=0)
        albedo += streak * 0.04 * (noise(rng, size, 4) + 0.5)
    elif kind == "metal":
        brush = np.repeat(noise(rng, size, 1024)[:, :1], size, axis=1)
        height += brush * 0.25 + fine * 0.15
        rough += brush * 0.22
    elif kind == "rubber":
        height += fine * 0.9 + mid * 0.3
        rough += 0.08
    elif kind == "plastic":
        height += fine * 0.45
    else:  # cast
        height += fine * 0.6 + mid * 0.5
    dx = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) * 0.5
    dy = (np.roll(height, -1, 0) - np.roll(height, 1, 0)) * 0.5
    n = np.dstack((-dx, dy, np.ones_like(dx)))
    n /= np.linalg.norm(n, axis=2, keepdims=True)

    def u8(a):
        return Image.fromarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8))
    orm = np.dstack((np.ones_like(rough), rough, np.ones_like(rough)))
    return u8(np.dstack([albedo] * 3)), u8(n * 0.5 + 0.5), u8(orm)


def kind_of(name, metallic):
    low = name.lower()
    if any(w in low for w in ("rubber", "tire", "tyre", "seat", "cable")):
        return "rubber"
    if any(w in low for w in ("paint", "grey", "gray", "base_paint", "darker", "material")):
        return "panel" if "gear" not in low else "metal"
    if "plastic" in low:
        return "plastic"
    if metallic > 0.5:
        return "metal"
    return "cast"


def save_tiers(vid, filename, img, cap):
    for tier, edge in TIERS.items():
        top = min(edge, cap, max(img.size))
        k = top / max(img.size)
        out = img if k == 1 else img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.LANCZOS)
        folder = os.path.join(OUT, vid, "textures", tier)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, filename)
        if filename.endswith(".png"):
            out.save(path, optimize=True)
        else:
            out.save(path, quality=93 if "_normal" in filename else 90, subsampling=0 if "_normal" in filename else 2)


def sources():
    out = {}
    for path in sorted(glob.glob(os.path.join(SRC, "*", "x", "scene.gltf"))):
        doc = json.load(open(path))
        for m in doc.get("materials", []):
            out[m["name"]] = (m, doc, os.path.dirname(path))
    return out


def main():
    src = sources()
    for vdir in sorted(glob.glob(os.path.join(OUT, "*", "model"))):
        vid = os.path.basename(os.path.dirname(vdir))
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
        cap = 1024 if vid == "humvee" and name.startswith(SMALL) else 4096

        def file_of(tex):
            return os.path.join(sdir, sdoc["images"][sdoc["textures"][tex["index"]]["source"]]["uri"])
        out = {}
        if "baseColorTexture" in pbr:
            alpha = source.get("alphaMode") in ("BLEND", "MASK")
            fn = safe + ("_albedo.png" if alpha else "_albedo.jpg")
            out["baseColorTexture"] = put(fn, lambda: Image.open(file_of(pbr["baseColorTexture"])).convert("RGBA" if alpha else "RGB"), cap)
            out["baseColorFactor"] = colour
            if "metallicRoughnessTexture" in pbr:
                out["metallicRoughnessTexture"] = put(safe + "_orm.jpg", lambda: Image.open(file_of(pbr["metallicRoughnessTexture"])).convert("RGB"), cap)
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
                out["baseColorTexture"] = put(kind + "_albedo.jpg", lambda: part(0), 2048)
                new["normalTexture"] = put(kind + "_normal.jpg", lambda: part(1), 2048)
                out["metallicRoughnessTexture"] = put(kind + "_orm.jpg", lambda: part(2), 2048)
                # The detail's green channel averages 0.88.
                out["roughnessFactor"] = round(min(1.0, rough / 0.88), 3)
        if name == "glass":
            out["baseColorFactor"] = [0.12, 0.16, 0.2, 0.35]
            out["metallicFactor"], out["roughnessFactor"] = 0.6, 0.05
            new["alphaMode"] = "BLEND"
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
