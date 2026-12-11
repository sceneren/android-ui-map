# Android UI & Class Map (`android-ui-map`)

一个用于 **Antigravity / Orca** 的自定义插件（同时支持独立 Python CLI 运行），可为任意 **Android 项目（Jetpack Compose、传统 XML View 或混合架构）** 生成**单文件、零外部 CDN、离线可交互的界面流转与类依赖关系图网页**。

A custom Antigravity plugin (and standalone Python toolkit) that analyzes Android codebases (Jetpack Compose, XML View, or hybrid), renders or collects real **9:16** UI previews, maps screen navigation flows and class dependencies, and exports a single self-contained offline HTML map.

---

## 核心特性 / Features

- **真实界面预览（严格 9:16 竖屏比例，Compose + 传统 XML View 全覆盖，零修改项目代码）**
  - **Jetpack Compose**：自动发现 `@Preview` 及自定义多预览注解（如 `@AppPreview`），通过 `android-cli studio render-compose-preview` 连接运行中的 Android Studio 批量渲染高清 Compose 预览图
  - **传统 XML View（方案 A 优先 → 方案 C 无侵入兜底）**：
    - **方案 A（真机/模拟器在线时自动优先）**：`adb_capture.py` 通过 `adb` 自动拉起已安装应用，结合 `uiautomator` 安全探索底部 Tab 与入口按钮，并通过 `dumpsys activity` 精确识别前台 Activity 与可见 Fragment，截取 **100% 真机还原的 9:16 画面**（支持 `--adb-watch <秒>` 边点边录深层页面）
    - **方案 C（无真机或补齐深层未触达页面时自动兜底）**：`layoutlib_render.py` 通过外部临时 **Gradle `--init-script` + Robolectric 原生 Skia 图形引擎（`@GraphicsMode(NATIVE)`）** 批量渲染 `res/layout/*.xml`，同时支持 `:app`（`com.android.application`）与 `com.android.library` 模块，还原度与 Android Studio 预览一致，跑完自动清理临时文件，**完全不修改目标项目代码**
  - 同时支持 `--auto-scan` 匹配 Roborazzi / Paparazzi 快照、`--screenshots-dir` 导入本地截图目录、以及 `--adb-current` / `--adb-node` 单页补抓
  - 所有预览图默认按 **9:16（手机 16:9 竖屏）** 标准化裁剪/适配，并压缩为内嵌 WebP，单文件体积小且清晰锐利
- **聚焦真实页面与弹窗，不混入局部子组件**
  - 默认保留 **所有有路由的界面 + 全部 Dialog / BottomSheet**（同时兼容路由弹窗和状态触发弹窗），自动剔除未注册路由的局部 UI 子组件与空壳 Activity（需要全量扫描时可传 `--include-unrouted`）
- **全面覆盖导航与类依赖**
  - 导航提取：Navigation 2（`NavHost`）、Navigation 3（`entry<Route>` / `bottomSheetEntry<Route>` / `dialogEntry<Route>` / `fullScreenOverlayEntry<Route>` / `navigator.push`）、Navigation XML、`Intent`/`startActivity`、`FragmentTransaction`
  - 类依赖提取：按声明作用域精确关联 `Screen -> ViewModel -> UseCase -> Repository / Layout XML / Adapter / Service`
  - 真实应用名解析：自动从 `AndroidManifest.xml`（`android:label`）→ `res/values/strings.xml` / Gradle `resValue` 读取真实应用名称
- **高清晰度离线交互网页**
  - 零外部 CDN，单 HTML 文件可直接分享打开
  - 支持「**关联图谱**（按模块泳道 / 按跳转层级排布）」「**界面画廊**」「**类关联清单**」三视图切换
  - 默认「仅选中页展开关联类」，点击任意卡片自动高亮上下游页面跳转并在画布右侧弹出其类依赖链；支持大图灯箱、搜索筛选、暗/亮主题、Mermaid 与 JSON 导出

---

## 安装插件 / Installation

### 方式一：Antigravity CLI 直接安装（推荐）

```bash
agy plugin install https://github.com/sceneren/android-ui-map
```

### 方式二：手动克隆到全局插件目录

```bash
git clone https://github.com/sceneren/android-ui-map.git ~/.gemini/config/plugins/android-ui-map
```

安装后即可使用内置专职助手：

```bash
agy --agent android-ui-mapper
```

或在任意 Antigravity / Orca 对话中直接说：

> 扫描 `D:/path/to/your-android-project` 生成带界面预览的 Android 界面与类关联图网页

---

## 独立 CLI 用法 / Standalone CLI Usage

环境要求：Python 3.9+（推荐安装 `Pillow` 以支持 9:16 裁剪与 WebP 压缩）；如需自动渲染 Compose `@Preview`，需安装 `android-cli` 并在 Android Studio 中打开目标项目。

```bash
# 1. 静态扫描（默认仅保留有路由界面 + 全部 Dialog/BottomSheet，自动解析真实应用名）
python skills/android-ui-map/scripts/scan_android.py "<PROJECT_ROOT>" \
  -o "<PROJECT_ROOT>/ui-map/graph.json"

# 2. 渲染/采集 9:16 真实界面预览（Compose 走 Android Studio；传统 View 优先真机 ADB，无设备自动降级零侵入 Layoutlib）
python skills/android-ui-map/scripts/capture_screens.py "<PROJECT_ROOT>" \
  --graph "<PROJECT_ROOT>/ui-map/graph.json" \
  --out-dir "<PROJECT_ROOT>/ui-map/screenshots" \
  --auto-scan \
  --render-compose-previews \
  --capture-xml-auto \
  --aspect-ratio 9:16

# 3. 生成单文件离线交互 HTML（默认输出到 <PROJECT_ROOT>/ui-map/android-ui-map.html）
python skills/android-ui-map/scripts/build_html.py "<PROJECT_ROOT>/ui-map/graph.json" \
  -o "<PROJECT_ROOT>/ui-map/android-ui-map.html" \
  --aspect-ratio 9:16
```

---

## 插件目录结构 / Structure

```text
android-ui-map/
├── plugin.json                                 # Antigravity 插件清单
├── assets/logo.svg                             # 插件图标
├── rules/AGENTS.md                             # 自动激活与输出规范
├── agents/android-ui-mapper.md                 # 内置专职 Agent 定义
└── skills/android-ui-map/
    ├── SKILL.md                                # 完整 6 步工作流说明
    ├── references/
    │   ├── schema.md                           # graph.json 数据结构说明
    │   └── orca-bot-setup.md                   # Orca 独立 Bot 助手配置模板
    └── scripts/
        ├── scan_android.py                     # 静态代码与路由/类依赖扫描器
        ├── capture_screens.py                  # 预览采集统一调度入口
        ├── adb_capture.py                      # 方案 A：ADB 真机/模拟器自动抓图与边点边录
        ├── layoutlib_render.py                 # 方案 C：零侵入 Gradle Init Script + Robolectric 原生 Skia XML 渲染器
        └── build_html.py                       # 零 CDN 单文件交互式 HTML 生成器
```

## License

MIT
