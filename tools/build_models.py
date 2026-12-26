# Blender 4.3: cuts each downloaded base model into named, pivoted parts and writes one
# glTF per vehicle (geometry and material names only; build_textures.py fills materials).
#   blender -b --factory-startup --python tools/build_models.py -- <downloads> <out_addon> <scratch> [ids]
# <downloads>/<id>/x/scene.gltf is each source (see CREDITS.md). Order matters: humvee
# saves the machine gun the gunboat carries.
import bpy, bmesh, sys, os, math, json
from mathutils import Vector, Matrix

ARGS = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT, TMP = ARGS[0], ARGS[1], ARGS[2]
IDS = ARGS[3:] or ["tank", "humvee", "jet", "gunboat", "motorcycle", "heli"]


def load(vid, yaw, scale):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    path = os.path.join(SRC, vid, "x", "scene.gltf")
    bpy.ops.import_scene.gltf(filepath=path if os.path.exists(path) else os.path.join(SRC, vid, "x", "model.glb"))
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

# --- jet: our own design, modelled here; no downloaded mesh or artwork ------------------
# A twin-engine, twin-tail strike fighter. +y is the nose, z = 0 the ground.
# Fuselage stations: y, half width, height above and below the centre line, centre, squareness.
HULL = [(9.03, 0.01, 0.01, 0.01, 2.34, 2.0), (8.6, 0.14, 0.13, 0.13, 2.35, 2.0), (7.6, 0.36, 0.33, 0.33, 2.37, 2.0),
        (6.4, 0.54, 0.48, 0.48, 2.37, 2.1), (5.2, 0.66, 0.56, 0.62, 2.35, 2.3), (3.8, 0.74, 0.62, 0.74, 2.32, 2.6),
        (2.2, 0.80, 0.66, 0.76, 2.30, 2.8), (0.8, 0.90, 0.80, 0.78, 2.30, 2.8), (-0.8, 1.05, 0.78, 0.72, 2.25, 3.0),
        (-3.0, 1.15, 0.62, 0.62, 2.20, 3.0), (-5.0, 1.10, 0.52, 0.52, 2.15, 3.2), (-6.6, 1.05, 0.44, 0.44, 2.08, 3.2),
        (-7.35, 0.95, 0.30, 0.34, 2.06, 2.6)]


def station(table, y):
    """A row of `table` (first column y, descending), interpolated smoothly at y."""
    for i in range(len(table) - 1):
        a, b = table[i], table[i + 1]
        if b[0] <= y <= a[0]:
            t = (a[0] - y) / (a[0] - b[0])
            before, after = table[max(i - 1, 0)], table[min(i + 2, len(table) - 1)]
            out = [y]
            for k in range(1, len(a)):
                m0, m1 = (b[k] - before[k]) / 2, (after[k] - a[k]) / 2
                v = ((2 * t**3 - 3 * t * t + 1) * a[k] + (t**3 - 2 * t * t + t) * m0
                     + (-2 * t**3 + 3 * t * t) * b[k] + (t**3 - t * t) * m1)
                out.append(min(max(v, min(a[k], b[k])), max(a[k], b[k])))
            return out
    return list(table[0] if y > table[0][0] else table[-1])


def superellipse(x, y, z, w, top, bot, n, sides):
    ring = []
    for i in range(sides):
        t = math.tau * i / sides
        c, s = math.cos(t), math.sin(t)
        ring.append((x + w * math.copysign(abs(c) ** (2 / n), c), y,
                     z + (top if s > 0 else bot) * math.copysign(abs(s) ** (2 / n), s)))
    return ring


def loft(name, rings, mat, caps=True, closed=True, keep=None):
    """A skin over equal-length rings of points. `keep(centre)` False drops a face."""
    bm = bmesh.new()
    rows = [[bm.verts.new(p) for p in ring] for ring in rings]
    for a, b in zip(rows, rows[1:]):
        for i in range(len(a) if closed else len(a) - 1):
            j = (i + 1) % len(a)
            bm.faces.new((a[i], a[j], b[j], b[i]))
    if caps:
        bm.faces.new(rows[0]), bm.faces.new(rows[-1])
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=0.0004)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    if keep:
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if not keep(f.calc_center_median())], context="FACES")
    return solid(name, bm, mat)


def steps(a, b, step):
    n = max(1, int(math.ceil(abs(b - a) / step)))
    return [a + (b - a) * i / n for i in range(n + 1)]


def foil(name, sections, mat, u0=0.0, u1=1.0, normal=(0, 0, 1)):
    """An aerofoil skin between chord fractions u0..u1. sections: (leading edge, trailing
    edge, thickness); u may be a function of the section's index."""
    normal = Vector(normal).normalized()
    rings = []
    for k, (le, te, thick) in enumerate(sections):
        le, te = Vector(le), Vector(te)
        a, b = (u(k) if callable(u) else u for u in (u0, u1))
        us = [a + (b - a) * (1 - math.cos(math.pi * i / 14)) / 2 for i in range(15)]

        def half(u):
            return thick * (1.4845 * math.sqrt(u) - 0.63 * u - 1.758 * u * u + 1.4215 * u**3 - 0.5075 * u**4) + 0.004
        rings.append([le.lerp(te, u) + normal * half(u) for u in us]
                     + [le.lerp(te, u) - normal * half(u) for u in reversed(us)])
    return loft(name, rings, mat)


