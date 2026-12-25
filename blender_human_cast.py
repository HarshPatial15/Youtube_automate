"""
blender_human_cast.py: render the cast as REAL HUMAN characters.

Replaces the old blob look. Loads the rigged Quaternius humans from assets/3d-cast
(CC0 / public domain), recolours their skin, hair and clothing per character, poses
the 23-bone skeleton to act out one emotion, and renders a transparent PNG.

The rigs carry NO facial blend shapes, so the face is deliberately left blank here and
drawn in 2D by faces.py on top of the render. That split is what lets one cached body
sprite serve every mouth position: lip-sync stays per-frame and free, while the
expensive 3D render happens once per (character, emotion, shot).

Alongside each PNG it writes a .json with the head's pixel position and radius, so the
2D face lands exactly on the head at any camera framing.

Run via animator.get_human_sprite(); not meant to be called by hand.
"""
import json
import math
import os
import sys

import bpy
from mathutils import Vector


def arg(name, default=None):
    if "--" not in sys.argv:
        return default
    args = sys.argv[sys.argv.index("--") + 1:]
    for i, value in enumerate(args):
        if value == f"--{name}" and i + 1 < len(args):
            return args[i + 1]
    return default


BASE = os.path.join(os.path.dirname(__file__), "assets", "3d-cast")

CAST_MODELS = {
    "dadi": "OldClassy_Female.glb",
    "dada": "OldClassy_Male.glb",
    "mummy": "Casual_Female.glb",
    "pinky": "Casual2_Female.glb",
    "papa": "Casual_Male.glb",
    "chintu": "Casual2_Male.glb",
    "bobo": "Casual_Bald.glb",
}

# Indian skin / hair / clothing tones, so the family reads as a family.
# (r, g, b) 0-1 linear-ish; Blender base colours.
LOOKS = {
    "dadi":   dict(skin=(0.78, 0.56, 0.40), hair=(0.88, 0.88, 0.90), shirt=(0.85, 0.22, 0.38), pants=(0.40, 0.12, 0.26)),
    "dada":   dict(skin=(0.72, 0.50, 0.34), hair=(0.92, 0.92, 0.93), shirt=(0.92, 0.92, 0.95), pants=(0.30, 0.34, 0.45)),
    "mummy":  dict(skin=(0.80, 0.58, 0.42), hair=(0.12, 0.08, 0.07), shirt=(0.18, 0.60, 0.42), pants=(0.20, 0.30, 0.34)),
    "pinky":  dict(skin=(0.85, 0.64, 0.48), hair=(0.14, 0.09, 0.08), shirt=(1.00, 0.42, 0.62), pants=(0.55, 0.18, 0.38)),
    "papa":   dict(skin=(0.74, 0.52, 0.36), hair=(0.11, 0.08, 0.07), shirt=(0.22, 0.38, 0.62), pants=(0.18, 0.20, 0.28)),
    "chintu": dict(skin=(0.83, 0.61, 0.45), hair=(0.10, 0.07, 0.06), shirt=(0.15, 0.62, 0.86), pants=(0.22, 0.26, 0.38)),
    "bobo":   dict(skin=(0.82, 0.60, 0.44), hair=(0.12, 0.09, 0.08), shirt=(1.00, 0.74, 0.12), pants=(0.32, 0.26, 0.20)),
}

MATERIAL_SLOTS = {
    "skin": ("Skin",),
    "hair": ("Hair",),
    "shirt": ("Shirt", "Belt"),
    "pants": ("Pants", "Material"),
}

