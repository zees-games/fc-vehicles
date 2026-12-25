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


def cut(o, name, planes, inside, near):
    """Splits the faces of o whose centre passes inside() into their own object, after slicing
    the faces within near() along planes [(point, normal)]. UVs are carried by the slice."""
    off = o.location.copy()
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bm.faces.ensure_lookup_table()
    for point, normal in planes:
        faces = [f for f in bm.faces if near(f.calc_center_median() + off)]
        geom = set(faces)
        for f in faces:
            geom.update(f.edges)
            geom.update(f.verts)
        bmesh.ops.bisect_plane(bm, geom=list(geom), dist=1e-5,
                               plane_co=Vector(point) - off, plane_no=Vector(normal))
    bm.to_mesh(o.data)
    bm.free()
    keep = {p.index for p in o.data.polygons if inside(p.center + off)}
    part = o.copy()
    part.data = o.data.copy()
    part.name = name
    part.data.name = name
    bpy.context.scene.collection.objects.link(part)
    for target, wanted in ((part, True), (o, False)):
        bm = bmesh.new()
        bm.from_mesh(target.data)
        bm.faces.ensure_lookup_table()
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if (f.index in keep) != wanted], context="FACES")
        bm.to_mesh(target.data)
        bm.free()
    print("CUT", name, len(part.data.polygons), "faces")
    return part


def outline(corners):
    """Point-in-polygon over (a, b) corners, and the outward normal of each edge."""
    def inside(a, b):
        hit = False
        for (a0, b0), (a1, b1) in zip(corners, corners[1:] + corners[:1]):
            if (b0 > b) != (b1 > b) and a < a0 + (b - b0) / (b1 - b0) * (a1 - a0):
                hit = not hit
        return hit
    edges = [((a0, b0), (b1 - b0, a0 - a1)) for (a0, b0), (a1, b1) in zip(corners, corners[1:] + corners[:1])]
    return inside, edges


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