def turned(name, centre, profile, mat, sides=32):
    """lathe() along the fuselage: (distance forward of centre, radius) points."""
    o = lathe(name, (0, 0, 0), profile, mat, "Z", sides)
    o.data.transform(Matrix.Translation(Vector(centre)) @ Matrix.Rotation(-math.pi / 2, 4, "X"))
    return o


def wing_le(x):
    return 0.6 - (x - 1.5) * 0.56


def wing_te(x):
    return -4.42 + 0.049 * (x - 1.48)


def jet_wings(skin):
    fixed, moving = [], {}

    def sect(s, x):
        te = wing_te(x)
        return ((s * x, wing_le(x), 2.3), (s * x, te, 2.3), 0.13 - (x - 1.2) * 0.018)
    for side, s in (("L", -1.0), ("R", 1.0)):
        fixed.append(foil("w", [sect(s, x) for x in (1.0, 1.5, 1.93)], skin))
        for name, x0, x1, chord in (("Flap", 1.95, 4.2, 0.85), ("Aileron", 4.3, 6.05, 0.65)):
            xs = steps(x0, x1, 0.5)

            def hinge(k, xs=xs, chord=chord):
                return 1 - chord / (wing_le(xs[k]) - wing_te(xs[k]))
            fixed.append(foil("w", [sect(s, x) for x in xs], skin, 0.0, lambda k, h=hinge: h(k) - 0.004))
            part = foil(name + side, [sect(s, x) for x in xs], skin, hinge, 1.0)
            mid = (x0 + x1) / 2
            pivot(part, (s * mid, wing_te(mid) + chord, 2.3))
            moving[name + side] = part
        fixed.append(foil("w", [sect(s, x) for x in (4.22, 4.28)], skin))
        fixed.append(foil("w", [sect(s, x) for x in (6.07, 6.35, 6.6)], skin))
    return fixed, moving


def jet_tails(skin):
    """Canted fins with their rudders, and the all-moving tailplanes."""
    fixed, moving = [], {}
    for side, s in (("L", -1.0), ("R", 1.0)):
        normal = (s * 0.933, 0.0, -0.36)

        def sect(z, s=s):
            x = s * (1.05 + 0.386 * (z - 2.55))
            te = -6.45 - 0.183 * (z - 2.55)
            le = -3.55 - (z - 2.55) * 0.99
            return ((x, le, z), (x, te, z), 0.085 - (z - 2.55) * 0.02)

        def hinge(k, zs):
            le, te, _ = sect(zs[k])
            return 1 - 0.42 / (le[1] - te[1])
        for zs, cut_out in ((steps(2.3, 2.83, 0.3), False), (steps(2.85, 4.35, 0.5), True), (steps(4.37, 4.95, 0.3), False)):
            if cut_out:
                fixed.append(foil("f", [sect(z) for z in zs], skin, 0.0, lambda k: hinge(k, zs) - 0.006, normal))
                rudder = foil("Rudder" + side, [sect(z) for z in zs], skin, lambda k: hinge(k, zs), 1.0, normal)
                pivot(rudder, (s * (1.05 + 0.386 * 1.05), -6.45 - 0.183 * 1.05 + 0.42, 3.6))
                moving["Rudder" + side] = rudder
            else:
                fixed.append(foil("f", [sect(z) for z in zs], skin, normal=normal))
        stab = foil("Stab" + side, [((s * x, -5.2 - (x - 1.06) * 1.06, 2.08), (s * x, -8.25 - (x - 1.06) * 0.3, 2.08),
                                     0.07 - (x - 1.06) * 0.018) for x in steps(1.07, 3.6, 0.6)], skin)
        a, b = bounds(stab)
        pivot(stab, (a + b) / 2)
        moving["Stab" + side] = stab
    return fixed, moving


