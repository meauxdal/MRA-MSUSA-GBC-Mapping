"""Extract level-ground race vehicles and drivers from both GBC ROMs."""
import hashlib
import json

from PIL import Image

from export_sprites import draw, gif, signed
from maps import ROOT, be16, far, read_rom

DEST = ROOT / "images/karts"
SIZE = 48
ORIGIN = (24, 20)
DIRECTIONS = {"mra": 32, "msusa": 24}
DRIVERS = ("Mickey", "Minnie", "Donald", "Daisy", "Goofy", "Pete")
MRA_VEHICLES = ("Car1", "Boat1", "Car2", "Boat2", "Car3", "Boat3", "Car4", "Boat4", "Hovercar")


def variants(game):
    if game == "mra":
        for vehicle, body in enumerate(MRA_VEHICLES):
            for driver, character in enumerate(DRIVERS[:5]):
                yield f"{character}_{body}", driver, vehicle, 0
        for slot in range(1, 4):
            yield f"Goon{slot}_Car1", 6, 0, slot
    else:
        for driver, character in enumerate(DRIVERS):
            yield f"{character}_Car", driver, 0, 0


def palettes(game, driver, slot):
    if game == "mra":
        head = (0, 9, 10, 11, 8, 0, 7)[driver]
        return {2 if slot else 0: 0xadd0 + 8*head,
                (1, 3, 5, 6)[slot]: 0xade8 + 8*slot, 4: 0xade0}
    # Player's car uses slot 3 (driver 4 in the Los Angeles sample).
    return {0: 0xbc10 + 8*(0, 2, 3, 4, 1, 5)[driver], 3: 0xbc18, 4: 0xbc40}


def layers(rom, game, driver, vehicle, slot, heading):
    n = DIRECTIONS[game]
    base = (0x80 if game == "mra" else 0x60) * 0x4000
    mirror = heading > n//2
    index = n-heading if mirror else heading
    if game == "mra":
        at = (0x2204 if slot else 0x21f0) + 2*vehicle
        body = int.from_bytes(rom[at:at+2], "little")
    else:
        body = 0x400c
    head = be16(rom, base + 2*driver)
    # Pitch index 3, neutral driver pose 1. Each table starts with the
    # bank of the cumulative offset lists. Later objects have priority.
    parts = [("body", body+6, (1, 3, 5, 6)[slot] if game == "mra" else 3, 8),
             ("driver", head+2, 2 if slot else 0, 0)]
    if driver in (2, 3):
        parts.insert(1 if game == "mra" else 2, ("detail", head+20, 4,
                                                  104 if game == "mra" or driver == 2 else 106))
    for name, pointer, palette, tile in parts:
        table = base + be16(rom, base+pointer-0x4000) - 0x4000
        record = table + 1 + 6*index
        count = rom[record]
        if not count:
            continue
        offsets = rom[table]*0x4000 + be16(rom, record+4) - 0x4000
        x, y = (-7 if mirror else 0), 0
        entries = []
        for i in range(count):
            dx, dy = rom[offsets+2*i:offsets+2*i+2]
            x += -signed(dx) if mirror else signed(dx)
            y += signed(dy)
            entries.append((y, x, palette | (32 if mirror else 0)))
        yield dict(part=name, record=record, data=far(rom, record+1),
                   offsets=offsets, tile=tile+26*slot, entries=entries)


def draw_parts(rom, game, driver, slot, parts, cell, eligible=None):
    colors = {}
    for pal, start in palettes(game, driver, slot).items():
        colors[pal] = []
        for pos in range(start, start+8, 2):
            word = int.from_bytes(rom[pos:pos+2], "little")
            colors[pal].append(tuple(((word >> shift) & 31)*8 for shift in (0, 5, 10)))
    for part in parts:
        for i, entry in enumerate(part["entries"]):
            if eligible is not None and part["tile"]+2*i not in eligible:
                continue
            y, x, _ = entry
            if not (0 <= x+ORIGIN[0] <= SIZE-8 and 0 <= y+ORIGIN[1] <= SIZE-16):
                raise ValueError((game, driver, part["record"], x, y))
            piece = dict(data=part["data"]+32*i, entries=[entry])
            draw(rom, colors, piece, cell, 0, 0, *ORIGIN)


def render(rom, game, driver, vehicle, slot, heading):
    cell = Image.new("RGBA", (SIZE, SIZE))
    parts = list(layers(rom, game, driver, vehicle, slot, heading))
    draw_parts(rom, game, driver, slot, parts, cell)
    return cell, parts


def main():
    for game, count in DIRECTIONS.items():
        folder = DEST / game.upper()
        folder.mkdir(parents=True, exist_ok=True)
        rom = read_rom(game)
        sheets = {}
        for stem, driver, vehicle, slot in variants(game):
            sheet = Image.new("RGBA", (8*SIZE, count//8*SIZE))
            cells, records = [], []
            for h in range(count):
                cell, parts = render(rom, game, driver, vehicle, slot, h)
                sheet.paste(cell, (h%8*SIZE, h//8*SIZE))
                cells.append(cell.resize((144, 144), Image.Resampling.NEAREST))
                records.append({p["part"]: p["record"] for p in parts})
            sheet.save(folder / (stem+".png"))
            gif(cells, folder / (stem+".gif"))
            hashes = {f.name: hashlib.sha256(f.read_bytes()).hexdigest()
                      for f in (folder/(stem+".png"), folder/(stem+".gif"))}
            sheets[stem] = dict(driver=driver, vehicle_id=vehicle//2, mode=vehicle%2, slot=slot,
                                palettes=palettes(game, driver, slot), records=records, sha256=hashes)
        manifest = dict(cell=SIZE, anchor=ORIGIN, columns=8, gif_size=144, sheets=sheets)
        (folder/"manifest.json").write_text(json.dumps(manifest, indent=2)+"\n")
        print(game, len(sheets), "sheets and GIFs")


if __name__ == "__main__":
    main()
