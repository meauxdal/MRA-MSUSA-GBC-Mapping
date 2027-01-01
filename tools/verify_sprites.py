"""Check export_sprites.py against the game running in PyBoy.

1. Every exported sheet is re-rendered from the ROM and must match its
   manifest hash. GIF frames must match the same RGBA cells.
2. The game's own OAM is compared with the ROM tables. Savestates are not part
   of the repository, so this step reads whatever local/research/mra/*.state
   files exist (town and Pluto scenes) and then walks Mickey in each direction
   from the first state that has him. A live frame matches a ROM frame when the
   OAM entries (relative position, attribute), their tile ids (2i, 2i+1) and
   the VRAM tile bytes all equal the table, and the OBJ palettes in use equal
   the ROM palette set.
"""
import hashlib
import io
import json
import sys
from PIL import ImageChops, ImageSequence
from maps import ROOT, read_rom
import export_sprites as sprites

sys.path.insert(0, str(ROOT/"local/tools/python"))
from pyboy import PyBoy


def table_frames(rom):
    frames=[]
    for stem, _, tables in sprites.SHEETS:
        for bank, address in tables:
            for frame in sprites.read_table(rom, bank, address):
                frame["stem"]=stem
                frames.append(frame)
    return frames


def check_sheets(rom):
    manifest=json.loads((ROOT/"images/sprites/MRA/manifest.json").read_text())
    bad=0
    assert len(manifest)==len(sprites.SHEETS)
    for entry, (stem, _, tables) in zip(manifest, sprites.SHEETS):
        assert entry["name"]==stem.replace("_", " ")
        palettes=sprites.read_palettes(rom, stem)
        pair=sprites.character_pair(stem)
        assert entry.get("palette_0_1")==(f"0x{pair:06x}" if pair else None)
        frames=[]
        seen=set()
        for bank, address in tables:
            for frame in sprites.read_table(rom, bank, address):
                key=sprites.frame_key(rom, frame)
                if key not in seen:
                    seen.add(key)
                    frames.append(frame)
        image, cells, _=sprites.sheet(rom, palettes, frames)
        path=ROOT/"images/sprites/MRA"/entry["file"]
        ok=(len(frames)==len(entry["frames"])
            and hashlib.sha256(path.read_bytes()).hexdigest()==entry["sha256"]
            and image.tobytes()==sprites.Image.open(path).convert("RGBA").tobytes())
        preview=ROOT/"images/thumbs/MRA_sprites"/path.name
        size=tuple(2*n for n in cells[0].size)
        with sprites.Image.open(preview) as still:
            ok &= still.convert("RGBA")==cells[0].resize(size, sprites.Image.NEAREST)
        if "gif" in entry:
            with sprites.Image.open(preview.with_suffix(".gif")) as animation:
                ok &= animation.n_frames==len(cells)
                for cell, frame in zip(cells, ImageSequence.Iterator(animation)):
                    ok &= frame.convert("RGBA").tobytes()==cell.resize(
                        size, sprites.Image.NEAREST).tobytes()
                    ok &= frame.info["duration"]==100
            with sprites.Image.open(path.with_suffix(".gif")) as animation:
                ok &= animation.n_frames==len(cells)
                for cell, frame in zip(cells, ImageSequence.Iterator(animation)):
                    ok &= frame.convert("RGBA").tobytes()==cell.tobytes()
                    ok &= frame.info["duration"]==100
        if not ok:
            bad+=1
            print("MISMATCH", entry["file"])
    print(f"sheets: {len(manifest)-bad}/{len(manifest)} match the ROM")
    return bad


def live(p):
    m=p.memory
    sprites_=[]
    for i in range(40):
        y, x, tile, attr=(m[0xfe00+i*4+k] for k in range(4))
        if 0<y<160 and 0<x<168:
            sprites_.append((y, x, tile, attr))
    palette=[]
    for i in range(64):
        m[0xff6a]=i
        palette.append(m[0xff6b])
    vram=[bytes(m[b, 0x8000:0x9800]) for b in (0, 1)]
    return sprites_, bytes(palette), vram


def match(rom, frames, state):
    sprites_, palette, vram=state
    if not sprites_:
        return None
    y0, x0, t0, _=sprites_[0]
    for frame in frames:
        entries=frame["entries"]
        if len(entries)!=len(sprites_):
            continue
        ok=True
        for i, ((dy, dx, attr), (y, x, tile, live_attr)) in enumerate(
                zip(entries, sprites_)):
            if (attr!=live_attr or tile!=t0+2*i
                    or (y-y0)&255!=(sprites.signed(dy)-sprites.signed(entries[0][0]))&255
                    or (x-x0)&255!=(sprites.signed(dx)-sprites.signed(entries[0][1]))&255):
                ok=False
                break
            bank=attr>>3&1
            data=rom[frame["data"]+i*32:frame["data"]+i*32+32]
            if vram[bank][tile*16:tile*16+32]!=data:
                ok=False
                break
        if ok:
            expected=sprites.palette_bytes(rom, frame["stem"])
            for _, _, _, attr in sprites_:
                p=attr&7
                if palette[p*8:p*8+8]!=expected[p*8:p*8+8]:
                    return (frame, False)
            return (frame, True)
    return None


