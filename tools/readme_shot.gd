extends Node3D
## The README's studio shots: every vehicle of the catalogue, three quarter view, ultra textures.
## Link gs_core and gs_vehicle into addons/, then on a GPU:
##   godot --path . --resolution 1280x720 res://tools/readme_shot.tscn
## writes screenshots/readme/<id>.png; README images are docs/img/<id>.webp made from them.

const CATALOGUE := "res://addons/fc_vehicles/catalogue.json"
const TEXTURES := "res://addons/gs_vehicle/client/gs_vehicle_textures.gd"
const OUT := "res://screenshots/readme"
const YAW := 38.0
const ELEVATION := 14.0

var _camera := Camera3D.new()


func _ready() -> void:
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(OUT))
	_stage()
	var data: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(CATALOGUE))
	for row: Dictionary in data["vehicles"]:
		await _shoot(row)
	get_tree().quit()


func _stage() -> void:
	var env := Environment.new()
	var sky := Sky.new()
	var sky_material := ProceduralSkyMaterial.new()
	sky_material.sky_top_color = Color(0.36, 0.45, 0.58)
	sky_material.sky_horizon_color = Color(0.74, 0.76, 0.79)
	sky_material.ground_horizon_color = Color(0.56, 0.55, 0.52)
	sky_material.ground_bottom_color = Color(0.3, 0.29, 0.27)
	sky.sky_material = sky_material
	env.background_mode = Environment.BG_SKY
	env.sky = sky
	env.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
	env.tonemap_mode = Environment.TONE_MAPPER_AGX
	env.ssao_enabled = true
	var world := WorldEnvironment.new()
	world.environment = env
	add_child(world)
	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-42.0, 155.0, 0.0)
	sun.light_energy = 1.6
	sun.shadow_enabled = true
	sun.directional_shadow_max_distance = 80.0
	add_child(sun)
	var floor_mesh := MeshInstance3D.new()
	var plane := PlaneMesh.new()
	plane.size = Vector2(600.0, 600.0)
	var ground := StandardMaterial3D.new()
	ground.albedo_color = Color(0.36, 0.35, 0.32)
	ground.roughness = 0.95
	plane.material = ground
	floor_mesh.mesh = plane
	floor_mesh.name = "Floor"
	add_child(floor_mesh)
	_camera.fov = 30.0
	add_child(_camera)


func _shoot(row: Dictionary) -> void:
	var vehicle: Node3D = (load(row["scene"]) as PackedScene).instantiate()
	vehicle.process_mode = Node.PROCESS_MODE_DISABLED
	add_child(vehicle)
	if ResourceLoader.exists(TEXTURES):
		var folders: Dictionary = (row["meta"] as Dictionary).get("textures", {})
		load(TEXTURES).apply(vehicle, _Def.new(folders), "ultra")
	var box := _bounds(vehicle)
	(get_node("Floor") as Node3D).position.y = box.position.y
	_frame(box)
	for i in 12:
		await get_tree().process_frame
	await RenderingServer.frame_post_draw
	var path := "%s/%s.png" % [OUT, row["id"]]
	get_viewport().get_texture().get_image().save_png(path)
	print("READMESHOT %s size %s" % [row["id"], box.size])
	remove_child(vehicle)
	vehicle.free()


func _bounds(root: Node3D) -> AABB:
	var box := AABB()
	var first := true
	for node in root.find_children("*", "MeshInstance3D", true, false):
		var mesh := node as MeshInstance3D
		if mesh.mesh == null or not mesh.is_visible_in_tree():
			continue
		var world := mesh.global_transform * mesh.get_aabb()
		box = world if first else box.merge(world)
		first = false
	return box


## The nearest distance along the view direction at which every corner of [param box] is in frame.
func _frame(box: AABB) -> void:
	var back := Vector3(0.0, 0.0, -1.0).rotated(Vector3.RIGHT, deg_to_rad(ELEVATION)).rotated(Vector3.UP, deg_to_rad(YAW))
	var side := Vector3.UP.cross(back).normalized()
	var up := back.cross(side)
	var tan_v := tan(deg_to_rad(_camera.fov) * 0.5) * 0.9
	var size := get_viewport().get_visible_rect().size
	var tan_h := tan_v * size.x / size.y
	var distance := 0.0
	for i in 8:
		var rel := box.get_endpoint(i) - box.get_center()
		var need := maxf(absf(rel.dot(side)) / tan_h, absf(rel.dot(up)) / tan_v)
		distance = maxf(distance, rel.dot(back) + need)
	_camera.position = box.get_center() + back * distance
	_camera.look_at(box.get_center())
	_camera.current = true


class _Def:
	extends RefCounted

	var meta: Dictionary

	func _init(folders: Dictionary) -> void:
		meta = {"textures": folders}
