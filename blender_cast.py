"""Procedural 3D cast renderer for Bobomate Shorts.

Run through Blender in background mode:
blender --background --python blender_cast.py -- --character dadi --emotion happy --output preview.png
"""

import math
import os
import shutil
import sys

import bpy
from mathutils import Vector


def arg(name, default=None):
    argv = sys.argv
    if "--" not in argv:
        return default
    args = argv[argv.index("--") + 1:]
    for i, value in enumerate(args):
        if value == f"--{name}" and i + 1 < len(args):
            return args[i + 1]
    return default


CHARACTERS = {
    "bobo": ("Bobo", (1.00, 0.74, 0.05), (1.00, 0.90, 0.25), "none"),
    "dadi": ("Dadi", (0.91, 0.65, 0.48), (0.87, 0.22, 0.38), "bun"),
    "dada": ("Dada", (0.82, 0.57, 0.38), (0.20, 0.42, 0.72), "topi"),
    "chintu": ("Chintu", (1.00, 0.75, 0.52), (0.12, 0.62, 0.86), "spiky"),
    "pinky": ("Pinky", (1.00, 0.78, 0.58), (1.00, 0.35, 0.58), "pigtails"),
    "mummy": ("Mummy", (0.92, 0.70, 0.54), (0.20, 0.62, 0.38), "bun"),
    "papa": ("Papa", (0.84, 0.58, 0.38), (0.16, 0.30, 0.52), "hair"),
}


def reset_scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for datablocks in (
        bpy.data.meshes,
        bpy.data.curves,
        bpy.data.materials,
        bpy.data.cameras,
        bpy.data.lights,
    ):
        for block in list(datablocks):
            if block.users == 0:
                datablocks.remove(block)


def material(name, color, metallic=0.0, roughness=0.38):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color, 1)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    return mat


def sphere(name, location, scale, mat, smooth=True):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, location=location)
    obj = bpy.context.object
    obj.name = name
    obj.scale = scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if smooth:
        for poly in obj.data.polygons:
            poly.use_smooth = True
    obj.data.materials.append(mat)
    return obj


def cylinder(name, location, radius, depth, mat, vertices=32):
    bpy.ops.mesh.primitive_cylinder_add(vertices=vertices, radius=radius, depth=depth, location=location)
    obj = bpy.context.object
    obj.name = name
    obj.data.materials.append(mat)
    for poly in obj.data.polygons:
        poly.use_smooth = True
    return obj


def torus(name, location, major_radius, minor_radius, mat, rotation=(0, 0, 0)):
    bpy.ops.mesh.primitive_torus_add(
        major_radius=major_radius,
        minor_radius=minor_radius,
        major_segments=48,
        minor_segments=12,
        location=location,
        rotation=rotation,
    )
    obj = bpy.context.object
    obj.name = name
    obj.data.materials.append(mat)
    return obj
    return obj


def mouth_curve(name, mat):
    data = bpy.data.curves.new(name, "CURVE")
    data.dimensions = "3D"
    data.bevel_depth = 0.045
    data.bevel_resolution = 4
    spline = data.splines.new("BEZIER")
    spline.bezier_points.add(4)
    for point, co in zip(
        spline.bezier_points,
        ((-0.52, -1.34, 2.82), (-0.28, -1.38, 2.62), (0, -1.39, 2.56),
         (0.28, -1.38, 2.62), (0.52, -1.34, 2.82)),
    ):
        point.co = co
        point.handle_left_type = "AUTO"
        point.handle_right_type = "AUTO"
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(mat)
    return obj


def add_camera_and_lights():
    bpy.ops.object.camera_add(location=(0, -11, 4.1))
    camera = bpy.context.object
    camera.name = "Camera"
    camera.rotation_euler = (math.radians(77), 0, 0)
    bpy.context.scene.camera = camera

    bpy.ops.object.light_add(type="AREA", location=(-5, -6, 9))
    key = bpy.context.object
    key.name = "Key"
    key.data.energy = 850
    key.data.shape = "RECTANGLE"
    key.data.size = 5
    key.data.size_y = 3

    bpy.ops.object.light_add(type="AREA", location=(5, -2, 6))
    fill = bpy.context.object
    fill.name = "Fill"
    fill.data.energy = 420
    fill.data.shape = "DISK"
    fill.data.size = 4

    bpy.ops.object.light_add(type="POINT", location=(0, -4, 2))
    rim = bpy.context.object
    rim.name = "Rim"
    rim.data.energy = 500


