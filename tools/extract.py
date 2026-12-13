#!/usr/bin/env python3
"""
Spheer save-file extractor.

Decodes a PS2 memory-card .max save (Ps2PowerSave / LZAri container) from the
RPG-MAKER2-style project format used by "Spheer" (a PS2 3D puzzle game by
Jeremy Kahn), and dumps every level, object catalog, event script and asset
table to JSON.

Usage:
    python3 extract.py /path/to/Spheer.max -o data.json

The .max layout (per Ross Ridge's mymc / ps2save.py):
    0x00  12  magic "Ps2PowerSave"
    0x0C   4  CRC32
    0x10  32  directory name
    0x30  32  icon/sys name
    0x50   4  clen   (compressed payload size incl. +4 quirk)
    0x54   4  dirlen (number of files in the save directory)
    0x58   4  length (uncompressed size)
    0x5C  ...  LZAri-compressed directory stream

The decompressed stream is a flat directory:
    repeat dirlen times: [u32 len][name 32s][data][pad to 16]

The big data file inside is the game project. Its internal layout was
reverse-engineered from the file itself (see README.md).
"""
import argparse
import json
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lzari  # Ross Ridge's LZAri codec (mymc)

MAX_MAGIC = b"Ps2PowerSave"


def round_up(v, m):
    return (v + m - 1) // m * m


def decode_max(path):
    """Return {filename: bytes} for every file in the .max save."""
    data = open(path, "rb").read()
    if data[:12] != MAX_MAGIC:
        raise ValueError("not a Ps2PowerSave .max file")
    magic, crc, dirname, iconsys, clen, dirlen, length = struct.unpack(
        "<12sL32s32sLLL", data[:0x5C])
    payload = data[0x5C:]
    assert len(payload) == clen - 4, (len(payload), clen - 4)
    s = lzari.decode(payload, length, None)
    assert len(s) == length

    files = {}
    off = 0
    for i in range(dirlen):
        (l, name) = struct.unpack("<L32s", s[off:off + 36])
        name = name.split(b"\x00")[0].decode("latin-1")
        files[name] = s[off + 36:off + 36 + l]
        off += 36 + l
        off = round_up(off + 8, 16) - 8
    meta = {
        "dirname": dirname.split(b"\x00")[0].decode("latin-1"),
        "iconsys": iconsys.split(b"\x00")[0].decode("latin-1", "replace"),
        "clen": clen, "dirlen": dirlen, "length": length,
    }
    return files, meta


# ---------------------------------------------------------------- project ---

def sjis(text):
    try:
        return text.decode("shift_jis")
    except Exception:
        return text.decode("latin-1", "replace")


def ascii_at(d, off, maxlen=64):
    m = re.match(rb"([ -~]{2,})\x00", d[off:off + maxlen])
    return m.group(1).decode("ascii") if m else None