# Emotion -> body acting. Rotations are degrees on the pose bone, applied over the
# rest pose. Keys are bone names from the Quaternius rig.
#   head/neck  : tilt and nod carry most of the read at this distance
#   torso/abdomen : lean in (aggressive) or back (recoil)
#   arms       : the gesture itself
POSES = {
    "neutral":  dict(Head=(2, 0, 0), Torso=(0, 0, 0),
                     UpperArm_L=(0, 0, 6), UpperArm_R=(0, 0, -6)),
    "happy":    dict(Head=(-6, 0, 0), Torso=(-3, 0, 0),
                     UpperArm_L=(12, 0, 22), UpperArm_R=(12, 0, -22),
                     LowerArm_L=(26, 0, 0), LowerArm_R=(26, 0, 0)),
    "excited":  dict(Head=(-14, 0, 0), Torso=(-7, 0, 0),
                     UpperArm_L=(105, 0, 26), UpperArm_R=(105, 0, -26),
                     LowerArm_L=(38, 0, 0), LowerArm_R=(38, 0, 0)),
    "proud":    dict(Head=(-11, 0, 0), Torso=(-8, 0, 0), Abdomen=(-4, 0, 0),
                     UpperArm_L=(18, 0, 34), UpperArm_R=(18, 0, -34),
                     LowerArm_L=(74, 0, 0), LowerArm_R=(74, 0, 0)),
    "smug":     dict(Head=(0, 9, -8), Torso=(-4, 0, 4),
                     UpperArm_L=(16, 0, 30), UpperArm_R=(10, 0, -12),
                     LowerArm_L=(80, 0, 0), LowerArm_R=(20, 0, 0)),
    "sly":      dict(Head=(4, 12, -10), Torso=(2, 0, 5),
                     UpperArm_L=(22, 0, 24), UpperArm_R=(8, 0, -10),
                     LowerArm_L=(92, 0, 0), LowerArm_R=(16, 0, 0)),
    "angry":    dict(Head=(3, 0, 0), Torso=(9, 0, 0), Abdomen=(4, 0, 0),
                     UpperArm_L=(30, 0, 18), UpperArm_R=(30, 0, -18),
                     LowerArm_L=(85, 0, 0), LowerArm_R=(85, 0, 0)),
    "shocked":  dict(Head=(-16, 0, 0), Torso=(-12, 0, 0), Abdomen=(-6, 0, 0),
                     UpperArm_L=(58, 0, 40), UpperArm_R=(58, 0, -40),
                     LowerArm_L=(62, 0, 0), LowerArm_R=(62, 0, 0)),
    "panic":    dict(Head=(-18, 0, 6), Torso=(-14, 0, 0),
                     UpperArm_L=(112, 0, 34), UpperArm_R=(112, 0, -34),
                     LowerArm_L=(48, 0, 0), LowerArm_R=(48, 0, 0)),
    "scared":   dict(Head=(-12, 0, 0), Torso=(-16, 0, 0), Abdomen=(-8, 0, 0),
                     UpperArm_L=(58, 0, 24), UpperArm_R=(58, 0, -24),
                     LowerArm_L=(82, 0, 0), LowerArm_R=(82, 0, 0)),
    "sad":      dict(Head=(6, 0, 0), Neck=(2, 0, 0), Torso=(11, 0, 0),
                     UpperArm_L=(-6, 0, 2), UpperArm_R=(-6, 0, -2),
                     LowerArm_L=(14, 0, 0), LowerArm_R=(14, 0, 0)),
    "crying":   dict(Head=(7, 0, 0), Neck=(3, 0, 0), Torso=(14, 0, 0),
                     UpperArm_L=(34, 0, 14), UpperArm_R=(34, 0, -14),
                     LowerArm_L=(88, 0, 0), LowerArm_R=(88, 0, 0)),
    "confused": dict(Head=(2, 16, -12), Neck=(0, 6, 0), Torso=(0, 0, 4),
                     UpperArm_L=(8, 0, 8), UpperArm_R=(48, 0, -30),
                     LowerArm_L=(12, 0, 0), LowerArm_R=(92, 0, 0)),
    "disgust":  dict(Head=(-4, -8, 6), Torso=(-7, 0, -4),
                     UpperArm_L=(40, 0, 26), UpperArm_R=(16, 0, -14),
                     LowerArm_L=(70, 0, 0), LowerArm_R=(24, 0, 0)),
}


def srgb_to_linear(c):
    """Blender base colours are LINEAR. Feeding sRGB values straight in washes the
    model out to near-white, which is what made the first human renders look bleached."""
    return tuple((v / 12.92) if v <= 0.04045 else (((v + 0.055) / 1.055) ** 2.4) for v in c)


def reset():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for block in (bpy.data.meshes, bpy.data.materials, bpy.data.armatures, bpy.data.actions):
        for item in list(block):
            try:
                block.remove(item)
            except Exception:
                pass


def recolour(character):
    """The GLBs ship without textures, so every material renders near-black.
    Give each named material an explicit base colour per character."""
    look = LOOKS.get(character, LOOKS["bobo"])
    wanted = {}
    for key, names in MATERIAL_SLOTS.items():
        for name in names:
            wanted[name.lower()] = look[key]

    for mat in bpy.data.materials:
        base = wanted.get(mat.name.split(".")[0].lower())
        if base is None:
            continue
        mat.use_nodes = True
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is None:
            continue
        bsdf.inputs["Base Color"].default_value = (*srgb_to_linear(base), 1.0)
        if "Roughness" in bsdf.inputs:
            bsdf.inputs["Roughness"].default_value = 0.62
        if "Specular IOR Level" in bsdf.inputs:
            bsdf.inputs["Specular IOR Level"].default_value = 0.25


