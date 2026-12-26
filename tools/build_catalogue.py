#!/usr/bin/env python3
"""Writes the five scenes, the catalogue and the credit files.

    python3 tools/build_catalogue.py

Positions below are "ground" coordinates (y = 0 is the ground, -Z forward). A scene's
root sits at the centre of its hull box, `LIFT` above the ground, which is what the
rigid chassis expect. Edit here and rerun; the .tscn files are output.
Sound files are listed in the catalogue only when they exist.
"""
import json, math, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDON = os.path.join(ROOT, "addons/fc_vehicles")
RES = "res://addons/fc_vehicles"
CHASSIS = "res://addons/gs_vehicle/runtime/gs_vehicle_%s.gd"


def r(v):
    return [round(c, 3) for c in v]


class Scene:
    def __init__(self, vid, title, lift, body="RigidBody3D", mass=1000, slide=0.0):
        """`slide` moves the model and every ground position along z, to put its wheels under the chassis rays."""
        self.vid, self.lift, self.slide = vid, lift, slide
        self.ext = ['[ext_resource type="PackedScene" path="%s/%s/model/%s.gltf" id="model"]' % (RES, vid, vid)]
        self.subs = []
        extra = "\nmass = %d.0" % mass
        self.nodes = ['[node name="%s" type="%s"]%s' % (title, body, extra)]

    def local(self, p):
        return r((p[0], p[1] - self.lift, p[2] + self.slide))

    def at(self, p):
        return "transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, %g, %g, %g)" % tuple(r(p))

    def box(self, name, size, centre, disabled=False):
        sid = "box%d" % len(self.subs)
        self.subs.append('[sub_resource type="BoxShape3D" id="%s"]\nsize = Vector3(%g, %g, %g)' % ((sid,) + tuple(size)))
        self.nodes.append('[node name="%s" type="CollisionShape3D" parent="."]\n%s\nshape = SubResource("%s")%s'
                          % (name, self.at(self.local(centre)), sid, "\ndisabled = true" if disabled else ""))

    def model(self):
        self.nodes.append('[node name="Model" parent="." instance=ExtResource("model")]\n' + self.at(self.local((0, 0, 0))))

    def marker(self, parent, name, pos):
        """pos is already relative to `parent`."""
        self.nodes.append('[node name="%s" type="Marker3D" parent="%s"]\n%s' % (name, parent, self.at(pos)))

    def group(self, name):
        self.nodes.append('[node name="%s" type="Node3D" parent="."]' % name)

    def wheel(self, key, hub, radius, steer, drive):
        name = "Wheel" + key.upper()
        self.ext.append('[ext_resource type="PackedScene" path="%s/%s/model/wheel_%s.gltf" id="wheel_%s"]' % (RES, self.vid, key, key))
        flags = ("\nuse_as_steering = true" if steer else "") + ("\nuse_as_traction = true" if drive else "")
        self.nodes.append('[node name="%s" type="VehicleWheel3D" parent="."]\n%s\nwheel_radius = %g\nwheel_rest_length = 0.15%s'
                          % (name, self.at(self.local((hub[0], hub[1] + 0.1, hub[2]))), radius, flags))
        self.nodes.append('[node name="Visual" parent="%s" instance=ExtResource("wheel_%s")]' % (name, key))

    def animations(self, clips):
        """An AnimationPlayer "Anim" for the runtime to play. clips: name -> tracks of
        (node path and property, times, values); a visibility track steps."""
        names = []
        for name, tracks in clips.items():
            rows = ['[sub_resource type="Animation" id="%s"]\nresource_name = "%s"\nlength = %g'
                    % (name, name, max(t[1][-1] for t in tracks))]
            for i, (path, times, values) in enumerate(tracks):
                step = isinstance(values[0], bool)
                keys = '"times": PackedFloat32Array(%s),\n"transitions": PackedFloat32Array(%s),\n"update": %d,\n"values": [%s]' % (
                    ", ".join("%g" % t for t in times), ", ".join("1" for t in times), int(step),
                    ", ".join(str(v).lower() if step else "%g" % v for v in values))
                rows.append("\n".join(["tracks/%d/%s" % (i, row) for row in (
                    'type = "value"', "imported = false", "enabled = true", 'path = NodePath("%s")' % path,
                    "interp = %d" % (1 if step else 2), "loop_wrap = false", "keys = {\n%s\n}" % keys)]))
            self.subs.append("\n".join(rows))
            names.append('&"%s": SubResource("%s")' % (name, name))
        self.subs.append('[sub_resource type="AnimationLibrary" id="clips"]\n_data = {\n%s\n}' % ",\n".join(names))
        self.nodes.append('[node name="Anim" type="AnimationPlayer" parent="."]\nlibraries = {\n&"": SubResource("clips")\n}')

    def save(self):
        head = "[gd_scene load_steps=%d format=3]" % (len(self.ext) + len(self.subs) + 1)
        with open(os.path.join(ADDON, self.vid, self.vid + ".tscn"), "w") as f:
            f.write("\n\n".join([head, "\n".join(self.ext)] + self.subs + self.nodes) + "\n")


