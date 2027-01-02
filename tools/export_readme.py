"""Write README thumbnails and the per-set map tables.

Reads the exported maps and their manifests, writes small thumbnails to
images/thumbs/, and replaces each generated table in README.md. A table sits
between "<!-- table:NAME -->" and "<!-- /table -->"; the prose around it is
hand-written. Run after all the export tools.
"""
import html
import json
from pathlib import Path
from urllib.parse import quote
from PIL import Image
from export_sprites import gif as save_gif
from maps import ROOT

IMG = ROOT/"images"
THUMBS = IMG/"thumbs"
BOX = (180, 180)    # thumbnail bounds; four per row fits GitHub's page width
PER_ROW = 4


def link(path, text):
    return f'<a href="{quote(path.relative_to(ROOT).as_posix())}">{text}</a>'


def thumb(src, set_name):
    """Write a thumbnail of src and return its path."""
    dst = THUMBS/set_name/(src.stem+".png")
    dst.parent.mkdir(parents=True, exist_ok=True)
    im = Image.open(src).convert("RGB")
    im.thumbnail(BOX, Image.LANCZOS)
    im.save(dst, optimize=True)
    return dst


def cell(name, src, set_name, links):
    """One table cell: linked thumbnail, name, then the file links."""
    t = thumb(src, set_name)
    w, h = Image.open(t).size
    img = (f'<img src="{quote(t.relative_to(ROOT).as_posix())}" '
           f'width="{w}" height="{h}" alt="{html.escape(name)}">')
    files = " · ".join(link(p, text) for text, p in links)
    return (f'<td align="center" valign="top">{link(src, img)}<br>'
            f"{html.escape(name)}<br><sub>{files}</sub></td>")


def table(cells, columns=PER_ROW):
    rows = [cells[i:i+columns] for i in range(0, len(cells), columns)]
    body = "\n".join("<tr>\n" + "\n".join(r) + "\n</tr>" for r in rows)
    return f"<table>\n{body}\n</table>"


def manifest(folder):
    entries = json.loads((folder/"manifest.json").read_text())
    return sorted(entries, key=lambda e: e["file"])


def courses(game):
    static = IMG/"reconstructed"/game
    animated = IMG/"animated"/game
    cells = []
    for e in manifest(static):
        src = static/e["file"]
        links = [("PNG", src)]
        gif = animated/(src.stem+".gif")
        if gif.exists():
            links.append(("GIF", gif))
        cells.append(cell(e["name"], src, f"{game}_courses", links))
    return cells


def terrain(game):
    folder = IMG/"terrain"/game
    cells = []
    for e in manifest_terrain(folder):
        files = {k: folder/v["file"] for k, v in e["files"].items()}
        links = [(k.capitalize(), files[k])
                 for k in ("regions", "boundaries") if k in files]
        cells.append(cell(e["name"], files["regions"], f"{game}_terrain",
                          links))
    return cells


def manifest_terrain(folder):
    entries = json.loads((folder/"manifest.json").read_text())
    return sorted(entries, key=lambda e: e["files"]["regions"]["file"])


def hubs():
    folder = IMG/"reconstructed/MRA_hubs"
    return [cell(e["name"], folder/e["file"], "MRA_overworld",
                 [("PNG", folder/e["file"])]) for e in manifest(folder)]


def arenas():
    folder = IMG/"reconstructed/MSUSA_extras"
    cells = []
    for e in manifest(folder):
        name = e["name"].split(": ", 1)[1].capitalize()
        raw = folder/e["file"]
        rec = e.get("reconstruction")
        src, links = raw, [("PNG", raw)]
        if e["index"] == 23:
            links.append(("Desert Reconstruction", folder/"23_Desert_Arena.png"))
            links.append(("City Reconstruction", folder/rec["filename"]))
        elif rec:
            links.append(("Reconstruction", folder/rec["filename"]))
        cells.append(cell(f"{e['index']}: {name}", src, "MSUSA_arenas",
                          links))
    return cells


def screens(group):
    folder = IMG/"screens"/group
    cells = []
    alt = folder/"alt_language"
    alts = manifest(alt) if (alt/"manifest.json").exists() else []
    entries = manifest(folder)
    if group == "MRA_cutscenes":
        # Show the opening in playback order, then keep the remaining file order.
        opening = (
            "Title Screen", "Pete's Mansion", "Mansion Door", "Pete Using Spyglass",
            "Opening Hills", "Mansion Window", "Opening Group", "Pete's Gang",
            "Pete's Gang Driving", "Pete's Dust", "Wrecked Parade",
            "Pluto and Mickey", "Pete's Note", "Mickey Oh No",
        )
        rank = {name: i for i, name in enumerate(opening)}
        entries.sort(key=lambda e: rank.get(e["name"], len(opening)))
    for e in entries:
        links = [("PNG", folder/e["file"])]
        clean = folder/"no_caption"/e["file"]
        if clean.exists():
            links.append(("No caption", clean))
        links += [(a["name"], alt/a["file"]) for a in alts
                  if a["replaces"] == e["name"]]
        cells.append(cell(e["name"], folder/e["file"], group, links))
    return cells


