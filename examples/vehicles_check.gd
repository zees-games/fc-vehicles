extends Node
## Headless check of the pack: every definition's scene loads, every path the catalogue
## names resolves to a node, the animation clips resolve, every model texture exists in every tier, and, when
## gs-vehicle is linked, its catalogue accepts the file. Exits 1 on any failure.

const PROVIDER := preload("res://addons/fc_vehicles/vehicle_provider.gd")
const DEF_SCRIPT := "res://addons/gs_vehicle/core/gs_vehicle_def.gd"
const SLOTS: Array[String] = ["albedo_texture", "normal_texture", "roughness_texture", "metallic_texture"]

var _failures: int = 0
var _checks: int = 0


func _ready() -> void:
	var file: FileAccess = FileAccess.open(PROVIDER.catalogue_path(), FileAccess.READ)
	var data: Variant = JSON.parse_string(file.get_as_text()) if file != null else null
	_expect(data is Dictionary, "the catalogue is JSON")
	var rows: Array = (data as Dictionary).get("vehicles", []) if data is Dictionary else []
	_expect(rows.size() == 6, "six vehicles")
	_expect(PROVIDER.credits().size() >= 5, "credits list the assets")
	for row: Dictionary in rows:
		_vehicle(row)
	print("vehicles_check: %d checks, %d failed" % [_checks, _failures])
	get_tree().quit(1 if _failures > 0 else 0)


func _vehicle(row: Dictionary) -> void:
	var id: String = row["id"]
	var packed: PackedScene = load(row["scene"]) as PackedScene
	_expect(packed != null, id + ": scene loads")
	if packed == null:
		return
	var root: Node = packed.instantiate()
	add_child(root)
	_expect(root is PhysicsBody3D, id + ": root is a physics body")
	var first: CollisionShape3D = null
	for child: Node in root.get_children():
		if child is CollisionShape3D:
			first = child as CollisionShape3D
			break
	_expect(first != null and first.shape is BoxShape3D, id + ": first shape is a box")
	var meta: Dictionary = row["meta"]
	for seat: Dictionary in row["seats"]:
		_path(root, seat["attach"], id)
		_path(root, seat["meta"]["cameras"]["first"]["path"], id)
		_expect(not (seat["exits"] as Array).is_empty(), id + ": seat has exits")
	for mount: Dictionary in meta["mounts"]:
		for key: String in ["yaw_path", "pitch_path", "muzzle_path"]:
			if mount[key] != "":
				_path(root, mount[key], id)
		_barrel(root, mount, id)
		if mount["seat"] == "gunner":
			var grips: Array = mount.get("grips", [])
			_expect(grips.size() == 3 and float(grips[0]) > 0.0, "%s: %s says where its gunner's hands go" % [id, mount["id"]])
	if id == "jet" and first != null:
		_gear(root, first)
	for key: String in (meta["audio"] as Dictionary):
		if meta["audio"][key] is String:
			_expect(load(meta["audio"][key]) is AudioStream, "%s: sound %s loads" % [id, key])
	_clips(root, id)
	var textures: int = _textures(root, meta["textures"], id)
	_expect(textures > 0, id + ": model has textures")
	if ResourceLoader.exists(DEF_SCRIPT):
		var def: RefCounted = (load(DEF_SCRIPT) as GDScript).call("from_dictionary", row)
		var result: RefCounted = def.call("validate")
		_expect(bool(result.get("ok")), id + ": gs-vehicle accepts the definition")
	root.queue_free()


func _path(root: Node, path: String, id: String) -> void:
	_expect(root.get_node_or_null(NodePath(path)) is Node3D, "%s: node %s" % [id, path])


