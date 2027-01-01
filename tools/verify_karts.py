"""Check sheets against ROM drawing code and optionally two live races."""
import argparse
import hashlib
import io
import json

from PIL import Image, ImageSequence

from emulator import Machine, PyBoy
from export_karts import DEST, DIRECTIONS, ORIGIN, SIZE, draw_parts, palettes, render, variants
from maps import CONFIG, ROOT, courses, read_rom, render_tiles


def check_call(machine, game, driver, vehicle, slot, heading, parts, transfers):
    m = machine.p.memory
    mr = game == "mra"
    base = 0xc000 + slot*256
    tile = 26*slot
    # Isolate the renderer. Clear cached record pointers to force both uploads.
    m[base:base+256] = [0]*256
    fields = {0x14: heading, 0x16: vehicle%2, 0x1a: driver, 0x1b: vehicle//2,
              0x1d: 128, 0x1e: 2, 0x3b: 88, 0x3c: 88, 0x3e: tile*16%256,
              0x3f: 128+tile//16, 0x40: tile, 0x42: 1, 0x46: 2 if slot else 0,
              0x48: (tile+8)*16%256, 0x49: 128+(tile+8)//16, 0x4a: tile+8,
              0x50: (1, 3, 5, 6)[slot] if mr else 3}
    for offset, value in fields.items():
        m[base+offset] = value
    cursor = 0xc661 if mr else 0xffcf
    m[cursor] = 160
    m[0xff9d] = base >> 8
    m[0xffc9] = 0xc5
    m[0xc65f] = 60
    m[0xc637] = 255
    m[0xc636] = 163
    m[0xc65d] = driver if driver in (2, 3) else 0
    for addr, first in ((0xffd2, 104), (0xc657, 104), (0xffc2, 106)):
        m[addr] = first
        m[addr+1] = first*16%256
        m[addr+2] = 128+first//16
    transfers.clear()
    machine.call(1, 0xc2b if mr else 0x8aa, 2)
    expected = []
    sources = []
    for part in parts:
        entries = part["entries"]
        sources.append((part["data"], part["tile"], len(entries)*2))
        for i, (y, x, attr) in enumerate(entries):
            expected.append((88+y, 88+x, part["tile"]+2*i, attr))
    assert sorted(transfers) == sorted(sources), (transfers, sources)
    actual = bytes(m[0xc500+m[cursor]:0xc5a0])
    assert actual == bytes(v for row in reversed(expected) for v in row), (actual.hex(), expected)


def check_palettes(machine, rom, game, driver, slot):
    m = machine.p.memory
    m[0xc6f9] = 0
    m[0xc01a] = driver if not slot else 0
    m[0xc31a] = 4
    machine.call(2, 0x42d8 if game == "mra" else 0x4367, 2)
    for pal, start in palettes(game, driver, slot).items():
        rgb = []
        for pos in range(start, start+8, 2):
            word = int.from_bytes(rom[pos:pos+2], "little")
            rgb.extend(((word >> shift) & 31)*(1 if game == "mra" else 8)
                       for shift in (0, 5, 10))
        addr = 0xcca0+12*pal
        assert list(m[addr:addr+12]) == rgb, (game, driver, pal)


