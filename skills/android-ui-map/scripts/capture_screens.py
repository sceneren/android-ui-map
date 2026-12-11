#!/usr/bin/env python3
"""
Screenshot collector & renderer for android-ui-map (v2.0).

Preview strategy:
  - Existing snapshots: --auto-scan / --screenshots-dir
  - Jetpack Compose: --render-compose-previews (Android Studio CLI `render-compose-preview`)
  - Traditional XML View (--capture-xml-auto, or auto-triggered with --render-compose-previews):
      1. Option A (Primary): Online ADB real device / emulator automatic capture (`adb_capture.py`)
         - 100% real-device fidelity, zero code modification
      2. Option C (Fallback / Gap-Filler): Zero-invasion Gradle --init-script
         + Robolectric Native Graphics (`@GraphicsMode(NATIVE)`, `layoutlib_render.py`)
         - Works on BOTH `com.android.application` (`:app`) and `com.android.library` modules
         - Pixel-identical to Android Studio XML preview with ZERO project code modifications
  - Manual / incremental ADB capture: --adb-current, --adb-node <id>, --adb-watch <seconds>
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def parse_aspect_ratio(spec: str) -> Optional[float]:
    """Parse ratio string like '9:16' (mobile portrait 16:9) or '16:9'. Returns width/height or None."""
    s = (spec or "").strip().lower()
    if not s or s == "original":
        return None
    m = re.match(r"^(\d+(?:\.\d+)?)\s*[:/]\s*(\d+(?:\.\d+)?)$", s)
    if not m:
        return None
    w, h = float(m.group(1)), float(m.group(2))
    if w <= 0 or h <= 0:
        return None
    return w / h


def normalize_image_aspect_ratio(img_path: Path, aspect_ratio: str = "9:16") -> None:
    """
    Normalize a captured/rendered preview image to exact target ratio (default 9:16 portrait):
      - If taller than target (e.g. 1080x2280), crop from top to show exact first-screen viewport.
      - If shorter/wider than target (e.g. compact dialog), center on matching edge-color canvas.
    """
    target = parse_aspect_ratio(aspect_ratio)
    if target is None or not img_path.exists():
        return
    try:
        from PIL import Image  # type: ignore

        with Image.open(img_path) as im:
            w, h = im.size
            if w <= 0 or h <= 0:
                return
            cur = w / float(h)
            if abs(cur - target) / target <= 0.02:
                return
            target_h = int(round(w / target))
            if h > target_h:
                out_im = im.crop((0, 0, w, target_h))
            else:
                rgb = im.convert("RGBA")
                bg_px = rgb.getpixel((0, 0))
                if bg_px[3] < 200:
                    bg_px = (15, 23, 42, 255)
                out_im = Image.new("RGBA", (w, target_h), bg_px)
                offset_y = (target_h - h) // 2
                out_im.paste(rgb, (0, offset_y), rgb)
            out_im.save(img_path, format="PNG", optimize=True)
    except Exception:
        pass


def find_android_cli() -> Optional[str]:
    candidates = [
        shutil.which("android-cli"),
        shutil.which("android"),
        str(Path.home() / ".android" / "bin" / "android-cli.exe"),
        str(Path.home() / ".android" / "bin" / "android-cli"),
        str(Path.home() / ".android" / "bin" / "android.exe"),
        str(Path.home() / ".android" / "bin" / "android"),
    ]
    for c in candidates:
        if c and Path(c).is_file():
            if "cmdline-tools" in str(c).lower():
                continue
            return str(c)
    return None


def find_ready_studio_project(cli_exe: str, project_root: Path) -> Optional[str]:
    try:
        proc = subprocess.run([cli_exe, "studio", "check"], capture_output=True, text=True, timeout=15)
        if proc.returncode != 0:
            return None
        norm_root = project_root.resolve().as_posix().lower().rstrip("/")
        for line in proc.stdout.splitlines():
            m = re.search(r"\bREADY\s+(\S+)\s+(.+)$", line.strip())
            if not m:
                continue
            pname = m.group(1).strip()
            ppath = m.group(2).strip().replace("\\", "/").lower().rstrip("/")
            if ppath == norm_root or pname.lower() == project_root.name.lower():
                return pname
    except Exception:
        return None
    return None


def normalize_token(text: str) -> str:
    s = re.sub(r"(Activity|Fragment|Screen|Page|Route|Dialog|BottomSheet|Preview|Snapshot|Test)$", "", text, flags=re.I)
    s = re.sub(r"[^a-z0-9]+", "", s.lower())
    return s or re.sub(r"[^a-z0-9]+", "", text.lower())


def pick_primary_layout(node: Dict[str, Any]) -> str:
    """Choose the primary screen layout over list item / empty-state layouts."""
    layouts = node.get("layouts") or []
    if len(layouts) <= 1:
        return layouts[0] if layouts else ""
    stype = node.get("screenType", "")
    norm_screen = normalize_token(node.get("name", ""))

    def score(lname: str) -> int:
        low = lname.lower()
        sc = 0
        if low.startswith(("item_", "rv_", "empty_", "layout_rv_", "view_", "include_", "header_", "footer_")) or "_item_" in low or low.endswith(("_item", "_empty")):
            sc -= 80
        if stype == "activity" and low.startswith(("activity_", "act_")):
            sc += 50
        elif stype == "fragment" and low.startswith(("fragment_", "frag_", "fg_")):
            sc += 50
        elif stype in ("dialog", "bottom_sheet") and low.startswith(("dialog_", "dg_", "bottom_sheet_", "sheet_", "bs_", "popup_")):
            sc += 50
        norm_l = re.sub(r"^(activity|act|fragment|frag|fg|dialog|dg|bottom_sheet|sheet|popup)_", "", low)
        norm_l = re.sub(r"[^a-z0-9]+", "", norm_l)
        if norm_l and norm_screen:
            if norm_l == norm_screen:
                sc += 60
            elif norm_l in norm_screen or norm_screen in norm_l:
                sc += 30
        return sc

    return max(layouts, key=score)


def score_match(image_path: Path, node: Dict[str, Any]) -> int:
    stem = image_path.stem.lower()
    stem_norm = normalize_token(image_path.stem)
    name = node["name"]
    name_lower = name.lower()
    name_norm = normalize_token(name)

    if stem == name_lower:
        return 100
    for prev in node.get("previews", []):
        if stem == prev["name"].lower() or prev["name"].lower() in stem:
            return 95
    for lay in node.get("layouts", []):
        if stem == lay.lower() or lay.lower() in stem:
            return 90
    if name_lower in stem:
        return 85
    if stem_norm and name_norm and stem_norm == name_norm:
        return 80
    if stem_norm and name_norm and len(name_norm) >= 4 and (name_norm in stem_norm or stem_norm in name_norm):
        return 65
    return 0


def find_repo_snapshots(project_root: Path, exclude_dir: Optional[Path] = None) -> List[Path]:
    found: List[Path] = []
    preferred_hints = ("roborazzi", "paparazzi", "snapshot", "screenshot", "golden", "preview")
    skip_dirs = {
        ".git",
        ".gradle",
        ".idea",
        ".kotlin",
        ".cxx",
        ".apifox",
        ".codegraph",
        "build",
        "ui-map",
        "node_modules",
        "drawable",
        "mipmap",
        "drawable-hdpi",
        "drawable-xhdpi",
        "drawable-xxhdpi",
        "drawable-xxxhdpi",
        "intermediates",
        "generated",
        "tmp",
        "kotlin",
        "classes",
    }
    excl_resolved = exclude_dir.resolve() if exclude_dir else None

    for dirpath, dirnames, filenames in os.walk(project_root):
        cur_p = Path(dirpath).resolve()
        if excl_resolved and (cur_p == excl_resolved or excl_resolved in cur_p.parents):
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if d not in skip_dirs and not d.startswith(".")]
        low_path = dirpath.lower()
        if not any(h in low_path for h in preferred_hints):
            continue
        for fn in filenames:
            p = Path(dirpath) / fn
            if p.suffix.lower() in IMAGE_EXTS:
                found.append(p)

    for rel_pat in ("*/build/outputs/roborazzi", "*/build/reports/paparazzi", "build/outputs/roborazzi", "build/reports/paparazzi"):
        for cand in project_root.glob(rel_pat):
            if cand.is_dir():
                for p in cand.rglob("*"):
                    if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
                        found.append(p)
    return found


def bind_images_to_nodes(
    images: List[Path],
    graph: Dict[str, Any],
    graph_dir: Path,
    out_dir: Path,
    source_label: str,
    overwrite: bool = False,
    aspect_ratio: str = "9:16",
    include_unrouted: bool = False,
) -> int:
    screens = [
        n
        for n in graph["nodes"]
        if n["kind"] == "screen"
        and (
            include_unrouted
            or n.get("hasRoute", True)
            or bool(n.get("route"))
            or n.get("screenType") in ("dialog", "bottom_sheet")
        )
    ]
    out_dir.mkdir(parents=True, exist_ok=True)
    matched = 0

    for node in screens:
        if node.get("screenshot") and not overwrite:
            continue
        best_score = 0
        best_img: Optional[Path] = None
        for img in images:
            sc = score_match(img, node)
            if sc > best_score:
                best_score = sc
                best_img = img
        if best_img and best_score >= 80:
            dest_name = f"{node['name']}{best_img.suffix.lower()}"
            dest_path = out_dir / dest_name
            if best_img.resolve() != dest_path.resolve():
                shutil.copy2(best_img, dest_path)
            normalize_image_aspect_ratio(dest_path, aspect_ratio)
            try:
                rel = dest_path.resolve().relative_to(graph_dir.resolve()).as_posix()
            except ValueError:
                rel = dest_path.resolve().as_posix()
            node["screenshot"] = rel
            node["screenshotSource"] = source_label
            matched += 1
            print(f"  [matched:{best_score}] {node['name']} <- {best_img.name}")
    return matched


def render_single_studio_preview(
    cli_exe: str,
    studio_proj: str,
    src_file: Path,
    preview_name: str,
    dest_png: Path,
) -> Tuple[bool, str]:
    cmd = [
        cli_exe,
        "studio",
        "render-compose-preview",
        f"--project={studio_proj}",
        f"--output-image-file={dest_png}",
        str(src_file),
        preview_name,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if proc.returncode == 0 and dest_png.exists() and dest_png.stat().st_size > 200:
            return True, "ok"
        combined = (proc.stdout + "\n" + proc.stderr).strip()
        avail_m = re.search(r"Previews in the file:\s*([^\n.]+)", combined)
        if avail_m:
            alts = [a.strip() for a in avail_m.group(1).split(",") if a.strip()]
            if alts and alts[0] != preview_name:
                cmd[-1] = alts[0]
                proc2 = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                if proc2.returncode == 0 and dest_png.exists() and dest_png.stat().st_size > 200:
                    return True, f"ok (fallback:{alts[0]})"
        return False, combined[:180]
    except Exception as exc:
        return False, str(exc)


def render_compose_previews(
    project_root: Path,
    graph: Dict[str, Any],
    graph_dir: Path,
    out_dir: Path,
    overwrite: bool = False,
    main_screens_only: bool = False,
    limit: int = 0,
    aspect_ratio: str = "9:16",
    include_unrouted: bool = False,
) -> int:
    cli_exe = find_android_cli()
    if not cli_exe:
        print("INFO: android-cli not found; skipping --render-compose-previews.")
        return 0

    studio_proj = find_ready_studio_project(cli_exe, project_root)
    if not studio_proj:
        print(
            f"INFO: Project '{project_root.name}' is not open/READY in Android Studio (`android-cli studio check`). "
            "Open the project in Android Studio to enable automatic Compose @Preview rendering."
        )
        return 0

    print(f"Connected to Android Studio project '{studio_proj}' via {cli_exe}")
    out_dir.mkdir(parents=True, exist_ok=True)
    rendered = 0
    attempted = 0

    candidates = [
        n
        for n in graph["nodes"]
        if n["kind"] == "screen"
        and n.get("previews")
        and (
            include_unrouted
            or n.get("hasRoute", True)
            or bool(n.get("route"))
            or n.get("screenType") in ("dialog", "bottom_sheet")
        )
        and (overwrite or not n.get("screenshot"))
        and (not main_screens_only or n.get("screenType") not in ("dialog", "bottom_sheet"))
    ]
    candidates.sort(key=lambda n: (1 if n.get("screenType") in ("dialog", "bottom_sheet") else 0, n["module"], n["name"]))

    for node in candidates:
        if limit > 0 and attempted >= limit:
            break
        prev = node["previews"][0]
        src_file = (project_root / prev["file"]).resolve()
        if not src_file.exists():
            continue
        dest_png = out_dir / f"{node['name']}.png"
        if dest_png.exists() and dest_png.stat().st_size > 200 and not overwrite:
            normalize_image_aspect_ratio(dest_png, aspect_ratio)
            try:
                rel = dest_png.resolve().relative_to(graph_dir.resolve()).as_posix()
            except ValueError:
                rel = dest_png.resolve().as_posix()
            node["screenshot"] = rel
            node["screenshotSource"] = "studio-preview"
            rendered += 1
            print(f"  [cached] {node['name']} <- {dest_png.name}")
            continue

        attempted += 1
        ok, msg = render_single_studio_preview(cli_exe, studio_proj, src_file, prev["name"], dest_png)
        if ok:
            normalize_image_aspect_ratio(dest_png, aspect_ratio)
            try:
                rel = dest_png.resolve().relative_to(graph_dir.resolve()).as_posix()
            except ValueError:
                rel = dest_png.resolve().as_posix()
            node["screenshot"] = rel
            node["screenshotSource"] = "studio-preview"
            rendered += 1
            print(f"  [rendered] {node['name']} via {prev['name']} ({msg})")
        else:
            print(f"  [skip] {node['name']} ({prev['name']}): {msg}", file=sys.stderr)
    return rendered


def run_adb_single_capture(
    adb_exe: str,
    dest: Path,
    serial: Optional[str] = None,
) -> bool:
    cmd = [adb_exe]
    if serial:
        cmd += ["-s", serial]
    cmd += ["exec-out", "screencap", "-p"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=20, check=False)
        if proc.returncode == 0 and proc.stdout.startswith(b"\x89PNG"):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(proc.stdout)
            return True
        print(f"ERROR: adb screencap failed (code {proc.returncode}): {proc.stderr.decode('utf-8', 'ignore')}", file=sys.stderr)
        return False
    except Exception as exc:
        print(f"ERROR: adb screencap exception: {exc}", file=sys.stderr)
        return False


def get_resumed_activity(adb_exe: str, serial: Optional[str] = None) -> Optional[str]:
    cmd = [adb_exe]
    if serial:
        cmd += ["-s", serial]
    cmd += ["shell", "dumpsys", "activity", "activities"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
        if proc.returncode != 0:
            return None
        for pattern in (
            r"topResumedActivity=ActivityRecord\{[^}]*\s+[\w.]+/([\w.$]+)",
            r"mResumedActivity:\s*ActivityRecord\{[^}]*\s+[\w.]+/([\w.$]+)",
            r"ResumedActivity:\s*ActivityRecord\{[^}]*\s+[\w.]+/([\w.$]+)",
        ):
            m = re.search(pattern, proc.stdout)
            if m:
                act = m.group(1)
                return act.split(".")[-1].split("$")[0]
    except Exception:
        return None
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect and render Android UI screenshots into graph.json")
    parser.add_argument("project_root", help="Path to Android project root")
    parser.add_argument("--graph", required=True, help="Path to graph.json to update")
    parser.add_argument("--out-dir", help="Directory to store collected screenshots (default: <graph_dir>/screenshots)")
    parser.add_argument("--auto-scan", action="store_true", help="Scan project for Roborazzi/Paparazzi/snapshot PNGs")
    parser.add_argument("--screenshots-dir", help="Import and fuzzy-match images from a custom folder")
    parser.add_argument("--render-compose-previews", action="store_true", help="Render Compose @Preview/@AppPreview via Android Studio CLI")
    parser.add_argument("--capture-xml-auto", action="store_true", help="For XML View screens: use Option A (ADB real device/emulator) first when online, then Option C (zero-invasion Robolectric Native Graphics) for remaining/offline XML screens")
    parser.add_argument("--adb-crawl", action="store_true", help="Force Option A: real-device/emulator automatic crawl & capture via ADB")
    parser.add_argument("--adb-watch", type=int, default=0, help="Option A watch mode: auto-capture every new Activity/Fragment for N seconds while user taps on device")
    parser.add_argument("--render-xml-layoutlib", action="store_true", help="Force Option C: zero-invasion Gradle --init-script + Robolectric Native Graphics XML rendering")
    parser.add_argument("--no-xml-capture", action="store_true", help="Disable automatic XML View capture fallback")
    parser.add_argument("--max-crawl-steps", type=int, default=24, help="Max UI click steps for Option A ADB crawl (default: 24)")
    parser.add_argument("--max-direct-launches", type=int, default=25, help="Max direct am-start Activity launches for Option A (default: 25)")
    parser.add_argument("--robolectric-version", default="4.14.1", help="Robolectric version for Option C Native Graphics (default: 4.14.1)")
    parser.add_argument("--main-screens-only", action="store_true", help="Only render Compose main screens (skip dialogs/sheets)")
    parser.add_argument("--limit", type=int, default=0, help="Max Compose previews to render in one run (0 = all)")
    parser.add_argument("--adb-current", action="store_true", help="Capture current ADB screen and match resumed Activity")
    parser.add_argument("--adb-node", help="Capture current ADB screen and bind to specific node id or name")
    parser.add_argument("--serial", help="ADB device serial (optional)")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite already-bound screenshots")
    parser.add_argument("--aspect-ratio", default="9:16", help="Normalize preview aspect ratio (default: 9:16 mobile portrait; 'original' to disable)")
    parser.add_argument("--include-unrouted", action="store_true", help="Also render/bind unrouted screens")
    args = parser.parse_args()

    script_dir = Path(__file__).resolve().parent
    if str(script_dir) not in sys.path:
        sys.path.insert(0, str(script_dir))

    project_root = Path(args.project_root).resolve()
    graph_path = Path(args.graph).resolve()
    if not graph_path.exists():
        print(f"ERROR: graph.json not found: {graph_path}", file=sys.stderr)
        return 1

    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    graph_dir = graph_path.parent
    out_dir = Path(args.out_dir).resolve() if args.out_dir else (graph_dir / "screenshots")
    normalize_fn = lambda p: normalize_image_aspect_ratio(p, args.aspect_ratio)
    total_added = 0

    if args.screenshots_dir:
        sdir = Path(args.screenshots_dir).resolve()
        if sdir.is_dir():
            imgs = [p for p in sdir.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_EXTS]
            print(f"Scanning custom screenshots dir ({len(imgs)} images): {sdir}")
            total_added += bind_images_to_nodes(
                imgs, graph, graph_dir, out_dir, "local-dir", args.overwrite, args.aspect_ratio, args.include_unrouted
            )

    if args.auto_scan:
        imgs = find_repo_snapshots(project_root, exclude_dir=out_dir)
        print(f"Auto-scanned project snapshots ({len(imgs)} images found)")
        total_added += bind_images_to_nodes(
            imgs, graph, graph_dir, out_dir, "repo-snapshot", args.overwrite, args.aspect_ratio, args.include_unrouted
        )

    if args.render_compose_previews:
        total_added += render_compose_previews(
            project_root=project_root,
            graph=graph,
            graph_dir=graph_dir,
            out_dir=out_dir,
            overwrite=args.overwrite,
            main_screens_only=args.main_screens_only,
            limit=args.limit,
            aspect_ratio=args.aspect_ratio,
            include_unrouted=args.include_unrouted,
        )

    # Traditional XML View / Live Device Capture: Option A (ADB real device/emulator) -> Option C (Zero-Invasion Layoutlib)
    has_uncaptured_xml = any(
        n["kind"] == "screen"
        and n.get("uiStack") in ("xml", "hybrid")
        and (args.overwrite or not n.get("screenshot"))
        for n in graph["nodes"]
    )

    run_auto_xml = (args.capture_xml_auto or (args.render_compose_previews and has_uncaptured_xml)) and not args.no_xml_capture

    if args.adb_watch > 0:
        import adb_capture

        total_added += adb_capture.run_adb_auto_capture(
            project_root=project_root,
            graph=graph,
            graph_dir=graph_dir,
            out_dir=out_dir,
            normalize_fn=normalize_fn,
            serial=args.serial,
            overwrite=args.overwrite,
            watch_seconds=args.adb_watch,
        )
    elif args.adb_crawl or run_auto_xml:
        import adb_capture

        adb_exe = adb_capture.find_adb()
        online_devices = adb_capture.list_online_devices(adb_exe) if adb_exe else []
        if online_devices:
            print(f"Detected online ADB device(s): {online_devices} -> using Option A (Real Device Capture)")
            added_a = adb_capture.run_adb_auto_capture(
                project_root=project_root,
                graph=graph,
                graph_dir=graph_dir,
                out_dir=out_dir,
                normalize_fn=normalize_fn,
                serial=args.serial,
                overwrite=args.overwrite,
                max_crawl_steps=args.max_crawl_steps,
                max_direct_launches=args.max_direct_launches,
            )
            total_added += added_a

        # Check if uncaptured XML screens still remain (either no device online, or deep pages Option A couldn't reach)
        still_missing_xml = any(
            n["kind"] == "screen"
            and n.get("layouts")
            and not n.get("screenshot")
            for n in graph["nodes"]
        )
        if run_auto_xml and not args.adb_crawl and still_missing_xml:
            if not online_devices:
                print("No online ADB device/emulator detected -> falling back to Option C (Zero-Invasion Robolectric Native Graphics)")
            else:
                print("Filling remaining uncaptured XML screens via Option C (Zero-Invasion Robolectric Native Graphics)")
            import layoutlib_render

            total_added += layoutlib_render.render_xml_via_layoutlib(
                project_root=project_root,
                graph=graph,
                graph_dir=graph_dir,
                out_dir=out_dir,
                pick_layout_fn=pick_primary_layout,
                normalize_fn=normalize_fn,
                overwrite=False,
                robolectric_version=args.robolectric_version,
            )
        elif not online_devices and args.adb_crawl:
            print("INFO: --adb-crawl requested, but no online ADB device/emulator was found.")

    if args.render_xml_layoutlib and not run_auto_xml:
        import layoutlib_render

        total_added += layoutlib_render.render_xml_via_layoutlib(
            project_root=project_root,
            graph=graph,
            graph_dir=graph_dir,
            out_dir=out_dir,
            pick_layout_fn=pick_primary_layout,
            normalize_fn=normalize_fn,
            overwrite=args.overwrite,
            robolectric_version=args.robolectric_version,
        )

    if args.adb_current or args.adb_node:
        import adb_capture

        adb_exe = adb_capture.find_adb()
        if not adb_exe:
            print("ERROR: adb not found on PATH", file=sys.stderr)
            return 1
        target_node: Optional[Dict[str, Any]] = None
        if args.adb_node:
            for n in graph["nodes"]:
                if n["kind"] == "screen" and (n["id"] == args.adb_node or n["name"] == args.adb_node):
                    target_node = n
                    break
            if not target_node:
                print(f"ERROR: screen node not found: {args.adb_node}", file=sys.stderr)
                return 1
        else:
            resumed = get_resumed_activity(adb_exe, args.serial)
            if resumed:
                for n in graph["nodes"]:
                    if n["kind"] == "screen" and n["name"].lower() == resumed.lower():
                        target_node = n
                        break
            if not target_node:
                print(f"WARN: resumed activity '{resumed}' did not match any screen node in graph.json", file=sys.stderr)
                return 2

        dest = out_dir / f"{target_node['name']}.png"
        if run_adb_single_capture(adb_exe, dest, args.serial):
            normalize_image_aspect_ratio(dest, args.aspect_ratio)
            try:
                rel = dest.resolve().relative_to(graph_dir.resolve()).as_posix()
            except ValueError:
                rel = dest.resolve().as_posix()
            target_node["screenshot"] = rel
            target_node["screenshotSource"] = "adb"
            total_added += 1
            print(f"  [adb] captured {target_node['name']} -> {dest}")

    screens = [n for n in graph["nodes"] if n["kind"] == "screen"]
    with_shots = sum(1 for n in screens if n.get("screenshot"))
    graph.setdefault("project", {}).setdefault("stats", {})["screensWithScreenshots"] = with_shots

    graph_path.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Updated {graph_path}: {with_shots}/{len(screens)} screens have screenshots (+{total_added} new)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
