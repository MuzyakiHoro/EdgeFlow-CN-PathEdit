import bpy
from bpy.props import BoolProperty, FloatProperty, EnumProperty
import bmesh

from . import util
from . import op_set_edge_flow


class SetEdgeLinearOP(bpy.types.Operator, op_set_edge_flow.SetEdgeLoopBase):
    bl_idname = "mesh.set_edge_linear"
    bl_label = "设置边拉直"
    bl_options = {'REGISTER', 'UNDO'}
    bl_description = "将选中的循环边在起点和终点之间拉直为一条直线"

    space_evenly: BoolProperty(name="均匀分布", default=False,
                               description="将循环边上的中间顶点按等距均匀排列")

    def invoke(self, context, event):
        super(SetEdgeLinearOP, self).invoke(context)

        if event and not event.alt:
            self.mix = 1.0

        return self.execute(context)

    def can_straighten(self):
        for obj in self.objects:
            for edgeloop in self.edgeloops[obj]:
                if len(edgeloop.edges) != 1:
                    return False

        return True

    def execute(self, context):
        if not self.is_invoked:
            return self.invoke(context, None)
        else:
            self.revert_to_intial_positions()

        refresh_positions = self.mix == self.last_mix

        if refresh_positions:
            for obj in self.objects:
                for edgeloop in self.edgeloops[obj]:
                    edgeloop.set_linear(self.space_evenly)
            self.store_final_positions()

        self.apply_mix()

        for obj in self.objects:
            self.bm[obj].normal_update()
            bmesh.update_edit_mesh(obj.data)

        self.last_mix = self.mix
        self.is_invoked = False
        return {'FINISHED'}
