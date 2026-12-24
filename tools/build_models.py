# Blender 4.3: cuts each downloaded base model into named, pivoted parts and writes one
# glTF per vehicle (geometry and material names only; build_textures.py fills materials).
#   blender -b --factory-startup --python tools/build_models.py -- <downloads> <out_addon> <scratch> [ids]
# <downloads>/<id>/x/scene.gltf is each source (see CREDITS.md). Order matters: humvee
# saves the machine gun the gunboat carries.
import bpy, bmesh, sys, os, math, json
from mathutils import Vector, Matrix

ARGS = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT, TMP = ARGS[0], ARGS[1], ARGS[2]
IDS = ARGS[3:] or ["tank", "humvee", "jet", "gunboat", "motorcycle"]


def load(vid, yaw, scale):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=os.path.join(SRC, vid, "x", "scene.gltf"))
    objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    turn = Matrix.Scale(scale, 4) @ Matrix.Rotation(math.radians(yaw), 4, "Z")
    for o in objs:
        o["group"] = o.parent.name if o.parent else ""
        m = turn @ o.matrix_world
        o.data = o.data.copy()
        o.parent = None
        o.matrix_world = Matrix()
        o.data.transform(m)
        if m.determinant() < 0:
            o.data.flip_normals()
    for o in list(bpy.context.scene.objects):
        if o.type != "MESH":
            bpy.data.objects.remove(o)
    return objs


def recentre(objs, drop=()):
    for o in list(objs):
        if o.name.startswith(drop) or o["group"].startswith(drop):
            objs.remove(o)
            bpy.data.objects.remove(o)
    lo = Vector((1e9,) * 3)
    hi = -lo
    for o in objs:
        for v in o.data.vertices:
            for k in range(3):
                lo[k] = min(lo[k], v.co[k])
                hi[k] = max(hi[k], v.co[k])
    shift = Matrix.Translation((-(lo.x + hi.x) / 2, -(lo.y + hi.y) / 2, -lo.z))
    for o in objs:
        o.data.transform(shift)
    return hi - lo


def islands(me):
    """Faces grouped by welded position, without changing the mesh."""
    par = {}

    def find(x):
        while par.setdefault(x, x) != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    key = [(round(v.co.x, 3), round(v.co.y, 3), round(v.co.z, 3)) for v in me.vertices]
    for p in me.polygons:
        first = find(key[p.vertices[0]])
        for i in p.vertices[1:]:
            par[find(key[i])] = first
    out = {}
    for p in me.polygons:
        g = out.setdefault(find(key[p.vertices[0]]), [[], Vector((1e9,) * 3), Vector((-1e9,) * 3)])
        g[0].append(p.index)
        for i in p.vertices:
            co = me.vertices[i].co
            for k in range(3):
                g[1][k] = min(g[1][k], co[k])
                g[2][k] = max(g[2][k], co[k])
    return out.values()


def split(objs, rule, by_island=True):
    """rule(obj, centre, lo, hi) -> part name. Returns {part: joined object}."""
    parts = {}
    for o in objs:
        want = {}
        if by_island:
            for faces, lo, hi in islands(o.data):
                want.setdefault(rule(o, (lo + hi) / 2, lo, hi), []).extend(faces)
        else:
            lo = Vector([min(v.co[k] for v in o.data.vertices) for k in range(3)])
            hi = Vector([max(v.co[k] for v in o.data.vertices) for k in range(3)])
            want[rule(o, (lo + hi) / 2, lo, hi)] = range(len(o.data.polygons))
        for name, faces in want.items():
            if name is None:
                continue
            c = o.copy()
            c.data = o.data.copy()
            bpy.context.scene.collection.objects.link(c)
            if len(want) > 1:
                keep = set(faces)
                bm = bmesh.new()
                bm.from_mesh(c.data)
                bm.faces.ensure_lookup_table()
                bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.index not in keep], context="FACES")
                bm.to_mesh(c.data)
                bm.free()
            parts.setdefault(name, []).append(c)
        bpy.data.objects.remove(o)
    return {name: join(name, items) for name, items in parts.items()}


