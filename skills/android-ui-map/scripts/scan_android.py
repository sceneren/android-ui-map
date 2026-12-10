#!/usr/bin/env python3
"""
Static analyzer for Android projects (Jetpack Compose, XML View, or Hybrid).
Supports Navigation 2, Navigation 3 (entry<Route>, bottomSheetEntry<Route>, navigator.push/replace),
Navigation XML, Intent/FragmentTransaction, custom MultiPreview annotations (@AppPreview, etc.),
and declaration-scoped class dependency extraction (ViewModel, UseCase, Repository, Adapter, Layout XML).
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

ANDROID_NS = "{http://schemas.android.com/apk/res/android}"
APP_NS = "{http://schemas.android.com/apk/res-auto}"
TOOLS_NS = "{http://schemas.android.com/tools}"

SKIP_DIRS = {
    ".git",
    ".gradle",
    ".idea",
    ".cxx",
    "build",
    "captures",
    "node_modules",
    ".kotlin",
    "__pycache__",
    "generated",
    "androidTest",
    "test",
    "testFixtures",
    "build-logic",
}

SCREEN_COMPOSABLE_SUFFIXES = (
    "Screen",
    "Page",
    "Route",
    "Dialog",
    "BottomSheet",
    "Sheet",
    "Modal",
    "Pane",
    "Destination",
)

IGNORED_COMPOSABLE_NAMES = {
    "ModalBottomSheet",
    "AlertDialog",
    "Dialog",
    "Screen",
    "Page",
    "Route",
    "Surface",
    "Scaffold",
    "Box",
    "Column",
    "Row",
    "LaunchedEffectAnalytics",
    "LaunchedEffect",
    "DisposableEffect",
    "SideEffect",
    "CompositionLocalProvider",
}


def strip_comments_preserve_lines(code: str) -> str:
    """Replace // and /* ... */ comments with spaces while preserving line breaks."""
    out: List[str] = []
    i = 0
    n = len(code)
    in_str: Optional[str] = None
    in_triple = False

    while i < n:
        ch = code[i]
        nxt = code[i + 1] if i + 1 < n else ""

        if in_triple:
            if code[i : i + 3] == '"""':
                out.append('"""')
                i += 3
                in_triple = False
            else:
                out.append(ch)
                i += 1
            continue

        if in_str is not None:
            if ch == "\\" and i + 1 < n:
                out.append(code[i : i + 2])
                i += 2
            elif ch == in_str:
                out.append(ch)
                in_str = None
                i += 1
            else:
                out.append(ch)
                i += 1
            continue

        if code[i : i + 3] == '"""':
            out.append('"""')
            in_triple = True
            i += 3
            continue

        if ch in ('"', "'"):
            in_str = ch
            out.append(ch)
            i += 1
            continue

        if ch == "/" and nxt == "/":
            while i < n and code[i] != "\n":
                out.append(" ")
                i += 1
            continue

        if ch == "/" and nxt == "*":
            out.append("  ")
            i += 2
            while i < n and not (code[i] == "*" and i + 1 < n and code[i + 1] == "/"):
                out.append("\n" if code[i] == "\n" else " ")
                i += 1
            if i < n:
                out.append("  ")
                i += 2
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def line_number_at(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def camel_to_snake(name: str) -> str:
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1).lower()


def rel_posix(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def extract_balanced(text: str, open_idx: int, open_ch: str, close_ch: str, max_len: int = 25000) -> Tuple[str, int]:
    """Return (substring including delimiters, end_index_exclusive)."""
    if open_idx < 0 or open_idx >= len(text) or text[open_idx] != open_ch:
        return "", open_idx
    depth = 0
    end_limit = min(len(text), open_idx + max_len)
    for idx in range(open_idx, end_limit):
        c = text[idx]
        if c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return text[open_idx : idx + 1], idx + 1
    return text[open_idx:end_limit], end_limit


def extract_balanced_block(text: str, open_brace_idx: int) -> str:
    block, _ = extract_balanced(text, open_brace_idx, "{", "}")
    return block


def extract_declaration_scope(text: str, decl_start: int, next_decl_start: int) -> str:
    """Return the signature + body text of a single class/function declaration."""
    limit = min(len(text), next_decl_start if next_decl_start > decl_start else len(text))
    window = text[decl_start:limit]
    brace_rel = window.find("{")
    if brace_rel == -1:
        return window
    brace_abs = decl_start + brace_rel
    body = extract_balanced_block(text, brace_abs)
    return text[decl_start:brace_abs] + body


def discover_modules(
    root: Path, include_modules: Optional[Set[str]], extra_excludes: Set[str]
) -> List[Dict[str, Any]]:
    modules: Dict[str, Path] = {}

    for settings_name in ("settings.gradle.kts", "settings.gradle"):
        sf = root / settings_name
        if sf.exists():
            txt = sf.read_text(encoding="utf-8", errors="ignore")
            for match in re.finditer(r'include\s*\(?\s*([^)\n]+)', txt):
                chunk = match.group(1)
                for mod_m in re.finditer(r'["\']:?([A-Za-z0-9_:-]+)["\']', chunk):
                    mod_spec = mod_m.group(1).strip(":")
                    mod_rel = Path(*mod_spec.split(":"))
                    mod_dir = root / mod_rel
                    if mod_dir.is_dir():
                        modules[mod_spec.replace(":", "/")] = mod_dir

    skip = SKIP_DIRS | extra_excludes
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip and not d.startswith(".")]
        p = Path(dirpath)
        if p == root:
            continue
        if ("build.gradle.kts" in filenames or "build.gradle" in filenames) and (
            (p / "src" / "main").exists() or (p / "AndroidManifest.xml").exists()
        ):
            mod_name = rel_posix(p, root)
            modules.setdefault(mod_name, p)

    if not modules:
        modules[root.name] = root

    result: List[Dict[str, Any]] = []
    for mod_name, mod_dir in sorted(modules.items()):
        if any(part in skip for part in Path(mod_name).parts):
            continue
        if include_modules and mod_name not in include_modules and mod_dir.name not in include_modules:
            continue
        gradle_text = ""
        for gname in ("build.gradle.kts", "build.gradle"):
            gf = mod_dir / gname
            if gf.exists():
                gradle_text = gf.read_text(encoding="utf-8", errors="ignore")
                break
        ns_m = re.search(r'namespace\s*=?\s*["\']([^"\']+)["\']', gradle_text)
        uses_compose = bool(
            re.search(r'compose\s*=\s*true|composeOptions|androidx\.compose|kotlin\.plugin\.compose|compose', gradle_text)
        )
        uses_vb = bool(re.search(r'viewBinding\s*=\s*true|dataBinding\s*=\s*true', gradle_text))
        result.append(
            {
                "name": mod_name,
                "path": rel_posix(mod_dir, root),
                "dir": mod_dir,
                "usesCompose": uses_compose,
                "usesViewBinding": uses_vb,
                "namespace": ns_m.group(1) if ns_m else "",
            }
        )
    return result


