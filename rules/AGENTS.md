# Android UI & Class Map Rule

When the user asks to generate an Android UI map, screen flow diagram with screenshots, Activity/Fragment/Compose screen-to-class relationship graph, or interactive HTML architecture map for an Android codebase:

1. Activate and follow the `android-ui-map` skill (`skills/android-ui-map/SKILL.md`).
2. Prefer running the bundled Python pipeline (`scan_android.py` -> `capture_screens.py --auto-scan --render-compose-previews --capture-xml-auto --aspect-ratio 9:16` -> AI enrichment of `graph.json` -> `build_html.py --aspect-ratio 9:16`) rather than hand-coding fragile one-off HTML.
3. By default, **include routed screens + all Dialogs and BottomSheets** (exclude unrouted local UI sub-components unless the user explicitly passes `--include-unrouted`) and **normalize preview screenshots to 9:16 portrait (16:9 vertical phone screen ratio)**.
4. For traditional XML View projects, **NEVER generate fake Python wireframes**: always use **Option A (`adb_capture.py` real device / emulator capture)** first when an ADB device/emulator is online, and use **Option C (`layoutlib_render.py` zero-invasion Gradle `--init-script` + Robolectric Native Graphics `@GraphicsMode(NATIVE)`)** as offline fallback or gap-filler for both `:app` (`com.android.application`) and library modules (without modifying any project files).
5. Always resolve the real application name from project files (`AndroidManifest.xml` `android:label` -> `res/values/strings.xml` / Gradle `resValue`, done automatically by `scan_android.py` into `project.appName`); NEVER invent, translate, or guess an app name.
6. Always write outputs (`graph.json`, `screenshots/`, `android-ui-map.html`) into `<project-root>/ui-map/` by default unless the user explicitly specifies another path, and verify the standalone `.html` file opens cleanly without console errors.
