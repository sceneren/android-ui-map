#!/usr/bin/env python3
"""
Pure-Python Android XML Layout Visual Renderer (9:16 high-fidelity UI preview).
Zero Gradle build / zero device required.

Parses res/layout/*.xml + res/values*/(strings, colors, dimens).xml + res/drawable* & res/mipmap*
and renders a crisp 540x960 (exact 9:16) Android UI preview PNG using Pillow.
"""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ANDROID_NS = "{http://schemas.android.com/apk/res/android}"
APP_NS = "{http://schemas.android.com/apk/res-auto}"
TOOLS_NS = "{http://schemas.android.com/tools}"

VIRTUAL_W = 360.0
VIRTUAL_H = 640.0
SCALE = 1.5  # 360x640 dp -> 540x960 px (exact 9:16)

SKIP_DIRS = {".git", ".gradle", ".idea", "build", ".kotlin", "node_modules", "androidTest", "test"}


def parse_color(raw: Optional[str], colors: Dict[str, str], default: Optional[Tuple[int, int, int, int]] = None) -> Optional[Tuple[int, int, int, int]]:
    if not raw:
        return default
    s = raw.strip()
    if s.startswith("@color/"):
        key = s[7:]
        s = colors.get(key, "")
    elif s.startswith("@android:color/"):
        builtin = {
            "white": "#FFFFFF",
            "black": "#000000",
            "transparent": "#00000000",
            "darker_gray": "#AAAAAA",
            "holo_blue_light": "#33B5E5",
            "holo_red_light": "#FF4444",
            "holo_green_light": "#99CC00",
        }
        s = builtin.get(s[15:], "")
    if not s or not s.startswith("#"):
        return default
    hexv = s[1:]
    try:
        if len(hexv) == 3:
            r, g, b = (int(c * 2, 16) for c in hexv)
            return (r, g, b, 255)
        if len(hexv) == 4:
            a, r, g, b = (int(c * 2, 16) for c in hexv)
            return (r, g, b, a)
        if len(hexv) == 6:
            r, g, b = int(hexv[0:2], 16), int(hexv[2:4], 16), int(hexv[4:6], 16)
            return (r, g, b, 255)
        if len(hexv) == 8:
            a, r, g, b = int(hexv[0:2], 16), int(hexv[2:4], 16), int(hexv[4:6], 16), int(hexv[6:8], 16)
            return (r, g, b, a)
    except ValueError:
        return default
    return default


def parse_dp(raw: Optional[str], dimens: Dict[str, float], default: float = 0.0) -> float:
    if not raw:
        return default
    s = raw.strip()
    if s.startswith("@dimen/"):
        key = s[7:]
        if key in dimens:
            return dimens[key]
        m = re.search(r"(\d+(?:\.\d+)?)", key)
        return float(m.group(1)) if m else default
    m = re.match(r"^(-?\d+(?:\.\d+)?)\s*(?:dp|dip|sp|px)?$", s, re.I)
    if not m:
        return default
    val = float(m.group(1))
    if s.lower().endswith("px"):
        return val / 2.5
    return val


def clean_id(raw: Optional[str]) -> str:
    if not raw:
        return ""
    return raw.replace("@+id/", "").replace("@id/", "").strip()


