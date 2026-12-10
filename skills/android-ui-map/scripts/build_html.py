#!/usr/bin/env python3
"""
Standalone offline interactive HTML generator for android-ui-map (v2 — High-Clarity Edition).
Produces a single zero-CDN .html file with:
  - Crisp portrait phone-frame UI preview cards (232x392) + full-res lightbox
  - Module Swimlane layout (default) + Wrapped Hierarchical Flow layout
  - Progressive-disclosure Class Dependencies: "Selected Screen Only" (default), "Hidden", or "All"
  - Clean Main-Pages-First toggle (optional Dialogs/BottomSheets toggle)
  - Quiet edges at rest that glow with labels on hover/select
  - Screen Gallery view + Class Coupling Table view + Right Inspector + Mermaid/JSON export
"""

from __future__ import annotations

import argparse
import base64
import html
import io
import json
import mimetypes
import sys
from pathlib import Path
from typing import Any, Dict, Optional


def encode_image_data_uri(img_path: Path, max_width: int = 540, aspect_ratio: str = "9:16") -> Optional[str]:
    if not img_path.exists() or not img_path.is_file():
        return None
    mime, _ = mimetypes.guess_type(str(img_path))
    mime = mime or "image/png"
    raw = img_path.read_bytes()

    if max_width > 0 or (aspect_ratio and aspect_ratio.lower() != "original"):
        try:
            from PIL import Image  # type: ignore

            with Image.open(io.BytesIO(raw)) as im:
                # Enforce exact 9:16 (vertical 16:9 mobile screen) aspect ratio if requested
                if aspect_ratio and ":" in aspect_ratio:
                    parts = aspect_ratio.split(":")
                    if len(parts) == 2:
                        rw, rh = float(parts[0]), float(parts[1])
                        if rw > 0 and rh > 0:
                            target = rw / rh
                            w, h = im.size
                            if w > 0 and h > 0 and abs((w / float(h)) - target) / target > 0.02:
                                target_h = int(round(w / target))
                                if h > target_h:
                                    im = im.crop((0, 0, w, target_h))
                                else:
                                    rgba = im.convert("RGBA")
                                    bg_px = rgba.getpixel((0, 0))
                                    if bg_px[3] < 200:
                                        bg_px = (15, 23, 42, 255)
                                    canvas = Image.new("RGBA", (w, target_h), bg_px)
                                    canvas.paste(rgba, (0, (target_h - h) // 2), rgba)
                                    im = canvas
                if max_width > 0 and im.width > max_width:
                    ratio = max_width / float(im.width)
                    new_h = max(1, int(im.height * ratio))
                    im = im.resize((max_width, new_h), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                try:
                    im.save(buf, format="WEBP", quality=86, method=4)
                    mime = "image/webp"
                except Exception:
                    if im.mode in ("RGBA", "LA"):
                        im.save(buf, format="PNG", optimize=True)
                        mime = "image/png"
                    else:
                        im.convert("RGB").save(buf, format="JPEG", quality=88, optimize=True)
                        mime = "image/jpeg"
                raw = buf.getvalue()
        except Exception:
            pass

    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{b64}"


def prepare_graph_payload(
    graph: Dict[str, Any],
    graph_dir: Path,
    embed_images: bool = True,
    max_image_width: int = 540,
    aspect_ratio: str = "9:16",
) -> Dict[str, Any]:
    payload = json.loads(json.dumps(graph))
    with_shots = 0
    for node in payload.get("nodes", []):
        shot = node.get("screenshot")
        if not shot:
            continue
        if isinstance(shot, str) and shot.startswith("data:image/"):
            node["screenshotDataUri"] = shot
            with_shots += 1
            continue
        img_path = Path(shot)
        if not img_path.is_absolute():
            img_path = (graph_dir / img_path).resolve()
        if embed_images:
            uri = encode_image_data_uri(img_path, max_width=max_image_width, aspect_ratio=aspect_ratio)
            if uri:
                node["screenshotDataUri"] = uri
                with_shots += 1
        elif img_path.exists():
            node["screenshotDataUri"] = shot
            with_shots += 1
    payload.setdefault("project", {}).setdefault("stats", {})["screensWithScreenshots"] = with_shots
    return payload


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="dark">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>__PAGE_TITLE__</title>
<style>
:root {
  --bg: #0c1222;
  --bg-elev: #131c33;
  --bg-card: #182340;
  --bg-subtle: #1f2d52;
  --zone-bg: rgba(30, 45, 82, 0.34);
  --zone-border: rgba(96, 133, 214, 0.32);
  --border: #2c3d6b;
  --border-strong: #4966ad;
  --text: #eef3fc;
  --text-muted: #9eb0d4;
  --text-dim: #7388b5;
  --accent: #4f8cff;
  --accent-soft: rgba(79, 140, 255, 0.18);
  --nav-color: #38bdf8;
  --nav-active: #60a5fa;
  --dep-color: #94a3b8;
  --compose: #14b8a6;
  --xml: #f59e0b;
  --hybrid: #818cf8;
  --vm: #3b82f6;
  --usecase: #a855f7;
  --repo: #10b981;
  --layout: #f59e0b;
  --adapter: #ec4899;
  --service: #64748b;
  --shadow: 0 14px 34px rgba(0, 0, 0, 0.44);
  --grid-dot: rgba(148, 163, 184, 0.14);
}
[data-theme="light"] {
  --bg: #eef2f8;
  --bg-elev: #ffffff;
  --bg-card: #ffffff;
  --bg-subtle: #f1f5fb;
  --zone-bg: rgba(255, 255, 255, 0.72);
  --zone-border: rgba(100, 128, 184, 0.34);
  --border: #d5dfef;
  --border-strong: #8ba6d6;
  --text: #111b31;
  --text-muted: #4b5e82;
  --text-dim: #7386ab;
  --accent: #2563eb;
  --accent-soft: rgba(37, 99, 235, 0.12);
  --nav-color: #0284c7;
  --nav-active: #2563eb;
  --dep-color: #64748b;
  --shadow: 0 10px 26px rgba(15, 23, 42, 0.10);
  --grid-dot: rgba(100, 116, 139, 0.22);
}
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0; height: 100%; width: 100%;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  background: var(--bg); color: var(--text); overflow: hidden;
  -webkit-font-smoothing: antialiased;
}
#app { display: flex; flex-direction: column; height: 100vh; width: 100vw; }

/* Header */
.topbar {
  height: 54px; flex: 0 0 54px;
  background: var(--bg-elev); border-bottom: 1px solid var(--border);
  display: flex; align-items: center; justify-content: space-between;
  padding: 0 16px; gap: 12px; z-index: 20;
}
.brand { display: flex; align-items: center; gap: 10px; min-width: 0; }
.brand-dot {
  width: 30px; height: 30px; border-radius: 9px;
  background: linear-gradient(135deg, #14b8a6, #4f8cff);
  display: grid; place-items: center; font-weight: 800; color: #fff; font-size: 13px; flex-shrink: 0;
}
.brand-title { font-weight: 700; font-size: 14.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.brand-sub { font-size: 11px; color: var(--text-muted); white-space: nowrap; }

.segmented {
  display: inline-flex; background: var(--bg-subtle); border: 1px solid var(--border);
  border-radius: 9px; padding: 3px; gap: 2px;
}
.segmented button {
  border: none; background: transparent; color: var(--text-muted);
  padding: 5px 13px; border-radius: 6px; font-size: 12.5px; font-weight: 600; cursor: pointer;
}
.segmented button.active { background: var(--accent); color: #fff; }

.actions { display: flex; align-items: center; gap: 6px; }
.btn {
  border: 1px solid var(--border); background: var(--bg-subtle); color: var(--text);
  padding: 5px 10px; border-radius: 7px; font-size: 12px; font-weight: 500; cursor: pointer;
  display: inline-flex; align-items: center; gap: 5px; white-space: nowrap;
}
.btn:hover { border-color: var(--border-strong); }
.btn.active { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); }

/* Toolbar */
.toolbar {
  height: 46px; flex: 0 0 46px;
  background: var(--bg-elev); border-bottom: 1px solid var(--border);
  display: flex; align-items: center; padding: 0 16px; gap: 9px; overflow-x: auto; z-index: 15;
}
.search-box {
  background: var(--bg-subtle); border: 1px solid var(--border); color: var(--text);
  border-radius: 7px; padding: 6px 10px; font-size: 12.5px; width: 220px; outline: none;
}
.search-box:focus { border-color: var(--accent); }
.select-box {
  background: var(--bg-subtle); border: 1px solid var(--border); color: var(--text);
  border-radius: 7px; padding: 5px 9px; font-size: 12px; outline: none; cursor: pointer;
}
.sep { width: 1px; height: 22px; background: var(--border); flex-shrink: 0; }
.toggle-pill {
  display: inline-flex; align-items: center; gap: 5px; font-size: 12px;
  color: var(--text-muted); cursor: pointer; user-select: none; white-space: nowrap;
  padding: 4px 9px; border-radius: 999px; border: 1px solid var(--border);
  background: var(--bg-subtle);
}
.toggle-pill input { accent-color: var(--accent); cursor: pointer; margin: 0; }
.toggle-pill:hover { border-color: var(--border-strong); color: var(--text); }
.stats-chip {
  margin-left: auto; font-size: 11.5px; color: var(--text-muted);
  background: var(--bg-subtle); border: 1px solid var(--border);
  padding: 4px 11px; border-radius: 999px; white-space: nowrap; font-weight: 500;
}

/* Main */
.main { flex: 1; display: flex; position: relative; overflow: hidden; }
.view-pane { flex: 1; position: relative; overflow: hidden; display: none; }
.view-pane.active { display: block; }

/* Graph Canvas */
#graph-viewport {
  width: 100%; height: 100%; position: relative; overflow: hidden; cursor: grab;
  background-image: radial-gradient(var(--grid-dot) 1.2px, transparent 1.2px);
  background-size: 26px 26px;
}
#graph-viewport.dragging-canvas { cursor: grabbing; }
#graph-world { position: absolute; top: 0; left: 0; transform-origin: 0 0; will-change: transform; }
#zones-layer { position: absolute; top: 0; left: 0; z-index: 0; pointer-events: none; }
#edges-svg { position: absolute; top: 0; left: 0; overflow: visible; pointer-events: none; z-index: 1; }
#nodes-layer { position: absolute; top: 0; left: 0; z-index: 2; }

/* Module Swimlane Box */
.module-zone {
  position: absolute; border-radius: 18px;
  background: var(--zone-bg); border: 1.5px dashed var(--zone-border);
}
.module-zone-label {
  position: absolute; top: 12px; left: 16px;
  font-size: 13px; font-weight: 700; color: var(--text);
  background: var(--bg-elev); border: 1px solid var(--border);
  padding: 4px 12px; border-radius: 999px;
  display: inline-flex; align-items: center; gap: 8px;
}
.module-zone-count { font-size: 11px; color: var(--text-muted); font-weight: 500; }

/* Screen Card Node — Exact 9:16 Portrait Phone Proportions (225x400 preview) */
.node-screen {
  position: absolute; width: 225px;
  background: var(--bg-card); border: 1.5px solid var(--border);
  border-radius: 16px; box-shadow: var(--shadow);
  user-select: none; cursor: pointer;
  transition: border-color 0.15s, opacity 0.18s, box-shadow 0.15s, transform 0.12s;
  overflow: hidden;
}
.node-screen:hover { border-color: var(--accent); z-index: 5; }
.node-screen.selected {
  border-color: var(--accent);
  box-shadow: 0 0 0 3.5px var(--accent-soft), 0 18px 40px rgba(0, 0, 0, 0.5);
  z-index: 6;
}
.node-screen.dimmed { opacity: 0.22; }

.node-screen-head {
  padding: 9px 11px 8px; display: flex; align-items: center; justify-content: space-between; gap: 6px;
  border-bottom: 1px solid var(--border); background: var(--bg-subtle);
}
.node-screen-title {
  font-size: 13px; font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.stack-badge {
  font-size: 9.5px; font-weight: 700; padding: 2px 6px; border-radius: 999px; color: #fff; flex-shrink: 0;
  text-transform: uppercase; letter-spacing: 0.3px;
}
.stack-compose { background: var(--compose); }
.stack-xml { background: var(--xml); color: #1a1200; }
.stack-hybrid { background: var(--hybrid); }

.node-screen-preview {
  width: 225px; height: 400px; aspect-ratio: 9 / 16; background: #0a0f1f; position: relative;
  display: flex; align-items: center; justify-content: center; overflow: hidden;
}
[data-theme="light"] .node-screen-preview { background: #e6edf8; }
.node-screen-preview img {
  width: 100%; height: 100%; object-fit: cover; object-position: top center; display: block;
}
.zoom-btn {
  position: absolute; right: 8px; bottom: 8px;
  background: rgba(11, 16, 32, 0.78); color: #fff; border: 1px solid rgba(255,255,255,0.22);
  border-radius: 7px; padding: 3px 7px; font-size: 10.5px; cursor: pointer;
  opacity: 0; transition: opacity 0.15s;
}
.node-screen:hover .zoom-btn { opacity: 1; }

/* Blueprint Placeholder (informative when screenshot not yet captured) */
.blueprint {
  width: 189px; height: 336px; aspect-ratio: 9 / 16; border-radius: 16px;
  border: 1.5px solid var(--border-strong); background: var(--bg-elev);
  padding: 14px 12px; display: flex; flex-direction: column; gap: 10px;
  box-shadow: inset 0 0 0 1px rgba(255,255,255,0.03);
}
.bp-notch { width: 42px; height: 4px; border-radius: 99px; background: var(--border); margin: 0 auto 2px; }
.bp-title { font-size: 12px; font-weight: 700; color: var(--text); text-align: center; word-break: break-word; line-height: 1.3; }
.bp-route {
  font-family: ui-monospace, Consolas, monospace; font-size: 10px; color: var(--nav-color);
  background: var(--bg-subtle); border: 1px solid var(--border); border-radius: 6px;
  padding: 4px 6px; text-align: center; word-break: break-all;
}
.bp-section {
  font-size: 10px; color: var(--text-muted); line-height: 1.45;
  background: var(--bg-subtle); border-radius: 7px; padding: 7px 8px; flex: 1; overflow: hidden;
}
.bp-footer {
  font-size: 9.5px; color: var(--text-dim); text-align: center;
  border-top: 1px dashed var(--border); padding-top: 6px;
}

.launcher-ribbon {
  position: absolute; top: 8px; left: 8px; font-size: 9.5px; font-weight: 800;
  background: #22c55e; color: #052e16; padding: 2px 7px; border-radius: 999px; z-index: 2;
}
.type-ribbon {
  position: absolute; top: 8px; right: 8px; font-size: 9.5px; font-weight: 600;
  background: rgba(11, 16, 32, 0.80); color: #e2e8f0; padding: 2px 7px; border-radius: 999px;
  border: 1px solid rgba(148, 163, 184, 0.35); z-index: 2;
}
.type-ribbon.is-dialog { background: rgba(147, 51, 234, 0.88); color: #faf5ff; border-color: rgba(216, 180, 254, 0.5); }
.type-ribbon.is-sheet { background: rgba(79, 70, 229, 0.88); color: #eef2ff; border-color: rgba(165, 180, 252, 0.5); }

.node-screen-foot {
  padding: 8px 11px 10px; display: flex; flex-direction: column; gap: 6px;
  border-top: 1px solid var(--border);
}
.node-screen-meta {
  font-size: 11px; color: var(--text-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.node-pills { display: flex; flex-wrap: wrap; gap: 4px; }
.pill {
  font-size: 10.5px; padding: 1.5px 6.5px; border-radius: 5px;
  background: var(--bg-subtle); color: var(--text-muted); border: 1px solid var(--border);
}
.pill.vm { border-color: rgba(59,130,246,0.55); color: #60a5fa; }
.pill.xml { border-color: rgba(245,158,11,0.55); color: #fbbf24; }
.pill.repo { border-color: rgba(16,185,129,0.55); color: #34d399; }
.pill.adapter { border-color: rgba(236,72,153,0.55); color: #f472b6; }
[data-theme="light"] .pill.vm { color: #1d4ed8; }
[data-theme="light"] .pill.xml { color: #b45309; }
[data-theme="light"] .pill.repo { color: #047857; }
[data-theme="light"] .pill.adapter { color: #be185d; }

/* Class Pill Node */
.node-class {
  position: absolute; width: 204px; min-height: 48px;
  background: var(--bg-card); border: 1.5px solid var(--border);
  border-left: 4px solid var(--vm); border-radius: 10px;
  padding: 7px 10px; box-shadow: 0 8px 20px rgba(0, 0, 0, 0.28);
  user-select: none; cursor: pointer; transition: opacity 0.18s, border-color 0.15s;
}
.node-class:hover { border-color: var(--accent); z-index: 6; }
.node-class.selected { box-shadow: 0 0 0 3px var(--accent-soft); border-color: var(--accent); z-index: 7; }
.node-class.dimmed { opacity: 0.18; }
.node-class.role-viewmodel { border-left-color: var(--vm); }
.node-class.role-usecase { border-left-color: var(--usecase); }
.node-class.role-repository { border-left-color: var(--repo); }
.node-class.role-layout { border-left-color: var(--layout); }
.node-class.role-adapter { border-left-color: var(--adapter); }
.node-class.role-service { border-left-color: var(--service); }
.node-class-role { font-size: 9.5px; text-transform: uppercase; letter-spacing: 0.4px; color: var(--text-dim); font-weight: 700; }
.node-class-name { font-size: 12px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-top: 2px; }

/* Floating Graph Controls */
.graph-controls {
  position: absolute; left: 16px; bottom: 16px; z-index: 12;
  display: flex; align-items: center; gap: 6px; background: var(--bg-elev); border: 1px solid var(--border);
  padding: 6px; border-radius: 11px; box-shadow: var(--shadow);
}
.zoom-readout { font-size: 11.5px; color: var(--text-muted); min-width: 42px; text-align: center; font-variant-numeric: tabular-nums; }
.legend-box {
  position: absolute; left: 16px; top: 12px; z-index: 12;
  background: var(--bg-elev); border: 1px solid var(--border);
  padding: 7px 12px; border-radius: 10px; font-size: 11.5px; color: var(--text-muted);
  display: flex; align-items: center; gap: 12px; flex-wrap: wrap; box-shadow: var(--shadow);
}
.leg-item { display: inline-flex; align-items: center; gap: 5px; }
.leg-swatch { width: 10px; height: 10px; border-radius: 3px; display: inline-block; }
.leg-line { width: 18px; height: 2px; display: inline-block; }
.leg-line.nav { background: var(--nav-color); }
.leg-line.dep { border-top: 2px dashed var(--dep-color); }

/* Right Inspector */
.inspector {
  width: 380px; flex: 0 0 380px;
  background: var(--bg-elev); border-left: 1px solid var(--border);
  display: flex; flex-direction: column; overflow: hidden; z-index: 14;
  transition: width 0.18s;
}
.inspector.collapsed { width: 0; flex-basis: 0; border-left: none; }
.insp-header {
  padding: 13px 15px; border-bottom: 1px solid var(--border);
  display: flex; align-items: flex-start; justify-content: space-between; gap: 8px;
}
.insp-body { flex: 1; overflow-y: auto; padding: 15px; display: flex; flex-direction: column; gap: 15px; }
.insp-shot-wrap {
  background: #070b16; border-radius: 12px; border: 1px solid var(--border);
  padding: 8px; display: flex; flex-direction: column; align-items: center; gap: 6px;
}
[data-theme="light"] .insp-shot-wrap { background: #e8eef8; }
.insp-shot {
  max-width: 100%; max-height: 360px; border-radius: 8px; object-fit: contain; cursor: zoom-in;
}
.insp-sec-title {
  font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px;
  color: var(--text-dim); margin-bottom: 6px;
}
.insp-summary {
  font-size: 12.5px; line-height: 1.6; color: var(--text);
  background: var(--bg-subtle); padding: 10px 12px; border-radius: 9px; border: 1px solid var(--border);
}
.kv-grid { display: grid; grid-template-columns: 78px 1fr; gap: 6px 8px; font-size: 12px; }
.kv-k { color: var(--text-dim); }
.kv-v { color: var(--text); word-break: break-all; }
.rel-list { display: flex; flex-direction: column; gap: 6px; }
.rel-item {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  padding: 8px 10px; border-radius: 9px; background: var(--bg-subtle);
  border: 1px solid var(--border); cursor: pointer; font-size: 12px;
}
.rel-item:hover { border-color: var(--accent); }
.rel-sub { font-size: 10.5px; color: var(--text-muted); margin-top: 2px; }
.code-path {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px; color: var(--accent); text-decoration: none; word-break: break-all;
}
.code-path:hover { text-decoration: underline; }

/* Gallery & Table Views */
#gallery-view, #table-view { overflow-y: auto; padding: 20px 24px; height: 100%; }
.mod-section { margin-bottom: 28px; }
.mod-heading {
  font-size: 15px; font-weight: 700; margin: 0 0 14px; display: flex; align-items: center; gap: 8px;
}
.gallery-grid {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(236px, 1fr)); gap: 16px;
}
.g-card {
  background: var(--bg-card); border: 1px solid var(--border); border-radius: 14px;
  overflow: hidden; cursor: pointer; display: flex; flex-direction: column;
  transition: transform 0.12s, border-color 0.15s; box-shadow: var(--shadow);
}
.g-card:hover { transform: translateY(-2px); border-color: var(--accent); }
.g-shot { width: 100%; aspect-ratio: 9 / 16; background: #0a0f1f; display: flex; align-items: center; justify-content: center; overflow: hidden; }
[data-theme="light"] .g-shot { background: #e6edf8; }
.g-shot img { width: 100%; height: 100%; object-fit: cover; object-position: top center; }
.g-info { padding: 11px 12px; display: flex; flex-direction: column; gap: 6px; border-top: 1px solid var(--border); }

table.matrix {
  width: 100%; border-collapse: collapse; font-size: 12.5px; background: var(--bg-card);
  border-radius: 12px; overflow: hidden; border: 1px solid var(--border);
}
table.matrix th, table.matrix td {
  text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border); vertical-align: top;
}
table.matrix th { background: var(--bg-subtle); color: var(--text-muted); font-weight: 700; position: sticky; top: 0; }
table.matrix tr:hover td { background: var(--accent-soft); }

/* Lightbox */
#lightbox {
  position: fixed; inset: 0; background: rgba(4, 8, 18, 0.90);
  display: none; align-items: center; justify-content: center; flex-direction: column;
  gap: 12px; z-index: 100; padding: 24px;
}
#lightbox.open { display: flex; }
#lightbox img { max-width: 92vw; max-height: 84vh; border-radius: 14px; box-shadow: 0 24px 60px rgba(0,0,0,0.65); }
#lightbox-caption { color: #e2e8f0; font-size: 13.5px; font-weight: 600; }

#toast {
  position: fixed; bottom: 20px; right: 20px; background: var(--accent); color: #fff;
  padding: 9px 15px; border-radius: 8px; font-size: 12.5px; font-weight: 600;
  opacity: 0; pointer-events: none; transition: opacity 0.2s; z-index: 120;
}
#toast.show { opacity: 1; }
</style>
</head>
<body>
<div id="app">
  <header class="topbar">
    <div class="brand">
      <div class="brand-dot">UI</div>
      <div>
        <div class="brand-title" id="proj-title">Android UI &amp; Class Map</div>
        <div class="brand-sub" id="proj-sub"></div>
      </div>
    </div>

    <div class="segmented" role="tablist">
      <button class="active" data-view="graph">关联图谱</button>
      <button data-view="gallery">界面画廊</button>
      <button data-view="table">类关联清单</button>
    </div>

    <div class="actions">
      <button class="btn" id="btn-export-mermaid" title="复制 Mermaid 页面流转图代码">Mermaid</button>
      <button class="btn" id="btn-export-json" title="下载当前 graph.json">JSON</button>
      <button class="btn" id="btn-theme" title="切换暗色/亮色主题">主题</button>
      <button class="btn active" id="btn-toggle-inspector" title="显示/隐藏右侧详情栏">详情栏</button>
    </div>
  </header>

  <div class="toolbar">
    <input class="search-box" id="search-input" type="search" placeholder="搜索界面 / 类名 / 路由 / XML..." />
    <select class="select-box" id="module-filter"><option value="all">全部模块</option></select>
    <select class="select-box" id="stack-filter">
      <option value="all">全部技术栈</option>
      <option value="compose">Jetpack Compose</option>
      <option value="xml">传统 XML View</option>
      <option value="hybrid">Hybrid 混合</option>
    </select>
    <select class="select-box" id="layout-mode">
      <option value="module">按模块泳道排布 (推荐)</option>
      <option value="flow">按跳转层级排布</option>
    </select>
    <select class="select-box" id="class-mode">
      <option value="selected">类节点：仅选中页展开</option>
      <option value="none">类节点：隐藏 (纯界面流转)</option>
      <option value="all">类节点：全部展开</option>
    </select>
    <div class="sep"></div>
    <label class="toggle-pill"><input type="checkbox" id="chk-dialogs" checked /> 含弹窗/Sheet</label>
    <label class="toggle-pill"><input type="checkbox" id="chk-nav" checked /> 跳转线</label>
    <label class="toggle-pill"><input type="checkbox" id="chk-labels" /> 常显边标签</label>
    <div class="stats-chip" id="stats-chip"></div>
  </div>

  <div class="main">
    <div class="view-pane active" id="graph-view">
      <div id="graph-viewport">
        <div class="legend-box">
          <span class="leg-item"><span class="leg-swatch" style="background:var(--compose)"></span>Compose</span>
          <span class="leg-item"><span class="leg-swatch" style="background:var(--xml)"></span>XML</span>
          <span class="leg-item"><span class="leg-swatch" style="background:var(--vm)"></span>ViewModel</span>
          <span class="leg-item"><span class="leg-swatch" style="background:var(--repo)"></span>Repo/Data</span>
          <span class="leg-item"><span class="leg-line nav"></span>页面跳转 (悬停/点击高亮)</span>
          <span class="leg-item"><span class="leg-line dep"></span>类依赖</span>
        </div>
        <div id="graph-world">
          <div id="zones-layer"></div>
          <svg id="edges-svg"></svg>
          <div id="nodes-layer"></div>
        </div>
        <div class="graph-controls">
          <button class="btn" id="btn-zoom-in">＋</button>
          <span class="zoom-readout" id="zoom-readout">80%</span>
          <button class="btn" id="btn-zoom-out">－</button>
          <button class="btn" id="btn-zoom-100">100%</button>
          <button class="btn" id="btn-fit">适应全图</button>
          <button class="btn" id="btn-reset-layout">重置布局</button>
          <button class="btn" id="btn-clear-focus">取消高亮</button>
        </div>
      </div>
    </div>

    <div class="view-pane" id="gallery-view"></div>
    <div class="view-pane" id="table-view"></div>

    <aside class="inspector" id="inspector">
      <div class="insp-header">
        <div>
          <div style="font-weight:700;font-size:14.5px" id="insp-title">点击任意界面卡片</div>
          <div style="font-size:11.5px;color:var(--text-muted);margin-top:2px" id="insp-subtitle">自动高亮跳转流向并在画布展开其关联类</div>
        </div>
        <button class="btn" id="btn-close-insp" style="padding:3px 7px">✕</button>
      </div>
      <div class="insp-body" id="insp-body"></div>
    </aside>
  </div>
</div>

<div id="lightbox" onclick="closeLightbox()">
  <img id="lightbox-img" src="" alt="Preview" />
  <div id="lightbox-caption"></div>
</div>
<div id="toast"></div>

<script>
const GRAPH_DATA = __GRAPH_JSON__;

const state = {
  view: "graph",
  search: "",
  module: "all",
  stack: "all",
  layoutMode: "module",
  classMode: "selected", // "selected" | "none" | "all"
  showDialogs: true,
  showNav: true,
  showLabels: false,
  selectedId: null,
  hoveredId: null,
  positions: {},
  zones: [],
  scale: 0.80,
  tx: 40,
  ty: 64,
  inspectorOpen: true,
};

const SCREEN_W = 225;
const SCREEN_H = 504;
const CLASS_W = 204;
const CLASS_H = 52;

const nodeMap = new Map();
GRAPH_DATA.nodes.forEach(n => nodeMap.set(n.id, n));

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" }[c]));
}

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 2000);
}

function fileUrl(relPath) {
  const root = (GRAPH_DATA.project.root || "").replace(/\\/g, "/").replace(/\/$/, "");
  const cleanRel = String(relPath || "").replace(/\\/g, "/").replace(/^\//, "");
  if (!cleanRel) return "#";
  if (/^[A-Za-z]:\//.test(cleanRel)) return "file:///" + encodeURI(cleanRel);
  if (/^[A-Za-z]:\//.test(root)) return "file:///" + encodeURI(root + "/" + cleanRel);
  return "file://" + encodeURI(root + "/" + cleanRel);
}

function isDialogOrSheet(n) {
  return n.kind === "screen" && (n.screenType === "dialog" || n.screenType === "bottom_sheet");
}

function getLinkedClassesFor(seedIds) {
  const out = new Set();
  let frontier = new Set(seedIds);
  for (let hop = 0; hop < 3; hop++) {
    const next = new Set();
    for (const e of GRAPH_DATA.edges) {
      if (e.kind !== "dependency") continue;
      if (frontier.has(e.from) && nodeMap.get(e.to)?.kind === "class" && !out.has(e.to)) {
        out.add(e.to);
        next.add(e.to);
      }
    }
    frontier = next;
    if (frontier.size === 0) break;
  }
  return out;
}

function getFilteredData() {
  const q = state.search.trim().toLowerCase();
  const visibleScreens = new Set();
  const allScreens = GRAPH_DATA.nodes.filter(n => n.kind === "screen");

  for (const s of allScreens) {
    if (!state.showDialogs && isDialogOrSheet(s) && s.id !== state.selectedId) {
      // Allow searching directly for a dialog even when toggle is off
      if (!q) continue;
    }
    if (state.module !== "all" && s.module !== state.module) continue;
    if (state.stack !== "all" && s.uiStack !== state.stack) continue;
    if (q) {
      const hay = [
        s.name, s.displayName, s.route, s.package, s.module, s.summary,
        ...(s.layouts || []), ...(s.previews || []).map(p => p.name)
      ].join(" ").toLowerCase();
      const linkedMatch = GRAPH_DATA.edges.some(e => {
        if (e.from !== s.id && e.to !== s.id) return false;
        const other = nodeMap.get(e.from === s.id ? e.to : e.from);
        return other && (other.name + " " + (other.summary || "")).toLowerCase().includes(q);
      });
      if (!hay.includes(q) && !linkedMatch) continue;
    }
    visibleScreens.add(s.id);
  }

  const visibleIds = new Set(visibleScreens);
  if (state.classMode === "all") {
    getLinkedClassesFor(visibleScreens).forEach(id => visibleIds.add(id));
  } else if (state.classMode === "selected" && state.selectedId && visibleScreens.has(state.selectedId)) {
    getLinkedClassesFor([state.selectedId]).forEach(id => visibleIds.add(id));
  } else if (state.classMode === "selected" && state.selectedId && nodeMap.get(state.selectedId)?.kind === "class") {
    visibleIds.add(state.selectedId);
    getLinkedClassesFor([state.selectedId]).forEach(id => visibleIds.add(id));
  }

  const nodes = GRAPH_DATA.nodes.filter(n => visibleIds.has(n.id));
  const edges = GRAPH_DATA.edges.filter(e => {
    if (!visibleIds.has(e.from) || !visibleIds.has(e.to)) return false;
    if (e.kind === "navigation" && !state.showNav) return false;
    if (e.kind === "dependency" && state.classMode === "none") return false;
    return true;
  });
  return { nodes, edges };
}

function computeLayout(nodes, edges, forceReset = false) {
  const screens = nodes.filter(n => n.kind === "screen");
  const classes = nodes.filter(n => n.kind === "class");

  const needScreens = forceReset || screens.some(s => !state.positions[s.id]);
  if (needScreens) {
    state.zones = [];
    const pos = {};
    if (state.layoutMode === "module") {
      const byMod = new Map();
      // Order: app first, then feature/*, then core/*
      const modPriority = m => m === "app" ? 0 : (m.startsWith("feature") ? 1 : 2);
      const sortedScreens = [...screens].sort((a, b) =>
        (modPriority(a.module) - modPriority(b.module)) ||
        a.module.localeCompare(b.module) ||
        (isDialogOrSheet(a) ? 1 : 0) - (isDialogOrSheet(b) ? 1 : 0) ||
        (b.isLauncher ? 1 : 0) - (a.isLauncher ? 1 : 0) ||
        a.name.localeCompare(b.name)
      );
      sortedScreens.forEach(s => {
        if (!byMod.has(s.module)) byMod.set(s.module, []);
        byMod.get(s.module).push(s);
      });

      const gapX = state.classMode === "all" ? 260 : 58;
      const gapY = 56;
      const padX = 28;
      const padTop = 58;
      const padBottom = 28;
      const maxCols = state.classMode === "all" ? 2 : 4;
      let cursorY = 54;

      for (const [mod, modScreens] of byMod) {
        const cols = Math.min(maxCols, Math.max(1, modScreens.length));
        const rows = Math.ceil(modScreens.length / cols);
        const zoneW = padX * 2 + cols * SCREEN_W + (cols - 1) * gapX + (state.classMode === "all" ? 220 : 0);
        const zoneH = padTop + rows * SCREEN_H + (rows - 1) * gapY + padBottom;
        state.zones.push({ label: mod, count: modScreens.length, x: 40, y: cursorY, w: zoneW, h: zoneH });

        modScreens.forEach((s, idx) => {
          const c = idx % cols;
          const r = Math.floor(idx / cols);
          pos[s.id] = {
            x: 40 + padX + c * (SCREEN_W + gapX),
            y: cursorY + padTop + r * (SCREEN_H + gapY),
          };
        });
        cursorY += zoneH + 46;
      }
    } else {
      // Wrapped BFS flow layout (max 4 rows per column!)
      const inDeg = new Map();
      const adj = new Map();
      screens.forEach(s => { inDeg.set(s.id, 0); adj.set(s.id, []); });
      edges.filter(e => e.kind === "navigation").forEach(e => {
        if (adj.has(e.from) && inDeg.has(e.to)) {
          adj.get(e.from).push(e.to);
          inDeg.set(e.to, inDeg.get(e.to) + 1);
        }
      });

      const rank = new Map();
      const queue = [];
      screens.filter(s => s.isLauncher).forEach(s => { rank.set(s.id, 0); queue.push(s.id); });
      if (!queue.length) screens.filter(s => inDeg.get(s.id) === 0 && (adj.get(s.id)?.length || 0) > 0).forEach(s => { rank.set(s.id, 0); queue.push(s.id); });
      if (!queue.length && screens.length) { rank.set(screens[0].id, 0); queue.push(screens[0].id); }

      while (queue.length) {
        const cur = queue.shift();
        const r = rank.get(cur);
        for (const nxt of adj.get(cur) || []) {
          if (!rank.has(nxt)) { rank.set(nxt, r + 1); queue.push(nxt); }
        }
      }
      const maxAssignedRank = Math.max(0, ...rank.values());
      screens.forEach(s => { if (!rank.has(s.id)) rank.set(s.id, maxAssignedRank + 1); });

      const byRank = new Map();
      screens.forEach(s => {
        const r = rank.get(s.id);
        if (!byRank.has(r)) byRank.set(r, []);
        byRank.get(r).push(s);
      });

      const maxRowsPerCol = 4;
      const colStepX = SCREEN_W + (state.classMode === "all" ? 260 : 88);
      const rowStepY = SCREEN_H + 58;
      let colCursor = 0;

      for (const r of [...byRank.keys()].sort((a, b) => a - b)) {
        const list = byRank.get(r);
        list.forEach((s, idx) => {
          const subCol = Math.floor(idx / maxRowsPerCol);
          const row = idx % maxRowsPerCol;
          pos[s.id] = {
            x: 60 + (colCursor + subCol) * colStepX,
            y: 60 + row * rowStepY,
          };
        });
        colCursor += Math.max(1, Math.ceil(list.length / maxRowsPerCol));
      }
    }

    for (const s of screens) {
      if (forceReset || !state.positions[s.id]) {
        state.positions[s.id] = pos[s.id] || { x: 60, y: 60 };
      }
    }
  }

  // Always position currently visible class nodes cleanly adjacent to their owning screen
  const roleOrder = { viewmodel: 0, layout: 1, adapter: 2, usecase: 3, repository: 4, service: 5, other: 6 };
  const ownerMap = new Map();
  GRAPH_DATA.edges.filter(e => e.kind === "dependency").forEach(e => {
    if (!ownerMap.has(e.to)) ownerMap.set(e.to, e.from);
  });

  const buckets = new Map();
  classes.forEach(c => {
    let owner = state.classMode === "selected" && state.selectedId && nodeMap.get(state.selectedId)?.kind === "screen"
      ? state.selectedId
      : ownerMap.get(c.id);
    let depth = 0;
    if (owner && !state.positions[owner] && ownerMap.has(owner)) {
      owner = ownerMap.get(owner);
      depth = 1;
    }
    const key = owner && state.positions[owner] ? owner : "__orphan__";
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key).push({ node: c, depth });
  });

  for (const [ownerId, items] of buckets) {
    items.sort((a, b) => (roleOrder[a.node.role] ?? 9) - (roleOrder[b.node.role] ?? 9));
    if (ownerId === "__orphan__") {
      items.forEach((it, i) => {
        if (forceReset || !state.positions[it.node.id]) {
          state.positions[it.node.id] = { x: 60 + (i % 5) * (CLASS_W + 20), y: 1200 + Math.floor(i / 5) * 68 };
        }
      });
    } else {
      const base = state.positions[ownerId];
      items.forEach((it, idx) => {
        // Place neatly beside the owner card; in "selected" mode always refresh position beside selected card
        if (forceReset || state.classMode === "selected" || !state.positions[it.node.id]) {
          const col = Math.floor(idx / 6);
          const row = idx % 6;
          state.positions[it.node.id] = {
            x: base.x + SCREEN_W + 32 + col * (CLASS_W + 18) + it.depth * 14,
            y: base.y + row * (CLASS_H + 12),
          };
        }
      });
    }
  }
}

function getActiveFocusId() {
  return state.selectedId || state.hoveredId;
}

function getNeighborhood(centerId, edges) {
  if (!centerId) return null;
  const set = new Set([centerId]);
  const edgeSet = new Set();
  edges.forEach(e => {
    if (e.from === centerId || e.to === centerId) {
      set.add(e.from);
      set.add(e.to);
      edgeSet.add(e.id);
    }
  });
  const firstHop = new Set(set);
  edges.forEach(e => {
    if (e.kind === "dependency" && firstHop.has(e.from) && nodeMap.get(e.to)?.kind === "class") {
      set.add(e.to);
      edgeSet.add(e.id);
    }
  });
  return { nodes: set, edges: edgeSet };
}

function summarizeDepsForScreen(screenId) {
  const counts = { vm: 0, xml: 0, repo: 0, adapter: 0, navOut: 0, navIn: 0 };
  const vmNames = [];
  for (const e of GRAPH_DATA.edges) {
    if (e.from === screenId && e.kind === "navigation") counts.navOut++;
    if (e.to === screenId && e.kind === "navigation") counts.navIn++;
    if (e.from === screenId && e.kind === "dependency") {
      const t = nodeMap.get(e.to);
      if (!t) continue;
      if (t.role === "viewmodel") { counts.vm++; vmNames.push(t.name); }
      else if (t.role === "layout") counts.xml++;
      else if (t.role === "repository" || t.role === "usecase") counts.repo++;
      else if (t.role === "adapter") counts.adapter++;
    }
  }
  counts.vmNames = vmNames;
  return counts;
}

function renderBlueprint(node, deps) {
  const vmText = deps.vmNames.length ? `VM: ${deps.vmNames.slice(0, 2).join(", ")}` : "";
  const layoutText = (node.layouts && node.layouts.length) ? `XML: ${node.layouts[0]}` : "";
  const prevText = (node.previews && node.previews.length) ? `Preview: ${node.previews[0].name}` : "暂无 @Preview / 截图";
  const body = node.summary || [vmText, layoutText].filter(Boolean).join(" · ") || `${node.module} / ${node.screenType}`;
  return `<div class="blueprint">
    <div class="bp-notch"></div>
    <div class="bp-title">${esc(node.displayName || node.name)}</div>
    ${node.route ? `<div class="bp-route">${esc(node.route)}</div>` : ""}
    <div class="bp-section">${esc(body)}</div>
    <div class="bp-footer" title="${esc(prevText)}">${esc(prevText)}</div>
  </div>`;
}

function renderGraph(forceLayout = false) {
  const { nodes, edges } = getFilteredData();
  computeLayout(nodes, edges, forceLayout);

  const focusId = getActiveFocusId();
  const neighbor = getNeighborhood(focusId, edges);

  // Render module swimlane zones
  const zonesLayer = document.getElementById("zones-layer");
  zonesLayer.innerHTML = state.layoutMode === "module"
    ? state.zones.map(z => `<div class="module-zone" style="left:${z.x}px;top:${z.y}px;width:${z.w}px;height:${z.h}px">
        <div class="module-zone-label">${esc(z.label)} <span class="module-zone-count">${z.count} 个界面</span></div>
      </div>`).join("")
    : "";

  const nodesLayer = document.getElementById("nodes-layer");
  nodesLayer.innerHTML = "";

  for (const n of nodes) {
    const p = state.positions[n.id] || { x: 0, y: 0 };
    const isSel = state.selectedId === n.id;
    const isDim = neighbor && !neighbor.nodes.has(n.id);
    const el = document.createElement("div");
    el.dataset.id = n.id;
    el.style.left = p.x + "px";
    el.style.top = p.y + "px";

    if (n.kind === "screen") {
      const c = summarizeDepsForScreen(n.id);
      const stackCls = n.uiStack === "compose" ? "stack-compose" : (n.uiStack === "hybrid" ? "stack-hybrid" : "stack-xml");
      const imgUri = n.screenshotDataUri || "";
      el.className = `node-screen${isSel ? " selected" : ""}${isDim ? " dimmed" : ""}`;
      const typeCls = n.screenType === "dialog" ? " is-dialog" : (n.screenType === "bottom_sheet" ? " is-sheet" : "");
      el.innerHTML = `
        <div class="node-screen-head">
          <div class="node-screen-title" title="${esc(n.displayName || n.name)}">${esc(n.displayName || n.name)}</div>
          <span class="stack-badge ${stackCls}">${esc(n.uiStack || "xml")}</span>
        </div>
        <div class="node-screen-preview">
          ${n.isLauncher ? '<span class="launcher-ribbon">LAUNCHER</span>' : ""}
          <span class="type-ribbon${typeCls}">${esc(n.screenType || "screen")}</span>
          ${imgUri ? `<img src="${imgUri}" alt="${esc(n.name)}" draggable="false" />
            <button class="zoom-btn" onclick="event.stopPropagation();openLightbox('${esc(n.id)}')">放大预览</button>` : renderBlueprint(n, c)}
        </div>
        <div class="node-screen-foot">
          <div class="node-screen-meta" title="${esc(n.summary || n.route || n.file)}">
            ${esc(n.summary || (n.route ? "路由: " + n.route : n.module + " · " + n.name))}
          </div>
          <div class="node-pills">
            ${c.navOut || c.navIn ? `<span class="pill">跳转 ${c.navOut}↗ ${c.navIn}↙</span>` : ""}
            ${c.vm ? `<span class="pill vm">VM ${c.vm}</span>` : ""}
            ${c.xml ? `<span class="pill xml">XML ${c.xml}</span>` : ""}
            ${c.repo ? `<span class="pill repo">Data ${c.repo}</span>` : ""}
            ${c.adapter ? `<span class="pill adapter">Adp ${c.adapter}</span>` : ""}
          </div>
        </div>`;
    } else {
      el.className = `node-class role-${esc(n.role || "other")}${isSel ? " selected" : ""}${isDim ? " dimmed" : ""}`;
      el.innerHTML = `
        <div class="node-class-role">${esc(n.role || "class")} · ${esc(n.module)}</div>
        <div class="node-class-name" title="${esc(n.name)}">${esc(n.name)}</div>`;
    }

    attachNodeInteraction(el, n.id);
    nodesLayer.appendChild(el);
  }

  renderEdges(nodes, edges, neighbor);
  applyTransform();
  updateStatsChip(nodes, edges);
}

function nodeSize(n) {
  return n.kind === "screen" ? { w: SCREEN_W, h: SCREEN_H } : { w: CLASS_W, h: CLASS_H };
}

function renderEdges(nodes, edges, neighbor) {
  const svg = document.getElementById("edges-svg");
  let maxX = 2400, maxY = 1800;
  nodes.forEach(n => {
    const p = state.positions[n.id];
    if (p) {
      maxX = Math.max(maxX, p.x + 600);
      maxY = Math.max(maxY, p.y + 600);
    }
  });
  svg.setAttribute("width", String(maxX));
  svg.setAttribute("height", String(maxY));

  let defs = `
    <defs>
      <marker id="arr-nav" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--nav-color)" />
      </marker>
      <marker id="arr-nav-hi" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--nav-active)" />
      </marker>
      <marker id="arr-dep" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
        <path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="var(--dep-color)" />
      </marker>
    </defs>`;

  let paths = "";
  let labelsSvg = "";
  for (const e of edges) {
    const aNode = nodeMap.get(e.from);
    const bNode = nodeMap.get(e.to);
    const pa = state.positions[e.from];
    const pb = state.positions[e.to];
    if (!aNode || !bNode || !pa || !pb) continue;

    const sa = nodeSize(aNode), sb = nodeSize(bNode);
    const ax = pa.x + sa.w / 2, ay = pa.y + sa.h / 2;
    const bx = pb.x + sb.w / 2, by = pb.y + sb.h / 2;

    let x1, y1, x2, y2, cx1, cy1, cx2, cy2;
    const dx = bx - ax, dy = by - ay;
    if (Math.abs(dx) >= Math.abs(dy) * 0.65) {
      x1 = dx >= 0 ? pa.x + sa.w : pa.x;
      y1 = ay;
      x2 = dx >= 0 ? pb.x : pb.x + sb.w;
      y2 = by;
      const bend = Math.max(55, Math.min(240, Math.abs(x2 - x1) * 0.42));
      cx1 = dx >= 0 ? x1 + bend : x1 - bend;
      cy1 = y1;
      cx2 = dx >= 0 ? x2 - bend : x2 + bend;
      cy2 = y2;
    } else {
      x1 = ax;
      y1 = dy >= 0 ? pa.y + sa.h : pa.y;
      x2 = bx;
      y2 = dy >= 0 ? pb.y : pb.y + sb.h;
      const bend = Math.max(52, Math.min(220, Math.abs(y2 - y1) * 0.42));
      cx1 = x1;
      cy1 = dy >= 0 ? y1 + bend : y1 - bend;
      cx2 = x2;
      cy2 = dy >= 0 ? y2 - bend : y2 + bend;
    }

    const isNav = e.kind === "navigation";
    const isHi = neighbor && neighbor.edges.has(e.id);
    const dimmed = neighbor && !isHi;
    // Keep edges quiet when nothing is focused so screenshots shine; brighten sharply on focus!
    const opacity = dimmed ? 0.06 : (isHi ? 0.98 : (isNav ? 0.34 : 0.45));
    const stroke = isNav ? (isHi ? "var(--nav-active)" : "var(--nav-color)") : "var(--dep-color)";
    const sw = isNav ? (isHi ? 3.0 : 1.8) : (isHi ? 2.0 : 1.3);
    const dash = isNav ? "" : 'stroke-dasharray="5 4"';
    const marker = isNav ? (isHi ? "url(#arr-nav-hi)" : "url(#arr-nav)") : "url(#arr-dep)";

    paths += `<path d="M ${x1} ${y1} C ${cx1} ${cy1}, ${cx2} ${cy2}, ${x2} ${y2}"
      fill="none" stroke="${stroke}" stroke-width="${sw}" ${dash} opacity="${opacity}" marker-end="${marker}" />`;

    if (e.label && (isHi || (state.showLabels && !dimmed))) {
      const mx = (x1 + 3 * cx1 + 3 * cx2 + x2) / 8;
      const my = (y1 + 3 * cy1 + 3 * cy2 + y2) / 8;
      const shortLbl = e.label.length > 24 ? e.label.slice(0, 23) + "…" : e.label;
      const boxW = Math.max(64, Math.min(160, shortLbl.length * 7.2 + 16));
      labelsSvg += `<g transform="translate(${mx},${my})">
        <rect x="${-boxW / 2}" y="-11" width="${boxW}" height="20" rx="6" fill="var(--bg-elev)" stroke="${isHi ? "var(--accent)" : "var(--border)"}" stroke-width="1" opacity="0.96" />
        <text text-anchor="middle" y="3" font-size="10.5" font-weight="600" fill="var(--text)">${esc(shortLbl)}</text>
      </g>`;
    }
  }
  svg.innerHTML = defs + paths + labelsSvg;
}

function attachNodeInteraction(el, nodeId) {
  let startX = 0, startY = 0, origX = 0, origY = 0, moved = false;

  el.addEventListener("pointerenter", () => {
    if (!state.selectedId && state.hoveredId !== nodeId) {
      state.hoveredId = nodeId;
      const { nodes, edges } = getFilteredData();
      renderEdges(nodes, edges, getNeighborhood(nodeId, edges));
    }
  });
  el.addEventListener("pointerleave", () => {
    if (!state.selectedId && state.hoveredId === nodeId) {
      state.hoveredId = null;
      const { nodes, edges } = getFilteredData();
      renderEdges(nodes, edges, null);
    }
  });

  el.addEventListener("pointerdown", ev => {
    if (ev.button !== 0 || ev.target.closest(".zoom-btn")) return;
    ev.stopPropagation();
    el.setPointerCapture(ev.pointerId);
    startX = ev.clientX;
    startY = ev.clientY;
    origX = state.positions[nodeId].x;
    origY = state.positions[nodeId].y;
    moved = false;

    const onMove = mv => {
      const dx = (mv.clientX - startX) / state.scale;
      const dy = (mv.clientY - startY) / state.scale;
      if (Math.abs(dx) > 3 || Math.abs(dy) > 3) moved = true;
      if (!moved) return;
      state.positions[nodeId] = { x: Math.round(origX + dx), y: Math.round(origY + dy) };
      el.style.left = state.positions[nodeId].x + "px";
      el.style.top = state.positions[nodeId].y + "px";
      const { nodes, edges } = getFilteredData();
      renderEdges(nodes, edges, getNeighborhood(getActiveFocusId(), edges));
    };

    const onUp = () => {
      el.removeEventListener("pointermove", onMove);
      el.removeEventListener("pointerup", onUp);
      if (!moved) selectNode(nodeId);
    };

    el.addEventListener("pointermove", onMove);
    el.addEventListener("pointerup", onUp);
  });
}

function selectNode(nodeId, panTo = false) {
  state.selectedId = nodeId;
  state.hoveredId = null;
  if (!state.inspectorOpen) toggleInspector(true);
  renderInspector(nodeId);
  if (state.view === "graph") {
    renderGraph(false);
    if (panTo && state.positions[nodeId]) {
      const vp = document.getElementById("graph-viewport");
      const p = state.positions[nodeId];
      const n = nodeMap.get(nodeId);
      const sz = nodeSize(n);
      state.scale = Math.max(state.scale, 0.78);
      state.tx = vp.clientWidth / 2 - (p.x + sz.w / 2) * state.scale;
      state.ty = vp.clientHeight / 2 - (p.y + sz.h / 2) * state.scale;
      applyTransform();
    }
  }
}

function renderInspector(nodeId) {
  const n = nodeMap.get(nodeId);
  const titleEl = document.getElementById("insp-title");
  const subEl = document.getElementById("insp-subtitle");
  const bodyEl = document.getElementById("insp-body");

  if (!n) {
    titleEl.textContent = "点击任意界面卡片";
    subEl.textContent = "自动高亮跳转流向并在画布展开其关联类";
    bodyEl.innerHTML = `<div class="insp-summary">
      <strong>使用提示：</strong><br/>
      • <strong>点击界面卡片</strong>：高亮它的上下游页面跳转，并自动在右侧弹出它关联的 ViewModel / UseCase / Repository 类节点。<br/>
      • <strong>点击「界面画廊」</strong>：以大卡片墙直观浏览所有页面截图。<br/>
      • <strong>滚轮缩放 / 拖拽画布</strong>：随时调整视角，也可按模块筛选。
    </div>`;
    return;
  }

  titleEl.textContent = n.displayName || n.name;
  subEl.textContent = n.kind === "screen"
    ? `${n.screenType} · ${n.uiStack} · ${n.module}`
    : `${n.role} · ${n.module}`;

  const outgoingNav = GRAPH_DATA.edges.filter(e => e.from === n.id && e.kind === "navigation");
  const incomingNav = GRAPH_DATA.edges.filter(e => e.to === n.id && e.kind === "navigation");
  const depsOut = GRAPH_DATA.edges.filter(e => e.from === n.id && e.kind === "dependency");
  const depsIn = GRAPH_DATA.edges.filter(e => e.to === n.id && e.kind === "dependency");

  let htmlParts = [];
  if (n.screenshotDataUri) {
    htmlParts.push(`
      <div class="insp-shot-wrap">
        <img class="insp-shot" src="${n.screenshotDataUri}" alt="${esc(n.name)}" onclick="openLightbox('${esc(n.id)}')" />
        <div style="font-size:11px;color:var(--text-dim)">
          来源: ${esc(n.screenshotSource || "preview")} · 点击查看大图
        </div>
      </div>`);
  }

  if (n.summary) {
    htmlParts.push(`<div><div class="insp-sec-title">业务说明</div><div class="insp-summary">${esc(n.summary)}</div></div>`);
  }

  htmlParts.push(`
    <div>
      <div class="insp-sec-title">基本信息</div>
      <div class="kv-grid">
        <div class="kv-k">类名/名称</div><div class="kv-v">${esc(n.name)}</div>
        <div class="kv-k">所属模块</div><div class="kv-v">${esc(n.module)}</div>
        ${n.package ? `<div class="kv-k">包名</div><div class="kv-v">${esc(n.package)}</div>` : ""}
        ${n.route ? `<div class="kv-k">路由</div><div class="kv-v"><code>${esc(n.route)}</code></div>` : ""}
        ${(n.deepLinks && n.deepLinks.length) ? `<div class="kv-k">DeepLink</div><div class="kv-v">${esc(n.deepLinks.join(", "))}</div>` : ""}
        ${(n.layouts && n.layouts.length) ? `<div class="kv-k">XML 布局</div><div class="kv-v">${esc(n.layouts.join(", "))}</div>` : ""}
        ${(n.previews && n.previews.length) ? `<div class="kv-k">@Preview</div><div class="kv-v">${esc(n.previews.map(p => p.name).join(", "))}</div>` : ""}
        <div class="kv-k">源码路径</div>
        <div class="kv-v"><a class="code-path" href="${fileUrl(n.file)}" target="_blank">${esc(n.file)}${n.line ? ":" + n.line : ""}</a></div>
      </div>
    </div>`);

  const renderRelSection = (title, items, pickTarget) => {
    if (!items.length) return;
    const rows = items.map(e => {
      const tid = pickTarget(e);
      const t = nodeMap.get(tid);
      if (!t) return "";
      const tag = t.kind === "screen" ? (t.uiStack || "screen") : (t.role || "class");
      return `<div class="rel-item" onclick="jumpToNode('${esc(t.id)}')">
        <div style="min-width:0">
          <div style="font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(t.displayName || t.name)}</div>
          <div class="rel-sub">${esc(e.label || e.mechanism || e.relation || "")} · ${esc(e.file)}:${e.line || 1}</div>
        </div>
        <span class="pill">${esc(tag)}</span>
      </div>`;
    }).join("");
    htmlParts.push(`<div><div class="insp-sec-title">${title} (${items.length})</div><div class="rel-list">${rows}</div></div>`);
  };

  renderRelSection("跳转到页面 (Outgoing)", outgoingNav, e => e.to);
  renderRelSection("来源页面 (Incoming)", incomingNav, e => e.from);
  renderRelSection("关联的类与布局 (Depends On)", depsOut, e => e.to);
  renderRelSection("被以下页面/类引用 (Used By)", depsIn, e => e.from);

  bodyEl.innerHTML = htmlParts.join("");
}

window.jumpToNode = function(id) {
  const t = nodeMap.get(id);
  if (t && isDialogOrSheet(t) && !state.showDialogs) {
    state.showDialogs = true;
    document.getElementById("chk-dialogs").checked = true;
    renderGraph(true);
  }
  if (state.view !== "graph") switchView("graph");
  selectNode(id, true);
};

window.openLightbox = function(id) {
  const n = nodeMap.get(id);
  if (!n || !n.screenshotDataUri) return;
  document.getElementById("lightbox-img").src = n.screenshotDataUri;
  document.getElementById("lightbox-caption").textContent = `${n.displayName || n.name} (${n.file})`;
  document.getElementById("lightbox").classList.add("open");
};

window.closeLightbox = function() {
  document.getElementById("lightbox").classList.remove("open");
};

function renderGallery() {
  const { nodes } = getFilteredData();
  const screens = nodes.filter(n => n.kind === "screen");
  const byMod = new Map();
  screens.forEach(s => {
    if (!byMod.has(s.module)) byMod.set(s.module, []);
    byMod.get(s.module).push(s);
  });

  const container = document.getElementById("gallery-view");
  if (!screens.length) {
    container.innerHTML = `<div style="color:var(--text-muted);padding:30px">当前筛选条件下没有匹配的界面。</div>`;
    return;
  }

  let out = "";
  for (const [mod, list] of byMod) {
    out += `<div class="mod-section"><h3 class="mod-heading">模块: ${esc(mod)} <span class="pill">${list.length} 个界面</span></h3><div class="gallery-grid">`;
    for (const s of list) {
      const c = summarizeDepsForScreen(s.id);
      const stackCls = s.uiStack === "compose" ? "stack-compose" : (s.uiStack === "hybrid" ? "stack-hybrid" : "stack-xml");
      out += `<div class="g-card" onclick="selectNode('${esc(s.id)}', false)">
        <div class="g-shot">
          ${s.screenshotDataUri ? `<img src="${s.screenshotDataUri}" alt="${esc(s.name)}" onclick="event.stopPropagation();openLightbox('${esc(s.id)}')" />` : renderBlueprint(s, c)}
        </div>
        <div class="g-info">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
            <strong style="font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(s.displayName || s.name)}</strong>
            <span class="stack-badge ${stackCls}">${esc(s.uiStack)}</span>
          </div>
          <div style="font-size:11.5px;color:var(--text-muted);min-height:18px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(s.summary || s.route || s.file)}</div>
          <div class="node-pills">
            ${c.vm ? `<span class="pill vm">VM ${c.vm}</span>` : ""}
            ${c.repo ? `<span class="pill repo">Data ${c.repo}</span>` : ""}
            <span class="pill" style="margin-left:auto;color:var(--accent)" onclick="event.stopPropagation();jumpToNode('${esc(s.id)}')">图谱定位 →</span>
          </div>
        </div>
      </div>`;
    }
    out += `</div></div>`;
  }
  container.innerHTML = out;
}

function renderTable() {
  const { nodes } = getFilteredData();
  const screens = nodes.filter(n => n.kind === "screen");
  const container = document.getElementById("table-view");

  const rows = screens.map(s => {
    const depNames = (roles) => GRAPH_DATA.edges
      .filter(e => e.from === s.id && e.kind === "dependency")
      .map(e => nodeMap.get(e.to))
      .filter(t => t && roles.includes(t.role))
      .map(t => `<span class="pill" style="cursor:pointer" onclick="jumpToNode('${esc(t.id)}')">${esc(t.name)}</span>`)
      .join(" ");

    const navTargets = GRAPH_DATA.edges
      .filter(e => e.from === s.id && e.kind === "navigation")
      .map(e => nodeMap.get(e.to))
      .filter(Boolean)
      .map(t => `<span class="pill" style="cursor:pointer" onclick="jumpToNode('${esc(t.id)}')">→ ${esc(t.name)}</span>`)
      .join(" ");

    return `<tr>
      <td>
        <div style="font-weight:700;cursor:pointer;color:var(--accent)" onclick="jumpToNode('${esc(s.id)}')">${esc(s.displayName || s.name)}</div>
        <div style="font-size:11px;color:var(--text-dim)">${esc(s.module)} · ${esc(s.screenType)} · ${esc(s.uiStack)}</div>
      </td>
      <td>${s.screenshotDataUri ? '<span class="pill repo">已有预览</span>' : '<span class="pill">待补图</span>'}</td>
      <td><div class="node-pills">${navTargets || '<span style="color:var(--text-dim)">—</span>'}</div></td>
      <td><div class="node-pills">${depNames(["viewmodel"]) || '<span style="color:var(--text-dim)">—</span>'}</div></td>
      <td><div class="node-pills">${depNames(["layout", "adapter"]) || '<span style="color:var(--text-dim)">—</span>'}</div></td>
      <td><div class="node-pills">${depNames(["usecase", "repository", "service"]) || '<span style="color:var(--text-dim)">—</span>'}</div></td>
      <td><a class="code-path" href="${fileUrl(s.file)}" target="_blank">${esc(s.file)}:${s.line || 1}</a></td>
    </tr>`;
  }).join("");

  container.innerHTML = `<table class="matrix">
    <thead>
      <tr>
        <th>界面</th><th>预览图</th><th>页面跳转目标</th><th>ViewModel</th><th>Layout / Adapter</th><th>UseCase / Repo</th><th>源码</th>
      </tr>
    </thead>
    <tbody>${rows || '<tr><td colspan="7" style="color:var(--text-muted)">无匹配结果</td></tr>'}</tbody>
  </table>`;
}

function applyTransform() {
  document.getElementById("graph-world").style.transform = `translate(${state.tx}px, ${state.ty}px) scale(${state.scale})`;
  document.getElementById("zoom-readout").textContent = Math.round(state.scale * 100) + "%";
}

function setReadableInitialView() {
  const { nodes } = getFilteredData();
  if (!nodes.length) return;
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  nodes.forEach(n => {
    const p = state.positions[n.id];
    if (!p) return;
    const sz = nodeSize(n);
    minX = Math.min(minX, p.x);
    minY = Math.min(minY, p.y);
    maxX = Math.max(maxX, p.x + sz.w);
    maxY = Math.max(maxY, p.y + sz.h);
  });
  const vp = document.getElementById("graph-viewport");
  const pad = 56;
  const bw = Math.max(100, maxX - minX);
  const bh = Math.max(100, maxY - minY);
  const fullFit = Math.min((vp.clientWidth - pad * 2) / bw, (vp.clientHeight - pad * 2) / bh);
  // Never start microscopic! Clamp initial scale >= 0.72 so cards & screenshots are immediately crisp and readable.
  if (fullFit >= 0.68) {
    state.scale = Math.min(1.0, fullFit);
    state.tx = (vp.clientWidth - bw * state.scale) / 2 - minX * state.scale;
    state.ty = (vp.clientHeight - bh * state.scale) / 2 - minY * state.scale;
  } else {
    state.scale = 0.78;
    state.tx = 32 - minX * state.scale;
    state.ty = 52 - minY * state.scale;
  }
  applyTransform();
}

function fitToScreen() {
  const { nodes } = getFilteredData();
  if (!nodes.length) return;
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  nodes.forEach(n => {
    const p = state.positions[n.id];
    if (!p) return;
    const sz = nodeSize(n);
    minX = Math.min(minX, p.x);
    minY = Math.min(minY, p.y);
    maxX = Math.max(maxX, p.x + sz.w);
    maxY = Math.max(maxY, p.y + sz.h);
  });
  const vp = document.getElementById("graph-viewport");
  const pad = 48;
  const bw = Math.max(100, maxX - minX);
  const bh = Math.max(100, maxY - minY);
  const scale = Math.min(1.0, Math.max(0.16, Math.min((vp.clientWidth - pad * 2) / bw, (vp.clientHeight - pad * 2) / bh)));
  state.scale = scale;
  state.tx = (vp.clientWidth - bw * scale) / 2 - minX * scale;
  state.ty = (vp.clientHeight - bh * scale) / 2 - minY * scale;
  applyTransform();
}

function updateStatsChip(nodes, edges) {
  const sc = nodes.filter(n => n.kind === "screen").length;
  const shots = nodes.filter(n => n.kind === "screen" && n.screenshotDataUri).length;
  const cl = nodes.filter(n => n.kind === "class").length;
  const nv = edges.filter(e => e.kind === "navigation").length;
  document.getElementById("stats-chip").textContent = `界面 ${sc} (预览 ${shots}) · 类 ${cl} · 跳转 ${nv}`;
}

function switchView(v) {
  state.view = v;
  document.querySelectorAll(".segmented button").forEach(b => b.classList.toggle("active", b.dataset.view === v));
  document.querySelectorAll(".view-pane").forEach(p => p.classList.remove("active"));
  document.getElementById(`${v}-view`).classList.add("active");
  refreshActiveView(false);
}

function refreshActiveView(forceLayout = false) {
  if (state.view === "graph") renderGraph(forceLayout);
  else if (state.view === "gallery") renderGallery();
  else renderTable();
}

function toggleInspector(forceVal) {
  state.inspectorOpen = typeof forceVal === "boolean" ? forceVal : !state.inspectorOpen;
  document.getElementById("inspector").classList.toggle("collapsed", !state.inspectorOpen);
  document.getElementById("btn-toggle-inspector").classList.toggle("active", state.inspectorOpen);
}

function exportMermaid() {
  const { nodes, edges } = getFilteredData();
  const safeId = id => id.replace(/[^A-Za-z0-9_]/g, "_");
  const lines = ["flowchart LR"];
  nodes.forEach(n => {
    const lbl = `${n.displayName || n.name}${n.kind === "screen" ? " [" + n.uiStack + "]" : " (" + n.role + ")"}`.replace(/"/g, "'");
    lines.push(`  ${safeId(n.id)}["${lbl}"]`);
  });
  edges.forEach(e => {
    const arrow = e.kind === "navigation" ? "-->" : "-.->";
    const lbl = (e.label || "").replace(/"/g, "'");
    lines.push(lbl ? `  ${safeId(e.from)} ${arrow}|"${lbl}"| ${safeId(e.to)}` : `  ${safeId(e.from)} ${arrow} ${safeId(e.to)}`);
  });
  const text = lines.join("\n");
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(() => toast("已复制 Mermaid 图谱代码到剪贴板"));
  } else {
    prompt("复制 Mermaid 代码：", text);
  }
}

function exportJson() {
  const clean = JSON.parse(JSON.stringify(GRAPH_DATA));
  clean.nodes.forEach(n => delete n.screenshotDataUri);
  const blob = new Blob([JSON.stringify(clean, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `${GRAPH_DATA.project.name || "android"}-ui-map.json`;
  a.click();
}

function initCanvasPanZoom() {
  const vp = document.getElementById("graph-viewport");
  let panning = false, sx = 0, sy = 0, stx = 0, sty = 0;

  vp.addEventListener("pointerdown", ev => {
    if (ev.button !== 0 || ev.target.closest(".node-screen, .node-class, .graph-controls, .legend-box")) return;
    panning = true;
    vp.classList.add("dragging-canvas");
    sx = ev.clientX; sy = ev.clientY;
    stx = state.tx; sty = state.ty;
  });
  window.addEventListener("pointermove", ev => {
    if (!panning) return;
    state.tx = stx + (ev.clientX - sx);
    state.ty = sty + (ev.clientY - sy);
    applyTransform();
  });
  window.addEventListener("pointerup", () => {
    if (!panning) return;
    panning = false;
    vp.classList.remove("dragging-canvas");
  });
  vp.addEventListener("wheel", ev => {
    ev.preventDefault();
    const rect = vp.getBoundingClientRect();
    const mx = ev.clientX - rect.left;
    const my = ev.clientY - rect.top;
    const factor = ev.deltaY < 0 ? 1.12 : 0.89;
    const nextScale = Math.min(2.2, Math.max(0.16, state.scale * factor));
    const ratio = nextScale / state.scale;
    state.tx = mx - (mx - state.tx) * ratio;
    state.ty = my - (my - state.ty) * ratio;
    state.scale = nextScale;
    applyTransform();
  }, { passive: false });
}

function init() {
  document.getElementById("proj-title").textContent = __TITLE_JSON__;
  document.getElementById("proj-sub").textContent = `${GRAPH_DATA.project.name} · 生成于 ${(GRAPH_DATA.generatedAt || "").replace("T", " ").replace("Z", " UTC")}`;

  const modSel = document.getElementById("module-filter");
  const modNames = [...new Set(GRAPH_DATA.nodes.filter(n => n.kind === "screen").map(n => n.module).filter(Boolean))].sort();
  modNames.forEach(m => {
    const opt = document.createElement("option");
    opt.value = m; opt.textContent = "模块: " + m;
    modSel.appendChild(opt);
  });

  // If project has few screens (<= 16), show dialogs by default too
  const totalMain = GRAPH_DATA.nodes.filter(n => n.kind === "screen" && !isDialogOrSheet(n)).length;
  if (totalMain <= 12) {
    state.showDialogs = true;
    document.getElementById("chk-dialogs").checked = true;
  }

  const savedTheme = localStorage.getItem("android-ui-map-theme");
  if (savedTheme) document.documentElement.setAttribute("data-theme", savedTheme);

  document.querySelectorAll(".segmented button").forEach(b => b.addEventListener("click", () => switchView(b.dataset.view)));
  document.getElementById("search-input").addEventListener("input", e => { state.search = e.target.value; refreshActiveView(true); setReadableInitialView(); });
  document.getElementById("module-filter").addEventListener("change", e => { state.module = e.target.value; refreshActiveView(true); setReadableInitialView(); });
  document.getElementById("stack-filter").addEventListener("change", e => { state.stack = e.target.value; refreshActiveView(true); setReadableInitialView(); });
  document.getElementById("layout-mode").addEventListener("change", e => { state.layoutMode = e.target.value; refreshActiveView(true); setReadableInitialView(); });
  document.getElementById("class-mode").addEventListener("change", e => { state.classMode = e.target.value; refreshActiveView(true); });
  document.getElementById("chk-dialogs").addEventListener("change", e => { state.showDialogs = e.target.checked; refreshActiveView(true); setReadableInitialView(); });
  document.getElementById("chk-nav").addEventListener("change", e => { state.showNav = e.target.checked; refreshActiveView(false); });
  document.getElementById("chk-labels").addEventListener("change", e => { state.showLabels = e.target.checked; refreshActiveView(false); });

  document.getElementById("btn-zoom-in").addEventListener("click", () => { state.scale = Math.min(2.2, state.scale * 1.15); applyTransform(); });
  document.getElementById("btn-zoom-out").addEventListener("click", () => { state.scale = Math.max(0.16, state.scale * 0.87); applyTransform(); });
  document.getElementById("btn-zoom-100").addEventListener("click", () => { state.scale = 1.0; applyTransform(); });
  document.getElementById("btn-fit").addEventListener("click", fitToScreen);
  document.getElementById("btn-reset-layout").addEventListener("click", () => { renderGraph(true); setReadableInitialView(); });
  document.getElementById("btn-clear-focus").addEventListener("click", () => { state.selectedId = null; renderInspector(null); renderGraph(false); });
  document.getElementById("btn-toggle-inspector").addEventListener("click", () => toggleInspector());
  document.getElementById("btn-close-insp").addEventListener("click", () => toggleInspector(false));
  document.getElementById("btn-export-mermaid").addEventListener("click", exportMermaid);
  document.getElementById("btn-export-json").addEventListener("click", exportJson);
  document.getElementById("btn-theme").addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("android-ui-map-theme", next);
  });

  initCanvasPanZoom();
  renderInspector(null);
  renderGraph(true);
  setTimeout(setReadableInitialView, 30);
}

init();
</script>
</body>
</html>
"""


def build_html(
    graph_path: Path,
    output_path: Path,
    title: Optional[str] = None,
    embed_images: bool = True,
    max_image_width: int = 540,
    aspect_ratio: str = "9:16",
) -> None:
    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    payload = prepare_graph_payload(
        graph,
        graph_path.parent,
        embed_images=embed_images,
        max_image_width=max_image_width,
        aspect_ratio=aspect_ratio,
    )
    proj = payload.get("project", {})
    repo_name = proj.get("name", "Android")
    app_name = (proj.get("appName") or "").strip()
    if title:
        page_title = title
    elif app_name and app_name != repo_name:
        page_title = f"{app_name} ({repo_name}) — 界面与类关联图"
    else:
        page_title = f"{app_name or repo_name} — 界面与类关联图"

    json_str = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    title_json = json.dumps(page_title, ensure_ascii=False)

    rendered = (
        HTML_TEMPLATE.replace("__PAGE_TITLE__", html.escape(page_title))
        .replace("__TITLE_JSON__", title_json)
        .replace("__GRAPH_JSON__", json_str)
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(rendered, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build standalone interactive HTML from android-ui-map graph.json")
    parser.add_argument("graph_json", help="Path to graph.json")
    parser.add_argument("-o", "--output", required=True, help="Output HTML file path")
    parser.add_argument("--title", help="Custom page title")
    parser.add_argument("--no-embed-images", action="store_true", help="Reference screenshot files by relative path instead of Base64")
    parser.add_argument("--max-image-width", type=int, default=540, help="Max width in px when embedding screenshots (0 = original)")
    parser.add_argument("--aspect-ratio", default="9:16", help="Enforce preview aspect ratio (default: 9:16 mobile portrait; 'original' to disable)")
    args = parser.parse_args()

    graph_path = Path(args.graph_json).resolve()
    if not graph_path.exists():
        print(f"ERROR: graph.json not found: {graph_path}", file=sys.stderr)
        return 1

    out_path = Path(args.output).resolve()
    build_html(
        graph_path=graph_path,
        output_path=out_path,
        title=args.title,
        embed_images=not args.no_embed_images,
        max_image_width=args.max_image_width,
        aspect_ratio=args.aspect_ratio,
    )
    size_kb = out_path.stat().st_size / 1024.0
    print(f"Built interactive HTML: {out_path} ({size_kb:.1f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