X, Y, Z = [1, 0, 0], [0, 1, 0], [0, 0, 1]
# The track meshes carry 1.19 of V a metre, falling towards +Z: a rising offset runs the lower run backwards.
TRACK_UV, TRACK_AXIS = 1.19, Y


def turn(source, gain, axis):
    return ["turn", source, round(gain, 4), axis]


def move(source, gain, axis):
    return ["move", source, gain, axis]


def part(path, *ops):
    return {"path": path, "ops": list(ops)}


def tank_anim():
    parts, rays = [], []
    for side, track in (("L", "dist_l"), ("R", "dist_r")):
        for i in range(6):
            sus = "sus%d" % len(rays)
            rays.append({"path": "Model/Wheel%s%d" % (side, i), "radius": 0.4, "travel": 0.08})
            parts.append(part("Model/Wheel%s%d" % (side, i), move(sus, 1, Y), turn(track, -1 / 0.4, X)))
        for wheel in ("Sprocket", "Idler"):
            parts.append(part("Model/%s%s" % (wheel, side), turn(track, -1 / 0.42, X)))
    parts.append(part("Model/Turret/Gun/GunBarrel", move("recoil0", 0.8, Z)))
    parts.append(part("Model/Turret/MGYaw/MGPitch/MGGun", move("recoil1", 0.16, Z)))
    tracks = [{"path": "Model/Track%s" % side, "source": "dist_%s" % side.lower(), "gain": TRACK_UV, "axis": TRACK_AXIS}
              for side in "LR"]
    return {"half_track": 1.3, "wheelbase": 4.5, "parts": parts, "rays": rays, "tracks": tracks,
            "guns": ["cannon", "mg"]}


def humvee_anim():
    parts, rays = [], []
    for i, key in enumerate(("FL", "FR", "RL", "RR")):
        rays.append({"path": "Wheel" + key, "radius": 0.461, "travel": 0.12})
        ops = [move("sus%d" % i, 1, Y)]
        if key[0] == "F":
            ops.append(turn("free_steer", 1, Y))
        ops.append(turn("free_" + key[1].lower(), -1 / 0.461, X))
        parts.append(part("Wheel%s/Visual" % key, *ops))
    parts.append(part("Model/MGYaw/MGPitch/MGGun", move("recoil0", 0.16, Z)))
    return {"half_track": 0.91, "wheelbase": 3.35, "max_steer_deg": 32, "parts": parts, "rays": rays, "guns": ["mg"],
            "clips": {"player": "Anim", "doors": {seat: "door_" + door.lower() for seat, door in HUMVEE_DOORS}}}


# The door each seat climbs in by. The roof gunner uses the hatch.
HUMVEE_DOORS = (("driver", "FL"), ("front_passenger", "FR"), ("rear_left", "RL"), ("rear_right", "RR"))


def humvee_clips():
    """Each door swings out from its front hinge, waits for its man and shuts."""
    return {"door_" + door.lower(): [("Model/Door%s:rotation:y" % door, [0, 0.25, 0.85, 1.2],
                                      [0, -1.1, -1.1, 0] if door[1] == "L" else [0, 1.1, 1.1, 0])]
            for _, door in HUMVEE_DOORS}