def detect_module_for_file(file_path: Path, modules: List[Dict[str, Any]]) -> Dict[str, Any]:
    resolved = file_path.resolve()
    best = modules[0]
    best_len = -1
    for m in modules:
        mdir = m["dir"].resolve()
        try:
            resolved.relative_to(mdir)
            plen = len(str(mdir))
            if plen > best_len:
                best = m
                best_len = plen
        except ValueError:
            continue
    return best


def resolve_app_name(
    root: Path, modules: List[Dict[str, Any]], extra_excludes: Set[str]
) -> str:
    """
    Resolve the real Android application name from project files (never guess/invent):
      1. Find <application android:label="..."> in the app/launcher module's AndroidManifest.xml
      2. If literal, return it; if @string/<key>, resolve from res/values/strings.xml (and values-zh*/strings.xml fallback)
      3. Also check build.gradle(.kts) resValue("string", "<key>", "...") and manifestPlaceholders
      4. Fallback to project root folder name.
    """
    skip = SKIP_DIRS | extra_excludes
    # Prioritize app / launcher modules first
    ordered_mods = sorted(modules, key=lambda m: (0 if m["name"] == "app" else (1 if "app" in m["name"] else 2), m["name"]))

    def lookup_string_res(key: str) -> Optional[str]:
        # Prefer default values/strings.xml in app module first, then values-zh*, then other modules
        candidates: List[Tuple[int, Path]] = []
        for idx, m in enumerate(ordered_mods):
            mod_dir: Path = m["dir"]
            for sfile in mod_dir.rglob("strings.xml"):
                if any(part in skip for part in sfile.parts):
                    continue
                parent = sfile.parent.name
                if parent == "values":
                    prio = idx * 10 + 0
                elif parent in ("values-zh-rCN", "values-zh"):
                    prio = idx * 10 + 1
                else:
                    prio = idx * 10 + 5
                candidates.append((prio, sfile))
        candidates.sort(key=lambda x: x[0])
        for _, sfile in candidates:
            try:
                tree = ET.parse(sfile)
                for elem in tree.getroot().findall("string"):
                    if elem.attrib.get("name") == key and elem.text and elem.text.strip():
                        val = elem.text.strip().strip('"')
                        if val and not val.startswith("@string/"):
                            return val
            except ET.ParseError:
                continue
        # Fallback: Gradle resValue("string", "app_name", "...")
        for m in ordered_mods:
            for gname in ("build.gradle.kts", "build.gradle"):
                gf = m["dir"] / gname
                if not gf.exists():
                    continue
                txt = gf.read_text(encoding="utf-8", errors="ignore")
                rm = re.search(rf'resValue\s*\(?\s*["\']string["\']\s*,\s*["\']{re.escape(key)}["\']\s*,\s*["\']([^"\']+)["\']', txt)
                if rm and rm.group(1).strip():
                    return rm.group(1).strip()
        return None

    for m in ordered_mods:
        mod_dir: Path = m["dir"]
        for manifest in mod_dir.rglob("AndroidManifest.xml"):
            if any(part in skip for part in manifest.parts):
                continue
            try:
                tree = ET.parse(manifest)
                r = tree.getroot()
            except ET.ParseError:
                continue
            app_elem = r.find("application")
            if app_elem is None:
                continue
            raw_label = (app_elem.attrib.get(f"{ANDROID_NS}label") or "").strip()
            if not raw_label:
                continue
            if raw_label.startswith("@string/"):
                resolved = lookup_string_res(raw_label[len("@string/") :])
                if resolved:
                    return resolved
            elif not raw_label.startswith("${"):
                return raw_label

    # Final fallback: try @string/app_name directly, else directory name
    return lookup_string_res("app_name") or root.resolve().name


def parse_manifests(
    root: Path, modules: List[Dict[str, Any]], extra_excludes: Set[str]
) -> Dict[str, Dict[str, Any]]:
    activities: Dict[str, Dict[str, Any]] = {}
    skip = SKIP_DIRS | extra_excludes

    for m in modules:
        mod_dir: Path = m["dir"]
        for manifest in mod_dir.rglob("AndroidManifest.xml"):
            if any(part in skip for part in manifest.parts):
                continue
            try:
                tree = ET.parse(manifest)
                r = tree.getroot()
            except ET.ParseError:
                continue

            pkg = r.attrib.get("package") or m.get("namespace", "")
            for act in r.findall(".//activity"):
                raw_name = act.attrib.get(f"{ANDROID_NS}name", "")
                if not raw_name:
                    continue
                if raw_name.startswith("."):
                    fqn = f"{pkg}{raw_name}" if pkg else raw_name.lstrip(".")
                elif "." not in raw_name and pkg:
                    fqn = f"{pkg}.{raw_name}"
                else:
                    fqn = raw_name
                simple = fqn.split(".")[-1]
                is_launcher = False
                deep_links: List[str] = []
                for intent_filter in act.findall("intent-filter"):
                    actions = [a.attrib.get(f"{ANDROID_NS}name", "") for a in intent_filter.findall("action")]
                    cats = [c.attrib.get(f"{ANDROID_NS}name", "") for c in intent_filter.findall("category")]
                    if "android.intent.action.MAIN" in actions and "android.intent.category.LAUNCHER" in cats:
                        is_launcher = True
                    for data in intent_filter.findall("data"):
                        scheme = data.attrib.get(f"{ANDROID_NS}scheme", "")
                        host = data.attrib.get(f"{ANDROID_NS}host", "")
                        path_p = (
                            data.attrib.get(f"{ANDROID_NS}pathPrefix")
                            or data.attrib.get(f"{ANDROID_NS}path")
                            or ""
                        )
                        if scheme:
                            deep_links.append(f"{scheme}://{host}{path_p}")

                activities[simple] = {
                    "fqn": fqn,
                    "module": m["name"],
                    "isLauncher": is_launcher,
                    "deepLinks": deep_links,
                    "manifest": rel_posix(manifest, root),
                }
    return activities