class ResourceIndex:
    """Fast project-wide Android resource index (strings, colors, dimens, layouts, drawables)."""

    def __init__(self, project_root: Path):
        self.root = project_root.resolve()
        self.strings: Dict[str, str] = {}
        self.colors: Dict[str, str] = {}
        self.dimens: Dict[str, float] = {}
        self.layouts: Dict[str, Path] = {}
        self.drawable_rasters: Dict[str, Tuple[int, Path]] = {}  # name -> (density_prio, path)
        self.drawable_shapes: Dict[str, Dict[str, Any]] = {}
        self._font_path: Optional[str] = self._find_font()
        self._font_cache: Dict[int, Any] = {}
        self._scan()

    def _find_font(self) -> Optional[str]:
        candidates = [
            # Windows Chinese + Latin crisp sans-serif fonts
            r"C:\Windows\Fonts\msyh.ttc",
            r"C:\Windows\Fonts\msyhbd.ttc",
            r"C:\Windows\Fonts\simhei.ttf",
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\arial.ttf",
            # macOS
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/STHeiti Light.ttc",
            "/System/Library/Fonts/Helvetica.ttc",
            # Linux
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
        for c in candidates:
            if Path(c).is_file():
                return c
        return None

    def get_font(self, px_size: int) -> Any:
        from PIL import ImageFont  # type: ignore

        sz = max(9, min(48, int(px_size)))
        if sz in self._font_cache:
            return self._font_cache[sz]
        if self._font_path:
            try:
                f = ImageFont.truetype(self._font_path, sz)
                self._font_cache[sz] = f
                return f
            except Exception:
                pass
        f = ImageFont.load_default()
        self._font_cache[sz] = f
        return f

    def _density_prio(self, folder_name: str) -> int:
        order = {
            "xxhdpi": 5,
            "xhdpi": 4,
            "xxxhdpi": 4,
            "nodpi": 3,
            "hdpi": 2,
            "mdpi": 1,
        }
        for k, v in order.items():
            if k in folder_name:
                return v
        return 2

    def _scan(self) -> None:
        # Walk only src/main/res directories across the project
        res_dirs: List[Path] = []
        for dirpath, dirnames, _ in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
            p = Path(dirpath)
            if p.name == "res" and p.parent.name == "main":
                res_dirs.append(p)
                dirnames[:] = []

        # Iterate library modules first and `app` last so app resources always override libraries (matching Gradle resource merging)
        res_dirs.sort(key=lambda p: (1 if "app" in p.parts else 0, -len(p.parts)))

        for res_dir in res_dirs:
            for sub in res_dir.iterdir():
                if not sub.is_dir():
                    continue
                sname = sub.name
                if sname.startswith("layout"):
                    for f in sub.glob("*.xml"):
                        self.layouts[f.stem] = f
                elif sname in ("values", "values-zh", "values-zh-rCN"):
                    is_app = "app" in res_dir.parts
                    for f in sub.glob("*.xml"):
                        self._parse_values_xml(f, prefer=(is_app or sname == "values"))
                elif sname.startswith(("drawable", "mipmap")):
                    prio = self._density_prio(sname)
                    for f in sub.iterdir():
                        if not f.is_file():
                            continue
                        ext = f.suffix.lower()
                        stem = f.stem
                        if stem.endswith(".9"):
                            stem = stem[:-2]
                        if ext in (".png", ".webp", ".jpg", ".jpeg"):
                            cur = self.drawable_rasters.get(stem)
                            if cur is None or prio > cur[0]:
                                self.drawable_rasters[stem] = (prio, f)
                        elif ext == ".xml" and stem not in self.drawable_shapes:
                            self._parse_drawable_shape(stem, f)

        # Resolve chained @color/xxx references
        for k, v in list(self.colors.items()):
            if v.startswith("@color/"):
                ref = v[7:]
                if ref in self.colors:
                    self.colors[k] = self.colors[ref]

    def _parse_values_xml(self, xml_path: Path, prefer: bool = True) -> None:
        try:
            tree = ET.parse(xml_path)
            root = tree.getroot()
        except ET.ParseError:
            return
        for elem in root:
            name = elem.attrib.get("name")
            txt = (elem.text or "").strip()
            if not name or not txt:
                continue
            if elem.tag == "string":
                if prefer or name not in self.strings:
                    self.strings[name] = txt.strip('"').replace("\\n", " ")
            elif elem.tag == "color":
                if prefer or name not in self.colors:
                    self.colors[name] = txt
            elif elem.tag == "dimen":
                if prefer or name not in self.dimens:
                    m = re.match(r"^(-?\d+(?:\.\d+)?)\s*(?:dp|dip|sp|px)?$", txt, re.I)
                    if m:
                        self.dimens[name] = float(m.group(1))

    def _parse_drawable_shape(self, name: str, xml_path: Path) -> None:
        try:
            tree = ET.parse(xml_path)
            r = tree.getroot()
        except ET.ParseError:
            return
        shape = r if r.tag == "shape" else r.find(".//shape")
        if shape is None:
            return
        info: Dict[str, Any] = {"fill": None, "stroke": None, "strokeWidth": 0.0, "radius": 0.0}
        solid = shape.find("solid")
        if solid is not None:
            info["fill"] = solid.attrib.get(f"{ANDROID_NS}color")
        grad = shape.find("gradient")
        if grad is not None and not info["fill"]:
            info["fill"] = grad.attrib.get(f"{ANDROID_NS}startColor") or grad.attrib.get(f"{ANDROID_NS}centerColor")
            info["endColor"] = grad.attrib.get(f"{ANDROID_NS}endColor")
        stroke = shape.find("stroke")
        if stroke is not None:
            info["stroke"] = stroke.attrib.get(f"{ANDROID_NS}color")
            info["strokeWidth"] = parse_dp(stroke.attrib.get(f"{ANDROID_NS}width"), self.dimens, 1.0)
        corners = shape.find("corners")
        if corners is not None:
            info["radius"] = parse_dp(
                corners.attrib.get(f"{ANDROID_NS}radius")
                or corners.attrib.get(f"{ANDROID_NS}topLeftRadius"),
                self.dimens,
                0.0,
            )
        self.drawable_shapes[name] = info

    def resolve_text(self, raw: Optional[str]) -> str:
        if not raw:
            return ""
        s = raw.strip()
        if s.startswith("@string/"):
            key = s[8:]
            return self.strings.get(key, key.replace("_", " "))
        return s.replace("\\n", " ")

    def resolve_drawable(self, raw: Optional[str]) -> Tuple[Optional[Path], Optional[Dict[str, Any]], Optional[Tuple[int, int, int, int]]]:
        """Return (raster_path, shape_info, solid_color)."""
        if not raw:
            return None, None, None
        s = raw.strip()
        if s.startswith("#") or s.startswith("@color/") or s.startswith("@android:color/"):
            return None, None, parse_color(s, self.colors)
        m = re.match(r"^@(?:drawable|mipmap)/([A-Za-z0-9_]+)$", s)
        if not m:
            return None, None, None
        key = m.group(1)
        if key in self.drawable_rasters:
            return self.drawable_rasters[key][1], None, None
        if key in self.drawable_shapes:
            return None, self.drawable_shapes[key], None
        return None, None, None


def simple_tag(tag: str) -> str:
    return tag.split(".")[-1]


def attr(elem: ET.Element, name: str, ns: str = ANDROID_NS) -> Optional[str]:
    return elem.attrib.get(f"{ns}{name}")


def get_padding(elem: ET.Element, res: ResourceIndex) -> Tuple[float, float, float, float]:
    p = parse_dp(attr(elem, "padding"), res.dimens, 0.0)
    ph = parse_dp(attr(elem, "paddingHorizontal"), res.dimens, p)
    pv = parse_dp(attr(elem, "paddingVertical"), res.dimens, p)
    pl = parse_dp(attr(elem, "paddingStart") or attr(elem, "paddingLeft"), res.dimens, ph)
    pr = parse_dp(attr(elem, "paddingEnd") or attr(elem, "paddingRight"), res.dimens, ph)
    pt = parse_dp(attr(elem, "paddingTop"), res.dimens, pv)
    pb = parse_dp(attr(elem, "paddingBottom"), res.dimens, pv)
    return pl, pt, pr, pb


def get_margin(elem: ET.Element, res: ResourceIndex) -> Tuple[float, float, float, float]:
    m = parse_dp(attr(elem, "layout_margin"), res.dimens, 0.0)
    mh = parse_dp(attr(elem, "layout_marginHorizontal"), res.dimens, m)
    mv = parse_dp(attr(elem, "layout_marginVertical"), res.dimens, m)
    ml = parse_dp(attr(elem, "layout_marginStart") or attr(elem, "layout_marginLeft"), res.dimens, mh)
    mr = parse_dp(attr(elem, "layout_marginEnd") or attr(elem, "layout_marginRight"), res.dimens, mh)
    mt = parse_dp(attr(elem, "layout_marginTop"), res.dimens, mv)
    mb = parse_dp(attr(elem, "layout_marginBottom"), res.dimens, mv)
    return ml, mt, mr, mb


def estimate_intrinsic_size(elem: ET.Element, res: ResourceIndex, avail_w: float, avail_h: float, depth: int = 0) -> Tuple[float, float]:
    if depth > 12:
        return min(avail_w, 60.0), 28.0
    stag = simple_tag(elem.tag)
    w_raw = attr(elem, "layout_width") or "wrap_content"
    h_raw = attr(elem, "layout_height") or "wrap_content"

    def dim_val(raw: str, avail: float, fallback: float) -> float:
        if raw in ("match_parent", "fill_parent"):
            return avail
        if raw == "wrap_content":
            return fallback
        if raw in ("0dp", "0px", "0"):
            return avail
        return max(1.0, parse_dp(raw, res.dimens, fallback))

    # Default sensible fallback sizes per widget type
    fw, fh = min(avail_w, 120.0), 36.0
    if "TextView" in stag or "Button" in stag or "EditText" in stag or "CheckBox" in stag or "RadioButton" in stag:
        txt = res.resolve_text(attr(elem, "text") or attr(elem, "text", TOOLS_NS) or attr(elem, "hint"))
        ts = parse_dp(attr(elem, "textSize"), res.dimens, 14.0)
        pl, pt, pr, pb = get_padding(elem, res)
        char_w = ts * (1.12 if any(ord(c) > 127 for c in txt) else 0.72)
        est_w = min(avail_w, max(44.0, len(txt) * char_w + pl + pr + 16.0)) if txt else min(avail_w, 90.0)
        lines = max(1, int((len(txt) * char_w) / max(40.0, avail_w - pl - pr)) + 1) if txt else 1
        est_h = max(ts * 1.45 * min(lines, 3) + pt + pb + 4.0, 38.0 if "Button" in stag or "EditText" in stag else 20.0)
        fw, fh = est_w, est_h
    elif "ImageView" in stag or "ImageButton" in stag:
        fw, fh = min(avail_w, 48.0), 48.0
    elif "Toolbar" in stag or "AppBar" in stag:
        fw, fh = avail_w, 52.0
    elif "BottomNavigation" in stag or "TabLayout" in stag:
        fw, fh = avail_w, 52.0
    elif "RecyclerView" in stag or "ListView" in stag or "ViewPager" in stag or "WebView" in stag:
        fw, fh = avail_w, max(120.0, avail_h * 0.5)
    elif stag in ("View", "Space"):
        fw, fh = avail_w, 1.0
    elif "Switch" in stag:
        fw, fh = 48.0, 28.0
    elif "ProgressBar" in stag or "SeekBar" in stag:
        fw, fh = min(avail_w, 180.0), 18.0
    elif len(elem) > 0:
        pl, pt, pr, pb = get_padding(elem, res)
        orient = attr(elem, "orientation") or "vertical"
        if "LinearLayout" in stag and orient == "horizontal":
            tot_w, max_h = pl + pr, 28.0
            for ch in elem:
                if attr(ch, "visibility") == "gone":
                    continue
                ml, mt, mr, mb = get_margin(ch, res)
                cw, chh = estimate_intrinsic_size(ch, res, max(40.0, avail_w / max(1, len(elem))), avail_h, depth + 1)
                tot_w += cw + ml + mr
                max_h = max(max_h, chh + mt + mb + pt + pb)
            fw, fh = min(avail_w, tot_w), min(avail_h, max_h)
        else:
            max_w, tot_h = 0.0, pt + pb
            for ch in elem:
                if attr(ch, "visibility") == "gone":
                    continue
                ml, mt, mr, mb = get_margin(ch, res)
                cw, chh = estimate_intrinsic_size(ch, res, max(40.0, avail_w - pl - pr - ml - mr), max(40.0, avail_h - tot_h), depth + 1)
                max_w = max(max_w, cw + ml + mr + pl + pr)
                tot_h += chh + mt + mb
            fw, fh = min(avail_w, max(60.0, max_w)), min(avail_h, max(36.0, tot_h))

    w = dim_val(w_raw, avail_w, fw)
    h = dim_val(h_raw, avail_h, fh)

    # Apply ConstraintLayout dimensionRatio (e.g. "h,360:146" or "16:9")
    ratio_str = attr(elem, "layout_constraintDimensionRatio", APP_NS)
    if ratio_str:
        m = re.search(r"(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)", ratio_str)
        if m:
            rw, rh = float(m.group(1)), float(m.group(2))
            if rw > 0 and rh > 0:
                if h_raw in ("0dp", "0"):
                    h = w * (rh / rw)
                elif w_raw in ("0dp", "0"):
                    w = h * (rw / rh)
    return max(1.0, min(avail_w, w)), max(1.0, min(avail_h, h))


class XmlCanvasRenderer:
    def __init__(self, res: ResourceIndex):
        self.res = res

    def _s(self, dp: float) -> int:
        return int(round(dp * SCALE))

    def render_layout(
        self,
        layout_name: str,
        output_png: Path,
        screen_type: str = "activity",
        screen_title: str = "",
    ) -> bool:
        from PIL import Image, ImageDraw  # type: ignore

        xml_path = self.res.layouts.get(layout_name)
        if not xml_path or not xml_path.exists():
            return False
        try:
            tree = ET.parse(xml_path)
            root_elem = tree.getroot()
        except ET.ParseError:
            return False

        # Unwrap <layout> DataBinding wrapper
        if root_elem.tag == "layout":
            non_data = [c for c in root_elem if c.tag != "data"]
            if not non_data:
                return False
            root_elem = non_data[0]

        img_w = self._s(VIRTUAL_W)
        img_h = self._s(VIRTUAL_H)
        canvas = Image.new("RGBA", (img_w, img_h), (248, 249, 252, 255))
        draw = ImageDraw.Draw(canvas, "RGBA")

        if screen_type == "bottom_sheet":
            # Scrim background + bottom-anchored rounded sheet
            draw.rectangle([0, 0, img_w, img_h], fill=(18, 24, 38, 220))
            _, est_h = estimate_intrinsic_size(root_elem, self.res, VIRTUAL_W, VIRTUAL_H * 0.78)
            sheet_h = max(VIRTUAL_H * 0.36, min(VIRTUAL_H * 0.82, est_h + 24.0))
            top_y = VIRTUAL_H - sheet_h
            draw.rounded_rectangle(
                [0, self._s(top_y), img_w, img_h + 20],
                radius=self._s(18),
                fill=(255, 255, 255, 255),
            )
            # Drag handle pill
            draw.rounded_rectangle(
                [self._s(VIRTUAL_W / 2 - 20), self._s(top_y + 8), self._s(VIRTUAL_W / 2 + 20), self._s(top_y + 12)],
                radius=self._s(2),
                fill=(203, 213, 225, 255),
            )
            self._render_node(canvas, draw, root_elem, 0.0, top_y + 16.0, VIRTUAL_W, sheet_h - 16.0, depth=0, visited={layout_name})
        elif screen_type == "dialog":
            draw.rectangle([0, 0, img_w, img_h], fill=(18, 24, 38, 225))
            dw = VIRTUAL_W * 0.84
            _, est_h = estimate_intrinsic_size(root_elem, self.res, dw, VIRTUAL_H * 0.65)
            dh = max(160.0, min(VIRTUAL_H * 0.68, est_h + 20.0))
            dx = (VIRTUAL_W - dw) / 2.0
            dy = (VIRTUAL_H - dh) / 2.0
            draw.rounded_rectangle(
                [self._s(dx), self._s(dy), self._s(dx + dw), self._s(dy + dh)],
                radius=self._s(14),
                fill=(255, 255, 255, 255),
                outline=(226, 232, 240, 255),
                width=2,
            )
            self._render_node(canvas, draw, root_elem, dx + 6.0, dy + 6.0, dw - 12.0, dh - 12.0, depth=0, visited={layout_name})
        else:
            # Subtle Android status bar at top (24dp)
            status_h = 22.0
            root_bg = attr(root_elem, "background")
            _, _, bg_col = self.res.resolve_drawable(root_bg)
            if bg_col:
                draw.rectangle([0, 0, img_w, img_h], fill=bg_col)
            self._render_node(canvas, draw, root_elem, 0.0, status_h, VIRTUAL_W, VIRTUAL_H - status_h, depth=0, visited={layout_name})
            # Status bar time + indicators overlay
            draw.rectangle([0, 0, img_w, self._s(status_h)], fill=(0, 0, 0, 24))
            draw.text((self._s(12), self._s(4)), "12:00", fill=(51, 65, 85, 220), font=self.res.get_font(self._s(10)))
            draw.rounded_rectangle([self._s(VIRTUAL_W - 28), self._s(7), self._s(VIRTUAL_W - 10), self._s(15)], radius=2, outline=(51, 65, 85, 200), width=1)
            draw.rectangle([self._s(VIRTUAL_W - 26), self._s(9), self._s(VIRTUAL_W - 14), self._s(13)], fill=(51, 65, 85, 200))

        # Subtle corner pill showing layout xml name so viewers immediately recognize XML wireframe preview
        badge_txt = f"XML · {layout_name}"
        font_b = self.res.get_font(self._s(9.5))
        tb = draw.textbbox((0, 0), badge_txt, font=font_b)
        bw = (tb[2] - tb[0]) + 16
        bh = (tb[3] - tb[1]) + 8
        draw.rounded_rectangle([img_w - bw - 10, img_h - bh - 10, img_w - 10, img_h - 10], radius=6, fill=(15, 23, 42, 195))
        draw.text((img_w - bw - 2, img_h - bh - 7), badge_txt, fill=(226, 232, 240, 255), font=font_b)

        output_png.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(output_png, format="PNG", optimize=True)
        return True

    def _draw_background(self, canvas: Any, draw: Any, elem: ET.Element, x: float, y: float, w: float, h: float) -> None:
        bg = attr(elem, "background") or attr(elem, "cardBackgroundColor", APP_NS)
        radius = parse_dp(
            attr(elem, "rRadius", APP_NS)
            or attr(elem, "cardCornerRadius", APP_NS)
            or attr(elem, "cornerRadius", APP_NS),
            self.res.dimens,
            0.0,
        )
        stroke_col = parse_color(attr(elem, "rStrokeColor", APP_NS) or attr(elem, "strokeColor", APP_NS), self.res.colors)
        stroke_w = parse_dp(attr(elem, "rStrokeWidth", APP_NS) or attr(elem, "strokeWidth", APP_NS), self.res.dimens, 0.0)

        raster_path, shape_info, solid_col = self.res.resolve_drawable(bg)
        x1, y1, x2, y2 = self._s(x), self._s(y), self._s(x + w), self._s(y + h)
        if x2 <= x1 or y2 <= y1:
            return

        if raster_path and raster_path.exists():
            self._paste_image(canvas, raster_path, x1, y1, x2 - x1, y2 - y1, radius_px=self._s(radius))
            return

        if shape_info:
            fill_c = parse_color(shape_info.get("fill"), self.res.colors)
            st_c = parse_color(shape_info.get("stroke"), self.res.colors) or stroke_col
            st_w = max(1, self._s(shape_info.get("strokeWidth", 0.0) or stroke_w)) if st_c else 0
            rad = self._s(shape_info.get("radius", 0.0) or radius)
            if fill_c or st_c:
                draw.rounded_rectangle([x1, y1, x2, y2], radius=rad, fill=fill_c, outline=st_c, width=st_w)
            return

        if solid_col or stroke_col:
            rad = self._s(radius)
            sw = max(1, self._s(stroke_w)) if stroke_col else 0
            draw.rounded_rectangle([x1, y1, x2, y2], radius=rad, fill=solid_col, outline=stroke_col, width=sw)

    def _paste_image(self, canvas: Any, img_path: Path, x: int, y: int, w: int, h: int, radius_px: int = 0) -> None:
        from PIL import Image, ImageDraw  # type: ignore

        if w < 2 or h < 2:
            return
        try:
            with Image.open(img_path) as im:
                rgba = im.convert("RGBA")
                # Preserve aspect ratio cleanly unless huge background stretch
                iw, ih = rgba.size
                if iw <= 0 or ih <= 0:
                    return
                scale = min(w / float(iw), h / float(ih)) if (w / float(h) < 3.0 and h / float(w) < 3.0) else max(w / float(iw), h / float(ih))
                nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))
                if nw > w * 1.4 or nh > h * 1.4:
                    resized = rgba.resize((w, h), Image.Resampling.LANCZOS)
                    px, py = x, y
                else:
                    resized = rgba.resize((nw, nh), Image.Resampling.LANCZOS)
                    px = x + (w - nw) // 2
                    py = y + (h - nh) // 2
                if radius_px > 0:
                    mask = Image.new("L", resized.size, 0)
                    ImageDraw.Draw(mask).rounded_rectangle([0, 0, resized.width, resized.height], radius=min(radius_px, resized.width // 2, resized.height // 2), fill=255)
                    canvas.paste(resized, (px, py), mask)
                else:
                    canvas.paste(resized, (px, py), resized)
        except Exception:
            pass

    def _render_node(
        self,
        canvas: Any,
        draw: Any,
        elem: ET.Element,
        x: float,
        y: float,
        w: float,
        h: float,
        depth: int,
        visited: set,
    ) -> None:
        if depth > 14 or w <= 0.5 or h <= 0.5:
            return
        if attr(elem, "visibility") == "gone":
            return

        stag = simple_tag(elem.tag)

        # Handle <include layout="@layout/xxx"/>
        if stag == "include":
            lay = (elem.attrib.get("layout") or "").replace("@layout/", "").strip()
            if lay and lay in self.res.layouts and lay not in visited:
                try:
                    inc_root = ET.parse(self.res.layouts[lay]).getroot()
                    if inc_root.tag == "layout":
                        non_data = [c for c in inc_root if c.tag != "data"]
                        inc_root = non_data[0] if non_data else inc_root
                    self._render_node(canvas, draw, inc_root, x, y, w, h, depth + 1, visited | {lay})
                except ET.ParseError:
                    pass
            return

        self._draw_background(canvas, draw, elem, x, y, w, h)

        # Render leaf widgets
        if "TextView" in stag or "Button" in stag or "EditText" in stag or "CheckBox" in stag or "RadioButton" in stag:
            self._render_text_widget(draw, elem, stag, x, y, w, h)
            return

        if "ImageView" in stag or "ImageButton" in stag:
            self._render_image_widget(canvas, draw, elem, x, y, w, h)
            return

        if "RecyclerView" in stag or "ListView" in stag:
            self._render_list_widget(canvas, draw, elem, x, y, w, h, depth, visited)
            return

        if "Toolbar" in stag:
            self._render_toolbar(draw, elem, x, y, w, h)
            if len(elem) == 0:
                return

        if "Switch" in stag:
            x1, y1 = self._s(x + max(0, (w - 40) / 2)), self._s(y + max(0, (h - 22) / 2))
            draw.rounded_rectangle([x1, y1, x1 + self._s(40), y1 + self._s(22)], radius=self._s(11), fill=(203, 213, 225, 255))
            draw.ellipse([x1 + self._s(3), y1 + self._s(3), x1 + self._s(19), y1 + self._s(19)], fill=(255, 255, 255, 255))
            return

        if "ProgressBar" in stag or "SeekBar" in stag:
            cy = self._s(y + h / 2)
            draw.rounded_rectangle([self._s(x + 4), cy - 3, self._s(x + w - 4), cy + 3], radius=3, fill=(226, 232, 240, 255))
            draw.rounded_rectangle([self._s(x + 4), cy - 3, self._s(x + w * 0.55), cy + 3], radius=3, fill=(79, 140, 255, 255))
            return

        if "WebView" in stag or "MapView" in stag or "TextureView" in stag or "SurfaceView" in stag:
            x1, y1, x2, y2 = self._s(x + 2), self._s(y + 2), self._s(x + w - 2), self._s(y + h - 2)
            draw.rounded_rectangle([x1, y1, x2, y2], radius=8, fill=(226, 232, 240, 180), outline=(148, 163, 184, 220), width=1)
            draw.text((x1 + 12, y1 + 12), stag, fill=(71, 85, 105, 255), font=self.res.get_font(self._s(12)))
            return

        if stag == "View" and len(elem) == 0:
            if not attr(elem, "background") and (h <= 2.5 or w <= 2.5):
                draw.rectangle([self._s(x), self._s(y), self._s(x + max(1.0, w)), self._s(y + max(1.0, h))], fill=(226, 232, 240, 255))
            return

        # Container layout dispatching
        children = [c for c in elem if attr(c, "visibility") != "gone" and simple_tag(c.tag) not in ("requestFocus", "Guideline")]
        if not children:
            return

        pl, pt, pr, pb = get_padding(elem, self.res)
        ix, iy = x + pl, y + pt
        iw, ih = max(1.0, w - pl - pr), max(1.0, h - pt - pb)

        if "ConstraintLayout" in stag:
            self._layout_constraint(canvas, draw, elem, ix, iy, iw, ih, depth, visited)
        elif "LinearLayout" in stag or "RadioGroup" in stag:
            orient = attr(elem, "orientation") or "horizontal"
            self._layout_linear(canvas, draw, children, orient, attr(elem, "gravity") or "", ix, iy, iw, ih, depth, visited)
        elif "RelativeLayout" in stag:
            self._layout_relative(canvas, draw, children, ix, iy, iw, ih, depth, visited)
        else:
            # FrameLayout / ScrollView / CardView / CoordinatorLayout / custom container
            if "ScrollView" in stag:
                self._layout_linear(canvas, draw, children, "vertical", "", ix, iy, iw, ih, depth, visited)
            else:
                self._layout_frame(canvas, draw, children, ix, iy, iw, ih, depth, visited)

    def _render_text_widget(self, draw: Any, elem: ET.Element, stag: str, x: float, y: float, w: float, h: float) -> None:
        raw_txt = attr(elem, "text") or attr(elem, "text", TOOLS_NS) or attr(elem, "hint") or ""
        txt = self.res.resolve_text(raw_txt)
        is_hint = not (attr(elem, "text") or attr(elem, "text", TOOLS_NS)) and bool(attr(elem, "hint"))
        if not txt:
            cid = clean_id(attr(elem, "id"))
            if cid:
                txt = re.sub(r"^(tv_|btn_|et_|act_|frag_|txt_)", "", cid).replace("_", " ")[:18]

        x1, y1, x2, y2 = self._s(x), self._s(y), self._s(x + w), self._s(y + h)
        if x2 <= x1 or y2 <= y1:
            return
        if "Button" in stag and not attr(elem, "background"):
            draw.rounded_rectangle([x1, y1, x2, y2], radius=self._s(8), fill=(79, 140, 255, 255))
            default_tc = (255, 255, 255, 255)
        elif "EditText" in stag:
            if not attr(elem, "background"):
                draw.rounded_rectangle([x1, y1, x2, y2], radius=self._s(6), fill=(255, 255, 255, 255), outline=(203, 213, 225, 255), width=1)
            default_tc = (148, 163, 184, 255) if is_hint else (30, 41, 59, 255)
        else:
            default_tc = (148, 163, 184, 255) if is_hint else (51, 65, 85, 255)

        tc = parse_color(attr(elem, "textColor"), self.res.colors, default_tc) or default_tc
        ts = parse_dp(attr(elem, "textSize"), self.res.dimens, 13.0)
        font = self.res.get_font(self._s(max(9.0, min(24.0, ts))))

        pl, pt, pr, pb = get_padding(elem, self.res)
        if not txt:
            return

        # Clip text to available width
        max_px = max(16, (x2 - x1) - self._s(pl + pr) - 4)
        disp = txt
        while len(disp) > 1 and draw.textlength(disp, font=font) > max_px:
            disp = disp[:-1]
        if len(disp) < len(txt) and len(disp) > 2:
            disp = disp[:-1] + "…"

        tb = draw.textbbox((0, 0), disp, font=font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        grav = (attr(elem, "gravity") or ("center" if "Button" in stag else "start|center_vertical")).lower()

        if "center_horizontal" in grav or grav == "center":
            tx = x1 + max(self._s(pl), ((x2 - x1) - tw) // 2)
        elif "end" in grav or "right" in grav:
            tx = max(x1 + self._s(pl), x2 - self._s(pr) - tw - 2)
        else:
            tx = x1 + self._s(pl) + 2

        if "center_vertical" in grav or grav == "center":
            ty = y1 + max(0, ((y2 - y1) - th) // 2)
        elif "bottom" in grav:
            ty = max(y1, y2 - self._s(pb) - th - 2)
        else:
            ty = y1 + self._s(pt) + 1

        draw.text((tx, ty), disp, fill=tc, font=font)

    def _render_image_widget(self, canvas: Any, draw: Any, elem: ET.Element, x: float, y: float, w: float, h: float) -> None:
        src = attr(elem, "src") or attr(elem, "srcCompat", APP_NS) or attr(elem, "src", TOOLS_NS) or attr(elem, "background")
        radius = parse_dp(attr(elem, "rRadius", APP_NS) or attr(elem, "cornerRadius", APP_NS), self.res.dimens, 0.0)
        x1, y1, x2, y2 = self._s(x), self._s(y), self._s(x + w), self._s(y + h)
        if x2 <= x1 or y2 <= y1:
            return
        raster, shape_info, solid = self.res.resolve_drawable(src)
        if raster and raster.exists():
            self._paste_image(canvas, raster, x1, y1, x2 - x1, y2 - y1, radius_px=self._s(radius))
        elif shape_info:
            fc = parse_color(shape_info.get("fill"), self.res.colors, (226, 232, 240, 255))
            draw.rounded_rectangle([x1, y1, x2, y2], radius=self._s(shape_info.get("radius", radius)), fill=fc)
        elif solid:
            draw.rounded_rectangle([x1, y1, x2, y2], radius=self._s(radius), fill=solid)
        elif w >= 12 and h >= 12:
            # Subtle clean placeholder frame for vector/dynamic images
            rad = self._s(max(radius, 4.0))
            draw.rounded_rectangle([x1, y1, x2, y2], radius=rad, fill=(226, 232, 240, 160), outline=(148, 163, 184, 180), width=1)

    def _render_toolbar(self, draw: Any, elem: ET.Element, x: float, y: float, w: float, h: float) -> None:
        x1, y1, x2, y2 = self._s(x), self._s(y), self._s(x + w), self._s(y + h)
        if not attr(elem, "background"):
            draw.rectangle([x1, y1, x2, y2], fill=(255, 255, 255, 255))
            draw.line([x1, y2, x2, y2], fill=(226, 232, 240, 255), width=1)
        title = self.res.resolve_text(attr(elem, "title", APP_NS) or attr(elem, "title"))
        if title:
            draw.text((x1 + self._s(16), y1 + self._s(14)), title, fill=(30, 41, 59, 255), font=self.res.get_font(self._s(16)))

    def _render_list_widget(
        self, canvas: Any, draw: Any, elem: ET.Element, x: float, y: float, w: float, h: float, depth: int, visited: set
    ) -> None:
        item_lay = (attr(elem, "listitem", TOOLS_NS) or "").replace("@layout/", "").strip()
        if item_lay and item_lay in self.res.layouts and item_lay not in visited:
            try:
                item_root = ET.parse(self.res.layouts[item_lay]).getroot()
                if item_root.tag == "layout":
                    non_data = [c for c in item_root if c.tag != "data"]
                    item_root = non_data[0] if non_data else item_root
                _, ih = estimate_intrinsic_size(item_root, self.res, w, min(140.0, h / 2.0))
                ih = max(44.0, min(140.0, ih))
                cy = y
                count = 0
                while cy + ih <= y + h + 10 and count < 5:
                    self._render_node(canvas, draw, item_root, x, cy, w, min(ih, y + h - cy), depth + 1, visited | {item_lay})
                    cy += ih + 6.0
                    count += 1
                return
            except ET.ParseError:
                pass

        # Clean list skeleton rows
        if w < 36.0 or h < 24.0:
            return
        row_h = min(56.0, max(28.0, h / 2.0))
        cy = y + 6.0
        idx = 0
        while cy + row_h <= y + h and idx < 6:
            rx1, ry1, rx2, ry2 = self._s(x + 10), self._s(cy), self._s(x + w - 10), self._s(cy + row_h - 8)
            if rx2 <= rx1 + 12 or ry2 <= ry1 + 12:
                break
            draw.rounded_rectangle([rx1, ry1, rx2, ry2], radius=self._s(8), fill=(255, 255, 255, 220), outline=(226, 232, 240, 255), width=1)
            if rx2 - rx1 > 70 and ry2 - ry1 > 24:
                draw.rounded_rectangle([rx1 + 10, ry1 + 10, min(rx2 - 10, rx1 + 44), ry2 - 10], radius=6, fill=(226, 232, 240, 255))
                if rx2 - rx1 > 120:
                    draw.rounded_rectangle([rx1 + 56, ry1 + 13, max(rx1 + 66, rx2 - 42), min(ry2 - 6, ry1 + 24)], radius=4, fill=(203, 213, 225, 255))
                    if ry2 - ry1 > 40:
                        draw.rounded_rectangle([rx1 + 56, ry1 + 31, max(rx1 + 66, rx2 - 92), min(ry2 - 6, ry1 + 40)], radius=4, fill=(226, 232, 240, 255))
            cy += row_h
            idx += 1

    def _layout_linear(
        self,
        canvas: Any,
        draw: Any,
        children: List[ET.Element],
        orientation: str,
        parent_gravity: str,
        x: float,
        y: float,
        w: float,
        h: float,
        depth: int,
        visited: set,
    ) -> None:
        is_vert = orientation != "horizontal"
        total_weight = sum(float(attr(c, "layout_weight") or 0.0) for c in children)
        fixed_used = 0.0
        measured: List[Tuple[ET.Element, float, float, Tuple[float, float, float, float], float]] = []

        for ch in children:
            ml, mt, mr, mb = get_margin(ch, self.res)
            wt = float(attr(ch, "layout_weight") or 0.0)
            cw, chh = estimate_intrinsic_size(ch, self.res, max(1.0, w - ml - mr), max(1.0, h - mt - mb), depth + 1)
            if is_vert:
                if wt > 0 and attr(ch, "layout_height") in ("0dp", "0"):
                    chh = 0.0
                fixed_used += chh + mt + mb
            else:
                if wt > 0 and attr(ch, "layout_width") in ("0dp", "0"):
                    cw = 0.0
                fixed_used += cw + ml + mr
            measured.append((ch, cw, chh, (ml, mt, mr, mb), wt))

        rem = max(0.0, (h if is_vert else w) - fixed_used)
        cursor = y if is_vert else x
        pgrav = parent_gravity.lower()

        for ch, cw, chh, (ml, mt, mr, mb), wt in measured:
            if wt > 0 and total_weight > 0:
                extra = rem * (wt / total_weight)
                if is_vert:
                    chh += extra
                else:
                    cw += extra

            lgrav = (attr(ch, "layout_gravity") or pgrav).lower()
            if is_vert:
                if cursor >= y + h:
                    break
                cy = cursor + mt
                avail_h = max(1.0, min(chh, (y + h) - cy))
                if "center_horizontal" in lgrav or lgrav == "center":
                    cx = x + max(ml, (w - cw) / 2.0)
                elif "end" in lgrav or "right" in lgrav:
                    cx = x + max(ml, w - cw - mr)
                else:
                    cx = x + ml
                self._render_node(canvas, draw, ch, cx, cy, min(cw, w - ml - mr), avail_h, depth + 1, visited)
                cursor = cy + chh + mb
            else:
                if cursor >= x + w:
                    break
                cx = cursor + ml
                avail_w = max(1.0, min(cw, (x + w) - cx))
                if "center_vertical" in lgrav or lgrav == "center":
                    cy = y + max(mt, (h - chh) / 2.0)
                elif "bottom" in lgrav:
                    cy = y + max(mt, h - chh - mb)
                else:
                    cy = y + mt
                self._render_node(canvas, draw, ch, cx, cy, avail_w, min(chh, h - mt - mb), depth + 1, visited)
                cursor = cx + cw + mr

    def _layout_frame(
        self, canvas: Any, draw: Any, children: List[ET.Element], x: float, y: float, w: float, h: float, depth: int, visited: set
    ) -> None:
        for ch in children:
            ml, mt, mr, mb = get_margin(ch, self.res)
            cw, chh = estimate_intrinsic_size(ch, self.res, max(1.0, w - ml - mr), max(1.0, h - mt - mb), depth + 1)
            grav = (attr(ch, "layout_gravity") or "").lower()
            if "center_horizontal" in grav or grav == "center":
                cx = x + (w - cw) / 2.0
            elif "end" in grav or "right" in grav:
                cx = x + w - cw - mr
            else:
                cx = x + ml
            if "center_vertical" in grav or grav == "center":
                cy = y + (h - chh) / 2.0
            elif "bottom" in grav:
                cy = y + h - chh - mb
            else:
                cy = y + mt
            self._render_node(canvas, draw, ch, cx, cy, min(cw, w), min(chh, h), depth + 1, visited)

    def _layout_relative(
        self, canvas: Any, draw: Any, children: List[ET.Element], x: float, y: float, w: float, h: float, depth: int, visited: set
    ) -> None:
        rects: Dict[str, Tuple[float, float, float, float]] = {}
        fallback_y = y
        for ch in children:
            ml, mt, mr, mb = get_margin(ch, self.res)
            cw, chh = estimate_intrinsic_size(ch, self.res, max(1.0, w - ml - mr), max(1.0, h - mt - mb), depth + 1)
            cx = x + ml
            cy = fallback_y + mt

            if attr(ch, "layout_alignParentEnd") == "true" or attr(ch, "layout_alignParentRight") == "true":
                cx = x + w - cw - mr
            elif attr(ch, "layout_centerHorizontal") == "true" or attr(ch, "layout_centerInParent") == "true":
                cx = x + (w - cw) / 2.0
            to_end = clean_id(attr(ch, "layout_toEndOf") or attr(ch, "layout_toRightOf"))
            if to_end and to_end in rects:
                cx = rects[to_end][0] + rects[to_end][2] + ml

            if attr(ch, "layout_alignParentBottom") == "true":
                cy = y + h - chh - mb
            elif attr(ch, "layout_centerVertical") == "true" or attr(ch, "layout_centerInParent") == "true":
                cy = y + (h - chh) / 2.0
            elif attr(ch, "layout_alignParentTop") == "true":
                cy = y + mt
            below = clean_id(attr(ch, "layout_below"))
            if below and below in rects:
                cy = rects[below][1] + rects[below][3] + mt
            above = clean_id(attr(ch, "layout_above"))
            if above and above in rects:
                cy = rects[above][1] - chh - mb

            cid = clean_id(attr(ch, "id"))
            if cid:
                rects[cid] = (cx, cy, cw, chh)
            self._render_node(canvas, draw, ch, cx, cy, min(cw, w), min(chh, h), depth + 1, visited)
            fallback_y = max(fallback_y, cy + chh + mb)

    def _layout_constraint(
        self, canvas: Any, draw: Any, parent: ET.Element, x: float, y: float, w: float, h: float, depth: int, visited: set
    ) -> None:
        # Collect Guidelines first
        rects: Dict[str, Tuple[float, float, float, float]] = {"parent": (x, y, w, h)}
        for ch in parent:
            if simple_tag(ch.tag) == "Guideline":
                gid = clean_id(attr(ch, "id"))
                if not gid:
                    continue
                orient = attr(ch, "orientation") or "vertical"
                pct = attr(ch, "layout_constraintGuide_percent", APP_NS)
                begin = attr(ch, "layout_constraintGuide_begin", APP_NS)
                if orient == "horizontal":
                    gy = y + (h * float(pct) if pct else parse_dp(begin, self.res.dimens, 0.0))
                    rects[gid] = (x, gy, w, 0.0)
                else:
                    gx = x + (w * float(pct) if pct else parse_dp(begin, self.res.dimens, 0.0))
                    rects[gid] = (gx, y, 0.0, h)

        children = [c for c in parent if attr(c, "visibility") != "gone" and simple_tag(c.tag) not in ("requestFocus", "Guideline")]
        computed: List[Tuple[ET.Element, float, float, float, float]] = []

        # 2 passes so forward ID references resolve cleanly
        for _pass in range(2):
            computed = []
            for ch in children:
                ml, mt, mr, mb = get_margin(ch, self.res)
                w_raw = attr(ch, "layout_width") or "wrap_content"
                h_raw = attr(ch, "layout_height") or "wrap_content"

                s2s = clean_id(attr(ch, "layout_constraintStart_toStartOf", APP_NS) or attr(ch, "layout_constraintLeft_toLeftOf", APP_NS))
                s2e = clean_id(attr(ch, "layout_constraintStart_toEndOf", APP_NS) or attr(ch, "layout_constraintLeft_toRightOf", APP_NS))
                e2e = clean_id(attr(ch, "layout_constraintEnd_toEndOf", APP_NS) or attr(ch, "layout_constraintRight_toRightOf", APP_NS))
                e2s = clean_id(attr(ch, "layout_constraintEnd_toStartOf", APP_NS) or attr(ch, "layout_constraintRight_toLeftOf", APP_NS))
                t2t = clean_id(attr(ch, "layout_constraintTop_toTopOf", APP_NS))
                t2b = clean_id(attr(ch, "layout_constraintTop_toBottomOf", APP_NS))
                b2b = clean_id(attr(ch, "layout_constraintBottom_toBottomOf", APP_NS))
                b2t = clean_id(attr(ch, "layout_constraintBottom_toTopOf", APP_NS))

                left_anchor: Optional[float] = None
                if s2s and s2s in rects:
                    left_anchor = rects[s2s][0] + ml
                elif s2e and s2e in rects:
                    left_anchor = rects[s2e][0] + rects[s2e][2] + ml

                right_anchor: Optional[float] = None
                if e2e and e2e in rects:
                    right_anchor = rects[e2e][0] + rects[e2e][2] - mr
                elif e2s and e2s in rects:
                    right_anchor = rects[e2s][0] - mr

                top_anchor: Optional[float] = None
                if t2t and t2t in rects:
                    top_anchor = rects[t2t][1] + mt
                elif t2b and t2b in rects:
                    top_anchor = rects[t2b][1] + rects[t2b][3] + mt

                bot_anchor: Optional[float] = None
                if b2b and b2b in rects:
                    bot_anchor = rects[b2b][1] + rects[b2b][3] - mb
                elif b2t and b2t in rects:
                    bot_anchor = rects[b2t][1] - mb

                span_w = max(1.0, (right_anchor - left_anchor)) if (left_anchor is not None and right_anchor is not None) else max(1.0, w - ml - mr)
                span_h = max(1.0, (bot_anchor - top_anchor)) if (top_anchor is not None and bot_anchor is not None) else max(1.0, h - mt - mb)

                est_w, est_h = estimate_intrinsic_size(ch, self.res, span_w, span_h, depth + 1)
                cw = span_w if w_raw in ("0dp", "0", "match_parent") else est_w
                chh = span_h if h_raw in ("0dp", "0", "match_parent") else est_h

                # Re-apply dimensionRatio if 0dp on one axis
                ratio_str = attr(ch, "layout_constraintDimensionRatio", APP_NS)
                if ratio_str:
                    rm = re.search(r"(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)", ratio_str)
                    if rm:
                        rw, rh = float(rm.group(1)), float(rm.group(2))
                        if rw > 0 and rh > 0:
                            if h_raw in ("0dp", "0"):
                                chh = cw * (rh / rw)
                            elif w_raw in ("0dp", "0"):
                                cw = chh * (rw / rh)

                h_bias = float(attr(ch, "layout_constraintHorizontal_bias", APP_NS) or 0.5)
                v_bias = float(attr(ch, "layout_constraintVertical_bias", APP_NS) or 0.5)

                if left_anchor is not None and right_anchor is not None:
                    cx = left_anchor + max(0.0, (right_anchor - left_anchor) - cw) * h_bias
                elif left_anchor is not None:
                    cx = left_anchor
                elif right_anchor is not None:
                    cx = right_anchor - cw
                else:
                    cx = x + ml

                if top_anchor is not None and bot_anchor is not None:
                    cy = top_anchor + max(0.0, (bot_anchor - top_anchor) - chh) * v_bias
                elif top_anchor is not None:
                    cy = top_anchor
                elif bot_anchor is not None:
                    cy = bot_anchor - chh
                else:
                    cy = y + mt

                cid = clean_id(attr(ch, "id"))
                if cid:
                    rects[cid] = (cx, cy, cw, chh)
                computed.append((ch, cx, cy, cw, chh))

        for ch, cx, cy, cw, chh in computed:
            self._render_node(canvas, draw, ch, cx, cy, cw, chh, depth + 1, visited)
