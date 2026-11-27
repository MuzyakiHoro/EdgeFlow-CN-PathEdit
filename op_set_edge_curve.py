import math
import time
import bpy
from bpy.props import BoolProperty, IntProperty, FloatProperty, EnumProperty
import bmesh

from . import op_set_edge_flow

class SetEdgeCurveOP(bpy.types.Operator, op_set_edge_flow.SetEdgeLoopBase):

    bl_idname = "mesh.set_edge_curve"
    bl_label = "设置边曲线"
    bl_options = {'REGISTER', 'UNDO'}
    bl_description = "沿循环边自身方向调整曲率，使其平滑过渡为样条曲线\n按住 ALT 点击：复用上次设置"

    rail_mode = (
        ("ABSOLUTE", "绝对距离", "", 1),
        ("FACTOR", "比例系数", "", 2),
    )

    mix: FloatProperty(name="混合", default=1.0, min=0.0, max=1.0, subtype='FACTOR', description="在原始顶点位置与计算后的目标位置之间进行插值")
    tension : IntProperty(name="张力", default=100, soft_min=-500, soft_max=500, description="用于控制曲线弯曲的紧绷程度")

    use_rail : BoolProperty(name="使用导轨", default=False, description="使用循环边的首尾两条边作为控制柄自定义插值曲率")
    rail_mode: bpy.props.EnumProperty(name="导轨模式", items=rail_mode, default=2, description="在“绝对距离”和“边长比例系数”之间切换导轨长度模式")
    rail_start_width : FloatProperty(name="起始导轨", default=1.0, subtype='DISTANCE', description="设置起点导轨的绝对长度")
    rail_end_width : FloatProperty(name="结束导轨", default=1.0, subtype='DISTANCE', description="设置终点导轨的绝对长度")
    rail_start_factor : FloatProperty(name="起始导轨", default=1.0, soft_min=0.0, soft_max=1.5, subtype='FACTOR', description="设置起点导轨的比例长度")
    rail_end_factor : FloatProperty(name="结束导轨", default=1.0, soft_min=0.0, soft_max=1.5, subtype='FACTOR', description="设置终点导轨的比例长度")
   
    def execute(self, context):
        if not self.is_invoked:        
            return self.invoke(context, None)
        else:
            self.revert_to_intial_positions()

        refresh_positions = self.mix == self.last_mix

        if refresh_positions:
            for obj in self.objects:            
                for edgeloop in self.edgeloops[obj]:
                    if self.rail_mode == 'ABSOLUTE':
                        rail_start = self.rail_start_width    
                        rail_end = self.rail_end_width
                    else:
                        rail_start = self.rail_start_factor
                        rail_end = self.rail_end_factor

                    edgeloop.set_curve_flow(self.tension / 100.0, self.use_rail, self.rail_mode, rail_start, rail_end)
                
                self.store_final_positions()

        self.apply_mix()

        for obj in self.objects:            
            self.bm[obj].normal_update()
            bmesh.update_edit_mesh(obj.data)

        self.last_mix = self.mix
        self.is_invoked = False
        return {'FINISHED'}

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True 
        column = layout.column(align=True)
        
        column.prop(self, "mix")
        column.prop(self, "tension")
        column.separator()

        column.prop(self, "use_rail")

        # Create a sub layout so that we can grey-out this if use_rail is unchecked
        sub_column = column.column(align=True)
        row = sub_column.row()
        row.prop(self, "rail_mode", expand=True)

        if self.rail_mode == 'ABSOLUTE':
            sub_column.prop(self, "rail_start_width", slider=False)
            sub_column.prop(self, "rail_end_width", slider=False)
        else:
            sub_column.prop(self, "rail_start_factor")
            sub_column.prop(self, "rail_end_factor")
        
        sub_column.enabled = self.use_rail

    def invoke(self, context, event):
        super(SetEdgeCurveOP, self).invoke(context)
     
        if event and not event.alt:
            self.tension = 100
            self.mix = 1.0

        return self.execute(context)