def solid(name, bm, mat):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(38))
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def box(name, centre, size, mat, turn=None, bevel=0.004):
    """A box with small bevels; `turn` is a rotation matrix about its centre."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bm.transform(Matrix.Diagonal((*size, 1.0)))
    bmesh.ops.bevel(bm, geom=bm.edges[:], offset=min(bevel, min(size) * 0.3), segments=1, affect="EDGES")
    bm.transform(Matrix.Translation(Vector(centre)) @ (turn.to_4x4() if turn else Matrix()))
    return solid(name, bm, mat)


def beam(name, a, b, width, depth, mat):
    """A flat bar from a to b, `width` across x."""
    a, b = Vector(a), Vector(b)
    turn = (b - a).to_track_quat("Z", "Y").to_matrix()
    return box(name, (a + b) / 2, (width, depth, (b - a).length), mat, turn)


def lathe(name, centre, profile, mat, axis="X", sides=40):
    """Spins (offset along the axis, radius) points into a closed solid."""
    bm = bmesh.new()
    rings = []
    for off, radius in profile:
        ring = []
        for i in range(sides if radius > 1e-6 else 1):
            t = math.tau * i / sides
            u, v = radius * math.cos(t), radius * math.sin(t)
            ring.append(bm.verts.new((off, u, v) if axis == "X" else (u, v, off)))
        rings.append(ring)
    for a, b in zip(rings, rings[1:]):
        for i in range(sides):
            quad = [a[i % len(a)], a[(i + 1) % len(a)], b[(i + 1) % len(b)], b[i % len(b)]]
            quad = [v for k, v in enumerate(quad) if v not in quad[:k]]
            if len(quad) > 2:
                bm.faces.new(quad)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.transform(Matrix.Translation(Vector(centre)))
    return solid(name, bm, mat)


def rename(parts, names):
    """Gives materials new names; several old ones may share one new material."""
    for o in parts:
        for slot in o.material_slots:
            new = names.get(slot.material.name)
            if new:
                slot.material = new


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
HUMVEE_DOORS = (
    ("DoorF", [(0.04, 1.71), (0.884, 1.71), (0.919, 0.63), (0.044, 0.63)], 0.9),
    ("DoorR", [(-0.844, 1.70), (-0.013, 1.70), (-0.013, 0.63), (-0.625, 0.63), (-0.813, 0.894), (-0.94, 1.238)], -0.005),
)


def humvee_doors(body):
    doors = []
    for name, corners, hinge in HUMVEE_DOORS:
        inside, edges = outline(corners)
        lo = [min(c[k] for c in corners) - 0.15 for k in range(2)]
        hi = [max(c[k] for c in corners) + 0.15 for k in range(2)]
        for side, s in (("L", -1.0), ("R", 1.0)):
            def near(c, s=s):
                return c.x * s > 0.9 and lo[0] < c.y < hi[0] and lo[1] < c.z < hi[1]
            door = cut(body, name + side, [((s, a, b), (0, na, nb)) for (a, b), (na, nb) in edges],
                       lambda c: c.x * s > 0.9 and inside(c.y, c.z), near)
            pivot(door, (s * 1.07, hinge, 1.15))
            doors.append(door)
    return doors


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
    # The source parks the gun a few degrees off centre: turn the barrel to the front.
    along = []
    for near, far in ((0.95, 1.1), (hi.y - pin.y - 0.1, 9.0)):
        ps = [v.co for v in parts["MGGun"].data.vertices if near < v.co.y - pin.y < far]
        along.append(Vector([(min(p[k] for p in ps) + max(p[k] for p in ps)) / 2 for k in range(3)]))
    base, tip = along
    yaw = math.atan2(tip.x - base.x, tip.y - base.y)
    turn = Matrix.Translation(ring) @ Matrix.Rotation(yaw, 4, "Z") @ Matrix.Translation(-ring)
    side = ring.x - (turn @ tip).x
    turn = Matrix.Translation((side, 0, 0)) @ turn
    for n in ("MGMount", "MGCrate", "MGGun"):
        if n in parts:
            parts[n].data.transform(turn if n != "MGMount" else Matrix.Translation((-side, 0, 0)) @ turn)
    bore = tip.z
    print("GUN YAW", math.degrees(yaw), "SIDE", side, "BORE", bore - pin.z)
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
    empty("MGMuzzle", (pin.x, hi.y + 0.03, bore), mgp)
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
    humvee_doors(parts["Body"])
    export("humvee", "humvee", [o for o in bpy.context.scene.objects if not o.parent])
    report("humvee", size, {"wheels": wheels})


# --- jet --------------------------------------------------------------------------------
ATLAS = 18.4  # metres across the airframe atlas; build_textures.py draws the same layout


def airframe_uv(objs):
    """Side view, plan of the top and plan of the bottom, both halves sharing each view."""
    for o in objs:
        me = o.data
        uv = me.uv_layers[0].data
        for p in me.polygons:
            if me.materials[p.material_index].name != "airframe":
                continue
            n = p.normal
            for li in p.loop_indices:
                co = me.vertices[me.loops[li].vertex_index].co + o.location
                if abs(n.x) > abs(n.z):
                    v = co.z - 1.0 + 13.95
                else:
                    v = abs(co.x) + (0.0 if n.z > 0 else 6.95)
                uv[li].uv = ((co.y + ATLAS / 2) / ATLAS, v / ATLAS)


def jet_gear(frame, lift):
    steel = material("gear_steel", (0.55, 0.57, 0.6, 1), 0.85, 0.35)
    paint = material("gear_white", (0.62, 0.63, 0.62, 1), 0.0, 0.45)
    dark = material("gear_brake", (0.06, 0.055, 0.05, 1), 0.8, 0.5)
    rubber = material("gear_tyre", (0.012, 0.012, 0.012, 1), 0.0, 0.85)
    panel = material("door_paint", (0.3, 0.32, 0.34, 1), 0.0, 0.6)

    def wheel(x, y, radius, w, out):
        """`out` is the side the hub cap faces."""
        half = [(-0.5, 0.62), (-0.52, 0.76), (-0.49, 0.89), (-0.40, 0.965), (-0.27, 0.995), (-0.19, 1.0),
                (-0.18, 0.975), (-0.13, 0.975), (-0.12, 1.0)]
        tyre = half + [(-a, b) for a, b in reversed(half)]
        rim = [(-0.5, 0.63), (-0.47, 0.57), (-0.26, 0.52), (-0.22, 0.26), (-0.4, 0.22), (-0.42, 0.0)]
        rim += [(-a, b) for a, b in reversed(rim)]
        c = (x, y, radius)
        items = [lathe("t", c, [(a * w, b * radius) for a, b in tyre + tyre[:1]], rubber, sides=48),
                 lathe("r", c, [(a * w, b * radius) for a, b in rim], paint, sides=48),
                 lathe("b", c, [(-out * w * a, b * radius) for a, b in ((0.2, 0), (0.2, 0.5), (0.62, 0.5), (0.62, 0))], dark)]
        for i in range(10):
            t = math.tau * i / 10
            at = Vector((x + out * w * 0.24, y + math.cos(t) * radius * 0.39, radius + math.sin(t) * radius * 0.39))
            items.append(cylinder("n", at, at + Vector((out * 0.018, 0, 0)), radius * 0.035, steel, 6))
        return items

    def belly(x, y):
        hit = frame.ray_cast(Vector((x, y, -5.0)), Vector((0, 0, 1)))
        return hit[1].z if hit[0] else lift + 0.45

    def leg(x, y, axle, piston, back):
        """Oleo leg: cylinder, bright piston, collars, scissor links, drag brace, hose."""
        top = belly(x, y) + 0.15
        mid = axle + (top - axle) * 0.45
        items = [
            lathe("c", (x, y, 0), [(mid, 0), (mid, piston * 1.75), (mid + 0.05, piston * 1.75), (mid + 0.06, piston * 1.5),
                                   (top - 0.32, piston * 1.5), (top - 0.3, piston * 1.9), (top - 0.22, piston * 1.9),
                                   (top - 0.2, piston * 1.5), (top, piston * 1.5), (top, 0)], paint, "Z", 28),
            cylinder("p", (x, y, axle), (x, y, mid + 0.02), piston, steel, 28),
            lathe("k", (x, y, 0), [(axle - piston * 1.3, 0), (axle - piston * 1.3, piston * 1.3),
                                   (axle + piston * 1.6, piston * 1.3), (axle + piston * 2.2, piston), ], paint, "Z", 28)]
        knee = Vector((x, y + back * 0.2, (axle + mid) / 2 + 0.02))
        for s in (-1, 1):
            off = Vector((s * piston * 0.8, 0, 0))
            items.append(beam("u", Vector((x, y + back * piston, mid + 0.02)) + off, knee + off, 0.018, 0.045, paint))
            items.append(beam("l", Vector((x, y + back * piston, axle + 0.05)) + off, knee + off * 0.6, 0.018, 0.045, paint))
        items.append(cylinder("j", knee - Vector((piston * 1.1, 0, 0)), knee + Vector((piston * 1.1, 0, 0)), 0.016, steel, 12))
        foot = (x, y - back * piston, mid + 0.1)
        up = y - back * 0.62
        items.append(cylinder("d", foot, (x, up, belly(x, up) + 0.1), piston * 0.6, paint, 16))
        items.append(cylinder("e", (x, y - back * 0.2, mid + 0.1 + (top - mid) * 0.2),
                              (x, y - back * 0.45, mid + 0.1 + (top - mid) * 0.62), piston * 0.8, steel, 16))
        hose = [Vector((x + piston * 1.6, y + back * 0.03, top - 0.1)), Vector((x + piston * 1.8, y + back * 0.05, mid)),
                Vector((x + piston * 1.5, y + back * 0.09, (mid + axle) / 2)), Vector((x + piston * 1.2, y + back * 0.02, axle + 0.03))]
        items += [cylinder("h", a, b, 0.009, rubber, 8) for a, b in zip(hose, hose[1:])]
        return items, top

    def door(x, y, length, drop, lean):
        """A thin door hanging from the belly, hinges at the top."""
        z = belly(x, y)
        turn = Matrix.Rotation(lean, 3, "Y")
        hinge = (x, y, z + 0.03)
        items = [box("o", Vector((x, y, z + 0.03)) + turn @ Vector((0, 0, -drop / 2)), (0.022, length, drop), panel, turn, 0.006)]
        for s in (-0.32, 0.0, 0.32):
            items.append(box("r", Vector((x, y + s * length, z + 0.03)) + turn @ Vector((-math.copysign(0.018, x), 0, -drop / 2)),
                             (0.02, 0.03, drop * 0.86), paint, turn))
        return hinge, items

    def hang(name, spec):
        """A door of its own, turning about its hinge line (the gear animations)."""
        finish(name, spec[0], spec[1])

    def finish(name, at, items):
        o = join(name, items)
        pivot(o, at)
        box_uv([o], set())

    y, r = 4.6, 0.3
    items, top = leg(0.0, y, r, 0.05, -1)
    items += wheel(-0.15, y, r, 0.15, -1) + wheel(0.15, y, r, 0.15, 1)
    items.append(cylinder("a", (-0.2, y, r), (0.2, y, r), 0.035, steel, 16))
    finish("GearNose", (0, y, top), items)
    hang("GearNoseDoorLeft", door(-0.3, y, 0.95, 0.42, 0.12))
    hang("GearNoseDoorRight", door(0.3, y, 0.95, 0.42, -0.12))
    y, r = -1.7, 0.42
    for name, side in (("GearLeft", -1), ("GearRight", 1)):
        x = side * 1.55
        inner = x - side * 0.26
        items, top = leg(inner, y, r, 0.062, 1)
        items += wheel(x, y, r, 0.27, side)
        items.append(cylinder("a", (inner, y, r), (x + side * 0.13, y, r), 0.045, steel, 16))
        # Side brace towards the centre line.
        up = side * 0.8
        items.append(cylinder("s", (inner, y, r + 0.62), (up, y, belly(up, y) + 0.08), 0.034, paint, 16))
        finish(name, (inner, y, top), items)
        hang(name.replace("Gear", "GearDoor"), door(x + side * 0.27, y, 1.0, 0.5, -side * 0.15))


FLAP_DEPLOY = 0.45  # radians, trailing edge down; build_catalogue.py retracts by the same


def jet_surfaces(frame):
    """Rudders, ailerons and flaps cut out of the one-piece airframe, each about its hinge."""
    def mid_at(part, point, normal):
        """Mean of the vertices on the hinge plane: where the pivot goes."""
        on = [v.co + part.location for v in part.data.vertices
              if abs((v.co + part.location - point).dot(normal)) < 0.002]
        return Vector([(min(v[k] for v in on) + max(v[k] for v in on)) / 2 for k in range(3)]), on

    for side, s in (("L", -1.0), ("R", 1.0)):
        # Fins: the trailing edge runs from (y -6.50, z 2.41) to (-6.96, 4.92).
        normal = Vector((0, 1.0, 0.183)).normalized()
        point = Vector((0, -6.08, 2.41))

        def near(c, s=s):
            return c.x * s > 0.9 and c.z > 2.6 and c.y < -5.0
        rudder = cut(frame, "Rudder" + side, [(point, normal), ((0, 0, 2.85), (0, 0, 1)), ((0, 0, 4.35), (0, 0, 1))],
                     lambda c: near(c) and 2.85 < c.z < 4.35 and (c - point).dot(normal) < 0, near)
        _, on = mid_at(rudder, point, normal)
        low, high = min(on, key=lambda v: v.z), max(on, key=lambda v: v.z)
        at = (low + high) / 2
        d = (high - low).normalized()
        print("HINGE Rudder" + side, "godot", round(d.x, 3), round(d.z, 3), round(-d.y, 3))
        pivot(rudder, at)
        # Wings: trailing edge y = -4.42 + 0.049 (|x| - 1.48).
        for name, x0, x1, chord in (("Flap", 1.95, 4.2, 0.85), ("Aileron", 4.3, 6.05, 0.65)):
            normal = Vector((-0.049 * s, 1.0, 0)).normalized()
            point = Vector((s * 1.48, -4.42 + chord, 2.2))

            def near(c, s=s, x0=x0, x1=x1):
                return x0 - 0.15 < c.x * s < x1 + 0.15 and c.y < -2.5 and 1.6 < c.z < 2.8
            part = cut(frame, name + side,
                       [(point, normal), ((s * x0, 0, 0), (1, 0, 0)), ((s * x1, 0, 0), (1, 0, 0))],
                       lambda c: near(c) and x0 < c.x * s < x1 and (c - point).dot(normal) < 0, near)
            at, _ = mid_at(part, point, normal)
            pivot(part, at)
            if name == "Flap":  # rests deployed, as the gear rests down; gear_up retracts it
                part.data.transform(Matrix.Rotation(FLAP_DEPLOY, 4, Vector((1.0, 0.049 * s, 0.0)).normalized()))


def jet():
    objs = load("jet", 90.0, 1.0)
    size = recentre(objs)

    def rule(o, c, lo, hi):
        # The bubble itself is the tinted "side_color" glass; Object_32 is the sill under it.
        if o.name.startswith("Object_32") or any(
                m.material and m.material.name == "side_color" for m in o.material_slots):
            return "Canopy"
        if o.name.startswith(("Object_21", "Object_22")):
            return "Nozzle" + ("L" if c.x < 0 else "R")
        # The all-moving tailplanes are the source's own thin islands aft of the wing.
        d = hi - lo
        if c.y < -6.0 and abs(c.x) > 1.5 and d.x > 2.0 and d.y > 3.0 and d.z < 0.15:
            return "Stab" + ("L" if c.x < 0 else "R")
        return "Airframe"
    parts = split(objs, rule, by_island=True)
    # The source paints the aircraft with scans of printed artwork that carry signatures,
    # unit badges and national markings. None of it is used: these surfaces get plain
    # materials of our own and the airframe an atlas that build_textures.py draws.
    skin = material("airframe", (1, 1, 1, 1), 0.0, 0.6)
    store = material("ordnance_white", (0.5, 0.51, 0.5, 1), 0.1, 0.5)
    rename(parts.values(), {
        "Fa18_R": skin, "Fa18_L": skin, "F15_L": skin, "F15_L.001": skin,
        "F15_R": store, "F15_R.001": store,
        "Nato_black": material("cockpit_black", (0.018, 0.019, 0.02, 1), 0.0, 0.7),
        "Fa18_engine": material("nozzle_steel", (0.2, 0.19, 0.18, 1), 0.85, 0.42),
        "screen.001": material("cockpit_screen", (0.01, 0.05, 0.03, 1), 0.0, 0.2)})
    box_uv(parts.values(), set())
    lift = 1.05
    for o in parts.values():
        o.data.transform(Matrix.Translation((0, 0, lift)))
    size.z += lift
    bpy.context.view_layer.update()
    frame = parts["Airframe"]
    airframe_uv(parts.values())
    jet_surfaces(frame)
    jet_gear(frame, lift)
    lo, hi = bounds(parts["Canopy"])
    pivot(parts["Canopy"], (0, lo.y, lo.z))
    for n in ("StabL", "StabR"):
        a, b = bounds(parts[n])
        pivot(parts[n], (a + b) / 2)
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
    scale = 1.15
    objs = load("gunboat", 0.0, scale)
    size = recentre(objs)
    # The outboard's leg hangs below the tubes: the origin belongs at the bottom of the boat.
    keel = min(v.co.z for o in objs if not o.name.startswith(("Main2_", "Orange")) for v in o.data.vertices)
    for o in objs:
        o.data.transform(Matrix.Translation((0, 0, -keel)))

    def rule(o, c, lo, hi):
        if o.name.startswith("Orange"):
            return None  # a life ring with a company name on it
        if o.name.startswith("Main2_"):
            return "Outboard"
        return "Hull"
    parts = split(objs, rule, by_island=False)
    box_uv(parts.values(), textured_materials("gunboat"))
    rename(parts.values(), {n: material("crrc_" + k) for n, k in (("Main", "rubber"), ("Metal", "metal"))})
    a, b = bounds(parts["Outboard"])
    pivot(parts["Outboard"], ((a.x + b.x) / 2, b.y, b.z))
    # A tiller reaching forward from the motor to the coxswain.
    grip = material("tiller_rubber", (0.02, 0.02, 0.022, 1), 0.0, 0.8)
    root, end = Vector((0, b.y - 0.08, b.z - 0.12)), Vector((0.12, b.y + 0.62, b.z - 0.1))
    helm = join("Helm", [cylinder("a", root, end, 0.022, material("pedestal_steel", (0.09, 0.095, 0.1, 1), 0.7, 0.45), 16),
                         cylinder("g", root.lerp(end, 0.7), end + (end - root) * 0.05, 0.032, grip, 16)])
    box_uv([helm], set())
    pivot(helm, root)
    frame = parts["Hull"]
    gy = 0.7
    hit = frame.ray_cast(Vector((0, gy, 2.2)), Vector((0, 0, -1)))
    deck = hit[1].z if hit[0] else 0.3
    print("DECK", deck, "size", size, "outboard", a, b)
    steel = material("pedestal_steel", (0.09, 0.095, 0.1, 1), 0.7, 0.45)
    pin = Vector((0, gy, deck + 1.07))
    post = [lathe("p", (0, gy, deck), [(-0.05, 0), (-0.05, 0.26), (0.025, 0.26), (0.03, 0.17), (0.06, 0.125), (0.14, 0.085),
                                       (0.2, 0.075), (0.8, 0.075), (0.81, 0.1), (0.88, 0.1), (0.89, 0.06), (0.92, 0.06),
                                       (0.92, 0)], steel, "Z", 36)]
    for i in range(8):
        t = math.tau * (i + 0.5) / 8
        at = Vector((math.cos(t) * 0.215, gy + math.sin(t) * 0.215, deck + 0.02))
        post.append(cylinder("n", at, at + Vector((0, 0, 0.022)), 0.017, steel, 6))
    for i in range(4):
        turn = Matrix.Rotation(math.tau * i / 4, 3, "Z")
        a, b = Vector((0.165, 0, 0.03)), Vector((0.07, 0, 0.3))
        post.append(box("g", Vector((0, gy, deck)) + turn @ ((a + b) / 2), (0.018, 0.012, 0.28), steel,
                        turn @ (b - a).to_track_quat("Z", "Y").to_matrix(), 0.002))
    box_uv([join("Pedestal", post)], set())
    # Yoke that turns with the gun, and the tray that tilts with it.
    arm = 0.092
    yoke = [cylinder("t", (0, gy, deck + 0.9), (0, gy, deck + 0.93), 0.115, steel, 36),
            box("b", (0, gy, deck + 0.935), (arm * 2 + 0.03, 0.15, 0.03), steel)]
    for s in (-1, 1):
        yoke.append(box("a", (s * arm, gy, deck + 1.01), (0.02, 0.12, 0.17), steel))
        yoke.append(cylinder("n", (s * (arm + 0.005), gy, pin.z), (s * (arm + 0.03), gy, pin.z), 0.026, steel, 20))
    yoke = join("MGYoke", yoke)
    tray = [box("t", (0, gy, pin.z - 0.13), (0.15, 0.36, 0.014), steel)]
    for s in (-1, 1):
        tray.append(box("l", (s * 0.078, gy, pin.z - 0.06), (0.01, 0.1, 0.15), steel))
    tray = join("MGTray", tray)
    box_uv([yoke, tray], set())
    with bpy.data.libraries.load(os.path.join(TMP, "mg.blend")) as (src, dst):
        dst.objects = ["MGGun"]
    gun = dst.objects[0]
    gun.parent = None
    bpy.context.scene.collection.objects.link(gun)
    # The receiver sits over the post, not in front of it.
    gun.data.transform(Matrix.Translation((0, -0.31, 0)))
    gun.location = pin
    bpy.context.view_layer.update()
    mg = empty("MGYaw", (0, gy, deck + 0.95))
    mgp = empty("MGPitch", pin, mg)
    attach(gun, mgp)
    attach(yoke, mg)
    attach(tray, mgp)
    lo, hi = bounds(gun)
    tip = [v.co.z for v in gun.data.vertices if v.co.y + pin.y > hi.y - 0.1]
    empty("MGMuzzle", (0, hi.y + 0.03, pin.z + (min(tip) + max(tip)) / 2), mgp)
    empty("Wake", (0, -2.7, 0.2))
    export("gunboat", "gunboat", [o for o in bpy.context.scene.objects if not o.parent])
    report("gunboat", size, {"deck": round(deck, 3)})


# --- motorcycle -------------------------------------------------------------------------
def motorcycle():
    objs = load("motorcycle", 0.0, 0.0063)
    size = recentre(objs)
    front_wheel = ("front tire", "front rim", "front rotor", "fromt rotor", "front  abs sensor ring", "front abs ring",
                   "valve stem_")
    rear_wheel = ("rear tire", "rear wheel geometry", "rear rotor")
    fork = ("fork", "front fender", "front axle", "handlebar", "grips", "bar end", "bar clamps", "bars bolts",
            "headlight", "Headlight", "front brake", "clutch lever", "clutch pivot bolt", "brake lever",
            "lower triple", "upper triple", "headlights switch", "turn signal switch", "rear turn signal.001",
            "rear turn signal lens.001", "front caliper", "front pad", "front spacer", "bleed nipple_", "lower reciever",
            "abs sensor", "abs cable strap", "instrument", "ignition switch", "head nut", "projector backlights",
            "led strips", "buttons", "banjo bolt_", "banjo fitting_", "clutch cable adjuster", "reach adjuster",
            "adjustment_screw", "throttle cables boot", "throttle cables housing", "throttle cables bolts",
            "master cylinder bolts", "left controls", "right controls", "traction control switch", "horn button",
            "starter kill switch", "hazard lights", "ride mode")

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