def parse_nav_xml(
    root: Path, modules: List[Dict[str, Any]], extra_excludes: Set[str]
) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]], Dict[str, str]]:
    dest_by_id: Dict[str, Dict[str, Any]] = {}
    xml_edges: List[Dict[str, Any]] = []
    action_id_to_target: Dict[str, str] = {}
    skip = SKIP_DIRS | extra_excludes

    for m in modules:
        mod_dir: Path = m["dir"]
        for nav_file in mod_dir.rglob("*.xml"):
            if "navigation" not in nav_file.parent.name:
                continue
            if any(part in skip for part in nav_file.parts):
                continue
            try:
                tree = ET.parse(nav_file)
                r = tree.getroot()
            except ET.ParseError:
                continue
            if r.tag != "navigation":
                continue

            rel_file = rel_posix(nav_file, root)
            start_dest = (r.attrib.get(f"{APP_NS}startDestination") or "").replace("@+id/", "").replace("@id/", "")
            local_dests: Dict[str, Dict[str, Any]] = {}

            for tag, stype in (("fragment", "fragment"), ("activity", "activity"), ("dialog", "dialog")):
                for elem in r.findall(f".//{tag}"):
                    did = (elem.attrib.get(f"{ANDROID_NS}id") or "").replace("@+id/", "").replace("@id/", "")
                    cname = elem.attrib.get(f"{ANDROID_NS}name", "")
                    layout = (elem.attrib.get(f"{TOOLS_NS}layout") or "").replace("@layout/", "")
                    if not did or not cname:
                        continue
                    simple = cname.split(".")[-1]
                    info = {
                        "id": did,
                        "fqn": cname,
                        "simpleName": simple,
                        "screenType": stype,
                        "layout": layout,
                        "module": m["name"],
                        "file": rel_file,
                        "isStart": did == start_dest,
                    }
                    local_dests[did] = info
                    dest_by_id[did] = info

            for elem in list(r.findall(".//fragment")) + list(r.findall(".//activity")) + list(r.findall(".//dialog")):
                src_id = (elem.attrib.get(f"{ANDROID_NS}id") or "").replace("@+id/", "").replace("@id/", "")
                src_info = local_dests.get(src_id)
                if not src_info:
                    continue
                for action in elem.findall("action"):
                    aid = (action.attrib.get(f"{ANDROID_NS}id") or "").replace("@+id/", "").replace("@id/", "")
                    dst_id = (action.attrib.get(f"{APP_NS}destination") or "").replace("@+id/", "").replace("@id/", "")
                    dst_info = local_dests.get(dst_id) or dest_by_id.get(dst_id)
                    if dst_info:
                        if aid:
                            action_id_to_target[aid] = dst_info["simpleName"]
                        xml_edges.append(
                            {
                                "fromSimple": src_info["simpleName"],
                                "toSimple": dst_info["simpleName"],
                                "label": aid or f"to {dst_info['simpleName']}",
                                "file": rel_file,
                                "actionId": aid,
                            }
                        )

    return dest_by_id, xml_edges, action_id_to_target


def index_layouts(
    root: Path, modules: List[Dict[str, Any]], extra_excludes: Set[str]
) -> Dict[str, Dict[str, Any]]:
    layouts: Dict[str, Dict[str, Any]] = {}
    skip = SKIP_DIRS | extra_excludes
    for m in modules:
        mod_dir: Path = m["dir"]
        for xml_file in mod_dir.rglob("*.xml"):
            if not xml_file.parent.name.startswith("layout"):
                continue
            if any(part in skip for part in xml_file.parts):
                continue
            lname = xml_file.stem
            if lname not in layouts:
                layouts[lname] = {
                    "name": lname,
                    "module": m["name"],
                    "file": rel_posix(xml_file, root),
                    "includes": [],
                    "fragments": [],
                }
                try:
                    txt = xml_file.read_text(encoding="utf-8", errors="ignore")
                    layouts[lname]["includes"] = re.findall(r'layout="@layout/([a-zA-Z0-9_]+)"', txt)
                    layouts[lname]["fragments"] = [
                        f.split(".")[-1]
                        for f in re.findall(r'android:name="([A-Za-z0-9_.]+Fragment[A-Za-z0-9_]*)"', txt)
                    ]
                except OSError:
                    pass
    return layouts


