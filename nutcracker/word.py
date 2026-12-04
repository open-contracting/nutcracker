"""Convert word-processing documents, presentations and HTML, with pandoc, textutil (macOS) or LibreOffice."""

import io
import os
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from nutcracker.exceptions import ConversionError, TimeoutConversionError
from nutcracker.util import run, unavailable, use, which

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
XML = "http://www.w3.org/XML/1998/namespace"

TABLES = str(Path(__file__).with_name("tables.lua"))

ROMAN = [(1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc")]
ROMAN += [(50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")]


def convert_pandoc(path, fmt):
    use("pandoc")
    # Tables as HTML, not grid tables, whose lines can be thousands of characters wide.
    result = run(["pandoc", "-f", fmt, "-t", "plain", "--wrap=none", "--eol=lf", "--lua-filter", TABLES, str(path)])
    if result.returncode:
        raise ConversionError(result.stderr.decode("utf-8", "replace")[:200])
    return [result.stdout.decode("utf-8", "replace")], [""]


def convert_textutil(path):
    use("textutil")
    result = run(["textutil", "-convert", "txt", "-stdout", str(path)])
    if result.returncode:
        raise ConversionError(result.stderr.decode("utf-8", "replace")[:200])
    return [result.stdout.decode("utf-8", "replace")], [""]


def convert_libreoffice(path, tmp, fmt):
    """Convert a file to another format (like "docx") with LibreOffice, and return the new file's path."""
    use("libreoffice")
    executable = which("soffice", "libreoffice")
    if not executable:
        raise unavailable(f"textutil (macOS) or LibreOffice is needed to convert {path.suffix} files")
    out = tmp / "libreoffice"
    # A profile per conversion, as LibreOffice won't start while another process uses the default profile.
    profile = (tmp / "libreoffice-profile").absolute().as_uri()
    command = [executable, f"-env:UserInstallation={profile}", "--headless", "--convert-to", fmt, "--outdir", str(out)]
    # LibreOffice's headless backend, as in Anthropic's skills, which run it in Claude's sandbox.
    # https://github.com/anthropics/skills/blob/e4bb5d960d87126ff3b3a8af1a104b7db67560ba/skills/docx/scripts/office/soffice.py
    # A timeout is cached, as LibreOffice loops forever on some files.
    result = run([*command, str(path)], env={**os.environ, "SAL_USE_VCLPLUGIN": "svp"}, cache_timeout=True)
    converted = out / f"{path.stem}.{fmt}"
    if result.returncode or not converted.exists():
        raise ConversionError(f"LibreOffice: {result.stderr.decode('utf-8', 'replace')[:200]}")
    return converted


def wq(name):
    return f"{{{W}}}{name}"


def child_val(el, *path):
    """Return the w:val of a descendant of el, by a path of w: tag names, or None."""
    if el is None:
        return None
    found = el.find("/".join(wq(name) for name in path))
    return None if found is None else found.get(wq("val"))


def is_on(el):
    """Return whether a toggle property like w:strike is on."""
    return el is not None and el.get(wq("val"), "true").lower() not in {"0", "false", "off"}


def strike_of(rpr):
    """Return whether run properties strike through, or None if they don't say."""
    found = [el for tag in ("strike", "dstrike") if rpr is not None and (el := rpr.find(wq(tag))) is not None]
    return any(is_on(el) for el in found) if found else None


def parse_part(data):
    """Parse an XML part, registering its namespace prefixes so that it serializes with the same prefixes."""
    root = None
    for event, item in ET.iterparse(io.BytesIO(data), events=("start-ns", "start")):  # noqa: S314
        if event == "start-ns":
            if not item[0]:
                raise ValueError("default namespace")
            ET.register_namespace(*item)
        elif root is None:
            root = item
    return root


def part_targets(z, part):
    """Map the relationship types of a docx part (like "styles") to member names."""
    folder, name = posixpath.split(part)
    rels = posixpath.join(folder, "_rels", f"{name}.rels")
    if rels not in z.namelist():
        return {}
    targets = {}
    for rel in ET.fromstring(z.read(rels)):  # noqa: S314
        target = rel.get("Target") or ""
        if rel.get("TargetMode") != "External" and target:
            path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
            targets[(rel.get("Type") or "").rsplit("/", 1)[-1]] = path
    return targets


def read_styles(root):
    """Return {style ID: style}, with each style's parent, numbering and strikethrough, and the default style IDs."""
    styles, defaults = {}, {}
    if root is None:
        return styles, defaults
    for style in root.iter(wq("style")):
        sid = style.get(wq("styleId"))
        styles[sid] = {
            "based": child_val(style, "basedOn"),
            "num_id": child_val(style, "pPr", "numPr", "numId"),
            "ilvl": child_val(style, "pPr", "numPr", "ilvl"),
            "strike": strike_of(style.find(wq("rPr"))),
        }
        if style.get(wq("default")) in {"1", "true", "on"}:
            defaults[style.get(wq("type"))] = sid
    return styles, defaults


def style_chain(styles, sid):
    """Yield a style and its ancestors."""
    seen = set()
    while sid in styles and sid not in seen:
        seen.add(sid)
        yield sid, styles[sid]
        sid = styles[sid]["based"]


def read_level(lvl):
    def val(tag):
        el = lvl.find(wq(tag))
        if el is None:
            el = lvl.find(f"{{{MC}}}AlternateContent/{{{MC}}}Fallback/{wq(tag)}")
        return None if el is None else el.get(wq("val"))

    restart = val("lvlRestart")
    return {
        "fmt": val("numFmt") or "decimal",
        "text": val("lvlText") or "",
        "start": int(val("start") or 0),
        "restart": None if restart is None else int(restart),
        "legal": is_on(lvl.find(wq("isLgl"))),
        "suff": val("suff") or "tab",
        "style": child_val(lvl, "pStyle"),
    }


def read_numbering(root, styles):
    """Return {numId: (counter key, {ilvl: level}, {ilvl: start override})}."""
    if root is None:
        return {}
    abstracts, links = {}, {}
    for abstract in root.findall(wq("abstractNum")):
        aid = abstract.get(wq("abstractNumId"))
        abstracts[aid] = {int(lvl.get(wq("ilvl"), 0)): read_level(lvl) for lvl in abstract.findall(wq("lvl"))}
        if link := child_val(abstract, "numStyleLink"):
            links[aid] = link
    raw = {num.get(wq("numId")): num for num in root.findall(wq("num"))}

    def resolve(aid):
        """Follow a numbering style link to the abstractNum that defines the levels."""
        if aid in links:
            num_id = next((s["num_id"] for _, s in style_chain(styles, links[aid]) if s["num_id"]), None)
            if num_id in raw:
                target = child_val(raw[num_id], "abstractNumId")
                if target != aid and target not in links:
                    return target
        return aid

    nums = {}
    for num_id, num in raw.items():
        aid = resolve(child_val(num, "abstractNumId"))
        levels = dict(abstracts.get(aid, {}))
        starts = {}
        for override in num.findall(wq("lvlOverride")):
            ilvl = int(override.get(wq("ilvl"), 0))
            if (lvl := override.find(wq("lvl"))) is not None:
                levels[ilvl] = read_level(lvl)
            if (start := child_val(override, "startOverride")) is not None:
                starts[ilvl] = int(start)
                levels[ilvl] = {**levels.get(ilvl, read_level(ET.Element("lvl"))), "start": int(start)}
        nums[num_id] = (aid, levels, starts)
    return nums


def format_number(n, fmt):
    if fmt in {"bullet", "none"}:
        return ""
    if n < 1 or fmt not in {"lowerLetter", "upperLetter", "lowerRoman", "upperRoman", "decimalZero"}:
        return str(n)
    if fmt == "decimalZero":
        return f"{n:02d}"
    if fmt.endswith("Letter"):
        # Word continues after z with aa, bb, ...
        text = chr(ord("a") + (n - 1) % 26) * ((n - 1) // 26 + 1)
    else:
        text = ""
        for value, numeral in ROMAN:
            count, n = divmod(n, value)
            text += numeral * count
    return text.upper() if fmt.startswith("upper") else text


def level_label(level, levels, count):
    """Return a level's label, filling its lvlText's %N placeholders with the counts of the levels."""
    if level["fmt"] == "bullet":
        return "•"

    def number(match):
        ref = levels.get(int(match[1]) - 1, level)
        return format_number(count.get(int(match[1]) - 1, ref["start"]), "decimal" if level["legal"] else ref["fmt"])

    return re.sub(r"%([1-9])", number, level["text"])


def paragraphs(el):
    """Yield w:p elements in document order, skipping mc:Fallback (a duplicate of mc:Choice)."""
    for child in el:
        if child.tag == f"{{{MC}}}Fallback":
            continue
        if child.tag == wq("p"):
            yield child
        yield from paragraphs(child)


def label_lists(root, nums, styles, defaults):
    """Prefix each numbered paragraph with its label as Word displays it, and remove its numbering."""
    counters = {}  # {counter key: {ilvl: count}}, shared by the numIds of an abstractNum
    seen = set()
    for p in paragraphs(root):
        ppr = p.find(wq("pPr"))
        num_pr = None if ppr is None else ppr.find(wq("numPr"))
        num_id = child_val(num_pr, "numId")
        ilvl = child_val(num_pr, "ilvl")
        sid = child_val(ppr, "pStyle") or defaults.get("paragraph")
        from_style = next(((s, x) for s, x in style_chain(styles, sid) if x["num_id"]), None)
        if num_id is None and from_style:
            num_id = from_style[1]["num_id"]
            ilvl = ilvl or from_style[1]["ilvl"]
        if num_id not in nums:
            continue
        key, levels, starts = nums[num_id]
        if ilvl is None:
            ilvl = next((i for i, lvl in levels.items() if lvl["style"] and lvl["style"] == sid), 0)
        ilvl = int(ilvl)
        count = counters.setdefault(key, {})
        if num_id not in seen:
            seen.add(num_id)
            for level in starts:
                for deeper in [i for i in count if i >= level]:
                    del count[deeper]
        # Word counts skipped parent levels at their start values, so their next item increments.
        for shallower in range(ilvl):
            count.setdefault(shallower, (levels.get(shallower) or read_level(ET.Element("lvl")))["start"])
        level = levels.get(ilvl) or read_level(ET.Element("lvl"))
        count[ilvl] = count[ilvl] + 1 if ilvl in count else level["start"]
        for deeper in [i for i in count if i > ilvl]:
            restart = levels.get(deeper, {}).get("restart")
            if restart is None or (restart and ilvl < restart):
                del count[deeper]

        label = level_label(level, levels, count)
        if num_pr is not None:
            ppr.remove(num_pr)
        if from_style:
            # numId 0 turns off the numbering that the paragraph style sets.
            num_pr = ET.SubElement(ppr, wq("numPr"))
            ET.SubElement(num_pr, wq("numId")).set(wq("val"), "0")
        if label.strip():
            run_ = ET.Element(wq("r"))
            text = ET.SubElement(run_, wq("t"))
            text.text = label + ("" if level["suff"] == "nothing" else " ")
            text.set(f"{{{XML}}}space", "preserve")
            p.insert(0 if ppr is None else list(p).index(ppr) + 1, run_)


#: Elements whose runs aren't text, between which runs are grouped.
NEUTRAL = {wq(tag) for tag in ("bookmarkStart", "bookmarkEnd", "proofErr", "commentRangeStart", "commentRangeEnd")}
NEUTRAL |= {wq(f"{tag}Range{end}") for tag in ("moveFrom", "moveTo") for end in ("Start", "End")}
#: Tracked changes' elements, and their markers.
TRACKED = {
    wq("del"): "usunięto",
    wq("ins"): "dodano",
    wq("moveFrom"): "przeniesiono stąd",
    wq("moveTo"): "przeniesiono tutaj",
}


def mark_tracked_changes(root):
    """
    Replace tracked deletions and insertions with their runs, wrapping sequences in "[usunięto: …]" or "[dodano: …]".

    Moved text is wrapped in "[przeniesiono stąd: …]" where it was, and "[przeniesiono tutaj: …]" where it is. Text
    inserted and then deleted is left out, as it's in neither version.
    """
    for insertion in [el for el in root.iter() if el.tag in {wq("ins"), wq("moveTo")}]:
        for parent in list(insertion.iter()):
            for child in [child for child in parent if child.tag in {wq("del"), wq("moveFrom")}]:
                parent.remove(child)

    def close(group):
        if not group:
            return
        texts = []
        for change in group:
            for el in change.iter():
                if el.tag == wq("delText"):
                    el.tag = wq("t")
                elif el.tag == wq("delInstrText"):
                    el.tag = wq("instrText")
            texts += [t for t in change.iter(wq("t")) if t.text]
        if "".join(t.text for t in texts).strip():
            texts[0].text = f"[{TRACKED[group[0].tag]}: {texts[0].text}"
            texts[-1].text = f"{texts[-1].text}]"

    # Inner changes first, if nested.
    for parent in reversed(list(root.iter())):
        if any(child.tag in TRACKED for child in parent):
            group = []
            for child in list(parent):
                if child.tag in TRACKED and (not group or TRACKED[child.tag] == TRACKED[group[0].tag]):
                    group.append(child)
                elif child.tag in TRACKED:
                    close(group)
                    group = [child]
                elif child.tag not in NEUTRAL:
                    close(group)
                    group = []
            close(group)
            for child in list(parent):
                if child.tag in TRACKED:
                    index = list(parent).index(child)
                    parent.remove(child)
                    parent[index:index] = list(child)


def mark_strikethrough(root, styles):
    """Wrap each sequence of struck-through runs in "[skreślono: …]"."""

    def struck(run_):
        rpr = run_.find(wq("rPr"))
        if (strike := strike_of(rpr)) is not None:
            return strike
        sid = child_val(rpr, "rStyle")
        return next((s["strike"] for _, s in style_chain(styles, sid) if s["strike"] is not None), False)

    def close(group):
        texts = [t for run_ in group for t in run_.iter(wq("t")) if t.text]
        if "".join(t.text for t in texts).strip():
            texts[0].text = f"[skreślono: {texts[0].text}"
            texts[-1].text = f"{texts[-1].text}]"
            # Turn off the strikethrough, which pandoc would otherwise also mark as ~~…~~.
            for run_ in group:
                rpr = run_.find(wq("rPr"))
                if rpr is None:
                    rpr = ET.Element(wq("rPr"))
                    run_.insert(0, rpr)
                for el in [el for el in rpr if el.tag in {wq("strike"), wq("dstrike")}]:
                    rpr.remove(el)
                ET.SubElement(rpr, wq("strike")).set(wq("val"), "0")

    for parent in list(root.iter()):
        group = []
        for child in parent:
            if child.tag == wq("r") and struck(child):
                group.append(child)
            elif child.tag not in NEUTRAL:
                close(group)
                group = []
        close(group)


def label_docx(path, out):
    """Write a copy of a docx with literal list labels, and marked tracked changes and strikethrough."""
    with zipfile.ZipFile(path) as z:
        document = part_targets(z, "").get("officeDocument", "word/document.xml")
        targets = part_targets(z, document)
        names = set(z.namelist())

        def load(kind):
            name = targets.get(kind)
            return parse_part(z.read(name)) if name in names else None

        styles, defaults = read_styles(load("styles"))
        nums = read_numbering(load("numbering"), styles)
        changed = {document: parse_part(z.read(document))}
        label_lists(changed[document], nums, styles, defaults)
        for kind in ("footnotes", "endnotes"):
            if (root := load(kind)) is not None:
                changed[targets[kind]] = root
        for root in changed.values():
            mark_tracked_changes(root)
            mark_strikethrough(root, styles)

        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
            for info in z.infolist():
                if info.filename in changed:
                    dst.writestr(info.filename, ET.tostring(changed[info.filename], encoding="UTF-8"))
                else:
                    dst.writestr(info.filename, z.read(info))


def convert_docx(path, tmp):
    use("docx")
    copy = tmp / "labelled.docx"
    try:
        label_docx(path, copy)
        return convert_pandoc(copy, "docx")
    except Exception:  # noqa: BLE001 # a malformed docx still gets pandoc's own conversion
        return convert_pandoc(path, "docx")


#: The programs that convert .doc, .rtf, .odt and .ods files, in order of preference.
OFFICE_CONVERTERS = ("libreoffice", "textutil")


def office_converter(name=None):
    """
    Return the office converter to use: the one named, or else the first installed of :data:`OFFICE_CONVERTERS`.

    LibreOffice is preferred, as it runs on every platform, and textutil's text has Word's field codes.

    :returns: the office converter's name, or ``None`` if none is installed
    :raises ConversionError: if the named office converter is unknown or isn't installed
    """
    installed = {"libreoffice": which("soffice", "libreoffice"), "textutil": which("textutil")}
    if name is None:
        return next((converter for converter in OFFICE_CONVERTERS if installed[converter]), None)
    if name not in installed:
        raise ConversionError(f"Unknown office converter {name!r}: choose from {', '.join(OFFICE_CONVERTERS)}")
    if not installed[name]:
        raise unavailable(f"The {name} office converter isn't installed")
    return name


def convert_word(path, tmp, converter, fallback=None, portable=None, *, retry_with_textutil=False):
    """
    Convert a .doc, .rtf or .odt file with an office converter (from :func:`office_converter`), else with ``portable``.

    With LibreOffice, the file goes through docx. With textutil, a file with struck-through text goes through docx, to
    mark it, and ``fallback`` converts a file without, instead of textutil.

    :param retry_with_textutil: convert with textutil, if installed, if LibreOffice doesn't finish in time
    """
    if converter == "libreoffice" or not (converter or portable):
        try:
            return convert_docx(convert_libreoffice(path, tmp, "docx"), tmp)
        except TimeoutConversionError:
            if not (retry_with_textutil and which("textutil")):
                raise
    elif converter is None:
        return portable()
    use("textutil")
    html = run(["textutil", "-convert", "html", "-stdout", str(path)])
    if b"line-through" in html.stdout:
        docx = tmp / f"{path.stem}.docx"
        result = run(["textutil", "-convert", "docx", "-output", str(docx), str(path)])
        if not result.returncode and docx.exists():
            return convert_docx(docx, tmp)
    return fallback() if fallback else convert_textutil(path)