def extract_terrain(p, n):
    """Parse the 56 map-environment (terrain) records.

    Returns a list of {name, palette, groups, blocks} where blocks is a list
    of [x, y, z, k]; k is a palette index 0-7, or -1 for "default" blocks
    (the level's accent color when above ground, dark floor at z=0).
    """
    sig = b"\xff\xff\xff\xff\x32\x00"
    sigs = [m.start() for m in re.finditer(re.escape(sig), p[0x7A3A0:0x9DC00])]
    sigs = [s + 0x7A3A0 for s in sigs]
    recs = []
    for i, s in enumerate(sigs):
        rec_start = s - 0x34
        rec_end = (sigs[i + 1] - 0x34) if i + 1 < len(sigs) else 0x9DC00
        name = p[rec_start + 4:rec_start + 36].split(b"\x00")[0]
        try:
            name = name.decode("ascii")
        except Exception:
            name = ""
        gcount = struct.unpack_from("<H", p, s + 6)[0]
        ecount = struct.unpack_from("<I", p, s + 8)[0]
        palette = ["#%02x%02x%02x" % tuple(p[s + 0xD + 3 * j: s + 0x10 + 3 * j])
                   for j in range(8)]
        groups = []
        off = s + 0x3C
        for _ in range(gcount):
            if off + 34 > rec_end:
                break
            g = p[off:off + 34]
            groups.append({
                "type": struct.unpack_from("<H", g, 0)[0],
                "colorA": g[2:10].hex(),
                "a": struct.unpack_from("<I", g, 10)[0],
                "b": struct.unpack_from("<I", g, 14)[0],
                "colorB": g[18:26].hex(),
                "c": g[26:34].hex(),
            })
            off += 34
        # block entries: exactly ecount u32s (skip garbage records like Pyramid!)
        limit = ecount if 0 < ecount < 100000 else 0
        blocks = []
        while off < rec_end - 3 and (limit == 0 or len(blocks) < limit):
            w = struct.unpack_from("<I", p, off)[0]
            off += 4
            pos = w & 0xFFFF
            if pos >= 16384:
                continue
            flags = w >> 16
            k = (flags >> 11) & 7 if flags >= 0x800 else -1
            blocks.append([pos & 31, (pos >> 5) & 31, pos >> 10, k])
        recs.append({"name": name, "off": rec_start, "palette": palette,
                     "groups": groups, "gcount": gcount, "ecount": ecount,
                     "blocks": blocks})
    return recs


def attach_terrain(maps, terrain):
    """Match terrain records to maps by name; add unmatched ones as extra maps."""
    by_name = {t["name"]: t for t in terrain}
    used = set()

    def find(map_name):
        if map_name in by_name:
            return map_name
        for prefix in ("TA Level ", "EH Level "):
            if map_name.startswith(prefix):
                mult = "Mult Level " + map_name[len(prefix):]
                if mult in by_name:
                    return mult
        # variant names: map "Level 2 C" <-> terrain "Level 2 C Draft"
        best = None
        for tname in by_name:
            if tname.startswith(map_name + " "):
                if best is None or len(tname) < len(best):
                    best = tname
        return best

    for m in maps:
        tname = find(m["name"])
        if not tname:
            continue
        # TA/EH arenas share one "Mult Level" terrain record — allow sharing
        shared = tname.startswith("Mult Level ")
        if tname in used and not shared:
            continue
        m["terrain"] = by_name[tname]
        used.add(tname)
    # unmatched terrain records become standalone maps (test/variant levels)
    extra_id = 900
    for t in terrain:
        if t["name"] in used:
            continue
        maps.append({"name": t["name"], "id": extra_id, "off": -1,
                     "placements": [], "terrain": t, "variant": True})
        used.add(t["name"])
        extra_id += 1
    return maps