def jet_body(skin, dark, glass):
    out = []
    ys = sorted(set([round(v, 3) for v in steps(9.03, -7.35, 0.2)] + [4.7, 2.3]), reverse=True)
    rings = []
    for y in ys:
        _, w, top, bot, z, n = station(HULL, y)
        rings.append(superellipse(0, y, z, w, top, bot, n, 64))

    def open_cockpit(c):
        _, w, top, bot, z, n = station(HULL, c.y)
        return not (2.3 < c.y < 4.7 and c.z > z and abs(c.x) < 0.47)
    out.append(loft("hull", rings, skin, keep=open_cockpit))
    # Intake trunks, running back into the engine bays: y, centre x, half width, top, bottom.
    duct = [(1.9, 1.14, 0.40, 2.46, 1.74), (0.6, 1.20, 0.50, 2.46, 1.70), (-1.7, 1.27, 0.60, 2.40, 1.70),
            (-3.6, 1.05, 0.55, 2.40, 1.72), (-5.4, 0.70, 0.45, 2.38, 1.76)]
    for s in (-1, 1):
        rings = []
        for y in steps(1.9, -5.4, 0.3):
            _, x, w, top, bot = station(duct, y)
            rings.append(superellipse(s * x, y, (top + bot) / 2, w, (top - bot) / 2, (top - bot) / 2, 5.0, 40))
        out.append(loft("duct", rings, skin, caps=False))
        _, x, w, top, bot = station(duct, 1.9)
        half = (top - bot) / 2
        mouth = [superellipse(s * x, y, bot + half, w * k, half * k, half * k, 5.0, 40)
                 for y, k in ((1.9, 1.0), (1.93, 0.93), (1.9, 0.86))]
        out.append(loft("lip", mouth, skin, caps=False))
        throat = [superellipse(s * x, y, bot + half, w * k, half * k, half * k, 5.0, 40)
                  for y, k in ((1.9, 0.86), (1.1, 0.7), (0.7, 0.45))]
        out.append(loft("throat", throat, dark, caps=False))
        out.append(turned("fan", (s * x, 0.72, bot + half), [(0, 0), (0, half * 0.5), (-0.03, half * 0.5), (-0.03, 0)], dark))
        # Splitter plate between the trunk and the body.
        out.append(box("splitter", (s * 0.77, 1.75, bot + half), (0.02, 0.6, half * 1.7), skin))
        # Leading-edge extension from beside the cockpit out to the wing.
        rows = [(5.3, 0.55), (4.2, 0.82), (3.0, 1.0), (1.8, 1.25), (0.95, 1.62), (0.3, 2.0)]
        out.append(foil("lex", [((s * x, y, 2.42), (s * 0.4, y - 1.2, 2.42), 0.05) for y, x in rows], skin))
    # Spine behind the canopy.
    spine = [(1.25, 0.34, 0.34), (0.2, 0.36, 0.30), (-1.5, 0.30, 0.24), (-3.4, 0.20, 0.14), (-4.8, 0.02, 0.02)]
    rings = []
    for y in steps(1.25, -4.8, 0.3):
        _, w, h = station(spine, y)
        _, _, top, _, z, _ = station(HULL, y)
        rings.append(superellipse(0, y, z + top - 0.1, w, h, 0.1, 2.2, 32))
    out.append(loft("spine", rings, skin))
    # Engine bay fairings, closing the body onto the nozzles.
    bay = [(-4.0, 0.2), (-5.2, 0.42), (-6.3, 0.49), (-7.22, 0.47)]
    for s in (-1, 1):
        rings = [superellipse(s * 0.49, y, 2.06, r, r, r, 2.3, 36) for y, r in (station(bay, v) for v in steps(-4.0, -7.22, 0.25))]
        out.append(loft("bay", rings, skin))
    return out


def canopy_arc(y, grow=0.0):
    """The glass at station y: from one sill over the pilot to the other."""
    glassline = [(5.75, 0.04, 0.02), (5.2, 0.30, 0.24), (4.5, 0.45, 0.55), (3.6, 0.50, 0.70), (2.6, 0.49, 0.64),
                 (1.7, 0.42, 0.46), (1.2, 0.36, 0.34)]
    _, w, rise = station(glassline, y)
    _, hw, top, _, z, n = station(HULL, y)
    sill = z + top * max(0.0, 1 - min(1.0, w / hw) ** n) ** (1 / n) - 0.015
    return [(-(w + grow) * math.copysign(abs(math.cos(t)) ** 0.8, math.cos(t)), y, sill + (rise + grow) * math.sin(t) ** 0.85)
            for t in (math.pi * i / 24 for i in range(25))]


def jet_canopy(skin, dark, glass):
    """(windscreen and frame that stay, the hood that lifts)."""
    def bow(y, wide):
        return loft("bow", [canopy_arc(y - wide, -0.008), canopy_arc(y - wide, 0.014), canopy_arc(y + wide, 0.014),
                            canopy_arc(y + wide, -0.008)], dark, caps=False, closed=False)

    def sills(y0, y1):
        out = []
        for i in (0, -1):
            rows = []
            for y in steps(y0, y1, 0.2):
                p = Vector(canopy_arc(y)[i])
                rows.append(superellipse(p.x, y, p.z, 0.022, 0.022, 0.022, 2.0, 10))
            out.append(loft("sill", rows, dark))
        return out
    fixed = [loft("screen", [canopy_arc(y) for y in steps(5.75, 4.55, 0.15)], glass, caps=False, closed=False),
             bow(4.55, 0.035)] + sills(5.7, 4.55)
    hood = [loft("hood", [canopy_arc(y) for y in steps(4.5, 1.2, 0.2)], glass, caps=False, closed=False),
            bow(4.46, 0.03), bow(2.35, 0.025), bow(1.23, 0.04)] + sills(4.5, 1.2)
    hood = join("Canopy", hood)
    box_uv([hood], set())
    pivot(hood, (0, 1.2, canopy_arc(1.2)[0][2]))
    return fixed, hood