def join(name, items):
    for o in items:
        uvs = o.data.uv_layers
        if not uvs:
            uvs.new(name="UVMap")
        uvs[0].name = "UVMap"
        while len(uvs) > 1:
            uvs.remove(uvs[-1])
    bpy.ops.object.select_all(action="DESELECT")
    for o in items:
        o.select_set(True)
    bpy.context.view_layer.objects.active = items[0]
    if len(items) > 1:
        bpy.ops.object.join()
    o = bpy.context.view_layer.objects.active
    o.name = name
    o.data.name = name
    return o


def decimate(parts, ratio, floor=600):
    for o in parts.values():
        if len(o.data.polygons) < floor:
            continue
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
        bm.to_mesh(o.data)
        bm.free()
        bpy.context.view_layer.objects.active = o
        o.select_set(True)
        if o.data.has_custom_normals:
            bpy.ops.mesh.customdata_custom_splitnormals_clear()
        mod = o.modifiers.new("d", "DECIMATE")
        mod.ratio = ratio
        bpy.ops.object.modifier_apply(modifier=mod.name)
        o.data.shade_smooth()
        o.data.set_sharp_from_angle(angle=math.radians(38))


def box_uv(objs, textured):
    """1 UV unit = 1 m, per dominant face axis, for materials that came with no texture."""
    for o in objs:
        me = o.data
        if not me.uv_layers:
            me.uv_layers.new(name="UVMap")
        uv = me.uv_layers[0].data
        for p in me.polygons:
            mat = me.materials[p.material_index].name if me.materials else ""
            if mat in textured:
                continue
            n = p.normal
            a = max(range(3), key=lambda k: abs(n[k]))
            u, v = [(1, 2), (0, 2), (0, 1)][a]
            for li in p.loop_indices:
                co = me.vertices[me.loops[li].vertex_index].co + o.location
                uv[li].uv = (co[u], co[v])


def textured_materials(vid):
    doc = json.load(open(os.path.join(SRC, vid, "x", "scene.gltf")))
    out = set()
    for m in doc.get("materials", []):
        s = json.dumps(m)
        if "Texture" in s:
            out.add(m["name"])
    return out


def bounds(o):
    """World bounds, also for a part already hung under a pivot."""
    bpy.context.view_layer.update()
    xs = [o.matrix_world @ v.co for v in o.data.vertices]
    return (Vector([min(p[k] for p in xs) for k in range(3)]), Vector([max(p[k] for p in xs) for k in range(3)]))


def empty(name, at, parent=None):
    e = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(e)
    e.location = Vector(at)
    if parent:
        attach(e, parent)
    bpy.context.view_layer.update()
    return e


def attach(child, parent):
    bpy.context.view_layer.update()
    w = child.matrix_world.copy()
    child.parent = parent
    child.matrix_parent_inverse = Matrix()
    child.matrix_basis = parent.matrix_world.inverted() @ w


def pivot(o, at):
    at = Vector(at)
    o.data.transform(Matrix.Translation(o.location - at))
    o.location = at
    bpy.context.view_layer.update()


def material(name, colour=(0.05, 0.05, 0.05, 1), metallic=0.3, rough=0.6):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = colour
    b.inputs["Metallic"].default_value = metallic
    b.inputs["Roughness"].default_value = rough
    return m


def cylinder(name, a, b, radius, mat, sides=20):
    a, b = Vector(a), Vector(b)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=sides, radius1=radius, radius2=radius, depth=(b - a).length)
    bm.transform(Matrix.Translation((a + b) / 2) @ (b - a).to_track_quat("Z", "Y").to_matrix().to_4x4())
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    me.set_sharp_from_angle(angle=math.radians(38))
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def export(vid, name, roots):
    bpy.ops.object.select_all(action="DESELECT")

    def pick(o):
        o.select_set(True)
        for c in o.children:
            pick(c)
    for r in roots:
        pick(r)
    path = os.path.join(OUT, vid, "model")
    os.makedirs(path, exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=os.path.join(path, name + ".gltf"), export_format="GLTF_SEPARATE",
                              use_selection=True, export_image_format="NONE", export_yup=True, export_apply=True,
                              export_animations=False, export_cameras=False, export_lights=False)