def jet_anim():
    # Ailerons and rudders turn about their own hinge lines, swept and canted.
    surfaces = [part("Model/Aileron%s" % side, turn("roll", gain, axis))
                for side, gain, axis in (("L", -0.35, [0.998802, 0, 0.048943]), ("R", 0.35, [0.998802, 0, -0.048943]))]
    surfaces += [part("Model/Rudder%s" % side, turn("yaw", -0.35, axis))
                 for side, axis in (("L", [-0.355, 0.92, 0.168]), ("R", [0.355, 0.92, 0.168]))]
    return {"wheelbase": 6.3, "gear_height": 8.0, "gear_speed": 30.0,
            "parts": [part("Model/Stab%s" % side, turn("pitch", -0.3, X), turn("roll", roll, X))
                      for side, roll in (("L", -0.2), ("R", 0.2))] + surfaces,
            "flames": [{"path": "Model/Exhaust%s" % side, "radius": 0.38, "length": 3.5} for side in "LR"],
            "clips": {"player": "Anim", "gear": ["gear_down", "gear_up"], "canopy": ["canopy_open", "canopy_close"]}}


def heli_anim():
    parts = [part("Model/Rotor", turn("rotor", 1.0, Y)), part("Model/TailRotor", turn("rotor", 4.0, X)),
             part("Model/GunYaw/GunPitch/MGGun", move("recoil0", 0.05, Z))]
    rays = []
    for i, side in enumerate("LR"):
        rays.append({"path": "Model/Skid" + side, "radius": 0.172, "travel": 0.1})
        parts.append(part("Model/Skid" + side, move("sus%d" % i, 1, Y)))
    return {"half_track": 1.38, "wheelbase": 3.0, "parts": parts, "rays": rays, "guns": ["mg"]}


def gunboat_anim():
    return {"wheelbase": 4.0, "guns": ["mg"], "wake": {"path": "Model/Wake", "width": 2.2, "height": 0.12}, "parts": [
        part("Model/Outboard", turn("steer", -1.2, Y)), part("Model/Helm", turn("steer", 4.0, Z)),
        part("Model/Outboard/Prop", turn("dist_l", 4.0, Z)),
        part("Model/MGYaw/MGPitch/MGGun", move("recoil0", 0.16, Z))]}


def motorcycle_anim():
    # The fork turns about its own raked axis, from the front hub up to the steering head.
    rake = [0, 0.884, 0.468]
    return {"half_track": 0.0, "wheelbase": 1.45, "max_steer_deg": 28, "parts": [
        part("Model/Lean/Fork", turn("steer", 1.0, rake)),
        part("Model/Lean/Fork/WheelFront", turn("dist_l", -1 / 0.32, X)),
        part("Model/Lean/WheelRear", turn("dist_l", -1 / 0.32, X))],
        "clips": {"player": "Anim", "stand": ["stand_down", "stand_up"]}}


def build(vid, name, category, chassis, scene, seats, mounts, third, audio, tuning, extra, health, cost, kind=2):
    """seats: (id, label, drives, fire, attach parent, attach pos, eye parent, eye pos, exits in ground x/z)."""
    scene.group("Seats")
    rows = []
    for sid, label, drives, fire, attach, apos, eye, epos, exits in seats:
        marker = "".join(w.title() for w in sid.split("_"))
        scene.marker(attach, marker + "Seat", scene.local(apos) if attach == "Seats" else apos)
        scene.marker(eye, marker + "Eye", scene.local(epos) if eye == "Seats" else epos)
        rows.append({
            "id": sid, "name": label, "drives": drives, "attach": "%s/%sSeat" % (attach, marker), "offset": [0, 0, 0],
            "aim": True, "fire": fire, "yaw_limit": 180 if fire or not drives else 100,
            "exits": [scene.local((x, 0.1, z)) for x, z in exits], "clearance": 0.45, "height": 1.8,
            "meta": {"cameras": {"third": third, "first": {"path": "%s/%sEye" % (eye, marker)}}},
        })
    scene.save()
    sounds = {k: "%s/sounds/%s" % (RES, v) for k, v in audio.items() if os.path.exists(os.path.join(ADDON, "sounds", v))}
    meta = {
        "mounts": mounts,
        "cameras": rows[0]["meta"]["cameras"],
        "audio": dict(sounds, top_speed_mps=tuning["top_speed"]),
        "textures": {t: "%s/%s/textures/%s" % (RES, vid, t) for t in ("low", "medium", "high", "very_high", "ultra")},
    }
    meta.update(extra)
    return {"id": vid, "name": name, "scene": "%s/%s/%s.tscn" % (RES, vid, vid), "category": category, "kind": kind,
            "chassis": CHASSIS % chassis, "cost": cost, "health": health, "enabled": True, "tuning": tuning,
            "seats": rows, "meta": meta}


