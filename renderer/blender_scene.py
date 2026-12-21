"""Trusted Blender script. No input-controlled expressions or code execution."""
import bpy, math, sys
from pathlib import Path
out = Path(sys.argv[sys.argv.index('--')+1]);out.mkdir(parents=True,exist_ok=True)
count = int(sys.argv[sys.argv.index('--')+2]);assert 1<=count<=12
bpy.ops.wm.read_factory_settings(use_empty=True)
scene=bpy.context.scene
scene.render.engine='BLENDER_WORKBENCH'
scene.render.resolution_x=1280;scene.render.resolution_y=720;scene.render.resolution_percentage=100
scene.display.shading.light='STUDIO';scene.display.shading.color_type='OBJECT';scene.display.shading.show_shadows=True
scene.display.shading.background_type='WORLD';scene.world=bpy.data.worlds.new('Background');scene.world.color=(.025,.03,.07)
bpy.ops.object.camera_add(location=(8,-10,7),rotation=(math.radians(61),0,math.radians(39)))
scene.camera=bpy.context.object;scene.camera.data.type='ORTHO';scene.camera.data.ortho_scale=11
objects=[]
for i in range(8):
    bpy.ops.mesh.primitive_cube_add(size=1,location=(2.8+(i%3)*.9,(i//3)*.9-1,0))
    obj=bpy.context.object;obj.color=(.12+.07*i,.4+.05*(i%3),.8,1);objects.append(obj)
    bevel=obj.modifiers.new('bevel','BEVEL');bevel.width=.1;bevel.segments=3
for j in range(count):
    for i,obj in enumerate(objects):
        obj.location.z=.2+.4*math.sin(j*.8+i*.7); obj.rotation_euler.z=.12*j+i*.16
    scene.render.filepath=str(out/f'background-{j:02}.png');scene.render.image_settings.file_format='PNG'
    bpy.ops.render.render(write_still=True)