def report(vid, size, extra):
    bpy.context.view_layer.update()
    nodes = {}

    def path(o):
        return (path(o.parent) + "/" if o.parent else "") + o.name
    for o in bpy.context.scene.objects:
        w = o.matrix_world.translation
        # Godot axes: x, up, back.
        row = {"path": path(o), "at": [round(w.x, 3), round(w.z, 3), round(-w.y, 3)]}
        if o.type == "MESH":
            xs = [o.matrix_world @ v.co for v in o.data.vertices]
            lo = [min(p[k] for p in xs) for k in range(3)]
            hi = [max(p[k] for p in xs) for k in range(3)]
            row["size"] = [round(hi[0] - lo[0], 3), round(hi[2] - lo[2], 3), round(hi[1] - lo[1], 3)]
            row["faces"] = len(o.data.polygons)
        nodes[o.name] = row
    data = {"size": [round(size.x, 3), round(size.z, 3), round(size.y, 3)], "nodes": nodes}
    data.update(extra)
    json.dump(data, open(os.path.join(TMP, vid + ".json"), "w"), indent=1)
    print("BUILT", vid, data["size"], sum(n.get("faces", 0) for n in nodes.values()))


# --- tank -------------------------------------------------------------------------------
def tank():
    objs = load("tank", 180.0, 1.0)
    size = recentre(objs)
    wheels_y = [-2.38, -1.42, -0.45, 0.51, 1.48, 2.44]
    # The numbers below were measured with the barrel not yet centred out: add d to a
    # measured y to get a model y.
    d = -1.0
    # Centre the hull, not the hull plus barrel, on the origin.
    fwd = 1.43
    for o in objs:
        o.data.transform(Matrix.Translation((0, fwd, 0)))
    d += fwd

    def rule(o, c, lo, hi):
        c = c - Vector((0, d, 0))
        side = "L" if c.x < 0 else "R"
        if o.data.materials[0].name == "truck":
            return "Track" + side
        if 1.1 < abs(c.x) < 1.75:
            for i, y in enumerate(reversed(wheels_y)):
                if (Vector((c.y - y, c.z - 0.43))).length < 0.3 and hi.z - lo.z < 0.85:
                    return "Wheel%s%d" % (side, i)
            if (Vector((c.y - 3.23, c.z - 0.89))).length < 0.25:
                return "Idler" + side
            if (Vector((c.y + 3.18, c.z - 0.83))).length < 0.25:
                return "Sprocket" + side
        if -1.05 < c.x < -0.4 and 0.2 < c.y < 2.0 and c.z > 2.82 and hi.y - lo.y < 1.7:
            return "MGGun" if c.z > 3.0 else "MGMount"
        if abs(c.x) < 0.5 and c.y > 1.85 and 1.72 < c.z < 2.4:
            return "GunBarrel"
        if c.z > 1.73 and -3.1 < c.y < 2.7:
            return "TurretBody"
        return "Hull"
    parts = split(objs, rule)
    turret = empty("Turret", (0, -0.3 + d, 1.74))
    gun = empty("Gun", (0, 1.9 + d, 2.02), turret)
    mg = empty("MGYaw", (-0.72, 0.75 + d, 2.8), turret)
    mgp = empty("MGPitch", (-0.72, 0.75 + d, 3.14), mg)
    attach(parts["TurretBody"], turret)
    pivot(parts["GunBarrel"], (0, 1.9 + d, 2.02))
    attach(parts["GunBarrel"], gun)
    lo, hi = bounds(parts["GunBarrel"])
    empty("Muzzle", (0, hi.y + 0.05, 2.0), gun)
    attach(parts["MGMount"], mg)
    pivot(parts["MGGun"], (-0.72, 0.75 + d, 3.14))
    attach(parts["MGGun"], mgp)
    lo, hi = bounds(parts["MGGun"])
    empty("MGMuzzle", (-0.72, hi.y + 0.03, 3.15), mgp)
    for n, o in parts.items():
        if n.startswith(("Wheel", "Idler", "Sprocket")):
            a, b = bounds(o)
            pivot(o, (a + b) / 2)
    empty("ExhaustL", (-1.0, -4.0 + d, 1.4))
    empty("ExhaustR", (1.0, -4.0 + d, 1.4))
    export("tank", "tank", [o for o in bpy.context.scene.objects if not o.parent])
    report("tank", size, {})


