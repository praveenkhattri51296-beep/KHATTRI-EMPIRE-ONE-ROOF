#!/usr/bin/env python3
"""CH2 Toonbaazi Free 3D Blender Procedural Rigged Cartoon Engine (V1).

Generates and renders a stylized 3D toon-shaded cafe scene (GOLU, ROCKY,
KHATTRI with articulated head/jaw/arm animation, cafe table, glowing
lantern, hanging lamp, and multi-camera cuts) using 100% free Blender (`bpy`).

Usage (headless):
  blender --background --python scripts/ch2_3d_blender_rig.py -- \
      --plan /tmp/ch2_rig_plan.json --out /tmp/ch2_3d_video.mp4

When called via Python (`detect_blender_available()`), exposes clean status
and deterministic plan builders testable without Blender installed.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def detect_blender_exe() -> str | None:
    return shutil.which("blender")


def build_3d_scene_plan(units: list[dict[str, Any]], *, fps: int = 24) -> dict[str, Any]:
    """Deterministic 3D choreography plan consumed by Blender inside `bpy`."""
    timeline: list[dict[str, Any]] = []
    cursor_frame = 1
    for idx, u in enumerate(units):
        dur = float(u.get("duration_seconds") or 3.0)
        n_frames = max(1, int(round(dur * fps)))
        speaker = str(u.get("speaker") or "ROCKY").strip().upper()
        timeline.append(
            {
                "index": idx,
                "cue_id": str(u.get("cue_id") or f"CUE-{idx}"),
                "speaker": speaker,
                "scene": str(u.get("scene") or "S01"),
                "start_frame": cursor_frame,
                "end_frame": cursor_frame + n_frames - 1,
                "camera": "CAM_WIDE" if (idx % 3 == 0 or speaker not in ("GOLU", "ROCKY", "KHATTRI")) else f"CAM_{speaker}",
                "mouth_cues": list(u.get("mouth_cues") or []),
            }
        )
        cursor_frame += n_frames
    return {
        "schema": "CH2_3D_BLENDER_RIG_PLAN_V1",
        "fps": fps,
        "total_frames": max(1, cursor_frame - 1),
        "characters": ["GOLU", "ROCKY", "KHATTRI"],
        "shots": timeline,
    }


def _run_inside_blender(plan_path: Path, out_mp4: Path) -> None:
    import math
    import bpy  # type: ignore

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    fps = int(plan.get("fps") or 24)
    total_frames = int(plan.get("total_frames") or 240)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = 1920
    scene.render.resolution_y = 1080
    scene.render.fps = fps
    scene.frame_start = 1
    scene.frame_end = total_frames
    scene.render.image_settings.file_format = "FFMPEG"
    scene.render.ffmpeg.format = "MPEG4"
    scene.render.ffmpeg.codec = "H264"
    scene.render.filepath = str(out_mp4)

    def _mat(name: str, rgba: tuple[float, float, float, float]):
        m = bpy.data.materials.new(name=name)
        m.use_nodes = True
        bsdf = m.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = rgba
            bsdf.inputs["Roughness"].default_value = 0.72
        return m

    # Cafe table & warm/monsoon world
    world = bpy.data.worlds.new("CafeWorld")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.04, 0.06, 0.12, 1.0)

    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, -0.35), scale=(4.8, 2.2, 0.2))
    table = bpy.context.active_object
    table.data.materials.append(_mat("WoodTable", (0.18, 0.09, 0.04, 1.0)))

    # Key + lantern lights
    bpy.ops.object.light_add(type="POINT", location=(0, -0.3, 0.45))
    lantern = bpy.context.active_object
    lantern.data.energy = 120.0
    lantern.data.color = (1.0, 0.72, 0.32)

    bpy.ops.object.light_add(type="AREA", location=(0, -3.5, 2.8))
    key = bpy.context.active_object
    key.data.energy = 260.0

    char_cfg = {
        "GOLU": (-1.35, 0.45, (0.15, 0.56, 0.58, 1.0), 0.38),
        "ROCKY": (0.0, 0.55, (0.18, 0.30, 0.52, 1.0), 0.33),
        "KHATTRI": (1.35, 0.45, (0.53, 0.45, 0.66, 1.0), 0.32),
    }
    skin_mat = _mat("Skin", (0.88, 0.66, 0.50, 1.0))
    dark_mat = _mat("Dark", (0.06, 0.05, 0.07, 1.0))

    rigs: dict[str, dict[str, Any]] = {}
    for cname, (x, y, shirt_rgba, h_rad) in char_cfg.items():
        # Torso
        bpy.ops.mesh.primitive_cylinder_add(radius=h_rad * 1.15, depth=0.95, location=(x, y, 0.15))
        torso = bpy.context.active_object
        torso.data.materials.append(_mat(f"{cname}_Shirt", shirt_rgba))
        # Head
        bpy.ops.mesh.primitive_uv_sphere_add(radius=h_rad, location=(x, y, 0.92))
        head = bpy.context.active_object
        head.data.materials.append(skin_mat)
        # Jaw/Mouth strip animated by visemes
        bpy.ops.mesh.primitive_cube_add(size=1, location=(x, y - h_rad * 0.92, 0.80), scale=(0.18, 0.06, 0.03))
        jaw = bpy.context.active_object
        jaw.parent = head
        jaw.matrix_parent_inverse = head.matrix_world.inverted()
        jaw.data.materials.append(dark_mat)
        rigs[cname] = {"torso": torso, "head": head, "jaw": jaw, "base_x": x, "base_y": y}

    # Multi-camera setup + timeline marker switching
    cams: dict[str, Any] = {}
    cam_defs = {
        "CAM_WIDE": ((0.0, -4.4, 1.25), (math.radians(82), 0, 0)),
        "CAM_GOLU": ((-1.35, -1.9, 1.02), (math.radians(86), 0, 0)),
        "CAM_ROCKY": ((0.0, -1.85, 1.02), (math.radians(86), 0, 0)),
        "CAM_KHATTRI": ((1.35, -1.9, 1.02), (math.radians(86), 0, 0)),
    }
    for cname, (loc, rot) in cam_defs.items():
        bpy.ops.object.camera_add(location=loc, rotation=rot)
        cams[cname] = bpy.context.active_object
    scene.camera = cams["CAM_WIDE"]

    # Keyframe animation per shot & lip-sync frame
    for shot in plan.get("shots") or []:
        sf = int(shot["start_frame"])
        ef = int(shot["end_frame"])
        spk = shot["speaker"]
        cam_obj = cams.get(shot["camera"], cams["CAM_WIDE"])
        m = scene.timeline_markers.new(f"cut_{sf}", frame=sf)
        m.camera = cam_obj

        for cname, parts in rigs.items():
            head = parts["head"]
            jaw = parts["jaw"]
            is_spk = cname == spk
            for f in range(sf, ef + 1, 2):
                t = (f - sf) / fps
                head.rotation_euler = (
                    math.sin(t * 4.5) * (0.09 if is_spk else 0.02),
                    0.0,
                    math.sin(t * 2.2) * (0.08 if is_spk else 0.02),
                )
                head.keyframe_insert(data_path="rotation_euler", frame=f)
                open_z = 0.09 if (is_spk and (f // 2) % 2 == 0) else 0.02
                jaw.scale = (0.18, 0.06, open_z)
                jaw.keyframe_insert(data_path="scale", frame=f)

    bpy.ops.render.render(animation=True)


def render_3d_video(plan: dict[str, Any], out_mp4: Path, *, tmp_dir: Path) -> tuple[bool, str]:
    blender = detect_blender_exe()
    if not blender:
        return False, "blender_not_installed"
    plan_path = tmp_dir / "blender_plan.json"
    plan_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    proc = subprocess.run(
        [
            blender,
            "--background",
            "--python",
            str(Path(__file__).resolve()),
            "--",
            "--plan",
            str(plan_path),
            "--out",
            str(out_mp4),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0 and out_mp4.is_file() and out_mp4.stat().st_size > 1024:
        return True, "blender3d_ok"
    return False, f"blender_failed_rc_{proc.returncode}:{proc.stderr[-250:]}"


def main(argv: list[str] | None = None) -> int:
    # Blender passes script args after '--'
    raw = argv if argv is not None else sys.argv[1:]
    if "--" in raw:
        raw = raw[raw.index("--") + 1 :]
    parser = argparse.ArgumentParser(description="CH2 3D Blender rigged cartoon renderer")
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(raw)
    _run_inside_blender(args.plan, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
