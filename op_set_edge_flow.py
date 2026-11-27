import math
import time
import bpy
from bpy.props import IntProperty, FloatProperty, EnumProperty
import bmesh
from . import util

class SetEdgeLoopBase():

    mix: FloatProperty(name="混合", default=1.0, min=0.0, max=1.0, subtype='FACTOR', description="在原始顶点位置与计算后的目标位置之间进行插值")
    
    def get_bm(self, obj):        
        bm = bmesh.from_edit_mesh(obj.data)
        bm.verts.ensure_lookup_table()
        return bm

    def revert_to_intial_positions(self):        
        for obj in self.objects:
            for index, pos in self.intial_vert_positions[obj].items():
                vert = self.bm[obj].verts[index]
                vert.co = pos

    def store_final_positions(self):        
        self.final_vert_positions = {}
        for obj in self.objects:
            self.final_vert_positions[obj] = {}
            for index in self.intial_vert_positions[obj].keys():
                v = self.bm[obj].verts[index]
                p = v.co.copy()            
                self.final_vert_positions[obj][v.index] = p

    def apply_mix(self):             
        if self.mix < 1.0 or (self.mix == 1.0 and self.last_mix < 1.0):
            for obj in self.objects:
                for edgeloop in self.edgeloops[obj]:
                    for vert in edgeloop.verts:
                        a = self.intial_vert_positions[obj][vert.index]
                        b = self.final_vert_positions[obj][vert.index]
                        vert.co = a.lerp(b, self.mix)            
         

    @classmethod
    def poll(cls, context):
        return (
            context.space_data.type == 'VIEW_3D'
            and context.active_object is not None
            and context.active_object.type == "MESH"
            and context.active_object.mode == 'EDIT')

    '''
    The base invoke stores affected objects, bmesh and intial vertex positions.
    The 'redo' calls by the undo system makes the bm invalid - so i have to look it up again...
    The storing of the intial vertex positions should only happen on the intial code path.  
    '''
    def invoke(self, context):
        self.is_invoked = True

        self.last_mix = self.mix
        
        self.intial_vert_positions = {}
        self.final_vert_positions = {}


        self.objects = set(context.selected_editable_objects) if context.selected_editable_objects else set([context.object])
        self.bm = {}
        self.edgeloops = {}
                
        store_intial_positions = not self.intial_vert_positions

        ignore = set()
        for obj in self.objects:
            if obj.mode != 'EDIT':
                ignore.add(obj)
                continue

            bm = self.get_bm(obj)
            edges = [e for e in bm.edges if e.select]
            if len(edges) == 0:
                ignore.add(obj)
                continue

            self.bm[obj] = bm
            edge_loops = util.get_edgeloops(bm, edges)
            self.edgeloops[obj] = edge_loops

            if store_intial_positions:
                self.intial_vert_positions[obj] = {}
                for e in edges:
                    for v in e.verts:
                        if v.index not in self.intial_vert_positions[obj]:
                            p = v.co.copy()
                            p = p.freeze()
                            self.intial_vert_positions[obj][v.index] = p

        self.objects = self.objects - ignore


class SetEdgeFlowOP(bpy.types.Operator, SetEdgeLoopBase):

    bl_idname = "mesh.set_edge_flow"
    bl_label = "设置边流"
    bl_options = {'REGISTER', 'UNDO'}
    bl_description = "根据穿过循环边的相邻网格自动调整曲率以贴合周围曲面\n按住 ALT 点击：复用上次设置"

    blend_mode = (
        ("ABSOLUTE", "绝对顶点数", "", 1),
        ("FACTOR", "比例系数", "", 2),
    )

    blend_type = (
        ("LINEAR", "线性", ""),
        ("SMOOTH", "平滑", ""),
    )   
    
    tension: IntProperty(name="张力", default=180, min=-500, max=500, description="用于控制曲率收紧或外凸的强度")    
    iterations: IntProperty(name="迭代次数", default=8, min=1, soft_max=32, description="重复执行曲率平滑计算的次数（多条相邻循环边时可适当调高）")
    
    blend_mode: bpy.props.EnumProperty(name="过渡模式", items=blend_mode, description="在“按绝对顶点数”和“按整条循环边比例”之间切换两端过渡方式")
    blend_start_int: bpy.props.IntProperty(name="起始过渡", default=0, min=0, description="从循环边起点开始用于平滑过渡到原位置的顶点数")
    blend_end_int: bpy.props.IntProperty(name="结束过渡", default=0, min=0, description="从循环边终点开始用于平滑过渡到原位置的顶点数")
    blend_start_float: bpy.props.FloatProperty(name="起始过渡", default=0.0, min=0.0, max=1.0, subtype='FACTOR', description="从循环边起点开始用于平滑过渡到原位置的长度比例")
    blend_end_float: bpy.props.FloatProperty(name="结束过渡", default=0.0, min=0.0, max=1.0, subtype='FACTOR', description="从循环边终点开始用于平滑过渡到原位置的长度比例")
    blend_type: bpy.props.EnumProperty(name="过渡曲线", items=blend_type, description="用于在调整后位置与未受影响的起点/终点之间过渡的插值曲线")
    
    min_angle : IntProperty(name="最小角度", default=0, min=0, max=180, subtype='FACTOR', description="超过该角度阈值的拐角将被忽略曲率平滑，防止在硬折角处产生异常鼓包")


    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True 
        column = layout.column(align=True)
        
        column.prop(self, "mix")
        column.prop(self, "tension")
        column.prop(self, "iterations")
        column.prop(self, "min_angle")
        column.separator()

        row = column.row()
        row.prop(self, "blend_mode", expand=True)
        
        if self.blend_mode == 'ABSOLUTE':
            column.prop(self, "blend_start_int")
            column.prop(self, "blend_end_int")
        else:
            column.prop(self, "blend_start_float")
            column.prop(self, "blend_end_float")

        row = column.row()
        row.prop(self, "blend_type", expand=True)
             

    def execute(self, context):
     
        if not self.is_invoked:             
            return self.invoke(context, None)

        refresh_positions = self.mix == self.last_mix
        
        if refresh_positions:  
            for obj in self.objects:
                for i in range(self.iterations):
                    for edgeloop in self.edgeloops[obj]:
                        edgeloop.set_flow(tension=self.tension / 100.0,
                                        min_angle=math.radians(self.min_angle))

                for edgeloop in self.edgeloops[obj]:
                    if self.blend_mode == 'ABSOLUTE':
                        start = self.blend_start_int
                        end = self.blend_end_int
                    else:
                        count = len(edgeloop.verts)
                        start = round(count * self.blend_start_float)
                        end = round(count * self.blend_end_float)
                
                    edgeloop.blend_start_end(blend_start=start, blend_end=end, blend_type=self.blend_type)
        
            self.store_final_positions()

        self.apply_mix()

        for obj in self.objects:
            self.bm[obj].normal_update()
            bmesh.update_edit_mesh(obj.data)

        self.last_mix = self.mix
        self.is_invoked = False
        return {'FINISHED'}


    def invoke(self, context, event):
        super(SetEdgeFlowOP, self).invoke(context)
          
        if event and not event.alt:     
            self.mix = 1.0
            self.tension = 180
            self.iterations = 16           
            self.min_angle = 0
            self.blend_start_int = 0
            self.blend_end_int = 0
            self.blend_start_float = 0
            self.blend_end_float = 0

        return self.execute(context)



