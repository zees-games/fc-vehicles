<p align="right"><a href="../README.md">← Back to README</a></p>

# Vehicles: who owns what, and the contract

## Where code goes
Anything another game could use goes in an addon, never in a game. A game holds wiring, cvars and rules.

| Repo | Owns |
| --- | --- |
| gs-vehicle | chassis (tracked, wheeled, motorcycle, boat, jet, helicopter), seats, turrets and mounts, vehicle cameras, crosshair HUD, spawn pads, bot crew, engine audio node, texture tiers, replication, provider registry |
| gs-sim (`rust/crates/gs-sim-vehicle`) | every per-tick and per-frame loop of the above; GDScript fallback must behave the same |
| gs-game | map editor: place, move and edit vehicle pads |
| fc-vehicles | the six definitions, scenes, models, textures, sounds, mounted weapon numbers, credits |
| game-fatal-contact | cvars, input rows, combat damage and kill feed, net bridge, bots' decisions to use vehicles |
| game-playlot | registering provider vehicles into the spawn menu |

## Rules
- Server authoritative, not predicted (as gs-vehicle already does).
- No `class_name` in packed code; preload by path, no `uid://`.
- gs-vehicle depends only on gs-core. Weapons, combat, bots and nav are seams (callables) the game wires.
- New calls in an addon raise its API level; a game guards them with `has_method` or a level floor.
- Vehicles are off by default. With them off a game must cost nothing extra per tick and load no vehicle content.

## Cvars (Fatal Contact)
| Cvar | Default | Meaning |
| --- | --- | --- |
| `fc_vehicles` | 0 | vehicles on the server |
| `fc_bot_vehicle_drive` | 1 | bots drive |
| `fc_bot_vehicle_ride` | 1 | bots board players' and each other's vehicles, and man guns |

## Provider contract
A content folder `addons/fc_vehicles/` holds `vehicle_provider.gd` (a game finds it by scanning `addons/*/vehicle_provider.gd`):
- `static func catalogue_path() -> String`: a `GSVehicleCatalogue` JSON
- `static func credits() -> Array`

Everything a vehicle is comes from the catalogue JSON. Extensions beyond gs-vehicle's existing keys go under the def's `meta` and each seat's `meta`:
- def `meta.mounts`: `[{id, seat, yaw_path, pitch_path, muzzle_path, yaw_limit_deg, pitch_min_deg, pitch_max_deg, traverse_deg_s, weapon:{kind:"cannon"|"mg"|"missile", damage, splash_m, rof_rpm, speed_mps, magazine, reload_s}}]`; a gunner's mount also has `grips`: `[half width, up, back]` of its two hand grips from the pitch node
- def `meta.cameras`: `{third:{distance, height}, first:{path}}`; a seat may override
- def `meta.audio`: `{engine_idle, engine_load, horn, ...}` resource paths
- def `meta.textures`: tier folders `low, medium, high, very_high, ultra`, chosen by the player's quality setting
- chassis: `chassis_script_path` under `res://addons/gs_vehicle/runtime/`

## Animation clips
A scene may carry an `AnimationPlayer` named `Anim` under its root. The pack only authors the clips; the gs-vehicle runtime decides when to play them.

| Vehicle | Clip | Play when |
| --- | --- | --- |
| `jet` | `gear_up` / `gear_down` | after take-off / before touchdown |
| `jet` | `canopy_open` / `canopy_close` | the pilot leaves / boards |
| `motorcycle` | `stand_up` / `stand_down` | the rider boards / leaves |

## Spawn pad (map data, edited in the map editor)
`{id, vehicle, pos:[x,y,z], yaw, team:""|"<team>", respawn_sec:30, abandon_sec:60, enabled:true}`
`team` empty means any. A pad respawns its vehicle `respawn_sec` after destruction, and returns an empty one after `abandon_sec` away from the pad.

## The six
| id | seats | notes |
| --- | --- | --- |
| `tank` | driver with cannon, MG gunner | tracked, pivot turn, third and first person |
| `humvee` | driver, 3 passengers, roof gunner | 5 riders |
| `jet` | pilot | arcade flight, cannon and missiles |
| `gunboat` | driver, centre gunner, 2 passengers | water only; on land the driver stays seated and it does not move |
| `motorcycle` | rider, pillion | leans; holding Ctrl lifts the front wheel, for jumps |
| `heli` | pilot, door gunner | helicopter: collective, cyclic and pedals, hovers hands-off; both doorways are open, so the crew can be seen and shot |

## Assets
Only CC0, CC BY or MIT (or a licence that plainly allows redistribution in a game). Each file gets a row in `CREDITS.md` and `licence.json` with its source URL and licence. No NC, ND or "editorial" assets, nothing ripped from a game.
