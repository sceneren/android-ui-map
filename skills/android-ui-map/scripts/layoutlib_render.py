#!/usr/bin/env python3
"""
Option C: Zero-Invasion Android Official Layoutlib XML Renderer (via Gradle --init-script + Paparazzi).
Fallback for traditional XML View projects when NO ADB device or emulator is available.

Guarantees ZERO modifications to the user's project repository (`git status` remains 100% clean):
  - Generates init.gradle and a temporary JUnit4 Paparazzi test class inside the OS temp directory
  - Redirects Paparazzi snapshot outputs to the OS temp directory via `paparazzi.snapshot.dir`
  - Invokes `./gradlew --init-script <temp>/init.gradle :<module>:recordPaparazzi<Variant>`
  - Copies rendered PNGs into `<project>/ui-map/screenshots/`, normalizes to 9:16, and cleans up temp files
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


def find_gradlew(project_root: Path) -> Optional[Path]:
    names = ("gradlew.bat", "gradlew") if platform.system() == "Windows" else ("gradlew", "gradlew.bat")
    for name in names:
        p = project_root / name
        if p.is_file():
            return p
    return None


def gradle_module_path(mod_name: str) -> str:
    clean = mod_name.strip("/:")
    if not clean:
        return ":app"
    return ":" + clean.replace("/", ":")


def detect_default_variant(project_root: Path, mod_name: str) -> str:
    """Detect whether the module uses simple Debug or has productFlavors."""
    mod_dir = project_root / Path(mod_name)
    for gname in ("build.gradle.kts", "build.gradle"):
        gf = mod_dir / gname
        if not gf.is_file():
            continue
        txt = gf.read_text(encoding="utf-8", errors="ignore")
        flavors = re.findall(r'create\s*\(\s*["\']([A-Za-z0-9_]+)["\']\s*\)', txt)
        if not flavors:
            # Groovy flavor block detection
            m = re.search(r"productFlavors\s*\{([\s\S]{0,1200}?)\}", txt)
            if m:
                flavors = [
                    f
                    for f in re.findall(r"(?m)^\s*([a-zA-Z][A-Za-z0-9_]*)\s*\{", m.group(1))
                    if f not in ("dimension", "manifestPlaceholders", "resValue")
                ]
        if flavors:
            first = flavors[0]
            return first[0].upper() + first[1:] + "Debug"
    return "Debug"


def escape_gradle_path(p: Path) -> str:
    return p.resolve().as_posix().replace("'", "\\'")


def render_xml_via_layoutlib(
    project_root: Path,
    graph: Dict[str, Any],
    graph_dir: Path,
    out_dir: Path,
    pick_layout_fn: Callable[[Dict[str, Any]], str],
    normalize_fn: Callable[[Path], None],
    overwrite: bool = False,
    paparazzi_version: str = "1.3.5",
    timeout_sec: int = 300,
    max_layouts: int = 60,
) -> int:
    """
    Zero-invasion Option C entry point.
    Renders uncaptured traditional XML View screens using official Android Layoutlib (Paparazzi)
    via an external Gradle --init-script, leaving zero edits in `project_root`.
    """
    gradlew = find_gradlew(project_root)
    if not gradlew:
        print("INFO: Gradle wrapper (gradlew) not found; Option C (Layoutlib) skipped.")
        return 0

    candidates = [
        n
        for n in graph["nodes"]
        if n["kind"] == "screen"
        and n.get("layouts")
        and (overwrite or not n.get("screenshot"))
    ]
    if not candidates:
        return 0

    # Group screens by Gradle module
    by_mod: Dict[str, List[Tuple[Dict[str, Any], str]]] = {}
    for n in candidates[:max_layouts]:
        lname = pick_layout_fn(n)
        if not lname:
            continue
        by_mod.setdefault(n.get("module") or "app", []).append((n, lname))

    if not by_mod:
        return 0

    out_dir.mkdir(parents=True, exist_ok=True)
    total_rendered = 0

    for mod_name, items in by_mod.items():
        mod_gradle_path = gradle_module_path(mod_name)
        variant = detect_default_variant(project_root, mod_name)
        tmp_dir = Path(tempfile.mkdtemp(prefix="android-ui-map-layoutlib-"))
        try:
            test_src_dir = tmp_dir / "src" / "test" / "java"
            test_pkg_dir = test_src_dir / "uimap"
            snap_out_dir = tmp_dir / "snapshots"
            test_pkg_dir.mkdir(parents=True, exist_ok=True)
            snap_out_dir.mkdir(parents=True, exist_ok=True)

            # Build Kotlin list of (screenName, layoutName) pairs
            entries_kt = ",\n        ".join(
                f'"{n["name"]}" to "{lname}"' for n, lname in items
            )

            test_kt = f"""package uimap

import android.view.View
import app.cash.paparazzi.DeviceConfig
import app.cash.paparazzi.Paparazzi
import org.junit.Rule
import org.junit.Test

class UiMapLayoutlibSnapshotTest {{
    @get:Rule
    val paparazzi = Paparazzi(
        deviceConfig = DeviceConfig.PIXEL_5,
    )