def extract_project(p):
    """Parse the 2 MB project file inside the save."""
    n = len(p)
    out = {}

    # --- header strings -----------------------------------------------------
    out["meta"] = {
        "title": ascii_at(p, 0x08),
        "subtitle": ascii_at(p, 0x0F),
        "author": ascii_at(p, 0x32),
        "company": ascii_at(p, 0x3E),
        "size": n,
    }

    # --- placement catalog (0x604c0): placeable world-object types ---------
    catalog = []
    off = 0x604C0
    while off < 0x79000:
        (l,) = struct.unpack_from("<I", p, off)
        ok = False
        if 20 <= l <= 0x1000 and off + 4 + l <= n:
            data = p[off + 4:off + 4 + l]
            m = re.match(rb"([ -~]{2,24})\x00", data[:26])
            if m:
                j = len(m.group(0))
                while j < len(data) and data[j] == 0:
                    j += 1
                m2 = re.match(rb"([ -~]{4,})\x00", data[j:j + 96])
                catalog.append({
                    "idx": len(catalog), "name": m.group(1).decode(),
                    "desc": m2.group(1).decode() if m2 else "",
                })
                off += 4 + l
                ok = True
        if not ok:
            off += 4
    out["catalog"] = catalog

    # --- map placement table ------------------------------------------------
    # record: [u32 len=64+8*count][name 44][u32 0][u16 1][u16 ffff]
    #         [u16 map_id][u32 ffffffff][u16 count][count * 8-byte placements]
    # placement: [u16 catalog_id][u8 x][u8 y][u8 z][u8 flags][u16 pad]
    maps = []
    for off in range(0, n - 68):
        (l,) = struct.unpack_from("<I", p, off)
        if not (64 <= l <= 0x2000) or (l - 64) % 8:
            continue
        if off + 4 + l > n:
            continue
        rec = p[off + 4:off + 4 + l]
        name = rec[0:44].split(b"\x00")[0]
        try:
            name = name.decode("ascii")
        except Exception:
            continue
        if len(name) < 2 or not name[0].isalnum():
            continue
        (f0,) = struct.unpack_from("<I", rec, 44)
        (f1,) = struct.unpack_from("<H", rec, 48)
        (f2,) = struct.unpack_from("<H", rec, 50)
        (mid,) = struct.unpack_from("<H", rec, 52)
        (f3,) = struct.unpack_from("<I", rec, 54)
        (count,) = struct.unpack_from("<H", rec, 58)
        if f0 != 0 or f1 != 1 or f2 != 0xFFFF or f3 != 0xFFFFFFFF:
            continue
        if 64 + 8 * count != l:
            continue
        objs = []
        for i in range(count):
            o = rec[60 + 8 * i: 60 + 8 * i + 8]
            (cid,) = struct.unpack_from("<H", o, 0)
            if cid >= len(catalog):
                break
            objs.append({"c": cid, "x": o[2], "y": o[3], "z": o[4],
                         "f": o[5]})
        if len(objs) == count:
            maps.append({"name": name, "id": mid, "off": off,
                         "placements": objs})
    # keep first occurrence of each name (file order is authoritative)
    seen = set()
    out["maps"] = []
    for m in maps:
        if m["name"] in seen:
            continue
        seen.add(m["name"])
        out["maps"].append(m)

    # --- map header table (80-byte records) ---------------------------------
    headers = []
    off = 0xA0B70
    while off + 80 <= n:
        name = ascii_at(p, off + 4, 32)
        if not name:
            break
        (mid,) = struct.unpack_from("<H", p, off + 54)
        headers.append({"name": name, "id": mid,
                        "extra": list(p[off + 56:off + 80])})
        off += 80
    out["map_headers"] = headers

    # --- event scripts (Content/Action records) -----------------------------
    events = []
    for m in re.finditer(rb"(Content|Action)\x00", p[0xB0F50:0xCE000]):
        pos = 0xB0F50 + m.start()
        name = p[pos - 17:pos].split(b"\x00")[0]
        try:
            name = name.decode("ascii")
        except Exception:
            name = ""
        # description: first printable run in the next 64 bytes
        m2 = re.search(rb"([ -~]{6,})\x00", p[pos + 8:pos + 96])
        events.append({
            "idx": len(events), "name": name,
            "type": m.group(1).decode(),
            "desc": m2.group(1).decode() if m2 else "",
        })
    out["events"] = events

    # --- geometry object definitions (0x9eae0-0xa0b42) ----------------------
    # Records don't chain cleanly (variable trailing padding); use a sliding
    # scan for [u32 len][printable name] inside the region.
    objects = []
    last_off = -100
    for off in range(0x9EAE0, 0xA0B50):
        (l,) = struct.unpack_from("<I", p, off)
        if not (32 <= l <= 0x400) or off + 4 + l > 0xA0B70:
            continue
        name = ascii_at(p, off + 4, 32)
        if name and len(name) >= 3 and off - last_off >= 8:
            objects.append({"name": name, "len": l, "off": off})
            last_off = off
    out["objects"] = objects

    # --- graphics asset names (0x3f250-0x56000) -----------------------------
    assets = []
    for off in range(0x3F250, 0x56000):
        (l,) = struct.unpack_from("<I", p, off)
        if not (32 <= l <= 0x4000):
            continue
        name = ascii_at(p, off + 4, 32)
        if name and len(name) >= 3:
            assets.append({"name": name, "len": l, "off": off})
    # dedupe near-duplicates from the sliding scan
    ded = []
    last_off = -100
    for a in assets:
        if a["off"] - last_off >= 8:
            ded.append(a)
            last_off = a["off"]
    out["assets"] = ded

    # --- map environment / terrain records (0x7a3a0-0x9dc00) ---------------
    # 56 records, each found by the signature  ff ff ff ff 32 00  at
    # rec_start+0x34.  Layout from the signature:
    #   +0x00  u32  0xffffffff
    #   +0x04  u16  0x0032
    #   +0x06  u16  material-group count
    #   +0x08  u32  block count
    #   +0x0c  u8   flag
    #   +0x0d  palette: 8 x RGB (3 bytes each)
    #   +0x25  cfg: 8 bytes
    #   +0x2d  15 zero bytes
    #   +0x3c  material groups: count x 34 bytes
    #          [u16 type][8B colorA][u32 a][u32 b][8B colorB][8B c]
    #   then   block entries: count x u32
    #          pos   = w & 0xffff   (x = pos&31, y = (pos>>5)&31, z = pos>>10)
    #          flags = w >> 16      (color k = (flags>>11)&7 when flags>=0x800)
    out["terrain"] = extract_terrain(p, n)

    # --- message/text database (EUC-JP strings) -----------------------------
    msgs = []
    for m in re.finditer(
            rb"(?:(?:[\xa1-\xfe][\xa1-\xfe]|[\x20-\x7e]){4,})\x00",
            p[0x1000:0x32000]):
        s = m.group(0)[:-1]
        try:
            t = s.decode("euc_jp")
        except Exception:
            continue
        t = t.replace("\x00", "").strip()
        if len(t) >= 3:
            msgs.append({"off": 0x1000 + m.start(), "text": t})
    # dedupe while keeping order
    seen_m = set()
    ded = []
    for mm in msgs:
        if mm["text"] not in seen_m:
            seen_m.add(mm["text"])
            ded.append(mm)
    out["messages"] = ded

    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("maxfile")
    ap.add_argument("-o", "--output", default="data.json")
    args = ap.parse_args()

    files, meta = decode_max(args.maxfile)
    print("save directory:", meta["dirname"], "|", meta["iconsys"])
    for name, blob in files.items():
        print(f"  {name}: {len(blob)} bytes")

    proj_name = max(files, key=lambda k: len(files[k]))
    project = extract_project(files[proj_name])
    project["save"] = meta
    attach_terrain(project["maps"], project["terrain"])
    n_terrain = len(project["terrain"])
    del project["terrain"]  # terrain now lives on each map; avoid duplication

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(project, f, ensure_ascii=False, separators=(",", ":"))

    print(f"\nwrote {args.output}")
    print(f"  maps:                 {len(project['maps'])}")
    print(f"  map headers:          {len(project['map_headers'])}")
    print(f"  catalog entries:      {len(project['catalog'])}")
    print(f"  events:               {len(project['events'])}")
    print(f"  geometry objects:     {len(project['objects'])}")
    print(f"  graphics assets:      {len(project['assets'])}")
    print(f"  terrain records:      {n_terrain}")
    print(f"  messages:             {len(project['messages'])}")
    total = sum(len(m["placements"]) for m in project["maps"])
    print(f"  total placements:     {total}")
    tb = sum(len(m.get("terrain", {}).get("blocks", [])) for m in project["maps"])
    with_t = sum(1 for m in project["maps"] if m.get("terrain"))
    print(f"  maps with terrain:    {with_t}  ({tb} terrain blocks)")


if __name__ == "__main__":
    main()
