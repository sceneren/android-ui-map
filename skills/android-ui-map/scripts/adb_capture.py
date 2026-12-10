#!/usr/bin/env python3
"""
Option A: Real Android Device / Emulator Automatic Screen Capturer (via ADB).
Produces 100% real-device screenshots with ZERO project code modification.

Capabilities:
  - Auto-detects online physical device or emulator (`adb devices`)
  - Resolves exact installed package name (`applicationId` + `.debug`/flavor check)
  - Inspects foreground Activity AND active visible Fragments (`dumpsys activity`)
  - Phase 1: Launches app, explores bottom tabs + safe clickable navigation nodes via uiautomator
  - Phase 2: Direct-launches remaining uncaptured Activities (`am start -n <pkg>/<fqn>`) safely
  - Optional Watch Mode (`--adb-watch <sec>`): records screens automatically as the user taps around
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

ANDROID_NS = "{http://schemas.android.com/apk/res/android}"
SKIP_DIRS = {".git", ".gradle", ".idea", "build", ".kotlin", "node_modules", "androidTest", "test"}

# Never click UI elements containing destructive / payment / external-app keywords
DANGEROUS_TEXT_KEYWORDS = (
    "删除", "清空", "注销", "退出", "登出", "卸载", "重置", "解绑",
    "支付", "付款", "购买", "开通", "续费", "充值", "立即下单", "去支付",
    "微信", "支付宝", "qq", "分享", "拨打", "呼叫", "客服", "反馈",
    "同意并", "不同意", "拒绝", "禁止", "关闭应用", "广告",
    "delete", "remove", "logout", "sign out", "pay", "purchase", "buy", "checkout", "uninstall", "reset",
)

IGNORED_FRAGMENTS = {
    "ReportFragment",
    "SupportRequestManagerFragment",
    "NavHostFragment",
    "LifecycleDispatcher",
    "RequestManagerFragment",
    "DialogFragment",
    "Fragment",
}


def find_adb() -> Optional[str]:
    found = shutil.which("adb")
    if found:
        return found
    for cand in (
        Path(os.environ.get("ANDROID_HOME", "")) / "platform-tools" / "adb.exe",
        Path(os.environ.get("ANDROID_SDK_ROOT", "")) / "platform-tools" / "adb.exe",
        Path("D:/Android/sdk/platform-tools/adb.exe"),
        Path.home() / "AppData/Local/Android/Sdk/platform-tools/adb.exe",
    ):
        if cand.is_file():
            return str(cand)
    return None


def list_online_devices(adb_exe: str) -> List[str]:
    """Return list of online ADB serials (physical devices sorted before emulators)."""
    try:
        proc = subprocess.run([adb_exe, "devices"], capture_output=True, text=True, timeout=10)
        if proc.returncode != 0:
            return []
        devices: List[str] = []
        for line in proc.stdout.splitlines()[1:]:
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1] == "device":
                devices.append(parts[0])
        # Prefer physical devices over emulators
        devices.sort(key=lambda s: (1 if s.startswith("emulator-") else 0, s))
        return devices
    except Exception:
        return []


def adb_cmd(adb_exe: str, serial: Optional[str], *args: str, timeout: int = 15) -> subprocess.CompletedProcess:
    cmd = [adb_exe]
    if serial:
        cmd += ["-s", serial]
    cmd.extend(args)
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, errors="ignore")


def adb_screencap(adb_exe: str, serial: Optional[str], dest: Path) -> bool:
    cmd = [adb_exe]
    if serial:
        cmd += ["-s", serial]
    cmd += ["exec-out", "screencap", "-p"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=15)
        if proc.returncode == 0 and proc.stdout.startswith(b"\x89PNG"):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(proc.stdout)
            return True
    except Exception:
        pass
    return False


def resolve_project_package_and_activities(
    project_root: Path, adb_exe: str, serial: Optional[str]
) -> Tuple[Optional[str], Optional[str], Dict[str, Dict[str, Any]]]:
    """
    Returns (installed_package, launcher_activity_fqn, activities_by_simple_name).
    activities_by_simple_name[SimpleName] = {fqn, exported, isLauncher}
    """
    app_ids: List[str] = []
    namespaces: List[str] = []
    activities: Dict[str, Dict[str, Any]] = {}
    launcher_fqn: Optional[str] = None

    # 1. Read app/build.gradle(.kts) for applicationId & namespace
    for gpath in sorted(project_root.glob("*/build.gradle*")) + sorted(project_root.glob("build.gradle*")):
        if not gpath.is_file():
            continue
        txt = gpath.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r'applicationId\s*=?\s*["\']([A-Za-z0-9_.]+)["\']', txt):
            if m.group(1) not in app_ids:
                app_ids.append(m.group(1))
        for m in re.finditer(r'namespace\s*=?\s*["\']([A-Za-z0-9_.]+)["\']', txt):
            if m.group(1) not in namespaces:
                namespaces.append(m.group(1))

    # 2. Parse AndroidManifest.xml files for activities
    for dirpath, dirnames, filenames in os.walk(project_root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        if "AndroidManifest.xml" not in filenames:
            continue
        mf = Path(dirpath) / "AndroidManifest.xml"
        try:
            root = ET.parse(mf).getroot()
        except ET.ParseError:
            continue
        pkg = root.attrib.get("package") or (namespaces[0] if namespaces else (app_ids[0] if app_ids else ""))
        for act in root.findall(".//activity"):
            raw = act.attrib.get(f"{ANDROID_NS}name", "").strip()
            if not raw:
                continue
            if raw.startswith("."):
                fqn = f"{pkg}{raw}" if pkg else raw.lstrip(".")
            elif "." not in raw and pkg:
                fqn = f"{pkg}.{raw}"
            else:
                fqn = raw
            simple = fqn.split(".")[-1]
            exported_attr = act.attrib.get(f"{ANDROID_NS}exported")
            has_intent_filter = act.find("intent-filter") is not None
            is_launcher = False
            for inf in act.findall("intent-filter"):
                actions = [a.attrib.get(f"{ANDROID_NS}name", "") for a in inf.findall("action")]
                cats = [c.attrib.get(f"{ANDROID_NS}name", "") for c in inf.findall("category")]
                if "android.intent.action.MAIN" in actions and "android.intent.category.LAUNCHER" in cats:
                    is_launcher = True
            if is_launcher and not launcher_fqn:
                launcher_fqn = fqn
            activities[simple] = {
                "fqn": fqn,
                "exported": (exported_attr == "true") or (exported_attr is None and has_intent_filter),
                "isLauncher": is_launcher,
            }

    # 3. Cross-check installed packages on device
    installed_pkgs: List[str] = []
    pm = adb_cmd(adb_exe, serial, "shell", "pm", "list", "packages")
    if pm.returncode == 0:
        for line in pm.stdout.splitlines():
            line = line.strip()
            if line.startswith("package:"):
                installed_pkgs.append(line[8:].strip())

    chosen_pkg: Optional[str] = None
    candidates = app_ids + namespaces
    for cand in candidates:
        # Exact match first
        if cand in installed_pkgs:
            chosen_pkg = cand
            break
        # Debug/dev suffix match (e.g. com.example.app.debug)
        for ip in installed_pkgs:
            if ip.startswith(cand + "."):
                chosen_pkg = ip
                break
        if chosen_pkg:
            break

    # Fallback: match by project folder name
    if not chosen_pkg:
        slug = re.sub(r"[^a-z0-9]", "", project_root.name.lower())
        for ip in installed_pkgs:
            if slug and slug in ip.lower().split(".")[-1]:
                chosen_pkg = ip
                break

    return chosen_pkg, launcher_fqn, activities


def get_foreground_info(adb_exe: str, serial: Optional[str]) -> Tuple[Optional[str], Optional[str], List[str]]:
    """
    Return (package_name, simple_activity_name, active_visible_fragment_simple_names).
    """
    pkg: Optional[str] = None
    act_fqn: Optional[str] = None
    act_simple: Optional[str] = None

    proc = adb_cmd(adb_exe, serial, "shell", "dumpsys", "activity", "activities")
    if proc.returncode == 0:
        for pat in (
            r"topResumedActivity=ActivityRecord\{[^}]*\s+([\w.]+)/([\w.$]+)",
            r"mResumedActivity:\s*ActivityRecord\{[^}]*\s+([\w.]+)/([\w.$]+)",
            r"ResumedActivity:\s*ActivityRecord\{[^}]*\s+([\w.]+)/([\w.$]+)",
        ):
            m = re.search(pat, proc.stdout)
            if m:
                pkg = m.group(1)
                act_fqn = m.group(2)
                act_simple = act_fqn.split(".")[-1].split("$")[0]
                break

    fragments: List[str] = []
    if pkg and act_fqn:
        top = adb_cmd(adb_exe, serial, "shell", "dumpsys", "activity", "top")
        if top.returncode == 0:
            # Find the section belonging to our foreground Activity
            needle = f"ACTIVITY {pkg}/{act_fqn}"
            idx = top.stdout.rfind(needle)
            if idx == -1:
                needle2 = f"ACTIVITY {pkg}/"
                idx = top.stdout.rfind(needle2)
            if idx != -1:
                section = top.stdout[idx : idx + 20000]
                # Stop at next ACTIVITY header if any
                nxt = section.find("\n  ACTIVITY ", 10)
                if nxt != -1:
                    section = section[:nxt]
                # Extract Added/Active fragments (prefer visible ones, skip ReportFragment etc.)
                cur_frag: Optional[str] = None
                frag_states: Dict[str, Dict[str, bool]] = {}
                for line in section.splitlines():
                    fm = re.search(r"#\d+:\s+([A-Z][A-Za-z0-9_]+)\{[0-9a-f]+", line)
                    if fm:
                        fname = fm.group(1)
                        if fname not in IGNORED_FRAGMENTS and not fname.startswith(("Support", "Lifecycle")):
                            cur_frag = fname
                            frag_states.setdefault(fname, {"hidden": False, "resumed": False, "visible": True})
                        else:
                            cur_frag = None
                        continue
                    if cur_frag:
                        if "mHidden=true" in line:
                            frag_states[cur_frag]["hidden"] = True
                        if "mUserVisibleHint=false" in line:
                            frag_states[cur_frag]["visible"] = False
                        if "mState=7" in line or "RESUMED" in line:
                            frag_states[cur_frag]["resumed"] = True
                for fname, st in frag_states.items():
                    if not st["hidden"] and st["visible"]:
                        fragments.append(fname)

    return pkg, act_simple, fragments


def dump_ui_clickables(adb_exe: str, serial: Optional[str]) -> Tuple[int, int, List[Dict[str, Any]]]:
    """Dump current UI hierarchy via uiautomator and return (screen_w, screen_h, clickable_items)."""
    adb_cmd(adb_exe, serial, "shell", "uiautomator", "dump", "/sdcard/ui_map_dump.xml", timeout=12)
    cat = adb_cmd(adb_exe, serial, "shell", "cat", "/sdcard/ui_map_dump.xml", timeout=10)
    if cat.returncode != 0 or "<hierarchy" not in cat.stdout:
        return 1080, 1920, []

    xml_str = cat.stdout[cat.stdout.find("<hierarchy") :]
    try:
        root = ET.fromstring(xml_str)
    except ET.ParseError:
        return 1080, 1920, []

    max_x, max_y = 1080, 1920
    items: List[Dict[str, Any]] = []
    seen_centers: Set[Tuple[int, int]] = set()

    for node in root.iter("node"):
        bounds = node.attrib.get("bounds", "")
        bm = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds)
        if not bm:
            continue
        x1, y1, x2, y2 = int(bm.group(1)), int(bm.group(2)), int(bm.group(3)), int(bm.group(4))
        max_x = max(max_x, x2)
        max_y = max(max_y, y2)

        if node.attrib.get("clickable") != "true" or node.attrib.get("enabled") == "false":
            continue
        w, h = x2 - x1, y2 - y1
        if w < 24 or h < 24 or (w > max_x * 0.92 and h > max_y * 0.75):
            continue

        # Collect label from self or immediate child TextView
        text = (node.attrib.get("text") or "").strip()
        desc = (node.attrib.get("content-desc") or "").strip()
        if not text:
            for ch in node.iter("node"):
                t = (ch.attrib.get("text") or "").strip()
                if t:
                    text = t
                    break
        label = (text or desc).strip()
        low_label = label.lower()
        if any(bad in low_label for bad in DANGEROUS_TEXT_KEYWORDS):
            continue

        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        grid_key = (cx // 36, cy // 36)
        if grid_key in seen_centers:
            continue
        seen_centers.add(grid_key)

        res_id = (node.attrib.get("resource-id") or "").split("/")[-1]
        if any(bad in res_id.lower() for bad in ("delete", "logout", "pay", "close", "back", "finish")):
            continue

        items.append(
            {
                "x": cx,
                "y": cy,
                "w": w,
                "h": h,
                "y1": y1,
                "y2": y2,
                "label": label,
                "resId": res_id,
            }
        )

    return max_x, max_y, items


def capture_foreground_to_graph(
    adb_exe: str,
    serial: Optional[str],
    target_pkg: str,
    graph: Dict[str, Any],
    graph_dir: Path,
    out_dir: Path,
    normalize_fn: Callable[[Path], None],
    overwrite: bool = False,
) -> List[str]:
    """Inspect current foreground Activity/Fragments, capture screenshot if any matching node lacks one."""
    pkg, act_simple, frags = get_foreground_info(adb_exe, serial)
    if pkg != target_pkg or not act_simple:
        return []

    screens_by_lower: Dict[str, Dict[str, Any]] = {
        n["name"].lower(): n for n in graph["nodes"] if n["kind"] == "screen"
    }

    # Match active visible Fragments first (e.g. TabGoodsFragment, DialogFragments), plus foreground Activity
    matched_nodes: List[Dict[str, Any]] = []
    for f in frags:
        n = screens_by_lower.get(f.lower())
        if n and (overwrite or not n.get("screenshot")):
            matched_nodes.append(n)
    act_node = screens_by_lower.get(act_simple.lower())
    if act_node and (overwrite or not act_node.get("screenshot")):
        if act_node not in matched_nodes:
            matched_nodes.append(act_node)

    if not matched_nodes:
        return []

    tmp_png = out_dir / "_adb_tmp_capture.png"
    if not adb_screencap(adb_exe, serial, tmp_png):
        return []
    normalize_fn(tmp_png)

    captured: List[str] = []
    for n in matched_nodes:
        dest = out_dir / f"{n['name']}.png"
        shutil.copy2(tmp_png, dest)
        try:
            rel = dest.resolve().relative_to(graph_dir.resolve()).as_posix()
        except ValueError:
            rel = dest.resolve().as_posix()
        n["screenshot"] = rel
        n["screenshotSource"] = "adb"
        captured.append(n["name"])
        print(f"  [adb-real] {n['name']} (activity={act_simple}, frags={frags[:3]})")

    if tmp_png.exists():
        tmp_png.unlink()
    return captured


def bring_app_to_front(adb_exe: str, serial: Optional[str], pkg: str, launcher_fqn: Optional[str]) -> None:
    if launcher_fqn:
        adb_cmd(adb_exe, serial, "shell", "am", "start", "-n", f"{pkg}/{launcher_fqn}")
    else:
        adb_cmd(adb_exe, serial, "shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1")
    time.sleep(1.8)


def run_adb_auto_capture(
    project_root: Path,
    graph: Dict[str, Any],
    graph_dir: Path,
    out_dir: Path,
    normalize_fn: Callable[[Path], None],
    serial: Optional[str] = None,
    overwrite: bool = False,
    max_crawl_steps: int = 24,
    max_direct_launches: int = 25,
    watch_seconds: int = 0,
) -> int:
    """
    Main Option A entry point:
      1. Finds online ADB device/emulator and installed target app package.
      2. Launches app, captures launcher/tabs + safe UI click exploration.
      3. Attempts direct `am start` for remaining uncaptured manifest Activities.
      4. Optionally runs interactive watch mode if watch_seconds > 0.
    """
    adb_exe = find_adb()
    if not adb_exe:
        print("INFO: adb not found on PATH; Option A skipped.")
        return 0

    online = list_online_devices(adb_exe)
    if not online:
        print("INFO: No online ADB device or emulator detected; Option A skipped.")
        return 0
    dev = serial if (serial and serial in online) else online[0]

    pkg, launcher_fqn, manifest_acts = resolve_project_package_and_activities(project_root, adb_exe, dev)
    if not pkg:
        print(
            f"INFO: Target app for '{project_root.name}' is not installed on ADB device '{dev}'. "
            "Install the debug APK on the device to enable Option A real-device capture."
        )
        return 0

    print(f"Option A (ADB real device): connected to '{dev}', package='{pkg}'")
    out_dir.mkdir(parents=True, exist_ok=True)
    total_captured = 0

    # Ensure screen is awake
    adb_cmd(adb_exe, dev, "shell", "input", "keyevent", "KEYCODE_WAKEUP")

    # Watch mode (user walks through app manually while script auto-snaps every new screen)
    if watch_seconds > 0:
        print(f"ADB Watch Mode active for {watch_seconds}s — navigate screens on device '{dev}' to capture automatically...")
        deadline = time.time() + watch_seconds
        while time.time() < deadline:
            got = capture_foreground_to_graph(adb_exe, dev, pkg, graph, graph_dir, out_dir, normalize_fn, overwrite=False)
            total_captured += len(got)
            time.sleep(1.2)
        return total_captured

    # Phase 1: Launch app (or stay if already in target app) & capture initial screen
    cur_pkg, _, _ = get_foreground_info(adb_exe, dev)
    if cur_pkg != pkg:
        bring_app_to_front(adb_exe, dev, pkg, launcher_fqn)
        time.sleep(1.2)
    total_captured += len(
        capture_foreground_to_graph(adb_exe, dev, pkg, graph, graph_dir, out_dir, normalize_fn, overwrite=overwrite)
    )

    # Phase 1b: Explore bottom tabs & safe clickable elements on current home screen
    if max_crawl_steps > 0:
        sw, sh, clickables = dump_ui_clickables(adb_exe, dev)
        if not clickables:
            print("  [adb-info] uiautomator returned 0 clickables (screen may have continuous animation); use `--adb-watch 60` to capture screens as you tap manually.")
        # Split into bottom tabs (bottom 15% of screen) and body elements (middle 12%..85%)
        bottom_tabs = sorted([c for c in clickables if c["y"] >= sh * 0.85], key=lambda c: c["x"])
        body_btns = [c for c in clickables if sh * 0.12 <= c["y"] < sh * 0.85]
        ordered_targets = bottom_tabs + body_btns

        steps = 0
        for item in ordered_targets:
            if steps >= max_crawl_steps:
                break
            steps += 1
            before_pkg, before_act, before_frags = get_foreground_info(adb_exe, dev)
            if before_pkg != pkg:
                bring_app_to_front(adb_exe, dev, pkg, launcher_fqn)

            is_tab = item in bottom_tabs
            adb_cmd(adb_exe, dev, "shell", "input", "tap", str(item["x"]), str(item["y"]))
            time.sleep(1.25)

            after_pkg, after_act, after_frags = get_foreground_info(adb_exe, dev)
            if after_pkg != pkg:
                # Left our app (e.g. browser/system dialog) — press back & restore app
                adb_cmd(adb_exe, dev, "shell", "input", "keyevent", "KEYCODE_BACK")
                time.sleep(0.7)
                bring_app_to_front(adb_exe, dev, pkg, launcher_fqn)
                continue

            if after_act != before_act or after_frags != before_frags:
                got = capture_foreground_to_graph(adb_exe, dev, pkg, graph, graph_dir, out_dir, normalize_fn, overwrite=overwrite)
                total_captured += len(got)
                # If we navigated to a new Activity (not just switching bottom tabs), go back to home
                if not is_tab and after_act != before_act:
                    adb_cmd(adb_exe, dev, "shell", "input", "keyevent", "KEYCODE_BACK")
                    time.sleep(0.8)

    # Phase 2: Direct-launch remaining uncaptured Activities from AndroidManifest
    if max_direct_launches > 0:
        remaining_acts = [
            n
            for n in graph["nodes"]
            if n["kind"] == "screen"
            and n.get("screenType") == "activity"
            and (overwrite or not n.get("screenshot"))
            and n["name"] in manifest_acts
        ]
        # Prefer exported activities first
        remaining_acts.sort(key=lambda n: (0 if manifest_acts[n["name"]].get("exported") else 1, n["name"]))

        tried = 0
        for node in remaining_acts:
            if tried >= max_direct_launches:
                break
            if node["name"] in ("WXEntryActivity", "WXPayEntryActivity") or node["name"].startswith(("WXEntry", "WXPay")):
                continue
            info = manifest_acts[node["name"]]
            if not info.get("exported") and not info.get("isLauncher"):
                # Non-exported activities throw SecurityException on non-root adb shell; skip cleanly
                continue
            tried += 1
            fqn = info["fqn"]
            res = adb_cmd(adb_exe, dev, "shell", "am", "start", "-W", "-n", f"{pkg}/{fqn}", timeout=10)
            if res.returncode != 0 or "SecurityException" in (res.stdout + res.stderr) or "Error" in (res.stdout + res.stderr):
                continue
            time.sleep(1.3)
            cur_pkg, cur_act, _ = get_foreground_info(adb_exe, dev)
            if cur_pkg == pkg and cur_act and cur_act.lower() == node["name"].lower():
                got = capture_foreground_to_graph(adb_exe, dev, pkg, graph, graph_dir, out_dir, normalize_fn, overwrite=overwrite)
                total_captured += len(got)
                adb_cmd(adb_exe, dev, "shell", "input", "keyevent", "KEYCODE_BACK")
                time.sleep(0.6)

    # Clean up temporary uiautomator dump file on device
    adb_cmd(adb_exe, dev, "shell", "rm", "-f", "/sdcard/ui_map_dump.xml")
    return total_captured
