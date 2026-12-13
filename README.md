# Spheer — Level Viewer

A web-based viewer for the levels of **Spheer**, a PS2 3D puzzle game by Jeremy
Kahn, reverse-engineered entirely from a single PS2 memory-card save
(`Spheer.max`, 326 KB).

**▶ Live demo:** <https://jeremyckahn.github.io/spheer-web/>

**Open `index.html` in a browser** — it's fully self-contained (no network, no
dependencies) and works from `file://`.

## Source data

The original `Spheer.max` memory-card save bundled in this repository was pulled
from the RPG Maker vault archive:
<https://www.rpgmmag.com/rmvault/rm2/games/151/spheer>.
Everything in this project — level geometry, the object catalog, event scripts,
and all text — was reverse-engineered from that single file.

## What's in the viewer

- **Levels** — all 62 maps found in the save (Main Area hub, Levels 1–8 with
  their areas/hubs/flip variants, Speed Attack, Time Attack, Electrode Hunt,
  Ending Area, plus the hidden test levels *Pyramid!* and *Monitor* and the
  *Mult Level* arenas), each rendered as an interactive 3D scene: the **terrain**
  (floors, walls, bridges — rebuilt from per-map block lists and colored with the
  level's own palette) **and** the functional object placements, on the original
  32×32×(z 0–240) grid. Drag to orbit, wheel to zoom, click objects to inspect them;
  a TOP view gives a 2D floor plan with a z-layer filter.
- **Catalog** — the 505-entry placeable-object catalog (names + descriptions).
- **Events** — the 566 Content/Action event scripts with descriptions.
- **Assets** — 34 geometry definitions and 82 graphics-asset entries
  (Spheer orb colors, electrodes, warp pads, jump/speed pads, markers, …).
- **About** — the full reverse-engineering report.

## Regenerating

```sh
python3 tools/extract.py /path/to/Spheer.max -o data.json   # decode the save
python3 tools/build.py                                       # data.json -> index.html
```

`tools/extract.py` needs only `tools/lzari.py` (Ross Ridge's LZAri codec from
*mymc*, public domain) — no third-party packages.

## The file format (summary)

`Spheer.max` is a PS2 memory-card save in the **Ps2PowerSave / `.max`**
container (same family documented by Ross Ridge's *mymc* / PS2 Save Tools):

| offset | size  | field                                            |
|--------|-------|--------------------------------------------------|
| 0x00   | 12    | magic `Ps2PowerSave`                             |
| 0x0C   | 4     | CRC32                                            |
| 0x10   | 32    | directory name (`BASLUS-2034000000000`)          |
| 0x30   | 32    | icon/sys name (`RPG MAKER2(0)   Spheer   /Jeremy`)|
| 0x50   | 4     | compressed size (incl. a +4 quirk)               |
| 0x54   | 4     | file count (5)                                   |
| 0x58   | 4     | uncompressed size (2,319,592)                    |
| 0x5C   | …     | **LZAri**-compressed directory stream            |

The decompressed stream is a flat directory (`[u32 len][name 32s][data]`,
16-byte aligned): `idle.ico`, `delete.ico`, `copy.ico`, `icon.sys`, and the
**2 MiB project file** `BASLUS-2034000000000` — the whole game, not just a
save slot. Inside the project file (offsets into the decompressed stream):

| region            | offset    | contents                                              |
|-------------------|-----------|-------------------------------------------------------|
| header            | 0x000000  | title `Spheer`, author `Jeremy Kahn`, `,INC.`         |
| section pointers  | 0x000100  | 29-entry monotonic directory                          |
| message text DB   | 0x001000  | **EUC-JP** strings (6,978 extracted; gravity/grip/etc)|
| string tables     | 0x032000  | menus, switches, variables, properties                |
| graphics assets   | 0x03F2A0  | 82 named assets (orb colors, electrodes, warp pads…)  |
| object catalog    | 0x0604C0  | **505 placeable types** `[u32 len][name 17][desc]`    |
| terrain records   | 0x07A3A0  | **56 maps**: 8-color palette + material groups + block list (see below) |
| geometry defs     | 0x09EAE0  | 34 named shapes (blocks, bridges, pyramids, mazes…)   |
| map headers       | 0x0A0B70  | 58 × 80-byte map metadata records                     |
| map placements    | 0x0A3E10  | **57 maps**: `[u32 len=64+8n][name 44][0][1][ffff][map id][ffffffff][u16 n]` then n × `[u16 catalog id][u8 x][u8 y][u8 z][u8 0][u16 0]` |
| event scripts     | 0x0B0F50  | 566 Content/Action events with descriptions           |

**Terrain block records** (the floors/walls/bridges). Each of the 56 records is
found by the signature `ff ff ff ff 32 00`; from there: a `u16` material-group
count, a `u32` block count, an 8×RGB palette, the material groups (34 B each),
then the block list — one `u32` per block:

```
pos   = w & 0xffff        x = pos & 31,  y = (pos >> 5) & 31,  z = pos >> 10
flags = w >> 16           color k = (flags >> 11) & 7  when flags >= 0x800,
                          otherwise "default" (dark floor at z=0, level accent above)
```

Each level's palette carries a signature accent (Level 1 red `b23636`, Level 2
blue, Level 3 green, …). The viewer rebuilds every level from these blocks as
perfect cubes, and the decode is confirmed by the hidden test level **Pyramid!**,
which renders as an actual stepped pyramid.

**Rendering conventions** (matched to the original game with its author):

- The two darkest palette slots (`#000000`, `#101010`) are **invisible collision
  geometry** and are not drawn.
- Neutral blocks (greys and white) are drawn in the **level's accent color**, so
  each level reads as one color plus its white markers. Levels whose own accent
  slot was left grey/white (drafts, hubs, test maps) borrow the accent from their
  `Level N` siblings when those agree on a single color.
- Blocks are unit cubes on a 1-unit grid. The *height* slider exaggerates the z
  axis; its default of 1.0 is true scale (cubes).

Semantic checks that confirm the decode: the Main Area's 8 placements are
exactly `Level 1 Ent … Level 8 Ent` (the warp entrances); Level 4 B places two
rows of `L4 B Bridge` segments plus `L4 B Bridge Sw`; the Instructions map
places the single `Instructions` object.

**Not fully decoded:** the mesh/texture bytes inside the geometry records
(the 34 named shapes) — located but not rendered; terrain comes from the block
lists above, not from those meshes.

## Files

```
Spheer.max            the original PS2 memory-card save (the source data)
index.html            the viewer (self-contained, ~0.9 MB)
data.json             full extraction (~0.85 MB: maps, terrain, placements, catalog, events, text)
tools/extract.py      .max -> LZAri -> project -> data.json
tools/build.py        inlines data.json into index.html
tools/lzari.py        LZAri codec (Ross Ridge, mymc — public domain)
tools/index.template.html   viewer source template
```