def blank_face():
    """Hide the model's own eyes and brows (its "Face" material): faces.py draws
    expressive ones instead, and leaving these visible shows as bumps on the skin."""
    for mat in bpy.data.materials:
        if mat.name.split(".")[0].lower() == "face":
            mat.use_nodes = True
            tree = mat.node_tree
            tree.nodes.clear()
            clear = tree.nodes.new("ShaderNodeBsdfTransparent")
            out = tree.nodes.new("ShaderNodeOutputMaterial")
            tree.links.new(clear.outputs[0], out.inputs[0])


def find_action(name):
    action = bpy.data.actions.get(name)
    if action is None:
        action = next((a for a in bpy.data.actions if name.lower() in a.name.lower()), None)
    return action


def apply_pose(emotion, intensity=1.0, base_clip="Idle", phase=0.0):
    """Pose = the rig's own Idle stance + an emotion delta on top.

    The rest pose of these rigs is a T-pose, so rotating bones from rest gives
    scarecrow arms. Starting from the shipped Idle clip gives a natural standing
    human, and the emotion is layered on as a relative rotation in bone space.
    """
    from mathutils import Euler

    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    if arm is None:
        return None
    bpy.context.view_layer.objects.active = arm

    # 1. evaluate the base clip at `phase` (0..1 through the loop) for a live stance
    action = find_action(base_clip)
    if action is not None:
        if arm.animation_data is None:
            arm.animation_data_create()
        arm.animation_data.action = action
        lo, hi = action.frame_range
        frame = lo + (hi - lo) * max(0.0, min(0.999, phase))
        bpy.context.scene.frame_set(int(frame), subframe=float(frame) % 1.0)
        bpy.context.view_layer.update()

    # 2. freeze that stance, then drop the action so nothing overrides our edits
    frozen = {b.name: b.matrix_basis.copy() for b in arm.pose.bones}
    if arm.animation_data:
        arm.animation_data_clear()
    for bone in arm.pose.bones:
        bone.matrix_basis = frozen[bone.name]

    # 3. layer the emotion on as a delta in each bone's own space
    pose = POSES.get(emotion, POSES["neutral"])
    for bone_key, angles in pose.items():
        bone = arm.pose.bones.get(bone_key.replace("_", "."))
        if bone is None:
            continue
        delta = Euler(tuple(math.radians(a * intensity) for a in angles), "XYZ").to_matrix().to_4x4()
        bone.matrix_basis = bone.matrix_basis @ delta
    bpy.context.view_layer.update()
    return arm


def face_anchor():
    """World-space centre and radius of the FACE itself.

    These meshes carry a dedicated "Face" material covering exactly the facial
    plate, so its polygons give an exact anchor -- unlike the Head bone (which sits
    low in the skull) or the silhouette (which long hair and hats distort). The mesh
    is read after armature deformation, so it follows whatever pose we applied.
    """
    deps = bpy.context.evaluated_depsgraph_get()
    best = None
    for obj in bpy.data.objects:
        if obj.type != "MESH" or not obj.data.materials:
            continue
        slots = [i for i, m in enumerate(obj.data.materials)
                 if m and m.name.split(".")[0].lower() == "face"]
        if not slots:
            continue
        eval_obj = obj.evaluated_get(deps)
        mesh = eval_obj.to_mesh()
        try:
            idx = set()
            for poly in mesh.polygons:
                if poly.material_index in slots:
                    idx.update(poly.vertices)
            if not idx:
                continue
            mw = eval_obj.matrix_world
            pts = [mw @ mesh.vertices[v].co for v in idx]
            centre = sum(pts, Vector((0, 0, 0))) / len(pts)
            radius = max((p - centre).length for p in pts)
            best = (centre, radius)
        finally:
            eval_obj.to_mesh_clear()
        if best:
            break
    return best


def head_metrics(arm, scene, cam):
    """Pixel position + radius of the face, so the 2D features register to it."""
    from bpy_extras.object_utils import world_to_camera_view

    rx = scene.render.resolution_x
    ry = scene.render.resolution_y

    anchor = face_anchor()
    if anchor is not None:
        centre, radius = anchor
        co = world_to_camera_view(scene, cam, centre)
        side = world_to_camera_view(scene, cam, centre + Vector((radius, 0, 0)))
        return {
            "head_x": round(co.x * rx, 2),
            "head_y": round((1 - co.y) * ry, 2),
            "head_r": round(max(8.0, abs(side.x - co.x) * rx), 2),
            "source": "face-material",
        }

    # Fallback: the Head bone, if a model has no Face material.
    bone = arm.pose.bones.get("Head") if arm else None
    if bone is None:
        return None
    mw = arm.matrix_world
    head_w = mw @ bone.head
    tail_w = mw @ bone.tail
    centre = (head_w + tail_w) / 2
    co = world_to_camera_view(scene, cam, centre)
    span = (tail_w - head_w).length or 0.25
    side = world_to_camera_view(scene, cam, centre + Vector((span, 0, 0)))
    return {
        "head_x": round(co.x * rx, 2),
        "head_y": round((1 - co.y) * ry, 2),
        "head_r": round(max(8.0, abs(side.x - co.x) * rx), 2),
        "source": "head-bone",
    }


