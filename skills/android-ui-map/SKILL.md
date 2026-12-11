---
name: android-ui-map
description: >-
  Analyze any Android project (Jetpack Compose, traditional XML View, or hybrid), extract all UI
  screens, navigation flows, and class dependencies (ViewModel, UseCase, Repository, Adapter,
  Layout XML), collect or render real UI screenshots (Compose @Preview, Roborazzi/Paparazzi,
  local folder, or live adb device/emulator), enrich nodes with concise business notes, and build
  a standalone interactive offline HTML relationship map. Use when the user asks for an Android UI
  graph, screen flow map with screenshots, Activity/Fragment/Compose class relationship web page,
  or visual architecture exploration of an Android codebase.
---

# Android UI & Class Relationship Map (`android-ui-map`)

Generate a self-contained, offline-capable interactive HTML webpage showing an Android app's **real UI screenshots**, **screen-to-screen navigation graph**, and **screen-to-class dependency architecture**.

Scripts live alongside this skill in `./scripts/`:
- [scan_android.py](./scripts/scan_android.py) — Static analyzer (`Kotlin`, `Java`, `AndroidManifest.xml`, `res/navigation/*.xml`, `res/layout/*.xml`) -> `graph.json`
- [capture_screens.py](./scripts/capture_screens.py) — Unified screenshot collector & renderer (snapshots, Compose `@Preview` via Android Studio, traditional XML Option A real-device ADB / Option C zero-invasion Gradle Layoutlib) -> updates `graph.json`
- [adb_capture.py](./scripts/adb_capture.py) — Option A: Real Android device / emulator automatic screen crawler & watch-mode capturer via ADB
- [layoutlib_render.py](./scripts/layoutlib_render.py) — Option C: Zero-invasion Gradle `--init-script` + Robolectric Native Graphics (`@GraphicsMode(NATIVE)`) XML renderer (supports both `com.android.application` `:app` and `com.android.library`; leaves project git status clean)
- [build_html.py](./scripts/build_html.py) — Standalone interactive HTML builder (zero CDN dependency, embeds screenshots as Base64 data URIs)

Schema reference: [references/schema.md](./references/schema.md)

---

## Workflow

### Step 1: Identify target project & output location

Confirm:
1. **Target Android project root** (contains `settings.gradle`, `settings.gradle.kts`, or `AndroidManifest.xml`).
2. **Scope** (entire repo or specific modules/features if it is a very large multi-module project; use `--include-module` or `--exclude-dir`).
3. **Output directory**: Default to `<project-root>/ui-map/` (unless the user explicitly specifies another path). Never dump final deliverables into internal agent/brain temp folders. Artifacts produced:
   - `graph.json` (structured editable model)
   - `screenshots/` (captured/rendered PNGs, if any)
   - `android-ui-map.html` (final standalone webpage)

### Step 2: Run static scan (`scan_android.py`)

```bash
python "<SKILL_DIR>/scripts/scan_android.py" "<PROJECT_ROOT>" -o "<PROJECT_ROOT>/ui-map/graph.json"
```

Default behavior:
- Automatically discovers Navigation 2 (`NavHost`), Navigation 3 (`entry<Route>`, `bottomSheetEntry<Route>`, `dialogEntry<Route>`, `fullScreenOverlayEntry<Route>`, `navigator.push`), Navigation XML, and custom MultiPreview annotations (e.g., `@AppPreview`).
- **Routed screens + Dialogs & BottomSheets (default)**: When the project has explicit routes, automatically keeps all routed screens PLUS all Dialogs and BottomSheets (both routed and state-triggered), while excluding unrouted local UI sub-components and thin shell Activities.

Optional flags:
- `--include-unrouted` — include unrouted local composables/dialogs/sheets as well
- `--max-files <n>` — safety cap for huge monorepos (default `4000`)
- `--include-module <name>` — repeatable, scan only named Gradle modules
- `--exclude-dir <name>` — repeatable, skip folders (e.g. `benchmark`, `wear`)

Review the printed summary (screen count, navigation edge count, class count, `@Preview` count).

### Step 3: AI semantic review & enrichment of `graph.json`

Static scanning catches standard Android patterns, but real codebases also use custom routers, sealed-class navigation events, deep-link dispatchers, or indirect fragment factories. Before generating HTML:

1. Inspect `graph.json` (and targeted source files / CodeGraph if `.codegraph/` exists).
2. Fix any missing or misclassified **screen nodes** (e.g., promote main entry composables or remove non-screen helper composables).
3. Add missing **navigation edges** (custom Navigator/Router, `Intent` builder helpers, `BottomNavigation` tabs, `ViewPager` pages).
4. Add concise Chinese (or user-language) **`summary`** text on each screen node explaining its user-facing purpose, and clear **`label`** text on navigation edges explaining the trigger (e.g. `"点击商品卡片"`, `"未登录跳转"`, `"底部 Tab 切换"`).
5. Verify **class links** (`ViewModel`, `UseCase`, `Repository`, `Adapter`, `Layout XML`) for key screens.

See [references/schema.md](./references/schema.md) for the exact JSON structure.

### Step 4: Collect or render UI screenshots (`capture_screens.py`)

Run screenshot acquisition in priority order from lowest friction to highest fidelity:

