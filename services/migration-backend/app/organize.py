"""Sort files into folders by type (and year) in the DESTINATION. The source is never changed.

Works on file names and dates only. A file renamed to the wrong extension is sorted by that extension.
"""
from collections import defaultdict
from datetime import datetime

LAYOUTS = ("keep", "by_type", "by_type_year")

CATEGORIES = {
    "Documents": "pdf doc docx odt rtf txt md epub pages tex",
    "Spreadsheets": "xls xlsx xlsm ods csv tsv numbers",
    "Presentations": "ppt pptx odp key",
    "Photos": "jpg jpeg png gif heic heif webp bmp tif tiff raw cr2 nef arw dng svg",
    "Videos": "mp4 mov avi mkv wmv flv webm m4v mpg mpeg 3gp",
    "Audio": "mp3 wav aac flac m4a ogg wma aiff",
    "Archives": "zip rar 7z tar gz tgz bz2 xz iso tib",
    "Code": "py js ts tsx jsx java kt swift c cpp h cs go rs rb php sh sql json xml yml yaml html css ipynb",
    "Design": "psd ai indd fig sketch xd dwg dxf rvt skp blend stl",
}
EXT_TO_CAT = {e: cat for cat, exts in CATEGORIES.items() for e in exts.split()}
OTHER = "Other"


def ext_of(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[-1].lower() if "." in name.strip(".") else ""


def category(path: str) -> str:
    return EXT_TO_CAT.get(ext_of(path), OTHER)


def breakdown(files: list[tuple[str, int]], top_ext: int = 5) -> list[dict]:
    """files: (path, size). One row per category, biggest first, with its most common extensions."""
    cats: dict[str, dict] = defaultdict(lambda: {"files": 0, "bytes": 0, "ext": defaultdict(lambda: [0, 0])})
    for path, size in files:
        c = cats[category(path)]
        c["files"] += 1
        c["bytes"] += size
        e = c["ext"][ext_of(path) or "(none)"]
        e[0] += 1
        e[1] += size
    rows = []
    for name, c in cats.items():
        top = sorted(c["ext"].items(), key=lambda kv: -kv[1][1])[:top_ext]
        rows.append({"category": name, "files": c["files"], "bytes": c["bytes"],
                     "top_extensions": [{"ext": k, "files": v[0], "bytes": v[1]} for k, v in top]})
    return sorted(rows, key=lambda r: -r["bytes"])


def _year(modified: str | None) -> str:
    try:
        return str(datetime.fromisoformat(modified.replace("Z", "+00:00")).year)
    except (AttributeError, ValueError):
        return "Undated"


def plan_paths(items: list[dict], layout: str) -> dict[str, str]:
    """items: dicts with path and modified_at. Returns source path -> destination path. Never two files on one path
    (compared case-insensitively, as Windows and Mac drives do); a clash gets ' (2)', ' (3)' before the extension."""
    if layout not in LAYOUTS:
        raise ValueError(f"layout must be one of {LAYOUTS}")
    taken: set[str] = set()
    out: dict[str, str] = {}
    for it in sorted(items, key=lambda i: i["path"]):
        path = it["path"]
        base = path.rsplit("/", 1)[-1]
        if layout == "keep":
            want = path
        elif layout == "by_type":
            want = f"{category(path)}/{base}"
        else:
            want = f"{category(path)}/{_year(it.get('modified_at'))}/{base}"
        final, n = want, 1
        stem, dot, ext = want.rpartition(".") if "." in base else (want, "", "")
        while final.lower() in taken:
            n += 1
            final = f"{stem} ({n}){dot}{ext}"
        taken.add(final.lower())
        out[path] = final
    return out


def tree(mapping: dict[str, str], sizes: dict[str, int], depth: int = 2) -> list[dict]:
    """Folder summary for the dry run: top `depth` folder levels with file counts and bytes."""
    rows: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for src, dst in mapping.items():
        parts = dst.split("/")[:-1][:depth]
        key = "/".join(parts) if parts else "(top level)"
        rows[key][0] += 1
        rows[key][1] += sizes.get(src, 0)
    return [{"folder": k, "files": v[0], "bytes": v[1]} for k, v in sorted(rows.items())]