def jet_cockpit(dark, grey):
    """Tub, ejection seat, panel with three displays, head-up display, stick, throttle and consoles."""
    fabric = material("seat_fabric", (0.045, 0.06, 0.035, 1), 0.0, 0.9)
    screen = material("cockpit_screen", (0.01, 0.07, 0.04, 1), 0.0, 0.2)
    hud = material("Glowing_hud", (0.3, 0.9, 0.4, 0.1), 0.0, 0.05)
    handle = material("handle_yellow", (0.75, 0.55, 0.03, 1), 0.0, 0.5)
    lamp = material("lamp_red", (0.5, 0.02, 0.01, 1), 0.0, 0.4)
    out = [box("floor", (0, 3.45, 1.9), (0.92, 2.5, 0.05), dark), box("aft", (0, 2.27, 2.45), (0.94, 0.05, 1.1), dark),
           box("fore", (0, 4.72, 2.45), (0.94, 0.05, 1.1), dark)]
    for s in (-1, 1):
        out.append(box("wall", (s * 0.47, 3.5, 2.42), (0.03, 2.45, 1.05), grey))
        out.append(box("console", (s * 0.35, 3.5, 2.42), (0.2, 1.5, 0.1), grey, bevel=0.02))
        for i in range(7):
            for j in range(3):
                at = (s * (0.29 + j * 0.06), 2.95 + i * 0.17, 2.48)
                out.append(cylinder("knob", at, (at[0], at[1], 2.505 + 0.012 * ((i + j) % 3)), 0.012, dark, 8))
        out.append(box("rail", (s * 0.17, 2.87, 2.75), (0.05, 0.09, 1.0), grey, Matrix.Rotation(0.2, 3, "X")))
        out.append(box("strap", (s * 0.08, 3.26, 2.72), (0.055, 0.02, 0.5), grey, Matrix.Rotation(0.2, 3, "X")))
        out.append(box("thigh", (s * 0.11, 3.75, 2.31), (0.17, 0.42, 0.05), fabric, bevel=0.02))
    lean = Matrix.Rotation(0.2, 3, "X")
    out += [box("pan", (0, 3.47, 2.2), (0.46, 0.55, 0.16), grey, bevel=0.03),
            box("cushion", (0, 3.5, 2.3), (0.38, 0.45, 0.07), fabric, bevel=0.03),
            box("back", (0, 3.14, 2.7), (0.4, 0.12, 0.78), fabric, lean, 0.05),
            box("head", (0, 3.0, 3.19), (0.26, 0.14, 0.24), grey, lean, 0.04),
            box("pad", (0, 3.08, 3.16), (0.18, 0.06, 0.15), fabric, lean, 0.02),
            box("loop", (0, 3.77, 2.33), (0.14, 0.025, 0.025), handle),
            box("panel", (0, 4.45, 2.55), (0.9, 0.1, 0.55), dark, Matrix.Rotation(-0.15, 3, "X"), 0.02),
            box("shield", (0, 4.5, 2.88), (0.8, 0.42, 0.06), dark, Matrix.Rotation(-0.12, 3, "X"), 0.025),
            box("upfront", (0, 4.27, 2.74), (0.26, 0.08, 0.14), grey),
            cylinder("stick", (0, 4.04, 1.93), (0, 3.98, 2.46), 0.025, grey, 12),
            box("grip", (0, 3.975, 2.52), (0.055, 0.075, 0.14), dark, bevel=0.02),
            box("throttle", (-0.33, 3.9, 2.55), (0.09, 0.11, 0.13), dark, bevel=0.025),
            cylinder("master", (0.32, 4.36, 2.76), (0.32, 4.4, 2.76), 0.025, lamp, 12)]
    for x, z, w, h in ((-0.27, 2.62, 0.22, 0.2), (0.27, 2.62, 0.22, 0.2), (0.0, 2.45, 0.24, 0.24)):
        at = Vector((x, 4.385 - (z - 2.55) * 0.15, z))
        out.append(box("bezel", at, (w + 0.04, 0.03, h + 0.04), grey, Matrix.Rotation(-0.15, 3, "X")))
        out.append(box("display", at + Vector((0, -0.017, 0)), (w, 0.006, h), screen, Matrix.Rotation(-0.15, 3, "X"), 0.0))
        for i in range(5):
            for edge in (-1, 1):
                out.append(box("key", at + Vector((-w / 2 + (i + 0.5) * w / 5, -0.02, edge * (h / 2 + 0.012))),
                               (0.022, 0.012, 0.012), dark))
    for s in (-1, 1):
        out.append(box("post", (s * 0.1, 4.45, 3.02), (0.018, 0.045, 0.26), grey))
    out.append(box("combiner", (0, 4.45, 3.14), (0.19, 0.006, 0.17), hud, Matrix.Rotation(-0.35, 3, "X"), 0.0))
    return out