def check_rendered(p, rom, frames, walker):
    """Compare opaque pixels with PyBoy, independently of our OAM draw order."""
    seen=set()
    for i, character in enumerate(sprites.CHARACTERS):
        railway=character=="Casey_Jr"
        for direction in ([None] if railway else ["down", "right", "up"]):
            p.load_state(io.BytesIO(walker.read_bytes()))
            if railway:
                # Let the railway entry point select the character and fade.
                p.memory[0xc1a9]=1
                p.register_file.PC=0x3817
                p.tick(100, False)
            else:
                p.memory[0xc12f]=0x80|i
                p.register_file.PC=0xc20e
                p.tick(24, False)
                p.button_press(direction)
            for _ in range(65):
                # Disable scenery priority. The next screen uses this OAM.
                p.memory[0xff40]&=0xfe
                objects, palette, vram=live(p)
                objects=[o for o in objects if o[3]&8]  # omit railway smoke
                result=match(rom, frames, (objects, palette, vram))
                p.tick(1, True)
                if not result:
                    continue
                frame, correct=result
                stem=frame["stem"]
                key=(stem, frame["index"])
                if key in seen or not (stem==character or stem.startswith(character+"_Walk_")):
                    continue
                assert correct, key
                image, _, (w, h, ax, ay)=sprites.sheet(
                    rom, sprites.read_palettes(rom, stem), [frame])
                dy, dx, _=frame["entries"][0]
                x=objects[0][1]-8-sprites.signed(dx)-ax
                y=objects[0][0]-16-sprites.signed(dy)-ay
                screen=p.screen.image.crop((x, y, x+w, y+h))
                mask=image.getchannel("A")
                # Sheets retain the whole train, even on overfull scanlines.
                for row in range(h):
                    if sum(oy-16<=y+row<oy for oy, *_ in objects)>10:
                        mask.paste(0, (0, row, w, row+1))
                diff=ImageChops.difference(image, screen).convert("RGB")
                assert not ImageChops.multiply(diff, mask.convert("RGB")).getbbox(), key
                seen.add(key)
            if direction:
                p.button_release(direction)
                p.tick(2, False)
    print(f"rendered: {len(seen)} distinct walking and railway frames matched")
    expected={(f["stem"], f["index"]) for f in frames
              if "_Walk_" in f["stem"] or f["stem"]=="Casey_Jr"}
    if expected-seen:
        print("unseen frames:", sorted(expected-seen))
    return len(expected-seen)


def main():
    rom=read_rom("mra")
    failures=check_sheets(rom)
    states=sorted((ROOT/"local/research/mra").glob("*.state"))
    if not states:
        print("no savestates in local/research/mra: emulator check skipped")
        return failures
    frames=table_frames(rom)
    rom_path=next((ROOT/"local").glob("*Racing Adventure*.gbc"))
    p=PyBoy(str(rom_path), window="null", sound_emulated=False,
            ram_file=io.BytesIO(bytes(128*1024)), log_level="ERROR")
    p.set_emulation_speed(0)
    hits, misses, palette_bad=set(), [], 0
    walker=None
    for path in states:
        p.load_state(path.open("rb"))
        p.tick(30, False)
        state=live(p)
        if not state[0]:
            continue
        result=match(rom, frames, state)
        if result is None:
            misses.append(path.name)
            continue
        hits.add((result[0]["table"], result[0]["index"]))
        palette_bad+=not result[1]
        if walker is None and result[0]["table"].startswith("6d:7"):
            walker=path
    print(f"states: {len(hits)} distinct ROM frames seen in OAM; "
          f"no ROM match for: {', '.join(misses) or 'none'}")
    if walker:
        # Replay the town fade-in from the saved WRAM code. Reading OBJ
        # colours during the fade would disturb its auto-increment index.
        for i, character in enumerate(sprites.CHARACTERS):
            p.load_state(io.BytesIO(walker.read_bytes()))
            p.memory[0xc12f]=0x80|i
            p.register_file.PC=0xc20e
            p.tick(24, False)
            if live(p)[1]!=sprites.palette_bytes(rom, character):
                print("fade palette mismatch:", character)
                palette_bad+=1
        print(f"town fade: checked {len(sprites.CHARACTERS)} character palettes")
        walked=set()
        p.load_state(walker.open("rb"))
        p.tick(10, False)
        for button in ("down", "left", "up", "right"):
            p.button_press(button)
            for _ in range(60):
                p.tick(1, False)
                result=match(rom, frames, live(p))
                if result:
                    walked.add((result[0]["table"], result[0]["index"]))
                    palette_bad+=not result[1]
            p.button_release(button)
            p.tick(5, False)
        print(f"walking from {walker.name}: {len(walked)} distinct ROM frames seen")
        failures+=len(walked)<40
        failures+=check_rendered(p, rom, frames, walker)
    failures+=palette_bad
    print(f"palette mismatches: {palette_bad}")
    p.stop(save=False)
    print("OK" if not failures else f"FAILED ({failures})")
    return failures


if __name__=="__main__":
    sys.exit(1 if main() else 0)
