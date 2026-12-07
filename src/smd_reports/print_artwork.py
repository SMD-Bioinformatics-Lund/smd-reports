"""Prepare opaque print copies of validated report artwork."""

import base64
import math
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import tostring

import resvg_py
import tinycss2
from defusedxml.ElementTree import fromstring
from fontTools.ttLib import TTFont
from PIL import Image

from .svg_validation import validate_svg


def _write_font(face, path):
    """Expand a validated SVG font and register its CSS family name for resvg."""
    rule = tinycss2.parse_stylesheet(face)[0]
    descriptors = {
        item.lower_name: item.value
        for item in tinycss2.parse_declaration_list(rule.content, skip_comments=True)
        if item.type == "declaration"
    }
    family = " ".join(
        token.value for token in descriptors["font-family"] if token.type in {"ident", "string"}
    )
    source = next(token for token in descriptors["src"] if token.type in {"url", "function"})
    uri = (
        source.value
        if source.type == "url"
        else next(token.value for token in source.arguments if token.type == "string")
    )
    with TTFont(BytesIO(base64.b64decode(uri.split(",", 1)[1]))) as font:
        font.flavor = None
        names = font["name"]
        for record in list(names.names):
            if record.nameID in {1, 16}:
                names.removeNames(record.nameID, record.platformID, record.platEncID, record.langID)
        for name_id in (1, 16):
            names.setName(family, name_id, 3, 1, 0x409)
        font.save(path)


def print_image(uri, width_mm, height_mm):
    """Create an opaque print image sized for its report placement.

    Args:
        uri: A validated, single-frame image from prepare_image.
        width_mm: Available printed width in millimetres.
        height_mm: Available printed height in millimetres.

    Returns:
        An embedded RGB PNG or the original opaque raster image.
    """
    prefix, data = uri.split(",", 1)
    if prefix == "data:image/jpeg;base64":
        return uri
    raw = base64.b64decode(data)
    if prefix == "data:image/svg+xml;base64":
        faces = validate_svg(raw)
        root = fromstring(raw)
        if root.tag == "svg":
            root.set("xmlns", "http://www.w3.org/2000/svg")
        with TemporaryDirectory() as directory:
            paths = [str(Path(directory, f"font-{i}.ttf")) for i in range(len(faces))]
            for face, path in zip(faces, paths):
                _write_font(face, path)
            # Fit both axes at 600 dpi, with a bound for custom poster-sized pages.
            raw = resvg_py.svg_to_bytes(
                svg_string=tostring(root, encoding="unicode"),
                width=max(1, min(4096, math.ceil(width_mm * 600 / 25.4))),
                height=max(1, min(4096, math.ceil(height_mm * 600 / 25.4))),
                dpi=96,
                background="#ffffff",
                font_files=paths,
            )
    with Image.open(BytesIO(raw)) as image:
        if prefix == "data:image/png;base64" and not image.has_transparency_data:
            return uri
        rgba = image.convert("RGBA")
        opaque = Image.new("RGB", rgba.size, "white")
        opaque.paste(rgba, mask=rgba.getchannel("A"))
        output = BytesIO()
        opaque.save(output, format="PNG")
    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode()