def setup_scene(size, shot, arm):
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.film_transparent = True
    scene.render.resolution_x = scene.render.resolution_y = size
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    try:
        scene.eevee.taa_render_samples = 12
    except Exception:
        pass

    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    for o in meshes:
        for corner in o.bound_box:
            w = o.matrix_world @ Vector(corner)
            lo = Vector((min(lo[i], w[i]) for i in range(3)))
            hi = Vector((max(hi[i], w[i]) for i in range(3)))
    height = max(0.1, hi.z - lo.z)
    feet_z = lo.z

    head_z = hi.z
    if arm is not None and arm.pose.bones.get("Head"):
        head_z = (arm.matrix_world @ arm.pose.bones["Head"].tail).z

    # Frame from the actual mesh bounds instead of guessing a distance -- the first
    # pass cropped every head off. "half" = waist-up dialogue shot (what Shorts
    # needs); "full" = whole body.
    top = hi.z
    if shot == "full":
        view_h = height * 1.12            # whole body + margin
        centre_z = feet_z + height * 0.5
        lens = 62
    else:
        view_h = height * 0.66            # head down to about the waist
        centre_z = top - view_h * 0.46    # bias up so the head is never clipped
        lens = 70

    cam_data = bpy.data.cameras.new("Cam")
    cam_data.lens = lens
    cam_data.sensor_fit = "VERTICAL"
    cam = bpy.data.objects.new("Cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    # distance so that `view_h` world units exactly fill the vertical frame
    half_fov = math.atan((cam_data.sensor_height / 2.0) / cam_data.lens)
    distance = (view_h / 2.0) / math.tan(half_fov)
    cam.location = (0, -distance, centre_z)
    cam.rotation_euler = (math.radians(90), 0, 0)

    key = bpy.data.objects.new("Key", bpy.data.lights.new("Key", type="AREA"))
    key.data.energy = 620
    key.data.size = 7
    key.location = (-3.2, -5.0, head_z + 2.2)
    key.rotation_euler = (math.radians(58), 0, math.radians(-30))
    scene.collection.objects.link(key)

    fill = bpy.data.objects.new("Fill", bpy.data.lights.new("Fill", type="AREA"))
    fill.data.energy = 240
    fill.data.size = 9
    fill.location = (4.0, -4.0, head_z)
    fill.rotation_euler = (math.radians(74), 0, math.radians(46))
    scene.collection.objects.link(fill)

    rim = bpy.data.objects.new("Rim", bpy.data.lights.new("Rim", type="AREA"))
    rim.data.energy = 420
    rim.data.size = 5
    rim.location = (1.6, 4.2, head_z + 1.6)
    rim.rotation_euler = (math.radians(118), 0, math.radians(195))
    scene.collection.objects.link(rim)

    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.30, 0.31, 0.38, 1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.85
    return scene, cam


def render_job(character, emotion, output, shot="half", size=700, frames=1, intensity=1.0,
               clip="Idle"):
    reset()
    path = os.path.join(BASE, CAST_MODELS.get(character, CAST_MODELS["bobo"]))
    bpy.ops.import_scene.gltf(filepath=path)
    recolour(character)
    blank_face()
    arm = apply_pose(emotion, intensity, clip, phase=0.0)
    scene, cam = setup_scene(size, shot, arm)
    meta = head_metrics(arm, scene, cam) or {}
    meta.update(character=character, emotion=emotion, shot=shot, size=size,
                frames=frames, clip=clip, per_frame=[])
    stem, ext = os.path.splitext(output)
    for i in range(frames):
        if frames > 1:
            apply_pose(emotion, intensity, clip, phase=i / float(frames))
        # The head drifts as the body moves, so record the anchor for every frame.
        meta["per_frame"].append(head_metrics(arm, scene, cam) or {})
        scene.render.filepath = output if frames == 1 else f"{stem}-f{i:02d}{ext}"
        bpy.ops.render.render(write_still=True)
    # Written last: its presence means the whole loop finished.
    with open(stem + ".json", "w", encoding="utf-8") as fh:
        json.dump(meta, fh)
    print("HUMAN_RENDER_OK", output)


def main():
    """--jobs FILE renders many poses in one launch. Starting Blender takes ~11s and a
    frame ~0.4s, so one launch per pose would be mostly waiting."""
    with open(arg("jobs"), encoding="utf-8") as fh:
        jobs = json.load(fh)
    for job in jobs:
        render_job(**job)


if __name__ == "__main__":
    main()