def mount(mid, seat, yaw, pitch, muzzle, yaw_limit, lo, hi, traverse, kind, damage, splash, rof, speed, mag, reload, grips=None):
    """`grips` is (half width, up, back) of the two hand grips from the pitch node; the game puts the gunner's hands there."""
    row = {"id": mid, "seat": seat, "yaw_path": yaw, "pitch_path": pitch, "muzzle_path": muzzle,
            "yaw_limit_deg": yaw_limit, "pitch_min_deg": lo, "pitch_max_deg": hi, "traverse_deg_s": traverse,
            "weapon": {"kind": kind, "damage": damage, "splash_m": splash, "rof_rpm": rof, "speed_mps": speed,
                       "magazine": mag, "reload_s": reload}}
    if grips:
        row["grips"] = list(grips)
    return row


def tank():
    s = Scene("tank", "Tank", 0.75, mass=20000)
    s.box("Hull", (3.5, 1.2, 7.0), (0, 0.75, 0))
    s.box("TurretShape", (2.6, 0.9, 3.6), (0, 2.2, 0))
    s.model()
    turret = (0, 1.74, -0.13)
    mg_pitch = (-0.72, 3.14, -1.18)
    mg_yaw = (-0.72, 2.8, -1.18)
    exits = [(-2.6, -1.5), (2.6, -1.5), (-2.6, 1.5), (2.6, 1.5), (0, 5.2)]
    seats = [
        ("driver", "Driver", True, True, "Seats", (0, 1.0, -2.8), "Model/Turret/Gun", (0.35, 0.5, -1.0), exits),
        ("gunner", "Machine gunner", False, True, "Model/Turret/MGYaw", (0, -0.87, 0.7),
         "Model/Turret/MGYaw/MGPitch", (0, 0.28, 0.5), exits),
    ]
    mounts = [
        mount("cannon", "driver", "Model/Turret", "Model/Turret/Gun", "Model/Turret/Gun/Muzzle",
              180, -8, 20, 35, "cannon", 320, 5.0, 12, 250, 40, 5.0),
        mount("mg", "gunner", "Model/Turret/MGYaw", "Model/Turret/MGYaw/MGPitch", "Model/Turret/MGYaw/MGPitch/MGMuzzle",
              180, -10, 45, 140, "mg", 14, 0.0, 600, 700, 200, 5.0, (0.07, 0.0, 0.5)),
    ]
    tuning = {"mass": 20000, "engine_force": 260000, "top_speed": 14, "reverse_fraction": 0.45, "brake_force": 135000,
              "suspension_travel": 0.3, "suspension_stiffness": 50, "damping_compression": 0.6, "damping_relaxation": 0.8,
              "linear_damp": 0.05, "max_exit_speed": 4}
    audio = {"engine_idle": "tank_idle.ogg", "engine_load": "tank_load.ogg", "tracks": "tank_tracks.ogg",
             "cannon": "cannon.ogg", "mg": "mg.ogg", "horn": "horn.ogg", "explosion": "explosion.ogg"}
    audio.update({"start": "tank_start.ogg", "stop": "tank_stop.ogg", "reload_cannon": "reload_cannon.ogg", "reload_mg": "reload_mg.ogg", "enter": "hatch.ogg", "exit": "hatch.ogg", "damage": "damage.ogg", "explosion": "explosion.ogg"})
    entry = build("tank", "Battle tank", "land", "tracked", s, seats, mounts, {"distance": 11.0, "height": 4.2}, audio,
                 tuning, {"chassis": {"grip_across": 0.4, "grip_along": 1.4, "road_wheels": 6, "turn_rate_deg": 40}, "anim": tank_anim()},
                 1500, 40)
    entry["seats"][0]["meta"]["optic"] = True  # the driver aims through the gun sight
    return entry