def jet_nozzles(steel, dark):
    moving = {}
    for side, s in (("L", -1.0), ("R", 1.0)):
        c = (s * 0.49, 0.0, 2.06)
        items = [turned("n", c, [(-7.15, 0.30), (-7.15, 0.455), (-7.45, 0.47), (-7.5, 0.44), (-7.55, 0.455), (-7.6, 0.43),
                                 (-7.6, 0.30)], steel, 36),
                 turned("i", c, [(-7.2, 0), (-7.2, 0.29), (-7.6, 0.34), (-8.1, 0.355), (-8.1, 0.33), (-7.62, 0.29),
                                 (-7.3, 0.22), (-7.3, 0)], dark, 36)]
        for i in range(18):
            t = math.tau * i / 18
            out = Vector((math.cos(t), 0, math.sin(t)))
            across = out.cross(Vector((0, 1, 0)))
            rows = []
            for y, radius, half in ((-7.55, 0.445, 0.073), (-7.9, 0.42, 0.068), (-8.2, 0.38, 0.058)):
                m = Vector(c) + Vector((0, y, 0)) + out * radius
                rows.append([m - across * half, m + out * 0.022, m + across * half, m - out * 0.012])
            items.append(loft("petal", rows, steel))
        o = join("Nozzle" + side, items)
        box_uv([o], set())
        a, b = bounds(o)
        pivot(o, (a + b) / 2)
        moving["Nozzle" + side] = o
    return moving


def missile(x, y, z, mat, dark, length=3.0, radius=0.09):
    front = y + length / 2
    items = [turned("m", (x, 0, z), [(y - length / 2, 0), (y - length / 2, radius), (front - 0.35, radius),
                                     (front - 0.2, radius * 0.85), (front - 0.08, radius * 0.55), (front, 0)], mat, 20),
             turned("band", (x, 0, z), [(front - 0.55, radius), (front - 0.55, radius * 1.04), (front - 0.48, radius * 1.04),
                                        (front - 0.48, radius)], dark, 20)]
    for i in range(4):
        out = Vector((math.cos(math.tau * (i + 0.5) / 4), 0, math.sin(math.tau * (i + 0.5) / 4)))
        for at, chord, span in ((y - length / 2 + 0.28, 0.42, 0.2), (front - 0.85, 0.22, 0.1)):
            root = Vector((x, at, z)) + out * radius * 0.8
            tip = root + out * span
            items.append(foil("fin", [(root + Vector((0, chord / 2, 0)), root - Vector((0, chord / 2, 0)), 0.008),
                                      (tip, tip - Vector((0, chord / 2, 0)), 0.002)], mat,
                              normal=out.cross(Vector((0, 1, 0)))))
    return items


def jet_stores(skin, white, dark, steel):
    out = []
    for s in (-1, 1):
        out.append(box("tiprail", (s * 6.64, -3.2, 2.3), (0.08, 2.3, 0.1), skin, bevel=0.02))
        out += missile(s * 6.77, -3.0, 2.3, white, dark, 2.9, 0.07)
        for x, y in ((3.6, -1.6), (5.1, -2.3)):
            out.append(foil("pylon", [((s * x, y + 0.8, z), (s * x, y - 0.9, z), 0.05) for z in (1.98, 2.27)], skin,
                            normal=(1, 0, 0)))
            out.append(box("rack", (s * x, y, 1.95), (0.11, 1.5, 0.08), skin, bevel=0.02))
            out += missile(s * x, y, 1.8, white, dark)
    # Centreline tank, on its pylon.
    out.append(box("strut", (0, -1.2, 1.5), (0.09, 1.4, 0.22), skin, bevel=0.02))
    out.append(turned("tank", (0, 0, 1.17), [(-3.5, 0), (-3.3, 0.1), (-2.6, 0.27), (-1.6, 0.32), (0.2, 0.32), (1.0, 0.24),
                                             (1.5, 0.1), (1.7, 0)], skin, 28))
    # Probes, blade aerials, gun port, arrester hook and lights.
    out.append(cylinder("pitot", (0, 9.0, 2.34), (0, 9.55, 2.34), 0.018, steel, 8))
    for s in (-1, 1):
        out.append(cylinder("aoa", (s * 0.5, 6.3, 2.3), (s * 0.66, 6.25, 2.3), 0.012, steel, 8))
        out.append(box("strip", (s * 0.93, -0.2, 2.62), (0.02, 1.1, 0.07), dark, bevel=0.006))
    for y, z, h in ((6.1, 1.82, -0.2), (-0.1, 3.36, 0.24), (-2.6, 3.1, 0.2)):
        out.append(foil("blade", [((0, y, z), (0, y - 0.3, z), 0.016), ((0, y - 0.17, z + h), (0, y - 0.3, z + h), 0.006)],
                        dark, normal=(1, 0, 0)))
    out.append(box("gunport", (0, 7.05, 2.79), (0.1, 0.42, 0.03), dark, Matrix.Rotation(-0.1, 3, "X"), 0.012))
    out.append(cylinder("hook", (0, -5.6, 1.66), (0, -7.2, 1.55), 0.045, steel, 12))
    out.append(box("claw", (0, -7.24, 1.52), (0.14, 0.14, 0.07), dark, bevel=0.015))
    for x, colour, name in ((-6.6, (0.6, 0.02, 0.02, 1), "lamp_red"), (6.6, (0.02, 0.45, 0.08, 1), "lamp_green")):
        out.append(box("nav", (x, -2.35, 2.3), (0.07, 0.2, 0.06), material(name, colour, 0.0, 0.2), bevel=0.02))
    return out