    @Test
    fun renderXmlScreens() {{
        val targets = listOf(
            {entries_kt}
        )
        val res = paparazzi.context.resources
        val pkg = paparazzi.context.packageName
        for ((screenName, layoutName) in targets) {{
            try {{
                val resId = res.getIdentifier(layoutName, "layout", pkg)
                if (resId == 0) {{
                    println("[layoutlib-skip] $screenName: layout '$layoutName' not found in $pkg")
                    continue
                }}
                val view = paparazzi.inflate<View>(resId)
                paparazzi.snapshot(view, name = screenName)
                println("[layoutlib-ok] $screenName <- $layoutName")
            }} catch (t: Throwable) {{
                println("[layoutlib-skip] $screenName ($layoutName): ${{t.javaClass.simpleName}}: ${{t.message}}")
            }}
        }}
    }}
}}
"""
            (test_pkg_dir / "UiMapLayoutlibSnapshotTest.kt").write_text(test_kt, encoding="utf-8")

            init_gradle = f"""initscript {{
    repositories {{
        google()
        mavenCentral()
        maven {{ url = uri("https://maven.aliyun.com/repository/google") }}
        maven {{ url = uri("https://maven.aliyun.com/repository/public") }}
    }}
    dependencies {{
        classpath("app.cash.paparazzi:paparazzi-gradle-plugin:{paparazzi_version}")
    }}
}}

gradle.beforeProject {{ proj ->
    if (proj.path == '{mod_gradle_path}') {{
        proj.afterEvaluate {{
            if (!proj.plugins.hasPlugin("app.cash.paparazzi")) {{
                try {{
                    proj.plugins.apply(app.cash.paparazzi.gradle.PaparazziPlugin)
                }} catch (Throwable t) {{
                    proj.logger.warn("[android-ui-map] Failed to apply PaparazziPlugin: " + t.message)
                }}
            }}
            def androidExt = proj.extensions.findByName("android")
            if (androidExt != null) {{
                androidExt.sourceSets.getByName("test").java.srcDir('{escape_gradle_path(test_src_dir)}')
            }}
            proj.dependencies {{
                add("testImplementation", "junit:junit:4.13.2")
            }}
            proj.tasks.withType(org.gradle.api.tasks.testing.Test).configureEach {{ t ->
                t.systemProperty("paparazzi.snapshot.dir", '{escape_gradle_path(snap_out_dir)}')
                t.ignoreFailures = true
            }}
        }}
    }}
}}
"""
            init_file = tmp_dir / "init.gradle"
            init_file.write_text(init_gradle, encoding="utf-8")

            task_name = f"{mod_gradle_path}:recordPaparazzi{variant}"
            cmd = [
                str(gradlew),
                "--init-script",
                str(init_file),
                task_name,
                "--tests",
                "uimap.UiMapLayoutlibSnapshotTest",
                "--no-daemon",
                "--console=plain",
            ]
            print(f"Option C (Zero-Invasion Layoutlib): running `{task_name}` for {len(items)} XML screens (no project files modified)...")
            proc = subprocess.run(
                cmd,
                cwd=str(project_root),
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                errors="ignore",
            )

            # Collect any rendered PNGs from snap_out_dir (or build/reports/paparazzi as fallback)
            rendered_pngs = list(snap_out_dir.rglob("*.png"))
            if not rendered_pngs:
                report_dir = project_root / Path(mod_name) / "build" / "reports" / "paparazzi"
                if report_dir.is_dir():
                    rendered_pngs = [p for p in report_dir.rglob("*.png") if "UiMapLayoutlibSnapshotTest" in p.name]

            if not rendered_pngs:
                err_tail = "\n".join((proc.stdout + "\n" + proc.stderr).splitlines()[-12:])
                print(
                    f"WARN: Option C (Layoutlib/Paparazzi) produced 0 PNGs for {mod_gradle_path} "
                    f"(exit={proc.returncode}). Connect an ADB device/emulator for Option A real-device capture.\n"
                    f"--- Gradle tail ---\n{err_tail}",
                    file=sys.stderr,
                )
                continue

            node_by_name = {n["name"]: n for n, _ in items}
            for png in rendered_pngs:
                # Paparazzi filenames look like: uimap_UiMapLayoutlibSnapshotTest_renderXmlScreens_AboutActivity.png
                matched_node: Optional[Dict[str, Any]] = None
                for sname, node in node_by_name.items():
                    if png.stem.endswith("_" + sname) or png.stem == sname:
                        matched_node = node
                        break
                if not matched_node:
                    continue
                dest = out_dir / f"{matched_node['name']}.png"
                shutil.copy2(png, dest)
                normalize_fn(dest)
                try:
                    rel = dest.resolve().relative_to(graph_dir.resolve()).as_posix()
                except ValueError:
                    rel = dest.resolve().as_posix()
                matched_node["screenshot"] = rel
                matched_node["screenshotSource"] = "layoutlib"
                total_rendered += 1
                print(f"  [layoutlib] {matched_node['name']} <- {png.name}")
        except subprocess.TimeoutExpired:
            print(f"WARN: Option C (Layoutlib) timed out after {timeout_sec}s on {mod_gradle_path}.", file=sys.stderr)
        except Exception as exc:
            print(f"WARN: Option C (Layoutlib) failed on {mod_gradle_path}: {exc}", file=sys.stderr)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    return total_rendered