1. **Unified capture pipeline (RECOMMENDED DEFAULT)**:
   ```bash
   python "<SKILL_DIR>/scripts/capture_screens.py" "<PROJECT_ROOT>" \
     --graph "<PROJECT_ROOT>/ui-map/graph.json" \
     --out-dir "<PROJECT_ROOT>/ui-map/screenshots" \
     --auto-scan \
     --render-compose-previews \
     --capture-xml-auto \
     --aspect-ratio 9:16
   ```
   - Renders/binds screenshots for **routed screens + all Dialogs & BottomSheets** by default (excludes unrouted local sub-components; pass `--include-unrouted` to override).
   - **Jetpack Compose**: `--render-compose-previews` detects `android-cli` and connects to the running Android Studio instance (`android-cli studio check`) to render every `@Preview` / custom MultiPreview (e.g., `@AppPreview`).
   - **Traditional XML View (`--capture-xml-auto`)**:
     - **Option A (Primary, when an ADB device or emulator is online)**: Runs [adb_capture.py](./scripts/adb_capture.py) to launch the installed app, explore bottom tabs and safe UI buttons via `uiautomator`, direct-launch exported Activities, inspect foreground Activity + visible Fragments via `dumpsys activity`, and capture 100% real-device 9:16 PNGs with zero code changes.
     - **Option C (Offline fallback / deep-screen gap-filler)**: Runs [layoutlib_render.py](./scripts/layoutlib_render.py) via an external temporary Gradle `--init-script` + Robolectric Native Graphics (`@GraphicsMode(NATIVE)`) to batch-inflate `res/layout/*.xml` with Android's real native Skia/layout engine on BOTH `:app` (`com.android.application`) and library modules without touching any file in the user's repository.
   - **Incremental manual walkthrough (optional)**: For login-gated or deep screens, run `--adb-watch 60` so the user can tap through screens on the device while the script automatically snaps and binds each new Activity/Fragment in real time.
   - `--aspect-ratio 9:16` (default) normalizes every preview image to exact **9:16 portrait (16:9 vertical phone screen ratio)** — top-cropping tall scrollable previews to the first-screen viewport and cleanly framing shorter dialogs (pass `--aspect-ratio original` to disable).
   - `--auto-scan` finds and fuzzy-matches PNGs from Roborazzi, Paparazzi, snapshot folders, or `--screenshots-dir <path>` while skipping Gradle `build/` intermediates and `ui-map/`.
   - `--render-compose-previews` automatically detects `android-cli` (`~/.android/bin/android-cli.exe` or `PATH`) and connects to the running Android Studio instance (`android-cli studio check`) to render every `@Preview` / custom MultiPreview (such as `@AppPreview`) directly to crisp PNGs. Already-rendered screenshots in `--out-dir` are reused as cache unless `--overwrite` is passed.
   - For very large repos with 50+ previews, pass `--main-screens-only` first to render all main pages cleanly before dialogs/sheets.

2. **Traditional XML View / Hybrid live capture via `adb` (if an emulator/device is connected)**:
   - Check connected devices: `adb devices`
   - Capture the currently displayed screen and auto-bind it to the matching Activity/Screen node:
     ```bash
     python "<SKILL_DIR>/scripts/capture_screens.py" "<PROJECT_ROOT>" \
       --graph "<OUT_DIR>/graph.json" \
       --out-dir "<OUT_DIR>/screenshots" \
       --adb-current
     ```
   - Or capture a specific node explicitly after navigating to it (via `adb`, `am start`, or `orca-emulator-android`):
     ```bash
     python "<SKILL_DIR>/scripts/capture_screens.py" "<PROJECT_ROOT>" \
       --graph "<OUT_DIR>/graph.json" \
       --out-dir "<OUT_DIR>/screenshots" \
       --adb-node "<node_id>"
     ```
   - If the user has no device connected and no snapshots yet, DO NOT block: screens without screenshots render clean structured wireframe cards showing their XML layout / Compose preview hints, and clearly report which screens still need screenshots.

### Step 5: Build standalone interactive HTML (`build_html.py`)

```bash
python "<SKILL_DIR>/scripts/build_html.py" "<PROJECT_ROOT>/ui-map/graph.json" \
  -o "<PROJECT_ROOT>/ui-map/android-ui-map.html" \
  --aspect-ratio 9:16
```

- **App name resolution**: Omit `--title` by default — `scan_android.py` automatically resolves the real app name from `AndroidManifest.xml` (`android:label`) + `res/values/strings.xml` / Gradle `resValue` into `project.appName`, and `build_html.py` uses `<appName> (<repoName>) — 界面与类关联图`. NEVER invent or guess a Chinese/English app name.

Options:
- `--aspect-ratio 9:16` — default; enforces exact 9:16 vertical phone preview frames (`225×400` in Graph View, `aspect-ratio: 9/16` in Gallery View)
- `--no-embed-images` — keep relative image links instead of Base64 WebP embedding (useful if there are 100+ high-res screenshots; default embeds WebP screenshots for single-file portability)
- `--max-image-width 540` — downscale embedded screenshots to keep HTML crisp and compact (default `540`)

### Step 6: Verify & deliver

1. Confirm `<OUT_DIR>/android-ui-map.html` exists and is non-empty.
2. When running inside Orca, optionally open the generated HTML in Orca's browser (`orca tab create --url "file:///..."`) or provide a clickable `file:///` link to the user.
3. Report:
   - Total screens found (Compose vs XML View vs Hybrid)
   - Screenshot coverage (`X / Y` screens matched)
   - Total navigation edges and linked classes
   - Clickable path to `android-ui-map.html` and `graph.json`
   - Any missing screenshots or dynamic routes the user can optionally supplement.