def build_character(character, emotion):
    name, skin_color, outfit_color, hair_style = CHARACTERS.get(character, CHARACTERS["bobo"])
    skin = material("Skin", skin_color)
    outfit = material("Outfit", outfit_color)
    hair = material("Hair", (0.08, 0.055, 0.04), roughness=0.55)
    white = material("EyeWhite", (0.94, 0.94, 0.90), roughness=0.25)
    iris = material("Iris", (0.10, 0.26, 0.38), roughness=0.20)
    mouth = material("Mouth", (0.30, 0.025, 0.055), roughness=0.32)
    pink = material("MouthInside", (0.95, 0.32, 0.42), roughness=0.42)

    # Rounded 3D head and torso.
    sphere("Head", (0, 0, 3.2), (1.55, 1.25, 1.65), skin)
    sphere("Torso", (0, 0.05, 1.15), (1.65, 1.05, 1.45), outfit)
    cylinder("Neck", (0, 0, 2.05), 0.58, 0.50, skin)

    # Arms and hands.
    for side in (-1, 1):
        arm = cylinder("Arm", (side * 1.75, -0.02, 1.45), 0.38, 1.75, skin)
        arm.rotation_euler[1] = math.radians(side * 55)
        sphere("Hand", (side * 2.12, -0.12, 1.05), (0.43, 0.38, 0.43), skin)

    # Eyes are glossy 3D spheres with pupils.
    for side in (-1, 1):
        sphere("EyeWhite", (side * 0.58, -1.18, 3.48), (0.48, 0.19, 0.58), white)
        sphere("Iris", (side * 0.58, -1.38, 3.48), (0.20, 0.08, 0.24), iris)
        sphere("PupilGlint", (side * 0.58 - 0.07, -1.47, 3.61), (0.055, 0.025, 0.055),
               white)

    # Expressive brows and facial features.
    brow_raise = 0.18 if emotion in ("happy", "shocked", "panic") else -0.12
    if emotion == "angry":
        brow_raise = -0.22
    for side in (-1, 1):
        z = 4.25 + brow_raise + (0.10 if side == 1 and emotion == "smug" else 0)
        cube = bpy.ops.mesh.primitive_cube_add(size=1, location=(side * 0.58, -1.30, z))
        brow = bpy.context.object
        brow.name = "Brow"
        brow.scale = (0.50, 0.035, 0.045)
        brow.rotation_euler[1] = math.radians(-12 * side)
        brow.data.materials.append(hair)

    mouth_open = emotion in ("happy", "shocked", "panic")
    open_mouth = sphere("Mouth", (0, -1.31, 2.70), (0.62, 0.10, 0.42), mouth)
    tongue = sphere("Tongue", (0, -1.42, 2.55), (0.38, 0.035, 0.13), pink)
    smile = mouth_curve("Smile", mouth)
    open_mouth.hide_render = not mouth_open
    tongue.hide_render = not mouth_open
    smile.hide_render = mouth_open

    # Simple recognizable hairstyles.
    if hair_style in ("bun", "pigtails"):
        sphere("HairCap", (0, 0.05, 4.28), (1.45, 1.12, 0.40), hair)
        if hair_style == "bun":
            sphere("HairBun", (0.75, 0.55, 4.72), (0.55, 0.55, 0.55), hair)
    elif hair_style == "spiky":
        for i, angle in enumerate((-70, -35, 0, 35, 70)):
            x = math.sin(math.radians(angle)) * 1.10
            z = 4.58 + (0.20 if abs(angle) < 20 else 0)
            cone = bpy.ops.mesh.primitive_cone_add(vertices=24, radius1=0.25, radius2=0,
                                                   depth=1.15, location=(x, -0.15, z))
            spike = bpy.context.object
            spike.name = "HairSpike"
            spike.rotation_euler[1] = math.radians(-angle)
            spike.data.materials.append(hair)
    elif hair_style in ("topi", "hair"):
        sphere("HairCap", (0, 0.02, 4.34), (1.46, 1.12, 0.42), hair)

    if character in ("dadi", "dada", "papa"):
        cylinder("GlassesBridge", (0, -1.48, 3.53), 0.035, 0.40,
                 material("Glass", (0.06, 0.07, 0.08), roughness=0.2))
        for side in (-1, 1):
            torus("Glasses", (side * 0.58, -1.49, 3.52), 0.50, 0.035,
                  material("Glass", (0.06, 0.07, 0.08), roughness=0.2),
                  rotation=(math.radians(90), 0, 0))

    # Floor and world.
    floor_mat = material("Floor", (0.035, 0.025, 0.055), roughness=0.62)
    bpy.ops.mesh.primitive_plane_add(size=30, location=(0, 0, -0.45))
    floor = bpy.context.object
    floor.name = "Floor"
    floor.data.materials.append(floor_mat)
    floor.hide_render = True

    world = bpy.context.scene.world
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.025, 0.018, 0.045, 1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.38
    return open_mouth, tongue, smile


def configure_render(output):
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
    scene.render.resolution_percentage = 100
    looks = {item.identifier for item in scene.view_settings.bl_rna.properties["look"].enum_items}
    preferred_looks = ("AgX - Medium High Contrast", "Medium High Contrast", "AgX")
    look = next((name for name in preferred_looks if name in looks), None)
    if look:
        scene.view_settings.look = look
    scene.render.filepath = output


def main():
    character = arg("character", "bobo")
    emotion = arg("emotion", "happy")
    output = arg("output", os.path.join(os.getcwd(), "output", f"{character}-3d.png"))
    talk_output = arg("talk-output")
    os.makedirs(os.path.dirname(output), exist_ok=True)
    if talk_output:
        os.makedirs(os.path.dirname(talk_output), exist_ok=True)
    reset_scene()
    add_camera_and_lights()
    open_mouth, tongue, smile = build_character(character, emotion)
    configure_render(output)
    bpy.ops.render.render(write_still=True)
    print("3D preview:", output)
    if talk_output:
        if emotion in ("happy", "shocked", "panic"):
            shutil.copyfile(output, talk_output)
        else:
            open_mouth.hide_render = False
            tongue.hide_render = False
            smile.hide_render = True
            bpy.context.scene.render.filepath = talk_output
            bpy.ops.render.render(write_still=True)
        print("3D talking preview:", talk_output)


main()