def humvee():
    s = Scene("humvee", "Utility truck", 1.1, body="VehicleBody3D", mass=2600)
    s.box("Hull", (2.2, 1.1, 4.6), (0, 1.15, 0))
    s.box("Cab", (2.1, 0.45, 2.4), (0, 1.9, 0.2))
    s.model()
    for key, hub, front in (("fl", (-0.911, 0.461, -1.898), True), ("fr", (0.911, 0.461, -1.833), True),
                            ("rl", (-0.904, 0.461, 1.473), False), ("rr", (0.904, 0.461, 1.473), False)):
        s.wheel(key, hub, 0.461, front, True)
    left = [(-2.0, -0.3), (-2.0, 1.0), (2.0, -0.3), (0, 3.2)]
    right = [(2.0, -0.3), (2.0, 1.0), (-2.0, -0.3), (0, 3.2)]
    seats = [("driver", "Driver", True, False, "Seats", (-0.55, 0.8, -0.2), "Seats", (-0.55, 1.56, -0.35), left)]
    for sid, label, x, z, ex in (("front_passenger", "Front passenger", 0.55, -0.2, right),
                                 ("rear_left", "Rear left", -0.55, 0.85, left), ("rear_right", "Rear right", 0.55, 0.85, right)):
        seats.append((sid, label, False, False, "Seats", (x, 0.8, z), "Seats", (x, 1.56, z - 0.15), ex))
    seats.append(("gunner", "Roof gunner", False, True, "Model/MGYaw", (0, -0.92, 0.2),
                  "Model/MGYaw/MGPitch", (0, 0.28, 0.55), [(2.0, 0.5), (-2.0, 0.5), (0, 3.2)]))
    mounts = [mount("mg", "gunner", "Model/MGYaw", "Model/MGYaw/MGPitch", "Model/MGYaw/MGPitch/MGMuzzle",
                    180, -10, 45, 120, "mg", 22, 0.0, 550, 750, 200, 5.0, (0.055, 0.0, -0.08))]
    s.animations(humvee_clips())
    tuning = {"mass": 2600, "engine_force": 14000, "top_speed": 30, "brake_force": 14000, "handbrake_force": 16000,
              "steering_limit_deg": 32, "suspension_travel": 0.3, "suspension_stiffness": 40, "friction_slip": 3.0,
              "centre_of_mass_drop": 0.5, "max_exit_speed": 6}
    audio = {"engine_idle": "diesel_idle.ogg", "engine_load": "diesel_load.ogg", "mg": "mg.ogg", "horn": "horn.ogg",
             "explosion": "explosion.ogg"}
    audio.update({"start": "diesel_start.ogg", "stop": "diesel_stop.ogg", "tyres_road": "tyres_road.ogg", "tyres_dirt": "tyres_dirt.ogg", "reload_mg": "reload_mg.ogg", "enter": "door_open.ogg", "exit": "door_close.ogg", "damage": "damage.ogg", "explosion": "explosion.ogg"})
    return build("humvee", "Utility truck", "land", "wheeled", s, seats, mounts, {"distance": 7.5, "height": 3.0}, audio,
                 tuning, {"anim": humvee_anim()}, 600, 18, kind=0)


def backwards(tracks):
    """The same movement from its end to its start."""
    end = max(t[1][-1] for t in tracks)
    out = []
    for path, times, values in tracks:
        times, values = [round(end - t, 3) for t in reversed(times)], list(reversed(values))
        if isinstance(values[0], bool):  # a step holds its value until the next key
            values = values[1:] + values[-1:]
        out.append((path, times, values))
    return out