def jet():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    skin = material("airframe", (1, 1, 1, 1), 0.0, 0.6)
    white = material("ordnance_white", (0.5, 0.51, 0.5, 1), 0.1, 0.5)
    dark = material("cockpit_black", (0.018, 0.019, 0.02, 1), 0.0, 0.7)
    grey = material("cockpit_grey", (0.12, 0.13, 0.135, 1), 0.1, 0.6)
    steel = material("nozzle_steel", (0.2, 0.19, 0.18, 1), 0.85, 0.42)
    glass = material("canopy_glass", (0.12, 0.16, 0.2, 0.35), 0.6, 0.05)
    body = jet_body(skin, dark, glass)
    wings, moving = jet_wings(skin)
    tails, more = jet_tails(skin)
    moving.update(more)
    screen, canopy = jet_canopy(skin, dark, glass)
    detail = jet_cockpit(dark, grey) + jet_stores(skin, white, dark, steel)
    nozzles = jet_nozzles(steel, dark)
    lift = 1.05
    frame = join("Airframe", body + wings + tails + screen + detail)
    box_uv([frame] + list(moving.values()) + list(nozzles.values()), set())
    bpy.context.view_layer.update()
    airframe_uv([frame] + list(moving.values()))
    for side in "LR":  # rests deployed, as the gear rests down; gear_up retracts it
        s = -1.0 if side == "L" else 1.0
        moving["Flap" + side].data.transform(Matrix.Rotation(FLAP_DEPLOY, 4, Vector((1.0, 0.049 * s, 0.0)).normalized()))
    jet_gear(frame, lift)
    for side, n in (("L", nozzles["NozzleL"]), ("R", nozzles["NozzleR"])):
        a, b = bounds(n)
        empty("Exhaust" + side, ((a.x + b.x) / 2, a.y, (a.z + b.z) / 2))
    empty("CannonMuzzle", (0, 7.3, 2.82))
    empty("MissileMuzzleL", (-3.6, 0.0, 1.8))
    empty("MissileMuzzleR", (3.6, 0.0, 1.8))
    export("jet", "jet", [o for o in bpy.context.scene.objects if not o.parent])
    lo, hi = bounds(canopy)
    report("jet", Vector((13.7, 18.6, 4.95)), {"canopy": [[round(v, 2) for v in lo], [round(v, 2) for v in hi]], "lift": lift})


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
    propeller(parts["Outboard"])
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


def propeller(outboard, radius=0.17, blades=3):
    """The source outboard stops at a bare shaft hub, so the propeller is modelled here. It turns
    about the shaft (Blender Y) behind the hub."""
    pts = [outboard.matrix_world @ v.co for v in outboard.data.vertices]
    zlo, zhi = min(p.z for p in pts), max(p.z for p in pts)
    low = [p for p in pts if p.z < zlo + 0.35 * (zhi - zlo)]
    rear = min(p.y for p in low)
    ring = [p for p in low if p.y < rear + 0.02]
    cx = (min(p.x for p in ring) + max(p.x for p in ring)) / 2
    cz = (min(p.z for p in ring) + max(p.z for p in ring)) / 2
    hub = (max(p.x for p in ring) - min(p.x for p in ring)) / 2 * 0.78
    centre = Vector((cx, rear - 0.055, cz))
    alloy = material("prop_alloy", (0.16, 0.165, 0.17, 1), 0.8, 0.35)
    steps_r, steps_c = 10, 8
    bits = [cylinder("h", centre + Vector((0, -0.045, 0)), centre + Vector((0, 0.058, 0)), hub, alloy, 28),
            cylinder("t", centre + Vector((0, -0.068, 0)), centre + Vector((0, -0.045, 0)), hub * 0.55, alloy, 20)]
    for b in range(blades):
        bm = bmesh.new()
        faces = []
        for side in (-0.003, 0.003):
            grid = []
            for i in range(steps_r + 1):
                f = i / steps_r
                r = hub * 0.85 + (radius - hub * 0.85) * f
                # Broad in the middle, rounded off at the tip, twisted flatter towards it.
                chord = 0.115 * (0.55 + 0.9 * f - 0.85 * f ** 3) * (1.0 if f < 1.0 else 0.7)
                twist = math.radians(52 - 26 * f)
                row = []
                for j in range(steps_c + 1):
                    c = (j / steps_c - 0.5) * chord
                    t = math.tau * b / blades + c * math.cos(twist) / r + 0.25 * f * f
                    thick = side * (1.0 - 0.8 * (2 * j / steps_c - 1) ** 2) * (1.0 - 0.6 * f)
                    row.append(bm.verts.new((centre.x + r * math.cos(t), centre.y + c * math.sin(twist) + thick,
                                             centre.z + r * math.sin(t))))
                grid.append(row)
            faces.append(grid)
        front, back = faces
        for grid in (front, back):
            for i in range(steps_r):
                for j in range(steps_c):
                    bm.faces.new((grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]))
        rim = lambda g: [g[0][j] for j in range(steps_c)] + [g[i][steps_c] for i in range(steps_r)] + \
            [g[steps_r][j] for j in range(steps_c, 0, -1)] + [g[i][0] for i in range(steps_r, 0, -1)]
        a, c = rim(front), rim(back)
        for k in range(len(a)):
            bm.faces.new((a[k], a[(k + 1) % len(a)], c[(k + 1) % len(c)], c[k]))
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        bits.append(solid("b", bm, alloy))
    prop = join("Prop", bits)
    box_uv([prop], set())
    pivot(prop, centre)
    attach(prop, outboard)
    print("PROP centre", tuple(round(v, 3) for v in centre), "hub", round(hub, 3))
    return prop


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