# --- humvee -----------------------------------------------------------------------------
def humvee():
    objs = load("humvee", -90.0, 0.81)
    size = recentre(objs, ("Plane",))
    gun_objs = [o for o in objs if o["group"].startswith("m2hb")]
    ring = None
    for o in gun_objs:
        if o.data.materials[0].name.startswith("turret"):
            xs = [v.co for v in o.data.vertices]
            ring = Vector([(min(v[k] for v in xs) + max(v[k] for v in xs)) / 2 for k in range(3)])
    wheel_z = 0.57 * 0.81

    def rule(o, c, lo, hi):
        g = o["group"]
        if g.startswith("m2hb"):
            mat = o.data.materials[0].name.lower()
            if "turret" in mat:
                return "MGMount"
            return "MGCrate" if "crate" in mat else "MGGun"
        if "wheels" in g and abs(c.x) > 0.5 and c.z < 1.1:
            return "Wheel" + ("F" if c.y > 0 else "R") + ("L" if c.x < 0 else "R")
        if "parts_black" in g and c.z > 2.0 and hi.z - lo.z > 0.8:
            return "Antenna"
        if "mirrors" in g:
            return "Mirrors"
        return "Body"
    parts = split(objs, rule)
    # The pintle of the gun, above the ring mount.
    lo, hi = bounds(parts["MGGun"])
    pin = Vector((ring.x, ring.y, (lo.z + hi.z) / 2))
    print("RING", ring, "GUN", lo, hi)
    decimate(parts, 0.085)
    box_uv(parts.values(), textured_materials("humvee"))
    mg = empty("MGYaw", ring)
    mgp = empty("MGPitch", pin, mg)
    attach(parts["MGMount"], mg)
    if "MGCrate" in parts:
        attach(parts["MGCrate"], mg)
    pivot(parts["MGGun"], pin)
    # The gunboat carries the same gun.
    bpy.data.libraries.write(os.path.join(TMP, "mg.blend"), {parts["MGGun"]}, fake_user=True)
    attach(parts["MGGun"], mgp)
    lo, hi = bounds(parts["MGGun"])
    empty("MGMuzzle", (pin.x, hi.y + 0.03, pin.z), mgp)
    wheels = {}
    for n in ("WheelFL", "WheelFR", "WheelRL", "WheelRR"):
        o = parts.pop(n)
        a, b = bounds(o)
        pivot(o, (a + b) / 2)
        wheels[n] = {"at": [round(o.location.x, 3), round(o.location.z, 3), round(-o.location.y, 3)],
                     "radius": round((b.z - a.z) / 2, 3)}
    empty("ExhaustL", (-0.6, -2.3, 0.6))
    for n, w in wheels.items():
        o = bpy.data.objects[n]
        keep = o.location.copy()
        o.location = (0, 0, 0)
        export("humvee", "wheel_" + n[5:].lower(), [o])
        o.location = keep
    for n in wheels:
        bpy.data.objects.remove(bpy.data.objects[n])
    export("humvee", "humvee", [o for o in bpy.context.scene.objects if not o.parent])
    report("humvee", size, {"wheels": wheels})