def jet_clips():
    """Gear and canopy. The nose leg folds forward and the mains aft, then the doors swing
    shut under them; a stowed leg is hidden, the belly has no well to hold it."""
    quarter = math.pi / 2
    up = []
    for leg, turn in (("GearNose", quarter), ("GearLeft", -quarter), ("GearRight", -quarter)):
        up.append(("Model/%s:rotation:x" % leg, [0, 0.3, 1.9], [0, 0, turn]))
        up.append(("Model/%s:visible" % leg, [0, 2.4], [True, False]))
    for door, x, lean in (("GearNoseDoorLeft", -1, 0.12), ("GearNoseDoorRight", 1, 0.12),
                          ("GearDoorLeft", -1, 0.15), ("GearDoorRight", 1, 0.15)):
        up.append(("Model/%s:rotation:z" % door, [0, 1.6, 2.4], [0, 0, -x * (quarter + lean)]))
    for side in "LR":  # the flaps rest deployed (build_models.py FLAP_DEPLOY) and fold up with the gear
        up.append(("Model/Flap%s:rotation:x" % side, [0, 1.5], [0, -0.45]))
    canopy = [("Model/Canopy:rotation:x", [0, 1.8], [0, 0.6])]
    return {"gear_up": up, "gear_down": backwards(up), "canopy_open": canopy, "canopy_close": backwards(canopy)}


def jet():
    s = Scene("jet", "Jet", 1.2, mass=9000, slide=-1.2)
    # The chassis measures the first box for its wheel rays (nose 0.7 of the half length
    # ahead, mains 0.06 behind and 0.35 of the half width out); this one puts them on the
    # visible wheels and collides with nothing. The boxes after it are the aircraft.
    s.box("ChassisSize", (8.86, 2.0, 16.6), (0, 1.2, 1.2), disabled=True)
    s.box("Nose", (1.2, 1.5, 4.6), (0, 2.1, -6.6))
    s.box("Hull", (2.4, 1.9, 5.0), (0, 2.35, -1.9))
    s.box("Engines", (3.4, 1.5, 7.2), (0, 2.0, 4.2))
    s.box("Wings", (13.4, 0.5, 3.8), (0, 2.0, 1.9))
    s.box("Tailplane", (7.6, 0.3, 2.8), (0, 2.1, 7.4))
    s.box("FinLeft", (0.9, 2.2, 3.0), (-1.45, 3.7, 5.6))
    s.box("FinRight", (0.9, 2.2, 3.0), (1.45, 3.7, 5.6))
    s.model()
    seats = [("pilot", "Pilot", True, True, "Seats", (0, 2.55, -3.5), "Seats", (0, 3.2, -3.65),
              [(-3.0, -5.0), (3.0, -5.0), (0, -10.5)])]
    mounts = [
        mount("cannon", "pilot", "", "", "Model/CannonMuzzle", 0, 0, 0, 0, "mg", 28, 0.6, 1800, 1000, 500, 8.0),
        mount("missile_left", "pilot", "", "", "Model/MissileMuzzleL", 0, 0, 0, 0, "missile", 260, 7.0, 40, 220, 4, 12.0),
        mount("missile_right", "pilot", "", "", "Model/MissileMuzzleR", 0, 0, 0, 0, "missile", 260, 7.0, 40, 220, 4, 12.0),
    ]
    tuning = {"mass": 9000, "engine_force": 160000, "top_speed": 200, "brake_force": 85000, "suspension_travel": 0.4,
              "suspension_stiffness": 45, "damping_compression": 0.7, "damping_relaxation": 0.85, "linear_damp": 0.0,
              "max_exit_speed": 4, "allow_exit_when_inverted": True}
    s.animations(jet_clips())
    audio = {"engine_idle": "jet_idle.ogg", "engine_load": "jet_load.ogg", "cannon": "jet_cannon.ogg", "missile": "missile.ogg",
             "explosion": "explosion.ogg"}
    audio.update({"start": "jet_start.ogg", "stop": "jet_stop.ogg", "afterburner": "afterburner.ogg", "flyby": "flyby.ogg", "reload_cannon": "reload_cannon.ogg", "tyres_road": "tyres_road.ogg", "enter": "hatch.ogg", "exit": "hatch.ogg", "damage": "damage.ogg", "explosion": "explosion.ogg"})
    return build("jet", "Strike jet", "air", "jet", s, seats, mounts, {"distance": 22.0, "height": 5.5}, audio,
                 tuning, {"anim": jet_anim(), "chassis": {"stall_speed": 35, "corner_speed": 70}}, 500, 45)