# --- helicopter -------------------------------------------------------------------------
HELI_SCALE = 1.1
# Source x (nose towards -x) that lands on the origin: just behind the rotor mast.
HELI_AFT = -4.3


def heli_at(x, y, z):
    """A point of the source model (x aft, y right, z up) in the built one (x right, y forward)."""
    return Vector((HELI_SCALE * y, -HELI_SCALE * (x - HELI_AFT), HELI_SCALE * (z + 2.0)))


def heli_doorways(parts):
    """Cuts a doorway in each side of the cabin and slides what was there back, as open doors."""
    front, rear = heli_at(-5.6, 0, 0).y, heli_at(-3.8, 0, 0).y
    low, high = heli_at(0, 0, -1.45).z, heli_at(0, 0, 0.05).z
    planes = [((0, front, 0), (0, 1, 0)), ((0, rear, 0), (0, 1, 0)), ((0, 0, low), (0, 0, 1)), ((0, 0, high), (0, 0, 1))]
    for side, s in (("L", -1.0), ("R", 1.0)):
        doors = []
        for key in ("Body", "Glass"):
            def near(c, s=s):
                return c.x * s > 0.95 and rear - 0.3 < c.y < front + 0.3 and low - 0.3 < c.z < high + 0.3
            doors.append(cut(parts[key], "Door%s%s" % (side, key), planes,
                             lambda c, s=s: c.x * s > 0.95 and rear < c.y < front and low < c.z < high, near))
        door = join("Door" + side, [d for d in doors if d.data.polygons])
        door.data.transform(Matrix.Translation((0.08 * s, -(front - rear) * 0.92, 0)))
        parts["Door" + side] = door


def heli_gun(mount, pivot_at, gun_height):
    """A six barrel door gun on a post. The yaw node rests with the barrels forward."""
    steel = material("gun_steel", (0.09, 0.092, 0.095, 1), 0.85, 0.4)
    dark = material("gun_black", (0.022, 0.023, 0.025, 1), 0.5, 0.55)
    olive = material("olive_paint", (0.07, 0.085, 0.045, 1), 0.15, 0.62)
    x, y, floor = pivot_at.x, pivot_at.y, pivot_at.z
    post = [cylinder("PostTube", (x, y, floor), (x, y, gun_height - 0.12), 0.035, steel),
            cylinder("PostFoot", (x, y, floor), (x, y, floor + 0.03), 0.12, steel)]
    join("GunPost", post)
    yaw = empty("GunYaw", (x, y, gun_height - 0.09))
    pitch = empty("GunPitch", (x, y, gun_height), yaw)
    cradle = join("GunCradle", [box("CradleBase", (x, y, gun_height - 0.1), (0.12, 0.16, 0.05), steel),
                                box("CradleL", (x - 0.085, y, gun_height - 0.04), (0.02, 0.1, 0.14), steel),
                                box("CradleR", (x + 0.085, y, gun_height - 0.04), (0.02, 0.1, 0.14), steel)])
    attach(cradle, yaw)
    body = [box("Receiver", (x, y + 0.04, gun_height), (0.14, 0.34, 0.15), dark, bevel=0.015),
            cylinder("Motor", (x + 0.1, y - 0.02, gun_height + 0.02), (x + 0.1, y + 0.16, gun_height + 0.02), 0.045, dark),
            cylinder("Hub", (x, y + 0.2, gun_height), (x, y + 0.27, gun_height), 0.07, steel)]
    for i in range(6):
        t = math.tau * i / 6
        dx, dz = 0.042 * math.cos(t), 0.042 * math.sin(t)
        body.append(cylinder("Barrel%d" % i, (x + dx, y + 0.27, gun_height + dz), (x + dx, y + 0.82, gun_height + dz),
                             0.013, steel, 10))
    for at in (0.48, 0.79):
        body.append(cylinder("Clamp%d" % int(at * 100), (x, y + at, gun_height), (x, y + at + 0.035, gun_height), 0.062, dark))
    for side in (-1, 1):  # spade grips
        body.append(cylinder("Grip%d" % side, (x + side * 0.09, y - 0.2, gun_height - 0.09),
                             (x + side * 0.09, y - 0.2, gun_height + 0.07), 0.018, dark, 10))
        body.append(beam("Arm%d" % side, (x + side * 0.05, y - 0.12, gun_height),
                         (x + side * 0.09, y - 0.2, gun_height - 0.01), 0.025, 0.025, steel))
    body.append(box("AmmoCan", (x - 0.17, y + 0.02, gun_height - 0.13), (0.14, 0.24, 0.18), olive, bevel=0.012))
    body.append(beam("Feed", (x - 0.17, y + 0.02, gun_height - 0.05), (x - 0.06, y + 0.02, gun_height + 0.04), 0.05, 0.1, steel))
    gun = join("MGGun", body)
    pivot(gun, (x, y, gun_height))
    attach(gun, pitch)
    empty("GunMuzzle", (x, y + 0.85, gun_height), pitch)
    mount.extend([yaw, pitch])


