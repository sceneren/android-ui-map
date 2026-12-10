# `graph.json` Schema Reference

`scan_android.py` outputs this JSON structure, `capture_screens.py` enriches screenshot fields, the AI assistant may enrich `summary` / edges / groups, and `build_html.py` renders it into `android-ui-map.html`.

```json
{
  "schemaVersion": "1.0",
  "generatedAt": "2026-12-10T17:30:00Z",
  "project": {
    "name": "MyAndroidApp",
    "appName": "我的应用",
    "root": "D:/projects/MyAndroidApp",
    "modules": [
      {
        "name": "app",
        "path": "app",
        "usesCompose": true,
        "usesViewBinding": true,
        "namespace": "com.example.app"
      }
    ],
    "stats": {
      "screens": 12,
      "classes": 28,
      "navEdges": 19,
      "depEdges": 41,
      "screensWithScreenshots": 8
    }
  },
  "nodes": [
    {
      "id": "screen:app:MainActivity",
      "kind": "screen",
      "screenType": "activity",
      "uiStack": "hybrid",
      "name": "MainActivity",
      "displayName": "首页容器 (MainActivity)",
      "module": "app",
      "package": "com.example.app.ui.main",
      "file": "app/src/main/java/com/example/app/ui/main/MainActivity.kt",
      "line": 24,
      "isLauncher": true,
      "hasRoute": true,
      "route": "main",
      "deepLinks": ["myapp://home"],
      "layouts": ["activity_main"],
      "previews": [
        {
          "name": "MainScreenPreview",
          "file": "app/src/main/java/com/example/app/ui/main/MainScreen.kt",
          "line": 120
        }
      ],
      "screenshot": "screenshots/MainActivity.png",
      "screenshotSource": "adb",
      "summary": "应用主入口，承载底部导航栏及首页推荐流。",
      "tags": ["entry", "tab-host"]
    },
    {
      "id": "class:app:HomeViewModel",
      "kind": "class",
      "role": "viewmodel",
      "name": "HomeViewModel",
      "displayName": "HomeViewModel",
      "module": "app",
      "package": "com.example.app.ui.home",
      "file": "app/src/main/java/com/example/app/ui/home/HomeViewModel.kt",
      "line": 15,
      "summary": "管理首页列表状态、分页加载与筛选条件。"
    }
  ],
  "edges": [
    {
      "id": "nav:1",
      "from": "screen:app:HomeScreen",
      "to": "screen:app:DetailActivity",
      "kind": "navigation",
      "mechanism": "intent",
      "label": "点击卡片查看详情",
      "file": "app/src/main/java/com/example/app/ui/home/HomeScreen.kt",
      "line": 88
    },
    {
      "id": "dep:1",
      "from": "screen:app:HomeScreen",
      "to": "class:app:HomeViewModel",
      "kind": "dependency",
      "relation": "uses_viewmodel",
      "label": "hiltViewModel()",
      "file": "app/src/main/java/com/example/app/ui/home/HomeScreen.kt",
      "line": 31
    }
  ]
}
```

## Allowed Values

- `node.kind`: `"screen"` | `"class"`
- `node.screenType` (for `kind == "screen"`): `"activity"` | `"fragment"` | `"composable"` | `"dialog"` | `"bottom_sheet"`
- `node.uiStack`: `"compose"` | `"xml"` | `"hybrid"`
- `node.role` (for `kind == "class"`): `"viewmodel"` | `"usecase"` | `"repository"` | `"layout"` | `"adapter"` | `"component"` | `"service"` | `"model"` | `"other"`
- `edge.kind`: `"navigation"` | `"dependency"`
- `edge.mechanism` (for navigation): `"intent"` | `"nav_compose"` | `"nav_xml"` | `"fragment_tx"` | `"dialog"` | `"compose_call"` | `"deep_link"` | `"custom"`
- `edge.relation` (for dependency): `"uses_viewmodel"` | `"uses_layout"` | `"uses_adapter"` | `"calls_usecase"` | `"uses_repository"` | `"hosts_screen"` | `"injects"` | `"references"`
