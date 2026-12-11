#!/usr/bin/env python3
"""
Option C: Zero-Invasion Android Native Graphics XML Renderer
(via external Gradle --init-script + Robolectric Native Graphics `@GraphicsMode(NATIVE)`).

Why Robolectric Native Graphics instead of Paparazzi?
  - Paparazzi ONLY supports `com.android.library` modules and fails on `com.android.application` (`:app`).
  - Robolectric 4.13+ Native Graphics uses Android's real native Skia / Font / NinePatch / VectorDrawable /
    ConstraintLayout rendering stack AND runs cleanly on BOTH `com.android.application` (`:app`) and
    `com.android.library` modules via standard `test<Variant>UnitTest`!
  - Using `@Config(application = android.app.Application::class)` bypasses app-level native SDK initializers
    (MMKV / ObjectBox / Push / Bugly), preventing JVM crashes.

Zero-invasion guarantee (`git status` stays 100% clean):
  - Generates `init.gradle` and `UiMapXmlRenderTest.kt` inside OS temp directory (`%TEMP%`)
  - Outputs PNGs directly to `<project>/ui-map/screenshots/`
  - Deletes the temp directory in `finally`
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

ANDROID_NS = "{http://schemas.android.com/apk/res/android}"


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
    """Detect default debug variant name (e.g. 'Debug' or 'Vest_normalDebug')."""
    mod_dir = project_root / Path(mod_name)
    for gname in ("build.gradle.kts", "build.gradle"):
        gf = mod_dir / gname
        if not gf.is_file():
            continue
        txt = gf.read_text(encoding="utf-8", errors="ignore")
        # Extract productFlavors block first so we don't match signingConfigs/buildTypes create(...)
        pf_idx = txt.find("productFlavors")
        if pf_idx != -1:
            brace = txt.find("{", pf_idx)
            if brace != -1:
                depth = 0
                end = brace
                for i in range(brace, min(len(txt), brace + 4000)):
                    if txt[i] == "{":
                        depth += 1
                    elif txt[i] == "}":
                        depth -= 1
                        if depth == 0:
                            end = i
                            break
                block = txt[brace + 1 : end]
                flavors = re.findall(r'create\s*\(\s*["\']([A-Za-z0-9_]+)["\']\s*\)', block)
                if not flavors:
                    flavors = [
                        f
                        for f in re.findall(r"(?m)^\s*([a-zA-Z][A-Za-z0-9_]*)\s*\{", block)
                        if f not in ("dimension", "manifestPlaceholders", "resValue", "buildConfigField")
                    ]
                if flavors:
                    first = flavors[0]
                    return first[0].upper() + first[1:] + "Debug"
    return "Debug"


def detect_app_theme(project_root: Path, mod_name: str) -> str:
    """Read android:theme from the module's AndroidManifest.xml (e.g. 'AppTheme')."""
    mod_dir = project_root / Path(mod_name)
    mf = mod_dir / "src" / "main" / "AndroidManifest.xml"
    if mf.is_file():
        try:
            root = ET.parse(mf).getroot()
            app_el = root.find("application")
            if app_el is not None:
                th = (app_el.attrib.get(f"{ANDROID_NS}theme") or "").strip()
                if th.startswith("@style/"):
                    return th[len("@style/") :]
        except ET.ParseError:
            pass
    return "Theme.MaterialComponents.Light.NoActionBar"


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
    robolectric_version: str = "4.14.1",
    timeout_sec: int = 360,
    max_layouts: int = 300,
    only_names: Optional[List[str]] = None,
) -> int:
    """
    Zero-invasion Option C entry point using Robolectric Native Graphics (`@GraphicsMode(NATIVE)`).
    Works on both `com.android.application` (`:app`) and `com.android.library` modules without
    modifying any file in `project_root`.
    """
    gradlew = find_gradlew(project_root)
    if not gradlew:
        print("INFO: Gradle wrapper (gradlew) not found; Option C (Robolectric Native Layoutlib) skipped.")
        return 0

    only_set = set(only_names) if only_names else None
    candidates = [
        n
        for n in graph["nodes"]
        if n["kind"] == "screen"
        and n.get("layouts")
        and (overwrite or not n.get("screenshot"))
        and (only_set is None or n["name"] in only_set)
    ]
    if not candidates:
        return 0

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
        app_theme = detect_app_theme(project_root, mod_name)
        tmp_dir = Path(tempfile.mkdtemp(prefix="android-ui-map-robolectric-"))

        try:
            test_src_dir = tmp_dir / "src" / "test" / "java"
            test_pkg_dir = test_src_dir / "uimap"
            render_out_dir = tmp_dir / "rendered"
            test_pkg_dir.mkdir(parents=True, exist_ok=True)
            render_out_dir.mkdir(parents=True, exist_ok=True)

            entries_kt = ",\n        ".join(
                f'Triple("{n["name"]}", "{lname}", "{n.get("screenType", "activity")}")'
                for n, lname in items
            )

            out_dir_escaped = render_out_dir.resolve().as_posix().replace('"', '\\"')
            theme_escaped = app_theme.replace('"', '\\"')

            test_kt = f"""package uimap

import android.app.Activity
import android.app.Application
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.view.ContextThemeWrapper
import android.view.Gravity
import android.view.LayoutInflater
import android.view.View
import android.widget.FrameLayout
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File
import java.io.FileOutputStream

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(
    application = Application::class,
    sdk = [33],
    qualifiers = "zh-rCN-w360dp-h640dp-xxhdpi",
)
class UiMapXmlRenderTest {{

    @Test
    fun renderXmlScreens() {{
        val outDir = File("{out_dir_escaped}")
        outDir.mkdirs()

        val app = RuntimeEnvironment.getApplication()
        val res = app.resources
        val pkg = app.packageName

        val themeCandidates = listOf(
            "{theme_escaped}",
            "Theme.MaterialComponents.Light.NoActionBar",
            "Theme.AppCompat.Light.NoActionBar",
        )
        var themeId = 0
        for (name in themeCandidates) {{
            val id = res.getIdentifier(name, "style", pkg)
            if (id != 0) {{
                themeId = id
                break
            }}
        }}
        if (themeId == 0) {{
            themeId = android.R.style.Theme_Material_Light_NoActionBar
        }}

        val widthPx = 1080
        val heightPx = 1920

        val targets = listOf(
            {entries_kt}
        )

        val baseActivity = try {{
            Robolectric.buildActivity(Activity::class.java).setup().get()
        }} catch (_: Throwable) {{
            null
        }}

        for ((screenName, layoutName, screenType) in targets) {{
            try {{
                val resId = res.getIdentifier(layoutName, "layout", pkg)
                if (resId == 0) {{
                    println("[layoutlib-skip] $screenName: layout '$layoutName' not found in $pkg")
                    continue
                }}
                val themedCtx = ContextThemeWrapper(baseActivity ?: app, themeId)
                val inflater = LayoutInflater.from(themedCtx)

                val container = FrameLayout(themedCtx)
                val isModal = screenType == "dialog" || screenType == "bottom_sheet"
                if (isModal) {{
                    container.setBackgroundColor(Color.argb(180, 15, 23, 42))
                }} else {{
                    container.setBackgroundColor(Color.WHITE)
                }}

                val child = inflater.inflate(resId, container, false)
                val lp = if (screenType == "bottom_sheet") {{
                    FrameLayout.LayoutParams(
                        FrameLayout.LayoutParams.MATCH_PARENT,
                        FrameLayout.LayoutParams.WRAP_CONTENT,
                        Gravity.BOTTOM,
                    )
                }} else if (screenType == "dialog") {{
                    FrameLayout.LayoutParams(
                        (widthPx * 0.88f).toInt(),
                        FrameLayout.LayoutParams.WRAP_CONTENT,
                        Gravity.CENTER,
                    )
                }} else {{
                    FrameLayout.LayoutParams(
                        FrameLayout.LayoutParams.MATCH_PARENT,
                        FrameLayout.LayoutParams.MATCH_PARENT,
                    )
                }}
                container.addView(child, lp)

                val wSpec = View.MeasureSpec.makeMeasureSpec(widthPx, View.MeasureSpec.EXACTLY)
                val hSpec = View.MeasureSpec.makeMeasureSpec(heightPx, View.MeasureSpec.EXACTLY)
                container.measure(wSpec, hSpec)
                container.layout(0, 0, widthPx, heightPx)

                val bmp = Bitmap.createBitmap(widthPx, heightPx, Bitmap.Config.ARGB_8888)
                val canvas = Canvas(bmp)
                container.draw(canvas)

                val destFile = File(outDir, "$screenName.png")
                FileOutputStream(destFile).use {{ fos ->
                    bmp.compress(Bitmap.CompressFormat.PNG, 95, fos)
                }}
                bmp.recycle()
                println("[layoutlib-ok] $screenName <- $layoutName")
            }} catch (t: Throwable) {{
                println("[layoutlib-skip] $screenName ($layoutName): ${{t.javaClass.simpleName}}: ${{t.message}}")
            }}
        }}
    }}
}}
"""
            (test_pkg_dir / "UiMapXmlRenderTest.kt").write_text(test_kt, encoding="utf-8")

            init_gradle = f"""gradle.beforeProject {{ proj ->
    if (proj.path == '{mod_gradle_path}') {{
        proj.afterEvaluate {{
            def androidExt = proj.extensions.findByName("android")
            if (androidExt != null) {{
                androidExt.sourceSets.getByName("test").java.srcDir('{escape_gradle_path(test_src_dir)}')
                androidExt.testOptions.unitTests.includeAndroidResources = true
            }}
            proj.dependencies {{
                add("testImplementation", "junit:junit:4.13.2")
                add("testImplementation", "org.robolectric:robolectric:{robolectric_version}")
            }}
            proj.tasks.withType(org.gradle.api.tasks.testing.Test).configureEach {{ t ->
                t.ignoreFailures = true
                t.jvmArgs("-Xmx2048m")
                t.outputs.upToDateWhen {{ false }}
                t.testLogging {{
                    showStandardStreams = true
                    events "passed", "failed", "skipped"
                }}
            }}
        }}
    }}
}}
"""
            init_file = tmp_dir / "init.gradle"
            init_file.write_text(init_gradle, encoding="utf-8")

            task_name = f"{mod_gradle_path}:test{variant}UnitTest"
            cmd = [
                str(gradlew),
                "--init-script",
                str(init_file),
                task_name,
                "--tests",
                "uimap.UiMapXmlRenderTest",
                "--no-daemon",
                "--console=plain",
            ]
            print(
                f"Option C (Zero-Invasion Robolectric Native Graphics): running `{task_name}` "
                f"for {len(items)} XML screens (0 project files modified)..."
            )
            proc = subprocess.run(
                cmd,
                cwd=str(project_root),
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                errors="ignore",
            )

            rendered_pngs = sorted(render_out_dir.glob("*.png"))
            if not rendered_pngs:
                err_tail = "\n".join((proc.stdout + "\n" + proc.stderr).splitlines()[-25:])
                print(
                    f"WARN: Option C (Robolectric Native Graphics) produced 0 PNGs for {mod_gradle_path} "
                    f"(exit={proc.returncode}).\n--- Gradle tail ---\n{err_tail}",
                    file=sys.stderr,
                )
                continue

            node_by_name = {n["name"]: n for n, _ in items}
            for png in rendered_pngs:
                node = node_by_name.get(png.stem)
                if not node or png.stat().st_size < 500:
                    continue
                dest = out_dir / f"{node['name']}.png"
                shutil.copy2(png, dest)
                normalize_fn(dest)
                try:
                    rel = dest.resolve().relative_to(graph_dir.resolve()).as_posix()
                except ValueError:
                    rel = dest.resolve().as_posix()
                node["screenshot"] = rel
                node["screenshotSource"] = "robolectric-native"
                total_rendered += 1
                print(f"  [layoutlib-native] {node['name']} <- {png.name}")
        except subprocess.TimeoutExpired:
            print(f"WARN: Option C (Robolectric Native Graphics) timed out after {timeout_sec}s on {mod_gradle_path}.", file=sys.stderr)
        except Exception as exc:
            print(f"WARN: Option C (Robolectric Native Graphics) failed on {mod_gradle_path}: {exc}", file=sys.stderr)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    return total_rendered