# --- jet --------------------------------------------------------------------------------
def jet():
    objs = load("jet", 90.0, 1.0)
    size = recentre(objs)

    def rule(o, c, lo, hi):
        if o.name.startswith("Object_32"):
            return "Canopy"
        if o.name.startswith(("Object_21", "Object_22")):
            return "Nozzle" + ("L" if c.x < 0 else "R")
        return "Airframe"
    parts = split(objs, rule, by_island=True)
    box_uv(parts.values(), textured_materials("jet"))
    lift = 1.05
    for o in parts.values():
        o.data.transform(Matrix.Translation((0, 0, lift)))
    size.z += lift
    bpy.context.view_layer.update()
    frame = parts["Airframe"]
    steel = material("gear_steel", (0.55, 0.57, 0.6, 1), 0.85, 0.35)
    rubber = material("gear_tyre", (0.012, 0.012, 0.012, 1), 0.0, 0.85)

    def gear(name, x, y, radius, width):
        hit = frame.ray_cast(Vector((x, y, -5.0)), Vector((0, 0, 1)))
        top = hit[1].z + 0.15 if hit[0] else lift + 0.6
        items = [cylinder("s", (x, y, radius), (x, y, top), 0.085, steel),
                 cylinder("b", (x, y + 0.04, radius + 0.45), (x, y + 0.6, top), 0.05, steel),
                 cylinder("a", (x - width, y, radius), (x + width, y, radius), 0.05, steel)]
        for s in (-1, 1):
            cx = x + s * width * 0.75
            items.append(cylinder("t", (cx - 0.09, y, radius), (cx + 0.09, y, radius), radius, rubber, 32))
            items.append(cylinder("h", (cx - 0.1, y, radius), (cx + 0.1, y, radius), radius * 0.45, steel))
        o = join(name, items)
        pivot(o, (x, y, top))
        box_uv([o], set())
    gear("GearNose", 0.0, 4.6, 0.3, 0.2)
    gear("GearLeft", -1.55, -1.7, 0.42, 0.17)
    gear("GearRight", 1.55, -1.7, 0.42, 0.17)
    lo, hi = bounds(parts["Canopy"])
    pivot(parts["Canopy"], (0, lo.y, lo.z))
    for n in ("NozzleL", "NozzleR"):
        a, b = bounds(parts[n])
        pivot(parts[n], (a + b) / 2)
        empty("Exhaust" + n[-1], ((a.x + b.x) / 2, a.y, (a.z + b.z) / 2))
    nose = max((v.co + frame.location for v in frame.data.vertices), key=lambda v: v.y)
    empty("CannonMuzzle", (0, nose.y - 0.9, nose.z + 0.35))
    empty("MissileMuzzleL", (-3.6, 0.0, lift + 0.75))
    empty("MissileMuzzleR", (3.6, 0.0, lift + 0.75))
    export("jet", "jet", [o for o in bpy.context.scene.objects if not o.parent])
    lo, hi = bounds(parts["Canopy"])
    report("jet", size, {"canopy": [[round(v, 2) for v in lo], [round(v, 2) for v in hi]], "lift": lift})