def heli():
    objs = load("heli", -90.0, HELI_SCALE)
    shift = Matrix.Translation(heli_at(0, 0, 0))
    for o in objs:
        o.data.transform(shift)
    size = bounds(objs[0])
    lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
    for o in objs:
        a, b = bounds(o)
        for k in range(3):
            lo[k], hi[k] = min(lo[k], a[k]), max(hi[k], b[k])
    size = hi - lo
    skid_top = heli_at(0, 0, -1.55).z

    def rule(o, c, lo, hi):
        if o.name.startswith("Object_13"):
            return "Rotor"
        if o.name.startswith("Object_20"):
            return "TailRotor"
        if o.name.startswith(("Object_29", "Object_30")):
            return "Glass"
        d = hi - lo
        if hi.z < skid_top and d.x < 0.6 and d.y > 1.0:
            return "Skid" + ("L" if c.x < 0 else "R")
        return "Body"
    parts = split(objs, rule, by_island=True)
    # Nothing of the source's paint is used: it carries a coast guard's colours and markings.
    paint = material("olive_paint", (0.07, 0.085, 0.045, 1), 0.15, 0.62)
    cabin = material("cabin_paint", (0.085, 0.092, 0.08, 1), 0.1, 0.75)
    black = material("cockpit_black", (0.018, 0.019, 0.02, 1), 0.0, 0.7)
    blade = material("rotor_paint", (0.02, 0.022, 0.022, 1), 0.3, 0.55)
    glass = material("glass", (0.18, 0.24, 0.24, 0.22), 0.0, 0.08)
    names = {m.name: black for m in bpy.data.materials if m.name.startswith("DefaultWhite_")}
    for key in list(names):
        if "texture" in key:
            names[key] = paint
        elif "interior" in key or "weight" in key or "vents" in key:
            names[key] = cabin
        elif "rotor" in key:
            names[key] = blade
    names.update({"DefaultWhite": paint, "transparent": glass, "transparent_tranp.png": glass,
                  "beacon": material("beacon_red", (0.45, 0.02, 0.01, 1), 0.0, 0.3)})
    rename(parts.values(), names)
    decimate({k: v for k, v in parts.items() if k != "Glass"}, 0.65, floor=2000)
    heli_doorways(parts)
    # A cushion where the door gunner sits, ahead of the source's own bench.
    seat = material("seat_cloth", (0.045, 0.055, 0.035, 1), 0.0, 0.9)
    floor = heli_at(0, 0, -1.25).z
    gunner = Vector((-0.72, heli_at(-4.5, 0, 0).y, floor + 0.47))
    join("GunnerSeat", [box("Cushion", (gunner.x, gunner.y, gunner.z - 0.06), (0.46, 0.46, 0.1), seat, bevel=0.03),
                        box("Stand", (gunner.x + 0.05, gunner.y, (floor + gunner.z - 0.1) / 2),
                            (0.3, 0.36, gunner.z - 0.1 - floor), black)])
    box_uv(list(parts.values()) + [o for o in bpy.context.scene.objects if o.type == "MESH" and o.name not in parts], set())
    hub = {}
    for name in ("Rotor", "TailRotor"):
        a, b = bounds(parts[name])
        hub[name] = (a + b) / 2
    # A two blade rotor's box is centred on its mast.
    pivot(parts["Rotor"], hub["Rotor"])
    pivot(parts["TailRotor"], hub["TailRotor"])
    for name in ("SkidL", "SkidR"):
        a, b = bounds(parts[name])
        pivot(parts[name], ((a.x + b.x) / 2, (a.y + b.y) / 2, (a.z + b.z) / 2))
    post = Vector((-1.36, gunner.y, floor))
    mount = []
    heli_gun(mount, post, floor + 0.83)
    export("heli", "heli", [o for o in bpy.context.scene.objects if not o.parent])
    report("heli", size, {"gunner_hips": [round(gunner.x, 3), round(gunner.z, 3), round(-gunner.y, 3)],
                          "floor": round(floor, 3)})


os.makedirs(TMP, exist_ok=True)
for vid in IDS:
    {"tank": tank, "humvee": humvee, "jet": jet, "gunboat": gunboat, "motorcycle": motorcycle, "heli": heli}[vid]()