def heli():
    s = Scene("heli", "Heli", 1.2, mass=4000)
    # The chassis measures the first box for its skid rays; it collides with nothing.
    s.box("ChassisSize", (3.48, 3.0, 10.0), (0, 1.5, -0.5), disabled=True)
    # The boxes leave the cockpit glass and both doorways open, so the crew can be shot.
    s.box("Belly", (2.3, 0.6, 6.2), (0, 0.55, -1.1))
    s.box("Roof", (2.2, 0.55, 4.6), (0, 2.73, -0.3))
    s.box("AftCabin", (2.4, 1.6, 1.9), (0, 1.65, 1.55))
    s.box("TailBoom", (0.8, 0.9, 7.7), (0, 2.05, 6.35))
    s.box("Fin", (0.25, 1.8, 2.0), (0, 3.3, 9.8))
    s.box("SkidLeft", (0.14, 0.14, 4.1), (-1.38, 0.07, -0.97))
    s.box("SkidRight", (0.14, 0.14, 4.1), (1.38, 0.07, -0.97))
    s.model()
    exits = [(-3.0, -2.5), (3.0, -2.5), (-3.0, 1.5), (3.0, 1.5)]
    seats = [
        ("pilot", "Pilot", True, False, "Seats", (0.572, 1.3, -2.53), "Seats", (0.57, 2.05, -2.5), exits),
        ("gunner", "Door gunner", False, True, "Seats", (-0.92, 1.295, -0.22), "Seats", (-0.55, 2.02, -0.22), exits),
    ]
    door_gun = mount("mg", "gunner", "Model/GunYaw", "Model/GunYaw/GunPitch", "Model/GunYaw/GunPitch/GunMuzzle",
                     60, -55, 15, 120, "mg", 14, 0.0, 900, 700, 200, 6.0, (0.1, -0.01, 0.21))
    door_gun["yaw_center_deg"] = 90
    tuning = {"mass": 4000, "engine_force": 60000, "top_speed": 70, "brake_force": 30000, "suspension_travel": 0.25,
              "suspension_stiffness": 45, "damping_compression": 0.7, "damping_relaxation": 0.85, "linear_damp": 0.0,
              "max_exit_speed": 4, "allow_exit_when_inverted": True}
    audio = {"engine_idle": "heli_idle.ogg", "engine_load": "heli_load.ogg", "rotor": "heli_rotor.ogg",
             "start": "heli_start.ogg", "stop": "heli_stop.ogg", "mg": "mg.ogg", "reload_mg": "reload_mg.ogg",
             "enter": "hatch.ogg", "exit": "hatch.ogg", "damage": "damage.ogg", "explosion": "explosion.ogg"}
    entry = build("heli", "Transport helicopter", "air", "heli", s, seats, [door_gun], {"distance": 16.0, "height": 4.0},
                  audio, tuning, {"anim": heli_anim(), "enclosed": False}, 450, 40)
    # The gunner sits facing out of the left door.
    entry["seats"][1]["meta"].update(pose="sit", facing_deg=90)
    return entry


def gunboat():
    s = Scene("gunboat", "Gunboat", 0.6, mass=2500)
    s.box("Hull", (2.35, 0.9, 5.1), (0, 0.5, 0))
    s.model()
    exits = [(-1.8, 0.8), (1.8, 0.8), (-1.8, -1.2), (1.8, -1.2), (0, 3.4)]
    seats = [
        ("driver", "Driver", True, False, "Seats", (0.45, 0.65, 1.45), "Seats", (0.45, 1.6, 1.4), exits),
        ("gunner", "Gunner", False, True, "Model/MGYaw", (0, -0.97, 0.55), "Model/MGYaw/MGPitch", (0, 0.28, 0.55), exits),
        ("passenger_left", "Left passenger", False, False, "Seats", (-0.62, 0.65, 0.5), "Seats", (-0.62, 1.45, 0.4), exits),
        ("passenger_right", "Right passenger", False, False, "Seats", (0.62, 0.65, 0.5), "Seats", (0.62, 1.45, 0.4), exits),
    ]
    mounts = [mount("mg", "gunner", "Model/MGYaw", "Model/MGYaw/MGPitch", "Model/MGYaw/MGPitch/MGMuzzle",
                    150, -10, 45, 120, "mg", 22, 0.0, 550, 750, 200, 5.0, (0.055, 0.0, 0.23))]
    tuning = {"mass": 2500, "engine_force": 14000, "top_speed": 18, "reverse_fraction": 0.3, "brake_force": 9000,
              "linear_damp": 0.1, "max_exit_speed": 6}
    audio = {"engine_idle": "boat_idle.ogg", "engine_load": "boat_load.ogg", "mg": "mg.ogg", "horn": "horn.ogg",
             "explosion": "explosion.ogg"}
    audio.update({"start": "boat_start.ogg", "stop": "boat_stop.ogg", "water": "water.ogg", "splash": "splash.ogg", "reload_mg": "reload_mg.ogg", "enter": "hatch.ogg", "exit": "hatch.ogg", "damage": "damage.ogg", "explosion": "explosion.ogg"})
    return build("gunboat", "Gunboat", "water", "boat", s, seats, mounts, {"distance": 10.0, "height": 3.8}, audio,
                 tuning, {"chassis": {"draft": 0.22}, "water_only": True, "anim": gunboat_anim()}, 700, 20)


