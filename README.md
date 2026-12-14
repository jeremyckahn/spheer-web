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

## Reverse-engineering process

The entire decode lives in `tools/extract.py` (pure Python 3, no third-party
dependencies — the only vendored code is Ross Ridge's LZAri codec). This section
walks through how the format was recovered from `Spheer.max` alone, so the same
approach can be applied to other PS2-era game saves.

### Step 1 — Identify the container

The file opens with the ASCII magic `Ps2PowerSave`: this is the PS2 memory-card
save container (the `.max` files handled by Ross Ridge's *mymc* / PS2 Save
Tools). Its 92-byte header is little-endian:

```
0x00  char[12]  magic "Ps2PowerSave"
0x0C  u32       CRC32 of the payload
0x10  char[32]  directory name        → "BASLUS-2034000000000"
0x30  char[32]  icon/sys name         → "RPG MAKER2(0)   Spheer   /Jeremy"
0x50  u32       clen   — compressed size (runs 4 bytes long; see Step 2)
0x54  u32       dirlen — number of files in the directory
0x58  u32       length — uncompressed size
0x5C  byte[…]   the compressed directory stream (LZAri)
```

Two clues come for free: `BASLUS-…` is a North American PS2 product code, and the
icon name gives the game title and author.

### Step 2 — Decompress with LZAri

The payload at `0x5C` carries no recognizable compression magic and its entropy is
a uniform ~7.5 bits/byte — the signature of an arithmetic coder rather than a
literal-format codec like gzip or zlib. Searching for `Ps2PowerSave` turns up
*mymc*, which handles these saves with **LZAri** (Haruhiko Okumura's arithmetic
coder). `tools/lzari.py` is his reference decoder (public domain; pure Python,
with an optional C accelerator it will use if present). One call does it:

```python
stream = lzari.decode(data[0x5C:], header.length)   # → 2,319,592 bytes
```

Header quirk to know: `clen` (0x50) is 4 bytes *larger* than the actual payload,
so decode `data[0x5C:]` and use `length` (0x58) as the target size.

### Step 3 — Unpack the file directory

The decompressed stream is a flat directory, repeated `dirlen` times:

```
u32       length
char[32]  name (NUL-padded)
byte[…]   data (length bytes)
# advance to the next entry with mymc's 16-byte alignment:
off += 36 + length
off  = round_up(off + 8, 16) - 8     # round_up(v,16) == (v+15)//16*16
```

Spheer's directory holds five files: three identical 73,750-byte save-slot icons
(`idle.ico`, `delete.ico`, `copy.ico`), a 964-byte `icon.sys`, and — the prize —
a **2 MiB project file** named `BASLUS-2034000000000`. (`icon.sys` parses with
*mymc*'s `unpack_icon_sys`, re-confirming the title/author.) That 2 MiB file is
not one save slot; it is the *whole game* — every level, object, event and string.

### Step 4 — Map the project file

The rest is heuristic analysis of the 2 MiB blob. Four techniques, used together,
recovered every region:

**(a) String anchoring.** Dump runs of printable ASCII and EUC-JP. Human-readable
strings are breadcrumbs — object names, map names, event names, and a large EUC-JP
message database. Clusters of strings mark where tables live, and the strings
themselves give known-good decode targets. (The text is EUC-JP, *not* Shift-JIS —
whichever decodes to coherent Japanese game terms like くりょく "gravity" and
握力 "grip strength" wins.)

**(b) Length-prefixed chains.** Most tables are `[u32 length][payload]` sequences.
Once one valid record is found (anchored by a known string), chain through the
table: read the length, skip it, repeat. Where padding breaks the chain, a
whole-file scan for plausible `(length, name)` pairs still recovers the records —
this is how the 505-entry object catalog and the 566 event scripts were extracted.

**(c) Signature scanning.** Some regions don't chain at all. For those, search for
a distinctive byte pattern. All 56 terrain records, for example, carry the
signature `ff ff ff ff 32 00` at a fixed offset from the record start — one regex
over the whole file finds every record, and the gap between consecutive signatures
gives each record's bounds.

**(d) Inferring numeric encodings.** With records located, field meanings come from
value distributions and cross-references:
- Placement entries store `(catalog_id, x, y, z)`; `z` is quantized in steps of 4
  over the range 0–240.
- Terrain blocks pack their position into one u16 — `pos = (z<<10) | (y<<5) | x` —
  plus a 16-bit color/flag word. The encoding is confirmed by every decoded
  coordinate landing inside a 32×32 grid with `z` in 0–15.
- Each terrain record carries an 8×RGB palette; slot 3 is the level's accent color.

### Step 5 — Verify semantically

Every hypothesis was checked against game logic before being accepted; this
feedback loop is what makes the process reliable:

- The Main Area's 8 placements decode to exactly `Level 1 Ent … Level 8 Ent` —
  the warp entrances.
- Level 4 B places two rows of `L4 B Bridge` segments plus its switch.
- A hidden test level literally named `Pyramid!` decodes to a block list that
  *renders* as a stepped pyramid.
- The EUC-JP text decodes to coherent game messages (level-complete notices,
  control hints).

If a decode produces nonsense, the hypothesis is wrong — iterate until the data
makes sense *as a game*.

### Putting it together

`tools/extract.py` implements Steps 1–4 and emits `data.json` (all maps, terrain,
catalog, events and text); `tools/build.py` inlines that JSON into
`tools/index.template.html` to produce the self-contained `index.html` viewer,
which re-renders each level from the decoded structures. To redo this for a
similar save: drop in the new `.max`, run `extract.py`, and inspect `data.json`.
The region offsets in the table below are specific to this file, but the
*techniques* — magic → known codec → directory → string/signature anchoring →
semantic checks — generalize to any PS2-era save.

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

## Known limitation: slopes render as steps

The viewer draws terrain as voxel blocks, so elevation changes appear as "stair
steps." In the original game these were smooth **slopes**: the player is a ball
that rolls on continuous surfaces and cannot traverse steps. The author confirms
this, and the RPG Maker 2 engine ships a terrain *slope* tool — slope/peak
parameters, 45° rotation, round-vs-square profiles — documented in the manual
embedded in the game ISO.

The slopes are **not recoverable from the save**. The editor bakes them into the
voxel grid when the project is saved, so no parametric slope data is stored. This
was verified exhaustively:

- The project file contains no slope / ramp / incline / gradient / tilt vocabulary.
- Every active byte of the 2 MiB project file is accounted for — there is no
  hidden region that could hold slope parameters.
- The engine's own block decoder, located in the game ISO's stripped MIPS
  executable, reads the same voxel format recovered here (a packed position plus
  a palette index) — there is no slope field.

Reconstructing smooth slopes from the voxels is therefore an inference, and a hard
one:

1. **The data is ambiguous.** Identical stepped voxels could be a baked smooth
   slope, deliberate stairs, or a terraced plateau, and nothing in the block
   records distinguishes the three. (The 5-bit subtype and the high flag bits were
   both investigated; neither cleanly marks slopes.)
2. **Smoothing fights the blocky look.** Replacing stepped tops with an
   interpolated surface works for large continuous slopes — the hidden *Pyramid!*
   test level renders as a clean pyramid — but the gameplay levels are mostly flat
   or terraced (most neighbouring cells share a height), so there the effect reads
   as softened edges rather than ramps, and the interpolated surface leaves visible
   lips and slivers where it meets flat or wall cells.
3. **The ground truth is locked away.** Learning exactly how the engine rendered
   slopes would mean reversing the stripped, symbol-less MIPS renderer in the game
   ISO — a large effort with no guaranteed payoff.

For now the viewer renders the voxel data faithfully, as blocks. Faithful slope
reconstruction is deferred as an open problem.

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