## A shot leaves the muzzle along its -Z, so a gun that turns must be on the axis it turns about.
func _barrel(root: Node, mount: Dictionary, id: String) -> void:
	var yaw: Node3D = root.get_node_or_null(NodePath(mount["yaw_path"])) as Node3D if mount["yaw_path"] != "" else null
	var muzzle: Node3D = root.get_node_or_null(NodePath(mount["muzzle_path"])) as Node3D if mount["muzzle_path"] != "" else null
	if yaw == null or muzzle == null:
		return
	var at: Vector3 = yaw.global_transform.affine_inverse() * muzzle.global_position
	var ahead: Vector3 = yaw.global_basis.inverse() * -muzzle.global_basis.z
	_expect(at.z < 0.0 and absf(at.x) < 0.15, "%s: muzzle %s ahead of its pivot" % [id, at])
	_expect(ahead.normalized().dot(Vector3.FORWARD) > 0.999, id + ": muzzle points along the barrel")


## gs-vehicle takes the wheel rays from the first box: nose at 0.7 of its half length
## ahead, mains 0.06 behind and 0.35 of its half width out.
func _gear(root: Node, first: CollisionShape3D) -> void:
	_expect(first.disabled, "jet: the measuring box does not collide")
	var half: Vector3 = (first.shape as BoxShape3D).size * 0.5
	var rays: Dictionary = {"GearNose": Vector2(0.0, -0.7 * half.z), "GearLeft": Vector2(-0.35 * half.x, 0.06 * half.z),
			"GearRight": Vector2(0.35 * half.x, 0.06 * half.z)}
	for part: String in rays:
		var leg: MeshInstance3D = root.find_child(part, true, false) as MeshInstance3D
		_expect(leg != null, "jet: has " + part)
		if leg == null:
			continue
		# The tyre is the lowest part; the leg above it leans on braces.
		var low: Vector3 = Vector3(0.0, INF, 0.0)
		for point: Vector3 in leg.mesh.get_faces():
			var at: Vector3 = leg.global_transform * point
			if at.y < low.y:
				low = at
		var off: Vector2 = Vector2(low.x, low.z) - (rays[part] as Vector2)
		_expect(absf(off.x) < 0.3 and absf(off.y) < 0.15, "jet: %s is %s from its ray" % [part, off])
		_expect(absf(low.y + half.y + 0.2) < 0.05, "jet: %s reaches the ground, %.2f" % [part, low.y])


## The clips the runtime plays: they exist and every track finds its node.
func _clips(root: Node, id: String) -> void:
	var wanted: Dictionary = {"jet": ["gear_up", "gear_down", "canopy_open", "canopy_close"],
			"humvee": ["door_fl", "door_fr", "door_rl", "door_rr"],
			"motorcycle": ["stand_up", "stand_down"]}
	var names: Array = wanted.get(id, [])
	if names.is_empty():
		return
	var player: AnimationPlayer = root.get_node_or_null(^"Anim") as AnimationPlayer
	_expect(player != null, id + ": has Anim")
	if player == null:
		return
	for clip: String in names:
		_expect(player.has_animation(clip), "%s: clip %s" % [id, clip])
		if not player.has_animation(clip):
			continue
		var animation: Animation = player.get_animation(clip)
		_expect(animation.get_track_count() > 0, "%s: clip %s has tracks" % [id, clip])
		for track: int in animation.get_track_count():
			var path: NodePath = animation.track_get_path(track)
			var node: Node = root.get_node_or_null(NodePath(path.get_concatenated_names()))
			_expect(node is Node3D, "%s: %s finds %s" % [id, clip, path])


## Counts the model's textured slots and checks each file in every tier.
func _textures(node: Node, tiers: Dictionary, id: String) -> int:
	var count: int = 0
	var instance: MeshInstance3D = node as MeshInstance3D
	if instance != null and instance.mesh != null:
		for surface: int in instance.mesh.get_surface_count():
			var material: Material = instance.mesh.surface_get_material(surface)
			if material == null:
				continue
			for slot: String in SLOTS:
				var texture: Texture2D = material.get(slot) as Texture2D
				if texture == null:
					continue
				count += 1
				for tier: String in tiers:
					var other: String = (tiers[tier] as String).path_join(texture.resource_path.get_file())
					if not ResourceLoader.exists(other):
						_expect(false, "%s: missing %s" % [id, other])
	for child: Node in node.get_children():
		count += _textures(child, tiers, id)
	return count


func _expect(ok: bool, what: String) -> void:
	_checks += 1
	if not ok:
		_failures += 1
		printerr("FAIL " + what)