def motorcycle():
    s = Scene("motorcycle", "Motorcycle", 0.45, mass=260)
    s.box("Hull", (0.4, 0.7, 1.65), (0, 0.45, 0))
    s.model()
    exits = [(-1.1, 0), (1.1, 0), (0, 1.8), (0, -1.8)]
    seats = [
        ("rider", "Rider", True, False, "Seats", (0, 0.82, 0.12), "Seats", (0, 1.48, -0.05), exits),
        ("pillion", "Pillion", False, False, "Seats", (0, 0.92, 0.48), "Seats", (0, 1.6, 0.35), exits),
    ]
    # The mesh rests folded along the frame; +x swings its foot down to the ground.
    down = [("Model/Lean/Kickstand:rotation:x", [0, 0.35], [0, 1.35])]
    s.animations({"stand_up": backwards(down), "stand_down": down})
    tuning = {"mass": 260, "engine_force": 2400, "top_speed": 38, "reverse_fraction": 0.1, "brake_force": 3000,
              "steering_limit_deg": 34, "suspension_travel": 0.2, "suspension_stiffness": 45, "max_exit_speed": 8}
    audio = {"engine_idle": "bike_idle.ogg", "engine_load": "bike_load.ogg", "horn": "horn.ogg",
             "explosion": "explosion.ogg"}
    audio.update({"start": "bike_start.ogg", "stop": "bike_stop.ogg", "tyres_road": "tyres_road.ogg", "tyres_dirt": "tyres_dirt.ogg", "damage": "damage.ogg", "explosion": "explosion.ogg"})
    return build("motorcycle", "Motorcycle", "land", "bike", s, seats, [], {"distance": 4.5, "height": 1.7}, audio,
                 tuning, {"anim": motorcycle_anim()}, 150, 8)


def dump(path, data):
    with open(path, "w") as f:
        json.dump(data, f, indent=1)
        f.write("\n")


def main():
    vehicles = [tank(), humvee(), jet(), heli(), gunboat(), motorcycle()]
    dump(os.path.join(ADDON, "catalogue.json"), {"format": 1, "vehicles": vehicles, "meta": {}})
    assets = json.load(open(os.path.join(ROOT, "tools/assets.json")))
    dump(os.path.join(ADDON, "credits.json"), assets)
    own = {"paths": [""], "licence": "MIT", "author": "TMC", "url": "https://github.com/zees-games/fc-vehicles",
           "title": "fc-vehicles (original content)"}
    dump(os.path.join(ROOT, "licence.json"), [own] + assets)
    lines = ["Every third-party file in this repository. Generated from `tools/assets.json`.", "",
             "| Files | Title | Author | Licence | Source | Changes |", "| --- | --- | --- | --- | --- | --- |"]
    for a in assets:
        lines.append("| %s | %s | %s | %s | [link](%s) | %s |" % (
            ", ".join("`%s`" % p for p in a["paths"]), a["title"], a["author"], a["licence"], a["url"], a.get("changes", "")))
    open(os.path.join(ROOT, "CREDITS.md"), "w").write("\n".join(lines) + "\n")


main()
