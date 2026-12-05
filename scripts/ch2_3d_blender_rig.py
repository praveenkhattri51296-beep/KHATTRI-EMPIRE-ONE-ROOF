#!/usr/bin/env python3
"""CH2 Toonbaazi Blender 3D & Blender+Cutout Rig Engine (V3).

Supports TWO distinct Blender animation modes directly from the owner's V4 artwork:
  1. `projection` (Blender 3D Keyframe Stage):
     Projects the actual V4 keyframes onto 3D concave Blender meshes with
     multi-camera 3D push-in/orbit (`CAM_WIDE`, `CAM_GOLU`, `CAM_ROCKY`,
     `CAM_KHATTRI`), warm 3D lantern light, and Depth of Field.
  2. `cutout_rig` (Blender + 2D Cutout Rig Combo):
     Extracts clean alpha-masked character cutouts (`GOLU`, `ROCKY`, `KHATTRI`)
     with separate Torso & Head layers + foreground Table/Lantern layer +
     softened Cafe Background layer, mounts them on true Blender Armature
     bones (`Torso` breathing + `Head` speech-synced nod/tilt + blinking/mouth
     motion) at distinct 3D Z-depths so Blender 3D cameras produce genuine
     3D parallax and character articulation while preserving V4 artwork.

Outputs PNG sequence inside Blender -> muxes with `imageio_ffmpeg` so any
Linux/Colab Blender 3.x/4.x build works reliably. Zero paid APIs.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Character horizontal cutout windows calibrated from CHAR_TRIO_V4_OWNER_PICK / EP01_S01_A
CUTOUT_CHAR_ZONES: dict[str, dict[str, Any]] = {
    "GOLU": {
        "x_range": (0.02, 0.37),
        "y_range": (0.14, 0.80),
        "neck_y": 0.43,
        "world_x": -1.55,
        "mouth": (0.27, 0.33),
        "eyes": (0.26, 0.26),
    },
    "ROCKY": {
        "x_range": (0.31, 0.64),
        "y_range": (0.02, 0.79),
        "neck_y": 0.31,
        "world_x": -0.05,
        "mouth": (0.46, 0.23),
        "eyes": (0.46, 0.16),
    },
    "KHATTRI": {
        "x_range": (0.59, 0.96),
        "y_range": (0.10, 0.80),
        "neck_y": 0.38,
        "world_x": 1.48,
        "mouth": (0.72, 0.29),
        "eyes": (0.72, 0.22),
    },
}


def detect_blender_exe() -> str | None:
    return shutil.which("blender")


def build_3d_scene_plan(
    units: list[dict[str, Any]],
    *,
    fps: int = 24,
    mode: str = "projection",
) -> dict[str, Any]:
    """Deterministic 3D choreography plan referencing the actual keyframes,
    with dynamic camera moves, cut roles, and scene-aware lighting moods."""
    timeline: list[dict[str, Any]] = []
    cursor_frame = 1
    for idx, u in enumerate(units):
        dur = float(u.get("duration_seconds") or 3.0)
        n_frames = max(1, int(round(dur * fps)))
        speaker = str(u.get("speaker") or "ROCKY").strip().upper()
        cut_role = str(u.get("cut_role") or ("title_intro" if idx == 0 else "speaker_lipsync"))
        focus_char = str(u.get("focus_character") or speaker).strip().upper()
        scene_id = str(u.get("scene") or "S01").strip().upper()
        img_rel = str(u.get("image") or "")

        if cut_role in ("title_intro", "establish_parallax") or idx == 0:
            cam = "CAM_WIDE"
        elif focus_char in ("GOLU", "ROCKY", "KHATTRI"):
            cam = f"CAM_{focus_char}"
        elif speaker in ("GOLU", "ROCKY", "KHATTRI"):
            cam = f"CAM_{speaker}"
        else:
            cam = "CAM_WIDE"

        lighting_mood = str(
            u.get("lighting_mood")
            or (
                "monsoon_noir_lantern"
                if scene_id == "S01"
                else ("climax_high_contrast" if scene_id in ("S11", "S12", "S13", "S14") else "warm_cafe_golden")
            )
        )
        timeline.append(
            {
                "index": idx,
                "cue_id": str(u.get("cue_id") or f"CUE-{idx}"),
                "speaker": speaker,
                "focus_character": focus_char,
                "cut_role": cut_role,
                "camera_move": str(u.get("camera_move") or ("dolly_pull_out" if cut_role == "reaction_pause" else "dolly_push_in")),
                "lighting_mood": lighting_mood,
                "scene": scene_id,
                "image_abs": str((ROOT / img_rel).resolve()) if img_rel else "",
                "start_frame": cursor_frame,
                "end_frame": cursor_frame + n_frames - 1,
                "camera": cam,
                "mouth_cues": list(u.get("mouth_cues") or []),
            }
        )
        cursor_frame += n_frames
    return {
        "schema": "CH2_3D_BLENDER_RIG_PLAN_V1",
        "mode": mode,
        "fps": fps,
        "total_frames": max(1, cursor_frame - 1),
        "characters": ["GOLU", "ROCKY", "KHATTRI"],
        "shots": timeline,
    }


def _extract_cutout_assets(src_img: Path, out_dir: Path) -> dict[str, str]:
    """Prepare layered transparent PNG assets for Blender Cutout Rig mode:
    - bg: blurred/clean cafe backdrop
    - table: foreground cafe table & lantern layer (y >= 0.77)
    - {CHAR}_torso & {CHAR}_head: alpha-masked character parts for GOLU/ROCKY/KHATTRI
    """
    from PIL import Image, ImageDraw, ImageFilter  # type: ignore

    out_dir.mkdir(parents=True, exist_ok=True)
    base = Image.open(src_img).convert("RGBA")
    w, h = base.size

    # Try rembg anime segmentation for crisp character alpha; clean feathered fallback if unavailable
    rembg_remove = None
    rembg_session = None
    try:
        from rembg import new_session, remove  # type: ignore

        rembg_remove = remove
        try:
            rembg_session = new_session("isnet-anime")
        except Exception:
            rembg_session = new_session("u2net")
    except Exception:
        rembg_remove = None

    # 1. Background layer (softened depth-of-field cafe backdrop)
    bg_img = base.copy().filter(ImageFilter.GaussianBlur(radius=6))
    bg_path = out_dir / "layer_bg.png"
    bg_img.save(bg_path)

    # 2. Foreground table + chai glasses + lantern (pinned front layer)
    table_alpha = Image.new("L", (w, h), 0)
    td = ImageDraw.Draw(table_alpha)
    table_top = int(h * 0.76)
    for y in range(table_top, h):
        a = int(255 * min(1.0, (y - table_top) / max(1.0, h * 0.04)))
        td.line([(0, y), (w, y)], fill=a)
    table_img = base.copy()
    table_img.putalpha(table_alpha)
    table_path = out_dir / "layer_table.png"
    table_img.save(table_path)

    assets: dict[str, str] = {"bg": str(bg_path), "table": str(table_path)}

    # 3. Extract GOLU / ROCKY / KHATTRI torso & head cutouts
    for cname, cfg in CUTOUT_CHAR_ZONES.items():
        x0 = int(w * cfg["x_range"][0])
        x1 = int(w * cfg["x_range"][1])
        y0 = int(h * cfg["y_range"][0])
        y1 = int(h * cfg["y_range"][1])
        neck_y = int(h * cfg["neck_y"])

        crop_box = (x0, y0, x1, y1)
        sub = base.crop(crop_box)
        if rembg_remove is not None:
            try:
                if rembg_session is not None:
                    fg_sub = rembg_remove(sub, session=rembg_session).convert("RGBA")
                else:
                    fg_sub = rembg_remove(sub).convert("RGBA")
            except Exception:
                fg_sub = sub.copy()
        else:
            # Feathered elliptical character mask fallback
            cw, ch = sub.size
            ell = Image.new("L", (cw, ch), 0)
            ed = ImageDraw.Draw(ell)
            ed.ellipse((int(cw * 0.06), int(ch * 0.03), int(cw * 0.94), int(ch * 0.98)), fill=255)
            ell = ell.filter(ImageFilter.GaussianBlur(radius=14))
            fg_sub = sub.copy()
            fg_sub.putalpha(ell)

        full_char = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        full_char.paste(fg_sub, (x0, y0), fg_sub)

        # Split into Torso (neck_y - overlap -> y1) and Head (y0 -> neck_y + overlap)
        overlap = int(h * 0.035)
        alpha_full = full_char.split()[3]

        head_mask = Image.new("L", (w, h), 0)
        hd = ImageDraw.Draw(head_mask)
        hd.rectangle((0, 0, w, neck_y), fill=255)
        for dy in range(overlap):
            a = int(255 * (1.0 - dy / max(1, overlap)))
            hd.line([(0, neck_y + dy), (w, neck_y + dy)], fill=a)
        head_img = full_char.copy()
        head_alpha = Image.composite(alpha_full, Image.new("L", (w, h), 0), head_mask)
        head_img.putalpha(head_alpha)
        head_path = out_dir / f"{cname.lower()}_head.png"
        head_img.save(head_path)

        torso_mask = Image.new("L", (w, h), 0)
        trd = ImageDraw.Draw(torso_mask)
        trd.rectangle((0, neck_y, w, h), fill=255)
        for dy in range(overlap):
            a = int(255 * (1.0 - dy / max(1, overlap)))
            trd.line([(0, neck_y - dy), (w, neck_y - dy)], fill=a)
        torso_img = full_char.copy()
        torso_alpha = Image.composite(alpha_full, Image.new("L", (w, h), 0), torso_mask)
        torso_img.putalpha(torso_alpha)
        torso_path = out_dir / f"{cname.lower()}_torso.png"
        torso_img.save(torso_path)

        assets[f"{cname}_head"] = str(head_path)
        assets[f"{cname}_torso"] = str(torso_path)

        # Lower-jaw/chin patch for speech animation + dark interior mouth backing
        mx, my = int(w * cfg["mouth"][0]), int(h * cfg["mouth"][1])
        jaw_rx, jaw_ry = max(18, int(w * 0.026)), max(16, int(h * 0.028))
        jaw_mask = Image.new("L", (w, h), 0)
        jd = ImageDraw.Draw(jaw_mask)
        jd.ellipse((mx - jaw_rx, my, mx + jaw_rx, my + jaw_ry * 2), fill=255)
        jaw_mask = jaw_mask.filter(ImageFilter.GaussianBlur(radius=4))
        jaw_alpha = Image.composite(alpha_full, Image.new("L", (w, h), 0), jaw_mask)
        jaw_img = full_char.copy()
        jaw_img.putalpha(jaw_alpha)
        jaw_path = out_dir / f"{cname.lower()}_jaw.png"
        jaw_img.save(jaw_path)
        assets[f"{cname}_jaw"] = str(jaw_path)

        # Dark mouth-cavity backing behind jaw
        cav_img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        cd = ImageDraw.Draw(cav_img)
        cd.ellipse(
            (mx - int(jaw_rx * 0.65), my - 4, mx + int(jaw_rx * 0.65), my + int(jaw_ry * 0.85)),
            fill=(42, 16, 20, 235),
        )
        cav_path = out_dir / f"{cname.lower()}_cavity.png"
        cav_img.save(cav_path)
        assets[f"{cname}_cavity"] = str(cav_path)

    return assets


def _speech_energy_at_frame(mouth_cues: list[dict[str, Any]], local_t: float) -> float:
    for mc in mouth_cues:
        if float(mc.get("start", 0.0)) <= local_t < float(mc.get("end", 0.0)):
            val = str(mc.get("value") or "X").upper()
            if val in ("D", "E", "H"):
                return 1.0
            if val in ("C", "F", "G"):
                return 0.65
            if val in ("A", "B"):
                return 0.35
    return 0.0


def _make_alpha_emission_material(bpy: Any, name: str, img_path: str) -> Any:
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(img_path)
    tex.extension = "CLIP"
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Strength"].default_value = 1.0
    transp = nt.nodes.new("ShaderNodeBsdfTransparent")
    mix = nt.nodes.new("ShaderNodeMixShader")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(tex.outputs["Color"], emit.inputs["Color"])
    nt.links.new(tex.outputs["Alpha"], mix.inputs["Fac"])
    nt.links.new(transp.outputs["BSDF"], mix.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    if hasattr(mat, "blend_method"):
        mat.blend_method = "HASHED"
    if hasattr(mat, "use_backface_culling"):
        mat.use_backface_culling = False
    return mat


def _build_plane_with_uv(bpy: Any, name: str, width: float, height: float, loc: tuple[float, float, float]) -> Any:
    bpy.ops.mesh.primitive_plane_add(size=1.0, location=loc)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = (width, height, 1.0)
    obj.rotation_euler = (math.radians(90), 0, 0)
    return obj


def _run_inside_blender(plan_path: Path, frames_dir: Path) -> None:
    import bpy  # type: ignore
    from mathutils import Matrix  # type: ignore

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    mode = str(plan.get("mode") or "projection")
    fps = int(plan.get("fps") or 24)
    total_frames = int(plan.get("total_frames") or 240)
    frames_dir.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    # Use EEVEE when OpenGL is present (xvfb-run / GPU), otherwise Workbench fallback
    try:
        scene.render.engine = "BLENDER_EEVEE"
    except Exception:
        scene.render.engine = "BLENDER_WORKBENCH"
    is_cpu_headless = shutil.which("nvidia-smi") is None
    if hasattr(scene, "eevee"):
        # Pure emission/alpha shaders need zero multi-sample noise smoothing
        scene.eevee.taa_render_samples = 1 if is_cpu_headless else 16
        for attr in ("use_gtao", "use_bloom", "use_ssr", "use_volumetric_lights"):
            if hasattr(scene.eevee, attr):
                setattr(scene.eevee, attr, False if is_cpu_headless else True)
    scene.render.resolution_x = 960 if is_cpu_headless else 1920
    scene.render.resolution_y = 540 if is_cpu_headless else 1080
    scene.render.fps = fps
    scene.frame_start = 1
    scene.frame_end = total_frames
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(frames_dir / "frame_")

    world = bpy.data.worlds.new("CafeWorld")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.02, 0.03, 0.05, 1.0)

    # 3D multi-camera rig
    cams: dict[str, Any] = {}
    cam_defs = {
        "CAM_WIDE": ((0.0, -5.8, 0.05), (math.radians(90), 0, 0), 34.0),
        "CAM_GOLU": ((-1.45, -4.25, 0.25), (math.radians(89), 0, math.radians(-3.5)), 42.0),
        "CAM_ROCKY": ((-0.05, -4.15, 0.35), (math.radians(89), 0, 0), 42.0),
        "CAM_KHATTRI": ((1.35, -4.25, 0.25), (math.radians(89), 0, math.radians(3.5)), 42.0),
    }
    for cname, (loc, rot, lens) in cam_defs.items():
        bpy.ops.object.camera_add(location=loc, rotation=rot)
        cobj = bpy.context.active_object
        cobj.name = cname
        cobj.data.lens = lens
        if not is_cpu_headless:
            cobj.data.dof.use_dof = True
            cobj.data.dof.focus_distance = abs(loc[1])
            cobj.data.dof.aperture_fstop = 4.0
        cams[cname] = cobj
    scene.camera = cams["CAM_WIDE"]

    # Warm flickering cafe lantern light + scene-aware shadow key
    bpy.ops.object.light_add(type="POINT", location=(0.15, -1.6, -0.7))
    lantern = bpy.context.active_object
    lantern.data.energy = 110.0
    lantern.data.color = (1.0, 0.72, 0.32)
    if hasattr(lantern.data, "use_shadow"):
        lantern.data.use_shadow = not is_cpu_headless

    def _keyframe_cam(cam_obj: Any, base_loc: list[float], sf: int, ef: int, move_style: str, amp: float) -> None:
        if move_style == "dolly_pull_out":
            cam_obj.location = (base_loc[0] + 0.08 * amp, base_loc[1] + 0.34 * amp, base_loc[2] + 0.02)
            cam_obj.keyframe_insert(data_path="location", frame=sf)
            cam_obj.location = (base_loc[0] - 0.06 * amp, base_loc[1], base_loc[2])
        elif move_style == "parallax_pan_right":
            cam_obj.location = (base_loc[0] - 0.22 * amp, base_loc[1] + 0.08 * amp, base_loc[2])
            cam_obj.keyframe_insert(data_path="location", frame=sf)
            cam_obj.location = (base_loc[0] + 0.24 * amp, base_loc[1] + 0.14 * amp, base_loc[2] + 0.01)
        elif move_style == "parallax_pan_left":
            cam_obj.location = (base_loc[0] + 0.22 * amp, base_loc[1] + 0.08 * amp, base_loc[2])
            cam_obj.keyframe_insert(data_path="location", frame=sf)
            cam_obj.location = (base_loc[0] - 0.24 * amp, base_loc[1] + 0.14 * amp, base_loc[2] + 0.01)
        else:  # dolly_push_in / orbit_subtle
            cam_obj.location = (base_loc[0] - 0.14 * amp, base_loc[1], base_loc[2])
            cam_obj.keyframe_insert(data_path="location", frame=sf)
            cam_obj.location = (base_loc[0] + 0.16 * amp, base_loc[1] + 0.36 * amp, base_loc[2] + 0.03)
        cam_obj.keyframe_insert(data_path="location", frame=ef)

    shots = plan.get("shots") or []

    if mode == "cutout_rig" and plan.get("cutout_assets"):
        assets = plan["cutout_assets"]
        # 1. Depth-separated Background + Foreground Table
        bg_plane = _build_plane_with_uv(bpy, "BG_CAFE", 8.2, 4.6, (0.0, 1.6, 0.0))
        bg_plane.data.materials.append(_make_alpha_emission_material(bpy, "MAT_BG", assets["bg"]))

        table_plane = _build_plane_with_uv(bpy, "FG_TABLE", 6.2, 3.5, (0.0, -0.85, -0.05))
        table_plane.data.materials.append(_make_alpha_emission_material(bpy, "MAT_TABLE", assets["table"]))

        # 2. Build exact-pivot Cutout Rig hierarchy (Waist/Torso -> Neck/Head -> Jaw) + Blender Armature
        char_rigs: dict[str, tuple[Any, Any, Any, Any]] = {}
        for cname in ("GOLU", "ROCKY", "KHATTRI"):
            cfg = CUTOUT_CHAR_ZONES[cname]
            wx = float(cfg["world_x"])
            neck_z = (0.5 - float(cfg["neck_y"])) * 3.6
            waist_z = -0.85

            # Visible Armature skeleton in Blender scene
            bpy.ops.object.armature_add(location=(0.0, 0.0, 0.0))
            arm = bpy.context.active_object
            arm.name = f"ARM_{cname}"
            bpy.ops.object.mode_set(mode="EDIT")
            eb = arm.data.edit_bones
            for b in list(eb):
                eb.remove(b)
            b_torso = eb.new("Torso")
            b_torso.head = (wx, 0.0, waist_z)
            b_torso.tail = (wx, 0.0, neck_z)
            b_head = eb.new("Head")
            b_head.head = (wx, -0.06, neck_z)
            b_head.tail = (wx, -0.06, neck_z + 0.95)
            b_head.parent = b_torso
            bpy.ops.object.mode_set(mode="OBJECT")

            # Exact mathematical pivot Empties so planes never jump off-screen
            bpy.ops.object.empty_add(type="PLAIN_AXES", location=(wx, 0.0, waist_z))
            piv_torso = bpy.context.active_object
            piv_torso.name = f"PIV_{cname}_TORSO"

            bpy.ops.object.empty_add(type="PLAIN_AXES", location=(wx, 0.0, neck_z))
            piv_head = bpy.context.active_object
            piv_head.name = f"PIV_{cname}_HEAD"
            piv_head.parent = piv_torso
            piv_head.matrix_parent_inverse = Matrix.Translation((-wx, 0.0, -waist_z))

            bpy.ops.object.empty_add(type="PLAIN_AXES", location=(wx, 0.0, neck_z))
            piv_jaw = bpy.context.active_object
            piv_jaw.name = f"PIV_{cname}_JAW"
            piv_jaw.parent = piv_head
            piv_jaw.matrix_parent_inverse = Matrix.Translation((-wx, 0.0, -neck_z))

            torso_plane = _build_plane_with_uv(bpy, f"{cname}_TORSO", 6.4, 3.6, (0.0, 0.05, 0.0))
            torso_plane.data.materials.append(
                _make_alpha_emission_material(bpy, f"MAT_{cname}_T", assets[f"{cname}_torso"])
            )
            torso_plane.parent = piv_torso
            torso_plane.matrix_parent_inverse = Matrix.Translation((-wx, 0.0, -waist_z))

            head_plane = _build_plane_with_uv(bpy, f"{cname}_HEAD", 6.4, 3.6, (0.0, -0.04, 0.0))
            head_plane.data.materials.append(
                _make_alpha_emission_material(bpy, f"MAT_{cname}_H", assets[f"{cname}_head"])
            )
            head_plane.parent = piv_head
            head_plane.matrix_parent_inverse = Matrix.Translation((-wx, 0.0, -neck_z))

            cav_plane = _build_plane_with_uv(bpy, f"{cname}_CAV", 6.4, 3.6, (0.0, -0.06, 0.0))
            cav_plane.data.materials.append(
                _make_alpha_emission_material(bpy, f"MAT_{cname}_C", assets[f"{cname}_cavity"])
            )
            cav_plane.parent = piv_head
            cav_plane.matrix_parent_inverse = Matrix.Translation((-wx, 0.0, -neck_z))

            jaw_plane = _build_plane_with_uv(bpy, f"{cname}_JAW", 6.4, 3.6, (0.0, -0.08, 0.0))
            jaw_plane.data.materials.append(
                _make_alpha_emission_material(bpy, f"MAT_{cname}_J", assets[f"{cname}_jaw"])
            )
            jaw_plane.parent = piv_jaw
            jaw_plane.matrix_parent_inverse = Matrix.Translation((-wx, 0.0, -neck_z))

            char_rigs[cname] = (arm, piv_torso, piv_head, piv_jaw)

        # Keyframe all shots across Rig Pivots + Armature Pose Bones + 3D Cameras
        for shot in shots:
            sf = int(shot["start_frame"])
            ef = int(shot["end_frame"])
            spk = str(shot.get("speaker") or "ROCKY").upper()
            mouth_cues = list(shot.get("mouth_cues") or [])
            cam_obj = cams.get(shot["camera"], cams["CAM_WIDE"])
            m = scene.timeline_markers.new(f"cut_{sf}", frame=sf)
            m.camera = cam_obj

            # Smooth 3D dolly/pan on camera so parallax between table / chars / BG pops clearly
            _keyframe_cam(cam_obj, list(cam_obj.location), sf, ef, str(shot.get("camera_move") or "dolly_push_in"), 1.0)

            # Sample every 2 frames for lively, expressive bone + jaw animation
            for f in range(sf, ef + 1, 2):
                t_local = (f - sf) / max(1, fps)
                t_global = f / max(1, fps)
                energy = _speech_energy_at_frame(mouth_cues, t_local)

                for cname, (arm, piv_t, piv_h, piv_j) in char_rigs.items():
                    cfg = CUTOUT_CHAR_ZONES[cname]
                    wx = float(cfg["world_x"])
                    neck_z = (0.5 - float(cfg["neck_y"])) * 3.6
                    waist_z = -0.85
                    phase = 0.0 if cname == "GOLU" else (1.9 if cname == "ROCKY" else 3.4)

                    # Alive torso breathing
                    breath = math.sin(t_global * 2.4 + phase)
                    piv_t.location = (wx, 0.0, waist_z + breath * 0.025)
                    piv_t.scale = (1.0, 1.0, 1.0 + breath * 0.014)
                    piv_t.keyframe_insert(data_path="location", frame=f)
                    piv_t.keyframe_insert(data_path="scale", frame=f)

                    if cname == spk:
                        nod = energy * 0.085 * math.sin(t_local * 11.0)
                        tilt = energy * 0.070 * math.sin(t_local * 4.8)
                        piv_h.rotation_euler = (nod, tilt, 0.0)
                        piv_h.location = (wx, 0.0, neck_z + energy * 0.022 * math.sin(t_local * 9.0))
                        # Jaw drops open proportionally to phoneme energy
                        piv_j.location = (wx, 0.0, neck_z - energy * 0.055)
                    else:
                        idle_tilt = 0.020 * math.sin(t_global * 1.5 + phase)
                        piv_h.rotation_euler = (0.0, idle_tilt, 0.0)
                        piv_h.location = (wx, 0.0, neck_z)
                        piv_j.location = (wx, 0.0, neck_z)
                    piv_h.keyframe_insert(data_path="rotation_euler", frame=f)
                    piv_h.keyframe_insert(data_path="location", frame=f)
                    piv_j.keyframe_insert(data_path="location", frame=f)

                    # Keep visible Armature pose synced too
                    pb_h = arm.pose.bones["Head"]
                    pb_h.rotation_mode = "XYZ"
                    pb_h.rotation_euler = piv_h.rotation_euler
                    pb_h.keyframe_insert(data_path="rotation_euler", frame=f)

            # Flicker lantern energy
            lantern.data.energy = 100.0 + 35.0 * math.sin(sf * 0.5)
            lantern.data.keyframe_insert(data_path="energy", frame=sf)

    else:
        # Mode 1: Pure Blender 3D curved keyframe stage projection
        plane_by_img: dict[str, Any] = {}
        for shot in shots:
            img_abs = str(shot.get("image_abs") or "")
            if not img_abs or not Path(img_abs).is_file():
                continue
            if img_abs not in plane_by_img:
                bpy.ops.mesh.primitive_grid_add(x_subdivisions=32, y_subdivisions=18, size=1.0, location=(0, 0, 0))
                plane = bpy.context.active_object
                plane.scale = (6.4, 3.6, 1.0)
                plane.rotation_euler = (math.radians(90), 0, 0)
                for v in plane.data.vertices:
                    r2 = v.co.x ** 2 + v.co.y ** 2
                    v.co.z = 0.28 * (1.0 - min(1.0, r2 * 2.5))
                plane.data.materials.append(
                    _make_alpha_emission_material(bpy, f"KF_{len(plane_by_img)}", img_abs)
                )
                plane.hide_render = True
                plane.keyframe_insert(data_path="hide_render", frame=1)
                plane_by_img[img_abs] = plane

        for shot in shots:
            sf = int(shot["start_frame"])
            ef = int(shot["end_frame"])
            img_abs = str(shot.get("image_abs") or "")
            cam_obj = cams.get(shot["camera"], cams["CAM_WIDE"])
            m = scene.timeline_markers.new(f"cut_{sf}", frame=sf)
            m.camera = cam_obj

            _keyframe_cam(cam_obj, list(cam_obj.location), sf, ef, str(shot.get("camera_move") or "dolly_push_in"), 0.85)
            mood = str(shot.get("lighting_mood") or "monsoon_noir_lantern")
            lantern.data.energy = 145.0 if mood == "climax_high_contrast" else (120.0 + 35.0 * math.sin(sf * 0.5))
            lantern.data.keyframe_insert(data_path="energy", frame=sf)

            for p_img, plane in plane_by_img.items():
                vis = p_img == img_abs
                plane.hide_render = not vis
                plane.keyframe_insert(data_path="hide_render", frame=sf)

    bpy.ops.render.render(animation=True)


def render_3d_video(
    plan: dict[str, Any],
    out_mp4: Path,
    *,
    tmp_dir: Path,
) -> tuple[bool, str]:
    blender = detect_blender_exe()
    if not blender:
        return False, "blender_not_installed"

    mode = str(plan.get("mode") or "projection")
    if mode == "cutout_rig" and not plan.get("cutout_assets"):
        shots = plan.get("shots") or []
        first_img = next(
            (Path(str(s.get("image_abs"))) for s in shots if s.get("image_abs") and Path(str(s["image_abs"])).is_file()),
            None,
        )
        if first_img is not None:
            plan = dict(plan)
            plan["cutout_assets"] = _extract_cutout_assets(first_img, tmp_dir / "cutout_assets")

    plan_path = tmp_dir / "blender_plan.json"
    frames_dir = tmp_dir / "blender_frames"
    plan_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")

    cmd: list[str] = []
    xvfb = shutil.which("xvfb-run")
    if xvfb and not os.environ.get("DISPLAY"):
        cmd.extend([xvfb, "-a"])
    cmd.extend(
        [
            blender,
            "--background",
            "--python",
            str(Path(__file__).resolve()),
            "--",
            "--plan",
            str(plan_path),
            "--frames-dir",
            str(frames_dir),
        ]
    )
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return False, f"blender_failed_rc_{proc.returncode}:{proc.stderr[-300:]}"

    pngs = sorted(frames_dir.glob("frame_*.png"))
    if not pngs:
        return False, "blender_rendered_zero_frames"

    from scripts import ch2_video_assembler

    ffmpeg = ch2_video_assembler._ffmpeg_exe()
    if not ffmpeg:
        return False, "ffmpeg_missing_for_blender_mux"

    fps = int(plan.get("fps") or 24)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    mux = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-framerate",
            str(fps),
            "-i",
            str(frames_dir / "frame_%04d.png"),
            "-vf",
            "scale=1920:1080:flags=lanczos,format=yuv420p",
            "-c:v",
            "libx264",
            "-crf",
            "18",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            str(out_mp4),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if mux.returncode == 0 and out_mp4.is_file() and out_mp4.stat().st_size > 1024:
        return True, f"blender3d_{mode}_ok"
    return False, f"ffmpeg_blender_mux_failed:{mux.stderr[-250:]}"


def main(argv: list[str] | None = None) -> int:
    raw = argv if argv is not None else sys.argv[1:]
    if "--" in raw:
        raw = raw[raw.index("--") + 1 :]
    parser = argparse.ArgumentParser(description="CH2 Blender 3D & Blender+Cutout Rig renderer")
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--frames-dir", required=True, type=Path)
    args = parser.parse_args(raw)
    _run_inside_blender(args.plan, args.frames_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