def check_game(game):
    rom = read_rom(game)
    folder = DEST / game.upper()
    manifest = json.loads((folder/"manifest.json").read_text())
    assert manifest["cell"] == SIZE and manifest["anchor"] == list(ORIGIN)
    assert manifest["columns"] == 8 and manifest["gif_size"] == 144
    sheets = manifest["sheets"]
    assert set(sheets) == {v[0] for v in variants(game)}
    machine = Machine(game)
    transfers = []

    def capture(_):
        reg = machine.p.register_file
        transfers.append(((reg.D-1)*16384+reg.HL, ((reg.B-128)*256+reg.C)//16, reg.E))

    try:
        machine.reset()
        machine.p.memory[0xc000:0xc700] = [0]*0x700
        machine.p.hook_register(0, 0x1477 if game == "mra" else 0x10e5, capture, None)
        for stem, driver, vehicle, slot in variants(game):
            if vehicle == 0:
                check_palettes(machine, rom, game, driver, slot)
            meta = sheets[stem]
            assert (meta["driver"], meta["vehicle_id"], meta["mode"], meta["slot"]) == (
                driver, vehicle//2, vehicle%2, slot)
            assert meta["palettes"] == {str(k): v for k, v in palettes(game, driver, slot).items()}
            assert set(meta["sha256"]) == {stem+".png", stem+".gif"}
            for name, digest in meta["sha256"].items():
                assert hashlib.sha256((folder/name).read_bytes()).hexdigest() == digest
            with Image.open(folder/(stem+".png")) as sheet, Image.open(folder/(stem+".gif")) as gif:
                assert sheet.size == (8*SIZE, DIRECTIONS[game]//8*SIZE)
                assert gif.size == (144, 144) and gif.n_frames == DIRECTIONS[game]
                for h, frame in enumerate(ImageSequence.Iterator(gif)):
                    cell, parts = render(rom, game, driver, vehicle, slot, h)
                    x, y = h%8*SIZE, h//8*SIZE
                    assert sheet.crop((x, y, x+SIZE, y+SIZE)).tobytes() == cell.tobytes()
                    assert frame.convert("RGBA").tobytes() == cell.resize((144, 144), 0).tobytes()
                    assert meta["records"][h] == {p["part"]: p["record"] for p in parts}
                    try:
                        check_call(machine, game, driver, vehicle, slot, h, parts, transfers)
                    except AssertionError as exc:
                        raise AssertionError((game, stem, h, exc)) from exc
    finally:
        machine.close()
    print(game, len(sheets), "sheets and GIFs,", len(sheets)*DIRECTIONS[game], "ROM calls")


def track_window(game, rom, m):
    course = next(c for c in courses(game, rom) if c.index == (2 if game == "mra" else 0))
    wx = m[0xc001]+256*m[0xc002]
    wy = m[0xc004]+256*m[0xc005]
    left, top = wx-ORIGIN[0], wy-ORIGIN[1]
    pairs = course.tile_pairs()
    graphics, _ = course.graphics()
    window = bytearray()
    for y in range(top//8, top//8+7):
        for x in range(left//8, left//8+7):
            addr = 0x9800 + y%32*32 + x%32
            i = (y*course.width*4+x)*2
            tile, attr = pairs[i:i+2]
            assert (m[0, addr], m[1, addr]) == (tile, attr)
            bank = (attr >> 3) & 1
            src = tile*16
            dst = 0x9000+src if tile < 128 else 0x8000+src
            assert bytes(m[bank, dst:dst+16]) == graphics[bank][src:src+16]
            window.extend((tile, attr))
    bg = render_tiles(7, 7, window, graphics, course.palette())
    return bg.crop((left%8, top%8, left%8+SIZE, top%8+SIZE)).convert("RGBA")


def check_race(game):
    mr = game == "mra"
    state = ROOT/"local/research"/game/("race.state" if mr else "race_la.state")
    rom = read_rom(game)
    path = next((ROOT/"local").glob(CONFIG[game]["pattern"]))
    p = PyBoy(str(path), window="null", sound_emulated=False,
              ram_file=io.BytesIO(bytes(131072)), log_level="ERROR")
    m = p.memory
    samples = []

    def before_hud(_):
        samples.append(bytes(m[0xfe00:0xfea0]))

    try:
        p.set_emulation_speed(0)
        with state.open("rb") as f:
            p.load_state(f)
        p.hook_register(0, 0x1202 if mr else 0xed8, before_hud, None)
        p.tick(3, True)
        oam = samples[-1]
        assert any(oam) and not any(m[0xfe00:0xfea0])
        vehicle = 2*m[0xc01b]+m[0xc016]
        driver = m[0xc01a]
        cell, parts = render(rom, game, driver, vehicle, 0, m[0xc014])
        ax, ay = m[0xc03b], m[0xc03c]
        for part in parts:
            for i, (dy, dx, attr) in enumerate(part["entries"]):
                tile = part["tile"]+2*i
                row = bytes([ay+dy, ax+dx, tile, attr])
                assert row in [oam[j:j+4] for j in range(0, 160, 4)]
                src, dst = part["data"]+32*i, 0x8000+16*tile
                assert rom[src:src+32] == bytes(m[0, dst:dst+32])
        for pal, pos in palettes(game, driver, 0).items():
            for i in range(8):
                m[0xff6a] = pal*8+i
                assert m[0xff6b] == rom[pos+i]
        # Recompose each scanline using only the first ten eligible objects.
        screen = p.screen.image
        background = track_window(game, rom, m)
        visible = clipped = 0
        for y in range(SIZE):
            sy = ay-16+y-ORIGIN[1]
            eligible = [oam[j+2] for j in range(0, 160, 4) if oam[j]-16 <= sy < oam[j]]
            line = cell
            if len(eligible) > 10:
                line = Image.new("RGBA", cell.size)
                draw_parts(rom, game, driver, 0, parts, line, eligible[:10])
            for x in range(SIZE):
                sx = ax-8+x-ORIGIN[0]
                pixel = line.getpixel((x, y))
                if pixel[3]:
                    assert pixel == screen.getpixel((sx, sy)), (sx, sy)
                    visible += 1
                else:
                    assert background.getpixel((x, y)) == screen.getpixel((sx, sy)), (sx, sy)
                    if cell.getpixel((x, y))[3]:
                        clipped += 1
        assert (visible, clipped) == (357, 3 if mr else 0)
        print(game, visible, "visible player pixels matched,", clipped, "clipped")
    finally:
        p.stop(save=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--races", action="store_true", help="also check local race states")
    args = parser.parse_args()
    for game in DIRECTIONS:
        check_game(game)
        if args.races:
            check_race(game)