# --- gunboat ----------------------------------------------------------------------------
def gunboat():
    objs = load("gunboat", -90.0, 1.0)
    size = recentre(objs)

    def rule(o, c, lo, hi):
        if "ensign" in o.data.materials[0].name:
            return "Flag"
        if c.y < -3.0 and c.z < 1.0 and abs(c.x) < 0.45 and hi.z < 1.25:
            return "Outboard"
        if o.name.startswith("Object_50"):
            return "Helm"
        return "Hull"
    parts = split(objs, rule)
    box_uv(parts.values(), textured_materials("gunboat"))
    for n, at in (("Flag", None), ("Outboard", None), ("Helm", None)):
        if n in parts:
            a, b = bounds(parts[n])
            mid = (a + b) / 2
            pivot(parts[n], (mid.x, b.y, b.z) if n == "Outboard" else mid)
    frame = parts["Hull"]
    gy = 1.55
    hit = frame.ray_cast(Vector((0, gy, 2.2)), Vector((0, 0, -1)))
    deck = hit[1].z if hit[0] else 0.7
    print("DECK", deck, "size", size)
    steel = material("pedestal_steel", (0.09, 0.095, 0.1, 1), 0.7, 0.45)
    post = join("Pedestal", [cylinder("p", (0, gy, deck - 0.05), (0, gy, deck + 0.95), 0.07, steel),
                             cylinder("f", (0, gy, deck - 0.05), (0, gy, deck + 0.04), 0.24, steel)])
    box_uv([post], set())
    with bpy.data.libraries.load(os.path.join(TMP, "mg.blend")) as (src, dst):
        dst.objects = ["MGGun"]
    gun = dst.objects[0]
    gun.parent = None
    bpy.context.scene.collection.objects.link(gun)
    pin = Vector((0, gy, deck + 1.07))
    gun.location = pin
    bpy.context.view_layer.update()
    mg = empty("MGYaw", (0, gy, deck + 0.95))
    mgp = empty("MGPitch", pin, mg)
    attach(gun, mgp)
    lo, hi = bounds(gun)
    empty("MGMuzzle", (0, hi.y + 0.03, pin.z), mgp)
    empty("Wake", (0, -3.9, 0.3))
    export("gunboat", "gunboat", [o for o in bpy.context.scene.objects if not o.parent])
    report("gunboat", size, {"deck": round(deck, 3)})


# --- motorcycle -------------------------------------------------------------------------
def motorcycle():
    objs = load("motorcycle", 0.0, 0.0063)
    size = recentre(objs)
    front_wheel = ("front tire", "front rim", "front rotor", "fromt rotor")
    rear_wheel = ("rear tire", "rear wheel geometry", "rear rotor")
    fork = ("fork", "front fender", "front axle", "handlebar", "grips", "bar end", "bar clamps", "bars bolts",
            "headlight", "Headlight", "front brake", "clutch lever", "brake lever", "upper clamps", "lower clamps",
            "lower triple", "upper triple", "headlights switch", "turn signal switch", "rear turn signal.001",
            "rear turn signal lens.001")

    def rule(o, c, lo, hi):
        n = o.name
        if n.startswith(front_wheel):
            return "WheelFront"
        if n.startswith(rear_wheel):
            return "WheelRear"
        if n.startswith("kickstand") and not n.startswith("kickstand bracket"):
            return "Kickstand"
        if n.startswith(fork):
            return "ForkBody"
        return "Frame"
    parts = split(objs, rule, by_island=False)
    decimate(parts, 0.27)
    box_uv(parts.values(), textured_materials("motorcycle"))
    for n in ("WheelFront", "WheelRear"):
        a, b = bounds(parts[n])
        pivot(parts[n], (a + b) / 2)
    front = parts["WheelFront"].location.copy()
    rear = parts["WheelRear"].location.copy()
    lean = empty("Lean", (0, 0, 0))
    head = Vector((0, front.y - 0.36, 0.98))
    steer = empty("Fork", head, lean)
    pivot(parts["ForkBody"], head)
    attach(parts["ForkBody"], steer)
    attach(parts["WheelFront"], steer)
    attach(parts["WheelRear"], lean)
    attach(parts["Frame"], lean)
    a, b = bounds(parts["Kickstand"])
    pivot(parts["Kickstand"], (b.x, b.y, b.z))
    attach(parts["Kickstand"], lean)
    empty("Exhaust", (0.13, rear.y + 0.35, 0.3), lean)
    export("motorcycle", "motorcycle", [lean])
    report("motorcycle", size, {"wheel_front": round(front.y, 3), "wheel_rear": round(rear.y, 3)})


os.makedirs(TMP, exist_ok=True)
for vid in IDS:
    {"tank": tank, "humvee": humvee, "jet": jet, "gunboat": gunboat, "motorcycle": motorcycle}[vid]()
