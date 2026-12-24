extends Node
## Headless check of the pack: every definition's scene loads, every path the catalogue
## names resolves to a node, every model texture exists in every tier, and, when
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
	_expect(rows.size() == 5, "five vehicles")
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
	for key: String in (meta["audio"] as Dictionary):
		if meta["audio"][key] is String:
			_expect(load(meta["audio"][key]) is AudioStream, "%s: sound %s loads" % [id, key])
	var textures: int = _textures(root, meta["textures"], id)
	_expect(textures > 0, id + ": model has textures")
	if ResourceLoader.exists(DEF_SCRIPT):
		var def: RefCounted = (load(DEF_SCRIPT) as GDScript).call("from_dictionary", row)
		var result: RefCounted = def.call("validate")
		_expect(bool(result.get("ok")), id + ": gs-vehicle accepts the definition")
	root.queue_free()


func _path(root: Node, path: String, id: String) -> void:
	_expect(root.get_node_or_null(NodePath(path)) is Node3D, "%s: node %s" % [id, path])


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