def classify_type(name: str, supers: str, manifest_acts: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    sup = supers or ""
    if name in manifest_acts or re.search(
        r"\b(AppCompatActivity|ComponentActivity|FragmentActivity|BaseActivity|Activity)\b", sup
    ) or name.endswith("Activity"):
        return ("screen", "activity")
    if re.search(r"\b(BottomSheetDialogFragment|BottomSheetDialog|BaseBottomSheet)\b", sup) or name.endswith(("BottomSheet", "BottomSheetDialog")):
        return ("screen", "bottom_sheet")
    if re.search(r"\b(DialogFragment|BaseDialog|SuperDialog|AlertDialog|Dialog)\b", sup) or name.endswith(("DialogFragment", "Dialog")):
        return ("screen", "dialog")
    if re.search(r"\b(Fragment|BaseFragment|PreferenceFragmentCompat)\b", sup) or name.endswith("Fragment"):
        return ("screen", "fragment")
    if re.search(r"\b(ViewModel|AndroidViewModel|BaseViewModel)\b", sup) or name.endswith("ViewModel"):
        return ("class", "viewmodel")
    if name.endswith(("UseCase", "Interactor")):
        return ("class", "usecase")
    if name.endswith(("Repository", "RepositoryImpl", "DataSource", "DataSourceImpl", "Dao", "ApiService", "Api")):
        return ("class", "repository")
    if re.search(
        r"\b(RecyclerView\.Adapter|ListAdapter|PagingDataAdapter|FragmentStateAdapter|BaseAdapter|BaseQuickAdapter)\b",
        sup,
    ) or name.endswith("Adapter"):
        return ("class", "adapter")
    if re.search(r"\b(Service|BroadcastReceiver|CoroutineWorker|Worker)\b", sup) or name.endswith(("Service", "Worker")):
        return ("class", "service")
    return (None, None)


def parse_nav_entries(clean: str) -> List[Tuple[str, str, str]]:
    """
    Parse Nav2 composable/dialog/bottomSheet and Nav3 entry<Route>/bottomSheetEntry<Route>/dialogEntry<Route>/fullScreenOverlayEntry<Route>.
    Returns list of (route_key_or_type, target_composable_name, entry_kind).
    Handles nested metadata = { ... } inside (...) before the trailing lambda { ... }!
    """
    results: List[Tuple[str, str, str]] = []
    entry_re = re.compile(
        r"\b(fullScreenOverlayEntry|bottomSheetEntry|dialogEntry|composable|bottomSheet|dialog|entry)\s*"
        r"(?:<\s*([A-Za-z0-9_.]+)\s*>)?"
    )
    for m in entry_re.finditer(clean):
        kind = m.group(1)
        route_type = m.group(2)
        pos = m.end()
        n = len(clean)
        while pos < n and clean[pos] in " \t\r\n":
            pos += 1
        args_str = ""
        if pos < n and clean[pos] == "(":
            args_str, pos = extract_balanced(clean, pos, "(", ")", max_len=4000)
            while pos < n and clean[pos] in " \t\r\n":
                pos += 1
        if pos >= n or clean[pos] != "{":
            continue
        body, _ = extract_balanced(clean, pos, "{", "}", max_len=8000)
        called = [
            c
            for c in re.findall(r"\b([A-Z][A-Za-z0-9_]*)\s*\(", body)
            if c not in IGNORED_COMPOSABLE_NAMES
            and not c.startswith(("remember", "Launched", "NavDisplay", "Modifier"))
            and not c.endswith(("Route", "State", "Event", "Spec", "Key"))
        ]
        chosen = next((c for c in called if c.endswith(SCREEN_COMPOSABLE_SUFFIXES)), None)
        if not chosen and called:
            chosen = called[0]
        if not chosen:
            continue

        keys: List[str] = []
        if route_type:
            keys.append(route_type.split(".")[-1])
        route_lit = re.search(r'["\']([^"\'{}]+)', args_str)
        if route_lit and kind in ("composable", "dialog", "bottomSheet"):
            keys.append(route_lit.group(1).strip("/"))
        if not keys:
            route_ref = re.search(r"\b([A-Za-z0-9_]+\.[A-Za-z0-9_]+)\b", args_str)
            if route_ref:
                keys.append(route_ref.group(1))
        for k in keys:
            results.append((k, chosen, kind))
    return results


def scan_project(
    root: Path,
    include_modules: Optional[Set[str]] = None,
    extra_excludes: Optional[Set[str]] = None,
    max_files: int = 4000,
    routed_only: bool = True,
) -> Dict[str, Any]:
    excludes = extra_excludes or set()
    modules = discover_modules(root, include_modules, excludes)
    app_name = resolve_app_name(root, modules, excludes)
    manifest_acts = parse_manifests(root, modules, excludes)
    nav_dests, nav_xml_edges, action_to_target = parse_nav_xml(root, modules, excludes)
    layouts = index_layouts(root, modules, excludes)

    skip = SKIP_DIRS | excludes
    source_files: List[Tuple[Path, Dict[str, Any]]] = []
    seen_paths: Set[Path] = set()
    for m in modules:
        mod_dir: Path = m["dir"]
        for dirpath, dirnames, filenames in os.walk(mod_dir):
            dirnames[:] = [d for d in dirnames if d not in skip and not d.startswith(".")]
            for fn in filenames:
                if fn.endswith((".kt", ".java")):
                    fp = (Path(dirpath) / fn).resolve()
                    if fp not in seen_paths:
                        seen_paths.add(fp)
                        source_files.append((fp, detect_module_for_file(fp, modules)))
                        if len(source_files) >= max_files:
                            break
            if len(source_files) >= max_files:
                break

    # Pass 0: Load files and auto-discover custom MultiPreview annotations (e.g. @AppPreview)
    file_cache: Dict[Path, Tuple[str, str, str, Dict[str, Any]]] = {}
    custom_preview_annos: Set[str] = {"Preview", "AppPreview", "DevicePreviews", "ThemePreviews", "PreviewLightDark", "PreviewScreenSizes"}

    for fp, mod in source_files:
        try:
            raw = fp.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        clean = strip_comments_preserve_lines(raw)
        pkg_m = re.search(r"^\s*package\s+([A-Za-z0-9_.]+)", clean, re.MULTILINE)
        pkg = pkg_m.group(1) if pkg_m else ""
        rel = rel_posix(fp, root)
        file_cache[fp] = (clean, pkg, rel, mod)

        if fp.suffix == ".kt" and "@Preview" in clean and "annotation class" in clean:
            for am in re.finditer(r"@Preview[\s\S]{0,600}?annotation\s+class\s+([A-Z][A-Za-z0-9_]*)", clean):
                custom_preview_annos.add(am.group(1))

    preview_anno_pattern = re.compile(
        r"@(?:" + "|".join(re.escape(a) for a in sorted(custom_preview_annos)) + r"|[A-Za-z0-9_]*Preview[A-Za-z0-9_]*)\b"
    )

    # Pass 1: Discover all screens, classes, previews, and route mappings
    nodes_by_id: Dict[str, Dict[str, Any]] = {}
    name_to_node_ids: Dict[str, List[str]] = {}
    previews_raw: List[Dict[str, Any]] = []
    route_to_screen_name: Dict[str, str] = {}
    nav_host_screens: Dict[str, str] = {}  # screen_name -> entry_kind

    def register_node(node: Dict[str, Any]) -> None:
        nid = node["id"]
        if nid not in nodes_by_id:
            nodes_by_id[nid] = node
            name_to_node_ids.setdefault(node["name"], []).append(nid)

    class_kt_re = re.compile(
        r"(?:^|\n)[ \t]*(?:(?:public|internal|private|open|abstract|sealed|data|final|inner|enum|annotation)[ \t]+)*"
        r"(?:class|interface|object)[ \t]+([A-Z][A-Za-z0-9_]*)(?:<[^>\n]*>)?[ \t]*(?:\([^)]*\))?[ \t]*(?::[ \t]*([^{\n]+))?"
    )
    class_java_re = re.compile(
        r"(?:^|\n)[ \t]*(?:(?:public|protected|private|abstract|final|static)[ \t]+)*"
        r"(?:class|interface)[ \t]+([A-Z][A-Za-z0-9_]*)(?:<[^>\n]*>)?(?:[ \t]+extends[ \t]+([\w.<>,\s]+?))?(?:[ \t]+implements[ \t]+([^{\n]+))?\s*\{"
    )
    composable_re = re.compile(
        r"((?:@[A-Za-z0-9_.]+(?:\([^)]*\))?\s*)+)"
        r"(?:(?:public|internal|private)\s+)?fun\s+(?:<[^>\n]*>\s*)?([A-Z][A-Za-z0-9_]*)\s*\(",
        re.MULTILINE,
    )

    # First pass over nav entries so route_to_screen_name and nav_host_screens are ready before classifying composables
    for fp, (clean, pkg, rel, mod) in file_cache.items():
        if fp.suffix == ".kt":
            for rkey, target_name, ekind in parse_nav_entries(clean):
                route_to_screen_name[rkey] = target_name
                nav_host_screens[target_name] = ekind

    for fp, (clean, pkg, rel, mod) in file_cache.items():
        is_core_mod = mod["name"].startswith("core/") or mod["name"] == "core"

        if fp.suffix == ".kt":
            for cm in class_kt_re.finditer(clean):
                cname = cm.group(1)
                supers = cm.group(2) or ""
                kind, subtype = classify_type(cname, supers, manifest_acts)
                if not kind:
                    continue
                ln = line_number_at(clean, cm.start(1))
                if kind == "screen":
                    has_compose = bool(re.search(r"\b(setContent|ComposeView|@Composable)\b", clean))
                    has_xml = bool(re.search(r"\bR\.layout\.|Binding\.inflate|setContentView\s*\(", clean))
                    ui_stack = "hybrid" if (has_compose and has_xml) else ("compose" if has_compose else "xml")
                    m_info = manifest_acts.get(cname, {})
                    tags = []
                    if m_info.get("isLauncher"):
                        tags.append("launcher")
                    if is_core_mod:
                        tags.append("shared-ui")
                    nid = f"screen:{mod['name']}:{cname}"
                    register_node(
                        {
                            "id": nid,
                            "kind": "screen",
                            "screenType": subtype,
                            "uiStack": ui_stack,
                            "name": cname,
                            "displayName": cname,
                            "module": mod["name"],
                            "package": pkg,
                            "file": rel,
                            "line": ln,
                            "isLauncher": bool(m_info.get("isLauncher", False)),
                            "route": "",
                            "deepLinks": list(m_info.get("deepLinks", [])),
                            "layouts": [],
                            "previews": [],
                            "screenshot": None,
                            "screenshotSource": None,
                            "summary": "",
                            "tags": tags,
                        }
                    )
                else:
                    nid = f"class:{mod['name']}:{cname}"
                    register_node(
                        {
                            "id": nid,
                            "kind": "class",
                            "role": subtype,
                            "name": cname,
                            "displayName": cname,
                            "module": mod["name"],
                            "package": pkg,
                            "file": rel,
                            "line": ln,
                            "summary": "",
                        }
                    )
        else:
            for cm in class_java_re.finditer(clean):
                cname = cm.group(1)
                supers = f"{cm.group(2) or ''} {cm.group(3) or ''}"
                kind, subtype = classify_type(cname, supers, manifest_acts)
                if not kind:
                    continue
                ln = line_number_at(clean, cm.start(1))
                if kind == "screen":
                    m_info = manifest_acts.get(cname, {})
                    nid = f"screen:{mod['name']}:{cname}"
                    register_node(
                        {
                            "id": nid,
                            "kind": "screen",
                            "screenType": subtype,
                            "uiStack": "xml",
                            "name": cname,
                            "displayName": cname,
                            "module": mod["name"],
                            "package": pkg,
                            "file": rel,
                            "line": ln,
                            "isLauncher": bool(m_info.get("isLauncher", False)),
                            "route": "",
                            "deepLinks": list(m_info.get("deepLinks", [])),
                            "layouts": [],
                            "previews": [],
                            "screenshot": None,
                            "screenshotSource": None,
                            "summary": "",
                            "tags": ["launcher"] if m_info.get("isLauncher") else [],
                        }
                    )
                else:
                    nid = f"class:{mod['name']}:{cname}"
                    register_node(
                        {
                            "id": nid,
                            "kind": "class",
                            "role": subtype,
                            "name": cname,
                            "displayName": cname,
                            "module": mod["name"],
                            "package": pkg,
                            "file": rel,
                            "line": ln,
                            "summary": "",
                        }
                    )

        # Scan @Composable & @Preview/@AppPreview functions
        if fp.suffix == ".kt" and "@Composable" in clean:
            for fm in composable_re.finditer(clean):
                annos = fm.group(1)
                fname = fm.group(2)
                if "@Composable" not in annos or fname in IGNORED_COMPOSABLE_NAMES:
                    continue
                ln = line_number_at(clean, fm.start(2))
                is_preview = bool(preview_anno_pattern.search(annos)) or fname.endswith("Preview")
                is_dest = bool(re.search(r"@Destination\b", annos))

                brace_pos = clean.find("{", fm.end())
                if is_preview:
                    body = extract_balanced_block(clean, brace_pos) if brace_pos != -1 else ""
                    previews_raw.append(
                        {
                            "name": fname,
                            "file": rel,
                            "line": ln,
                            "module": mod["name"],
                            "body": body,
                        }
                    )
                    continue

                if is_dest or fname.endswith(SCREEN_COMPOSABLE_SUFFIXES) or fname in nav_host_screens:
                    ekind = nav_host_screens.get(fname, "")
                    if ekind == "bottomSheetEntry" or ekind == "bottomSheet" or fname.endswith(("BottomSheet", "Sheet")):
                        stype = "bottom_sheet"
                    elif ekind in ("dialogEntry", "dialog") or fname.endswith(("Dialog", "Modal")):
                        stype = "dialog"
                    else:
                        stype = "composable"
                    tags = []
                    if is_dest:
                        tags.append("compose-destination")
                    if is_core_mod:
                        tags.append("shared-ui")
                    if fname in nav_host_screens:
                        tags.append("routed")
                    nid = f"screen:{mod['name']}:{fname}"
                    register_node(
                        {
                            "id": nid,
                            "kind": "screen",
                            "screenType": stype,
                            "uiStack": "compose",
                            "name": fname,
                            "displayName": fname,
                            "module": mod["name"],
                            "package": pkg,
                            "file": rel,
                            "line": ln,
                            "isLauncher": False,
                            "route": "",
                            "deepLinks": [],
                            "layouts": [],
                            "previews": [],
                            "screenshot": None,
                            "screenshotSource": None,
                            "summary": "",
                            "tags": tags,
                        }
                    )

    # Ensure screens mentioned in Navigation XML exist
    for dest in nav_dests.values():
        sname = dest["simpleName"]
        if sname not in name_to_node_ids:
            nid = f"screen:{dest['module']}:{sname}"
            register_node(
                {
                    "id": nid,
                    "kind": "screen",
                    "screenType": dest["screenType"],
                    "uiStack": "xml",
                    "name": sname,
                    "displayName": sname,
                    "module": dest["module"],
                    "package": ".".join(dest["fqn"].split(".")[:-1]),
                    "file": dest["file"],
                    "line": 1,
                    "isLauncher": dest["isStart"],
                    "route": dest["id"],
                    "deepLinks": [],
                    "layouts": [dest["layout"]] if dest["layout"] else [],
                    "previews": [],
                    "screenshot": None,
                    "screenshotSource": None,
                    "summary": "",
                    "tags": ["nav-xml-start"] if dest["isStart"] else ["nav-xml"],
                }
            )
        else:
            for nid in name_to_node_ids[sname]:
                node = nodes_by_id[nid]
                if node["kind"] == "screen":
                    if dest["layout"] and dest["layout"] not in node["layouts"]:
                        node["layouts"].append(dest["layout"])
                    if not node.get("route"):
                        node["route"] = dest["id"]

    # Attach routes discovered in NavHost/Nav3 to screen nodes (support multiple routes per screen)
    for route_key, sname in route_to_screen_name.items():
        for nid in name_to_node_ids.get(sname, []):
            node = nodes_by_id[nid]
            if node["kind"] == "screen":
                if not node.get("route"):
                    node["route"] = route_key
                elif route_key not in node["route"]:
                    node["route"] = f"{node['route']}, {route_key}"

    def resolve_node_id(name: str, prefer_module: str, kind_filter: Optional[str] = None) -> Optional[str]:
        candidates = name_to_node_ids.get(name, [])
        if kind_filter:
            candidates = [c for c in candidates if nodes_by_id[c]["kind"] == kind_filter]
        if not candidates:
            return None
        for c in candidates:
            if nodes_by_id[c]["module"] == prefer_module:
                return c
        return candidates[0]

    # Attach @Preview / @AppPreview functions to Screen nodes (3-tier matching!)
    screens_by_file: Dict[str, List[str]] = {}
    for nid, n in nodes_by_id.items():
        if n["kind"] == "screen":
            screens_by_file.setdefault(n["file"], []).append(nid)

    screen_names = [n["name"] for n in nodes_by_id.values() if n["kind"] == "screen"]
    for prev in previews_raw:
        matched_nid: Optional[str] = None
        # Tier 1: Direct call to ScreenName(...) or ScreenNameContent(...) in preview body
        for sname in screen_names:
            base = re.sub(r"(Screen|Page|Dialog|BottomSheet)$", "", sname)
            if re.search(rf"\b{re.escape(sname)}(?:Content)?\s*\(", prev["body"]):
                matched_nid = resolve_node_id(sname, prev["module"], "screen")
                if matched_nid:
                    break
            if base and len(base) >= 4 and re.search(rf"\b{re.escape(base)}(?:Screen|Page|Dialog|BottomSheet)?Content\s*\(", prev["body"]):
                matched_nid = resolve_node_id(sname, prev["module"], "screen")
                if matched_nid:
                    break
        # Tier 2: Same file as a screen node (very common in state-hoisted Compose files!)
        if not matched_nid and prev["file"] in screens_by_file:
            file_screens = screens_by_file[prev["file"]]
            if len(file_screens) == 1:
                matched_nid = file_screens[0]
            else:
                pstem = re.sub(r"(Content)?Preview\w*$", "", prev["name"]).lower()
                for cand in file_screens:
                    if pstem and (pstem in nodes_by_id[cand]["name"].lower() or nodes_by_id[cand]["name"].lower() in pstem):
                        matched_nid = cand
                        break
                if not matched_nid:
                    matched_nid = file_screens[0]
        # Tier 3: Name stem similarity
        if not matched_nid:
            stem = re.sub(r"(Content|Empty|Loading|Error|Dark|Light)?(Preview|Sample)\w*$", "", prev["name"])
            if len(stem) >= 4:
                for sname in screen_names:
                    if sname.lower() == stem.lower() or sname.lower().startswith(stem.lower()):
                        matched_nid = resolve_node_id(sname, prev["module"], "screen")
                        if matched_nid:
                            break
        if matched_nid:
            entry = {"name": prev["name"], "file": prev["file"], "line": prev["line"]}
            if entry not in nodes_by_id[matched_nid]["previews"]:
                nodes_by_id[matched_nid]["previews"].append(entry)

    # Pass 2: Extract Navigation Edges and Class Dependency Edges
    edges: List[Dict[str, Any]] = []
    seen_edges: Set[Tuple[str, str, str, str]] = set()
    edge_counter = 1

    def add_edge(
        src: str,
        dst: str,
        kind: str,
        label: str,
        file_path: str,
        line: int,
        mechanism: Optional[str] = None,
        relation: Optional[str] = None,
    ) -> None:
        nonlocal edge_counter
        if not src or not dst or src == dst:
            return
        dedup_key = (src, dst, kind, mechanism or relation or "")
        if dedup_key in seen_edges:
            return
        seen_edges.add(dedup_key)
        e: Dict[str, Any] = {
            "id": f"{'nav' if kind == 'navigation' else 'dep'}:{edge_counter}",
            "from": src,
            "to": dst,
            "kind": kind,
            "label": label,
            "file": file_path,
            "line": line,
        }
        if mechanism:
            e["mechanism"] = mechanism
        if relation:
            e["relation"] = relation
        edges.append(e)
        edge_counter += 1

    for ne in nav_xml_edges:
        src_id = resolve_node_id(ne["fromSimple"], "", "screen")
        dst_id = resolve_node_id(ne["toSimple"], "", "screen")
        if src_id and dst_id:
            add_edge(src_id, dst_id, "navigation", ne["label"], ne["file"], 1, mechanism="nav_xml")

    file_to_nodes: Dict[str, List[str]] = {}
    for nid, node in nodes_by_id.items():
        file_to_nodes.setdefault(node["file"], []).append(nid)

    known_screen_names = {n["name"] for n in nodes_by_id.values() if n["kind"] == "screen"}
    known_class_names = {n["name"] for n in nodes_by_id.values() if n["kind"] == "class"}

    def resolve_route_arg(arg: str) -> Tuple[Optional[str], str]:
        label = re.sub(r"\s+", " ", arg).strip()[:36]
        act_m = re.search(r"R\.id\.([A-Za-z0-9_]+)", arg)
        if act_m and act_m.group(1) in action_to_target:
            return action_to_target[act_m.group(1)], act_m.group(1)
        lit_m = re.search(r'["\']([^"\'${}]+)', arg)
        if lit_m:
            rkey = lit_m.group(1).strip("/")
            if rkey in route_to_screen_name:
                return route_to_screen_name[rkey], rkey
        cls_m = re.match(r"([A-Z][A-Za-z0-9_]*)", arg.strip())
        if cls_m:
            cand = cls_m.group(1)
            if cand in route_to_screen_name:
                return route_to_screen_name[cand], cand
            base = re.sub(r"(Route|Destination|Directions)$", "", cand)
            if base and len(base) >= 3:
                for sn in known_screen_names:
                    if sn == cand or sn.startswith(base):
                        return sn, cand
        ref_m = re.search(r"([A-Za-z0-9_]+\.[A-Za-z0-9_]+)", arg)
        if ref_m and ref_m.group(1) in route_to_screen_name:
            return route_to_screen_name[ref_m.group(1)], ref_m.group(1)
        return None, label

    def ensure_layout_node(lname: str) -> Optional[str]:
        linfo = layouts.get(lname)
        if not linfo:
            return None
        nid = f"class:{linfo['module']}:layout:{lname}"
        if nid not in nodes_by_id:
            register_node(
                {
                    "id": nid,
                    "kind": "class",
                    "role": "layout",
                    "name": f"{lname}.xml",
                    "displayName": f"{lname}.xml",
                    "module": linfo["module"],
                    "package": "res/layout",
                    "file": linfo["file"],
                    "line": 1,
                    "summary": "",
                }
            )
        return nid

    nav_call_re = re.compile(
        r"(?:\b(?:navController|navigator|appNavigator|tabNavigator|backStack)\s*\.\s*(?:navigate|push|replace|open|select|add|switchTo|goTo|popUpToAndPush)\s*\(|\b\.navigate\s*\()"
    )

    for fp, (clean, pkg, rel, mod) in file_cache.items():
        defined_ids = file_to_nodes.get(rel, [])
        if not defined_ids:
            continue

        line_starts = [0]
        for idx, ch in enumerate(clean):
            if ch == "\n":
                line_starts.append(idx + 1)

        def offset_of_line(line_num: int) -> int:
            idx = max(0, min(len(line_starts) - 1, line_num - 1))
            return line_starts[idx]

        ordered_ids = sorted(defined_ids, key=lambda nid: nodes_by_id[nid].get("line", 1))
        scopes: List[Tuple[str, str, int]] = []
        for i, nid in enumerate(ordered_ids):
            node = nodes_by_id[nid]
            st_off = offset_of_line(node.get("line", 1))
            nxt_off = offset_of_line(nodes_by_id[ordered_ids[i + 1]].get("line", 1)) if i + 1 < len(ordered_ids) else len(clean)
            scope_txt = extract_declaration_scope(clean, st_off, nxt_off)
            scopes.append((nid, scope_txt, st_off))

        for src_id, scope_txt, st_off in scopes:
            src_node = nodes_by_id[src_id]
            base_line = line_number_at(clean, st_off) - 1

            if src_node["kind"] == "screen":
                # 1) Intent / startActivity / TargetActivity.createIntent|start|launch|open
                for m in re.finditer(
                    r"\b([A-Z][A-Za-z0-9_]*Activity)(?:::class(?:\.java)?|\.class|\s*\.\s*(?:createIntent|newIntent|start|startActivity|launch|open|go|navigate)\s*\()",
                    scope_txt,
                ):
                    target = m.group(1)
                    dst_id = resolve_node_id(target, mod["name"], "screen")
                    ln = base_line + line_number_at(scope_txt, m.start())
                    if dst_id and src_id != dst_id:
                        add_edge(src_id, dst_id, "navigation", f"Intent -> {target}", rel, ln, mechanism="intent")

                # 2) FragmentTransaction / DialogFragment.show
                for m in re.finditer(
                    r"(?:\.(?:replace|add)\s*\([^,]+,\s*([A-Z][A-Za-z0-9_]*(?:Fragment|Dialog|Sheet))|"
                    r"\b([A-Z][A-Za-z0-9_]*(?:DialogFragment|BottomSheet|Dialog))\s*(?:\([^)]*\))?\s*\.\s*show\s*\()",
                    scope_txt,
                ):
                    target = m.group(1) or m.group(2)
                    dst_id = resolve_node_id(target, mod["name"], "screen")
                    ln = base_line + line_number_at(scope_txt, m.start())
                    if dst_id and src_id != dst_id:
                        mech = "dialog" if "Dialog" in target or "Sheet" in target else "fragment_tx"
                        add_edge(src_id, dst_id, "navigation", f"{mech} -> {target}", rel, ln, mechanism=mech)

                # 3) Nav2 .navigate(...) and Nav3 navigator.push/replace/select(...)
                for m in nav_call_re.finditer(scope_txt):
                    paren_pos = m.end() - 1
                    arg_chunk, _ = extract_balanced(scope_txt, paren_pos, "(", ")", max_len=600)
                    inner = arg_chunk[1:-1].strip() if len(arg_chunk) >= 2 else ""
                    if not inner:
                        continue
                    ln = base_line + line_number_at(scope_txt, m.start())
                    dst_name, label = resolve_route_arg(inner)
                    if dst_name:
                        dst_id = resolve_node_id(dst_name, mod["name"], "screen")
                        if dst_id and src_id != dst_id:
                            add_edge(src_id, dst_id, "navigation", label, rel, ln, mechanism="nav_compose")

                # 4) Route class instantiation / TabRoute reference inside Screen (e.g. MainTabScreen referencing HomeRoute / InsightRoute / MineRoute)
                for rkey, target_screen in route_to_screen_name.items():
                    if not re.match(r"^[A-Z][A-Za-z0-9_]*Route$", rkey):
                        continue
                    if target_screen == src_node["name"]:
                        continue
                    rm = re.search(rf"\b{re.escape(rkey)}\b", scope_txt)
                    if rm:
                        dst_id = resolve_node_id(target_screen, mod["name"], "screen")
                        if dst_id and src_id != dst_id:
                            ln = base_line + line_number_at(scope_txt, rm.start())
                            add_edge(src_id, dst_id, "navigation", rkey, rel, ln, mechanism="nav_compose")

                # 5) Direct Screen / Dialog / Sheet composable call
                for sname in known_screen_names:
                    if sname == src_node["name"]:
                        continue
                    for call_m in re.finditer(rf"\b{re.escape(sname)}\s*\(", scope_txt):
                        prefix = scope_txt[max(0, call_m.start() - 12) : call_m.start()]
                        if re.search(r"\bfun\s+$", prefix):
                            continue
                        dst_id = resolve_node_id(sname, mod["name"], "screen")
                        if not dst_id or dst_id == src_id:
                            continue
                        ln = base_line + line_number_at(scope_txt, call_m.start())
                        dst_node = nodes_by_id[dst_id]
                        if src_node["screenType"] in ("activity", "fragment") and dst_node["uiStack"] == "compose":
                            add_edge(src_id, dst_id, "navigation", f"hosts {sname}", rel, ln, mechanism="compose_call")
                        elif dst_node["screenType"] in ("dialog", "bottom_sheet"):
                            add_edge(src_id, dst_id, "navigation", f"show {sname}", rel, ln, mechanism="dialog")
                        elif src_node["screenType"] == "composable" and dst_node["screenType"] == "composable":
                            add_edge(src_id, dst_id, "navigation", f"renders {sname}", rel, ln, mechanism="compose_call")
                        break

            # 6) Layout XML references
            found_layouts: List[Tuple[str, int]] = []
            for lm in re.finditer(r"\bR\.layout\.([a-z0-9_]+)\b", scope_txt):
                found_layouts.append((lm.group(1), base_line + line_number_at(scope_txt, lm.start())))
            for bm in re.finditer(r"\b([A-Z][A-Za-z0-9_]*)Binding\b", scope_txt):
                lname = camel_to_snake(bm.group(1))
                if lname in layouts:
                    found_layouts.append((lname, base_line + line_number_at(scope_txt, bm.start())))

            for lname, ln in found_layouts:
                layout_nid = ensure_layout_node(lname)
                if src_node["kind"] == "screen" and lname not in src_node["layouts"]:
                    src_node["layouts"].append(lname)
                if layout_nid:
                    add_edge(src_id, layout_nid, "dependency", f"R.layout.{lname}", rel, ln, relation="uses_layout")

            # 7) Scoped class dependencies
            tokens = set(re.findall(r"\b([A-Z][A-Za-z0-9_]*)\b", scope_txt))
            matched_classes = tokens & known_class_names
            for cname in matched_classes:
                if cname == src_node["name"]:
                    continue
                dst_id = resolve_node_id(cname, mod["name"], "class")
                if not dst_id or dst_id == src_id:
                    continue
                dst_role = nodes_by_id[dst_id]["role"]
                first_m = re.search(rf"\b{re.escape(cname)}\b", scope_txt)
                ln = base_line + (line_number_at(scope_txt, first_m.start()) if first_m else 1)
                if src_node["kind"] == "screen":
                    rel_map = {
                        "viewmodel": "uses_viewmodel",
                        "adapter": "uses_adapter",
                        "usecase": "calls_usecase",
                        "repository": "uses_repository",
                        "service": "references",
                    }
                    relation = rel_map.get(dst_role, "references")
                    add_edge(src_id, dst_id, "dependency", relation.replace("_", " "), rel, ln, relation=relation)
                elif src_node["kind"] == "class":
                    src_role = src_node["role"]
                    if src_role == "viewmodel" and dst_role in ("usecase", "repository", "service"):
                        relation = "calls_usecase" if dst_role == "usecase" else "uses_repository"
                        add_edge(src_id, dst_id, "dependency", "injects", rel, ln, relation=relation)
                    elif src_role == "usecase" and dst_role in ("repository", "service"):
                        add_edge(src_id, dst_id, "dependency", "injects", rel, ln, relation="uses_repository")
                    elif src_role == "repository" and dst_role == "repository" and cname.endswith(("Dao", "Api", "ApiService", "DataSource")):
                        add_edge(src_id, dst_id, "dependency", "data source", rel, ln, relation="uses_repository")

    # Layout-embedded Fragment links
    for src_node in list(nodes_by_id.values()):
        if src_node["kind"] != "screen":
            continue
        for lname in src_node.get("layouts", []):
            linfo = layouts.get(lname)
            if not linfo:
                continue
            for frag_name in linfo.get("fragments", []):
                dst_id = resolve_node_id(frag_name, src_node["module"], "screen")
                if dst_id and dst_id != src_node["id"]:
                    add_edge(src_node["id"], dst_id, "navigation", f"xml <fragment> in {lname}", linfo["file"], 1, mechanism="fragment_tx")

    # Filter out unrouted local sub-components when routed_only=True and project has explicit routes
    # Keep: (1) all routed screens, (2) all UI dialogs & bottom sheets (including state-driven ones),
    #       (3) hybrid XML-layout Activities.
    # Exclude: unrouted local sub-page composables & base container wrappers in core/navigation.
    routed_screens = [n for n in nodes_by_id.values() if n["kind"] == "screen" and n.get("route")]
    apply_routed_filter = routed_only and len(routed_screens) >= 1

    if apply_routed_filter:
        kept_screen_ids: Set[str] = set()
        for nid, n in nodes_by_id.items():
            if n["kind"] != "screen":
                continue
            has_route = bool(n.get("route"))
            n["hasRoute"] = has_route
            is_modal = n["screenType"] in ("dialog", "bottom_sheet")
            is_nav_infra_wrapper = n["module"].startswith("core/navigation") and not n.get("previews")
            if has_route and not is_nav_infra_wrapper:
                kept_screen_ids.add(nid)
            elif is_modal and not is_nav_infra_wrapper:
                # Always keep dialogs & bottom sheets (both routed and state-triggered)
                kept_screen_ids.add(nid)
            elif n["screenType"] == "activity" and n.get("layouts"):
                # In hybrid apps, keep XML-layout Activities; skip thin Compose shell / SDK callback Activities without routes
                kept_screen_ids.add(nid)
        # Keep only edges whose endpoints survive (screens in kept_screen_ids + classes reachable from them)
        nav_edges = [e for e in edges if e["kind"] == "navigation" and e["from"] in kept_screen_ids and e["to"] in kept_screen_ids]
        dep_edges_all = [e for e in edges if e["kind"] == "dependency"]
        reachable_classes: Set[str] = set()
        frontier = set(kept_screen_ids)
        for _ in range(4):
            nxt: Set[str] = set()
            for e in dep_edges_all:
                if e["from"] in frontier and e["to"] in nodes_by_id and nodes_by_id[e["to"]]["kind"] == "class":
                    if e["to"] not in reachable_classes:
                        reachable_classes.add(e["to"])
                        nxt.add(e["to"])
            frontier = nxt
            if not frontier:
                break
        kept_ids = kept_screen_ids | reachable_classes
        edges = nav_edges + [e for e in dep_edges_all if e["from"] in kept_ids and e["to"] in kept_ids]
        final_nodes = [n for nid, n in nodes_by_id.items() if nid in kept_ids]
    else:
        for n in nodes_by_id.values():
            if n["kind"] == "screen":
                n["hasRoute"] = bool(n.get("route"))
        connected_ids: Set[str] = set()
        for e in edges:
            connected_ids.add(e["from"])
            connected_ids.add(e["to"])
        final_nodes = [
            n
            for n in nodes_by_id.values()
            if n["kind"] == "screen" or n["id"] in connected_ids
        ]

    final_nodes.sort(key=lambda x: (0 if x["kind"] == "screen" else 1, x["module"], x["name"]))

    screen_count = sum(1 for n in final_nodes if n["kind"] == "screen")
    class_count = sum(1 for n in final_nodes if n["kind"] == "class")
    nav_count = sum(1 for e in edges if e["kind"] == "navigation")
    dep_count = sum(1 for e in edges if e["kind"] == "dependency")

    return {
        "schemaVersion": "1.0",
        "generatedAt": datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "project": {
            "name": root.resolve().name,
            "appName": app_name,
            "root": root.resolve().as_posix(),
            "modules": [
                {
                    "name": m["name"],
                    "path": m["path"],
                    "usesCompose": m["usesCompose"],
                    "usesViewBinding": m["usesViewBinding"],
                    "namespace": m["namespace"],
                }
                for m in modules
            ],
            "stats": {
                "screens": screen_count,
                "classes": class_count,
                "navEdges": nav_count,
                "depEdges": dep_count,
                "screensWithScreenshots": 0,
            },
        },
        "nodes": final_nodes,
        "edges": edges,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Scan an Android project into an android-ui-map graph.json")
    parser.add_argument("project_root", help="Path to Android project root")
    parser.add_argument("-o", "--output", required=True, help="Output path for graph.json")
    parser.add_argument("--include-module", action="append", default=[], help="Only scan named module(s)")
    parser.add_argument("--exclude-dir", action="append", default=[], help="Extra directory names to skip")
    parser.add_argument("--max-files", type=int, default=4000, help="Maximum Kotlin/Java files to scan")
    parser.add_argument("--include-unrouted", action="store_true", help="Include local unrouted composables/dialogs/sheets as well")
    args = parser.parse_args()

    root = Path(args.project_root).resolve()
    if not root.exists() or not root.is_dir():
        print(f"ERROR: Project root not found: {root}", file=sys.stderr)
        return 1

    graph = scan_project(
        root=root,
        include_modules=set(args.include_module) if args.include_module else None,
        extra_excludes=set(args.exclude_dir) if args.exclude_dir else None,
        max_files=args.max_files,
        routed_only=not args.include_unrouted,
    )

    out_path = Path(args.output).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")

    st = graph["project"]["stats"]
    previews_screens = sum(1 for n in graph["nodes"] if n["kind"] == "screen" and n.get("previews"))
    previews_total = sum(len(n.get("previews", [])) for n in graph["nodes"] if n["kind"] == "screen")
    print(f"Scanned: {root}")
    print(f"Output : {out_path}")
    print(
        f"Summary: {st['screens']} screens ({previews_screens} screens with {previews_total} @Previews), "
        f"{st['classes']} linked classes, {st['navEdges']} nav edges, {st['depEdges']} class edges"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
