extends RefCounted
## The vehicle provider of this content folder. A game finds it by scanning
## `addons/*/vehicle_provider.gd` and loads the catalogue it names.


static func catalogue_path() -> String:
	return "res://addons/fc_vehicles/catalogue.json"


## One row per third-party asset: title, author, licence, url, paths, changes.
static func credits() -> Array:
	var file: FileAccess = FileAccess.open("res://addons/fc_vehicles/credits.json", FileAccess.READ)
	if file == null:
		return []
	var parsed: Variant = JSON.parse_string(file.get_as_text())
	return parsed if parsed is Array else []
