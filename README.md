Six drivable vehicles for [Fatal Contact](https://github.com/zees-games/game-fatal-contact) (FC): a tank, a utility truck, a strike jet, a transport helicopter, a gunboat and a motorcycle, with models, textures, sounds and definitions for [GameSpice Vehicle](https://github.com/gamespice-platform/vehicle).

Requires Godot 4.7+.

> **Work in progress.** Every vehicle loads and passes the content check. Model detail and handling have not been judged in a real match yet, and the pack is not published.

## Vehicles

| | Vehicle | Health | Seats | Weapons |
| --- | --- | --- | --- | --- |
| <a href="https://raw.githubusercontent.com/zees-games/fc-vehicles/main/docs/img/tank.webp"><img src="https://raw.githubusercontent.com/zees-games/fc-vehicles/main/docs/img/tank_thumb.webp" width="200" alt="Battle tank"></a> | Battle tank | 1500 | driver, machine gunner | cannon, turret machine gun |
| <a href="https://raw.githubusercontent.com/zees-games/fc-vehicles/main/docs/img/humvee.webp"><img src="https://raw.githubusercontent.com/zees-games/fc-vehicles/main/docs/img/humvee_thumb.webp" width="200" alt="Utility truck"></a> | Utility truck | 600 | driver, front passenger, two rear, roof gunner | roof machine gun |
| <a href="https://raw.githubusercontent.com/zees-games/fc-vehicles/main/docs/img/jet.webp"><img src="https://raw.githubusercontent.com/zees-games/fc-vehicles/main/docs/img/jet_thumb.webp" width="200" alt="Strike jet"></a> | Strike jet | 500 | pilot | cannon, two missile mounts |
| <a href="https://raw.githubusercontent.com/zees-games/fc-vehicles/main/docs/img/heli.webp"><img src="https://raw.githubusercontent.com/zees-games/fc-vehicles/main/docs/img/heli_thumb.webp" width="200" alt="Transport helicopter"></a> | Transport helicopter | 450 | pilot, door gunner | door machine gun |
| <a href="https://raw.githubusercontent.com/zees-games/fc-vehicles/main/docs/img/gunboat.webp"><img src="https://raw.githubusercontent.com/zees-games/fc-vehicles/main/docs/img/gunboat_thumb.webp" width="200" alt="Gunboat"></a> | Gunboat | 700 | driver, gunner, two passengers | deck machine gun |
| <a href="https://raw.githubusercontent.com/zees-games/fc-vehicles/main/docs/img/motorcycle.webp"><img src="https://raw.githubusercontent.com/zees-games/fc-vehicles/main/docs/img/motorcycle_thumb.webp" width="200" alt="Motorcycle"></a> | Motorcycle | 150 | rider, pillion | none |

The pictures are studio renders of the models.

Seats, health, speed and weapon numbers are defaults in [catalogue.json](addons/fc_vehicles/catalogue.json), which a server can override.

## Contents

| Path | What it holds |
| --- | --- |
| `addons/fc_vehicles/vehicle_provider.gd` | what a host reads: the catalogue path and the credits |
| `addons/fc_vehicles/<vehicle>/` | scene, model and textures |
| `addons/fc_vehicles/sounds/` | engine, track, weapon, horn and explosion sounds |
| `tools/` | scripts that rebuild everything from the downloaded sources |

## Texture quality

| Tier | Longest side, up to |
| --- | --- |
| low | 256 |
| medium (what the models reference) | 512 |
| high | 1024 |
| very_high | 2048 |
| ultra | 4096 |

Painted source sheets get sun fade, dust and uneven gloss. Up to the source sheet's size a tier is a reduction of it. Above that size the tier is enlarged and given grain, scratches and relief drawn at its own resolution, so it adds detail instead of a plain upscale. Small parts stop at 1024 or 2048.

## Rebuilding

Run in this order, with each source download unpacked in `<downloads>/<vehicle>/x/` (the jet has none: the scripts model and paint it) and sound previews named `<downloads>/sounds/<id>.ogg`.

| Step | Command |
| --- | --- |
| Models | `blender -b --factory-startup --python-exit-code 1 --python tools/build_models.py -- <downloads> addons/fc_vehicles <scratch>` |
| Textures | `python3 -I tools/build_textures.py <downloads> addons/fc_vehicles` |
| Sounds | `python3 -I tools/build_sounds.py <downloads>/sounds addons/fc_vehicles` |
| Scenes, catalogue, credits | `python3 -I tools/build_catalogue.py` |

## Checking

Link `gs_core` and `gs_vehicle` into `addons/`, then run `res://examples/vehicles_check.tscn` headless.

## Publishing

`bash tools/publish.sh VERSION [publish_pack.sh flags]` publishes `addons/fc_vehicles` through [gs-cloud](https://github.com/gamespice-platform/cloud). Use `--dry-run` first.

## Quality and ongoing improvement

Models, textures, sounds and handling are still being improved. Feedback and bug reports are welcome on the [issue tracker](https://github.com/zees-games/fc-vehicles/issues).

## Licences

The code is [MIT](LICENSE). Models are CC BY 4.0 and sounds are CC0; every source, author and change is in [CREDITS.md](CREDITS.md).

## Documentation

- [`docs/architecture.md`](docs/architecture.md): Anything another game could use goes in an addon, never in a game.

