import math
import os
import sys

import bpy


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

OUTFIT_COLORS = {
    "dadi": (0.87, 0.22, 0.38),
    "dada": (0.20, 0.42, 0.72),
    "mummy": (0.20, 0.62, 0.38),
    "pinky": (1.00, 0.35, 0.58),
    "papa": (0.16, 0.30, 0.52),
    "chintu": (0.12, 0.62, 0.86),
    "bobo": (1.00, 0.74, 0.05),
}


def reset():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)


def add_world():
    world = bpy.context.scene.world
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.12, 0.10, 0.16, 1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.9


def import_model(character):
    path = os.path.join(BASE, CAST_MODELS[character])
    bpy.ops.import_scene.gltf(filepath=path)
    imported = list(bpy.context.selected_objects)
    if not imported:
        raise RuntimeError(f"GLB import returned no objects: {path}")
    return imported


def frame_model(objects):
    all_points = []
    for obj in objects:
        if obj.type == "MESH":
            all_points.extend([obj.matrix_world @ Vector(corner) for corner in obj.bound_box])
    if not all_points:
        return
    mins = Vector((min(p.x for p in all_points), min(p.y for p in all_points), min(p.z for p in all_points)))
    maxs = Vector((max(p.x for p in all_points), max(p.y for p in all_points), max(p.z for p in all_points)))
    center = (mins + maxs) * 0.5
    size = max(maxs.x - mins.x, maxs.y - mins.y, maxs.z - mins.z)
    for obj in objects:
        obj.location -= center
    scale = 5.2 / max(size, 0.001)
    for obj in objects:
        obj.scale *= scale


def find_armature(objects):
    return next((obj for obj in objects if obj.type == "ARMATURE"), None)


def apply_idle_or_animation(armature):
    if not armature or not armature.animation_data:
        return
    actions = bpy.data.actions
    if not actions:
        return
    preferred = ("Idle", "Standing", "Talk", "Victory")
    action = next((actions[name] for name in preferred if name in actions), actions[0])
    armature.animation_data.action = action
    bpy.context.scene.frame_set(int(action.frame_range[1] // 2))


def set_camera():
    bpy.ops.object.camera_add(location=(0, -8.5, 3.0))
    camera = bpy.context.object
    camera.name = "Camera"
    camera.data.lens = 58
    camera.data.dof.use_dof = True
    camera.data.dof.focus_distance = 11
    target = Vector((0, 0, 0))
    direction = target - camera.location
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.camera = camera


def add_lighting():
    bpy.ops.object.light_add(type="AREA", location=(-4, -5, 8))
    key = bpy.context.object
    key.data.energy = 2200
    key.data.shape = "RECTANGLE"
    key.data.size = 5
    key.data.use_shadow = True
    bpy.ops.object.light_add(type="AREA", location=(5, -2, 5))
    fill = bpy.context.object
    fill.data.energy = 1400
    fill.data.shape = "DISK"
    fill.data.size = 4
    bpy.ops.object.light_add(type="AREA", location=(0, 3, 7))
    rim = bpy.context.object
    rim.data.energy = 1800
    rim.data.shape = "DISK"
    rim.data.size = 3


def add_floor():
    mat = bpy.data.materials.new("Floor")
    mat.diffuse_color = (0.035, 0.025, 0.055, 1)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.035, 0.025, 0.055, 1)
    bpy.ops.mesh.primitive_plane_add(size=30, location=(0, 0, -2.75))
    floor = bpy.context.object
    floor.data.materials.append(mat)


def configure(output):
    scene = bpy.context.scene
    engines = {item.identifier for item in scene.render.bl_rna.properties["engine"].enum_items}
    scene.render.engine = next(
        engine for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE") if engine in engines
    )
    scene.render.resolution_x = 700
    scene.render.resolution_y = 700
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.film_transparent = True
    looks = {item.identifier for item in scene.view_settings.bl_rna.properties["look"].enum_items}
    preferred_looks = ("AgX - Medium High Contrast", "Medium High Contrast", "AgX")
    look = next((name for name in preferred_looks if name in looks), None)
    if look:
        scene.view_settings.look = look
    scene.render.filepath = output


def main():
    character = arg("character", "dadi")
    emotion = arg("emotion", "happy")
    output = arg("output", os.path.join(os.getcwd(), "output", f"{character}-glb-3d.png"))
    os.makedirs(os.path.dirname(output), exist_ok=True)
    reset()
    add_world()
    objects = import_model(character)
    frame_model(objects)
    apply_idle_or_animation(find_armature(objects))
    set_camera()
    add_lighting()
    add_floor()
    configure(output)
    bpy.ops.render.render(write_still=True)
    print("GLB 3D preview:", output)


from mathutils import Vector

main()