def dig():
    folder = IMG/"screens"/"MRA_dig"
    cells = []
    for e in manifest(folder):
        links = [("PNG", folder/e["file"])]
        gif = folder/e["gif"] if "gif" in e else None
        if gif and gif.exists():
            links.append(("GIF", gif))
        cells.append(cell(e["name"], folder/e["file"], "MRA_dig", links))
    return cells


def sheet_preview(sheet, set_name, width, height, columns, count, start=0):
    """Keep the static thumbnail and render moving previews at 2x pixel size."""
    dst = THUMBS/set_name/sheet.name
    dst.parent.mkdir(parents=True, exist_ok=True)
    frames = []
    with Image.open(sheet) as image:
        for i in range(count):
            row, col = divmod((start+i) % count, columns)
            x, y = col*width, row*height
            frame = image.crop((x, y, x+width, y+height))
            frames.append(frame.resize((width*2, height*2), Image.NEAREST))
    frames[0].save(dst, optimize=True)
    if count > 1:
        dst = dst.with_suffix(".gif")
        save_gif(frames, dst)
    return dst


def sprites():
    """Play only sheets identified as animations in the manifest."""
    folder = IMG/"sprites"/"MRA"
    cells = []
    entries = manifest(folder)
    # Arrange the gallery independently of the numbered downloads.
    order = (
        "Pluto Walk Front", "Pluto Walk Side", "Pluto Walk Back", "Pluto Stills",
        "Pluto Dig Front", "Pluto Dig Side", "Pluto Dig Back", "Pluto Scratch",
        "Goon Walk Front", "Goon Walk Side", "Goon Walk Back", "Casey Jr",
    )
    group = {e["name"]: e for e in entries if e["name"] in order}
    entries = [e for e in entries if e["name"] not in group]
    first_item = next(i for i, e in enumerate(entries) if e["name"] == "Nut")
    entries[first_item:first_item] = [group[name] for name in order]
    for e in entries:
        sheet = folder/e["file"]
        w, h = e["cell_width"], e["cell_height"]
        count = len(e["frames"]) if "gif" in e else 1
        dst = sheet_preview(sheet, "MRA_sprites", w, h, e["columns"], count)
        links = [("PNG", sheet)]
        if "gif" in e:
            links.append(("GIF", folder/e["gif"]))
        files = " · ".join(link(p, text) for text, p in links)
        img = (f'<img src="{quote(dst.relative_to(ROOT).as_posix())}" '
               f'width="{w*2}" height="{h*2}" '
               f'alt="{html.escape(e["name"])}">')
        cells.append(f'<td align="center" valign="top">{link(sheet, img)}<br>'
                     f'{html.escape(e["name"])}<br><sub>{files}</sub></td>')
    return cells


def karts(game):
    folder = IMG/"karts"/game
    data = json.loads((folder/"manifest.json").read_text())
    cells = []
    for stem, entry in data["sheets"].items():
        character, vehicle = stem.split("_")
        if entry["slot"]:
            label = f'Goon {entry["slot"]}'
        else:
            label = character
            if game == "MRA":
                label += " · " + (vehicle if not vehicle[-1].isdigit() else f"{vehicle[:-1]} {vehicle[-1]}")
        sheet = folder/(stem+".png")
        size = data["cell"]
        count = len(entry["records"])
        # Heading zero faces away. Start half a turn later, facing the viewer.
        dst = sheet_preview(sheet, game+"_karts", size, size, data["columns"],
                            count, start=count//2)
        img = (f'<img src="{dst.relative_to(ROOT).as_posix()}" '
               f'width="{size*2}" height="{size*2}" alt="{label}">')
        files = link(sheet, "PNG")+" · "+link(folder/(stem+".gif"), "GIF")
        cells.append(f'<td align="center" valign="top">{link(sheet, img)}<br>'
                     f'{label}<br><sub>{files}</sub></td>')
    return cells


TABLES = {
    "mra-karts": lambda: karts("MRA"),
    "msusa-karts": lambda: karts("MSUSA"),
    "msusa-courses": lambda: courses("MSUSA"),
    "msusa-arenas": arenas,
    "msusa-printer": lambda: screens("MSUSA_printer"),
    "msusa-us-map": lambda: screens("MSUSA_us_map"),
    "msusa-cards": lambda: screens("MSUSA_cards"),
    "msusa-cutscenes": lambda: screens("MSUSA_cutscenes"),
    "msusa-terrain": lambda: terrain("MSUSA"),
    "mra-courses": lambda: courses("MRA"),
    "mra-overworld": hubs,
    "mra-printer": lambda: screens("MRA_printer"),
    "mra-worlds": lambda: screens("MRA_worlds"),
    "mra-dig": dig,
    "mra-cutscenes": lambda: screens("MRA_cutscenes"),
    "mra-sprites": sprites,
    "mra-terrain": lambda: terrain("MRA"),
}


def main():
    readme = ROOT/"README.md"
    text = readme.read_text(encoding="utf-8")
    for name, build in TABLES.items():
        start = f"<!-- table:{name} -->"
        end = "<!-- /table -->"
        i = text.index(start) + len(start)
        j = text.index(end, i)
        cells = build()
        columns = {"mra-karts": 5, "msusa-karts": 3}.get(name, PER_ROW)
        text = text[:i] + "\n" + table(cells, columns) + "\n" + text[j:]
        print(f"{name}: {len(cells)} entries")
    readme.write_bytes(text.encode("utf-8"))


if __name__ == "__main__":
    main()
