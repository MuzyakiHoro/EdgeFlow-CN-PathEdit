bl_info = {
    "name": "EdgeFlow",
    "category": "Mesh",
    "author": "Benjamin Sauder",
    "description": "Helps adjusting geometry to curved surfaces",
    "version": (1, 1, 2),
    "location": "Mesh > Edge > Set Edge Flow",
    "blender": (3, 5, 1),
    "tracker_url": "https://github.com/BenjaminSauder/EdgeFlow/issues",
    "wiki_url": "https://github.com/BenjaminSauder/EdgeFlow" ,
}


import sys
import importlib

_submodules = (
    "util",
    "interpolate",
    "edgeloop",
    "op_set_edge_flow",
    "op_set_edge_linear",
    "op_set_edge_curve",
    "op_set_vertex_curve",
    "op_set_nurbs_path",
    "op_interactive_nurbs",
)

for _name in _submodules:
    _full = f"{__name__}.{_name}"
    if _full in sys.modules:
        importlib.reload(sys.modules[_full])

from . import (
    util,
    interpolate,
    edgeloop,
    op_set_edge_flow,
    op_set_edge_linear,
    op_set_edge_curve,
    op_set_vertex_curve,
    op_set_nurbs_path,
    op_interactive_nurbs,
)

    

import bpy
from bpy.types import Menu
from bpy.props import BoolProperty, EnumProperty


def menu_func_edges(self, context):
    layout = self.layout
    layout.separator()
    layout.operator_context = "INVOKE_DEFAULT"

    layout.operator(op_interactive_nurbs.InteractiveNurbsCurveOP.bl_idname, text='原生路径曲线编辑 (拖控制点)')
    layout.operator(op_set_edge_flow.SetEdgeFlowOP.bl_idname, text='设置边流 (Set Flow)')
    layout.operator(op_set_edge_curve.SetEdgeCurveOP.bl_idname, text='设置边曲线 (Set Curve)')
    layout.operator(op_set_edge_linear.SetEdgeLinearOP.bl_idname, text='设置边拉直 (Set Linear)')

def menu_func_vertices(self, context):
    layout = self.layout
    layout.separator()
    layout.operator_context = "INVOKE_DEFAULT"

    layout.operator(op_interactive_nurbs.InteractiveNurbsCurveOP.bl_idname, text='原生路径曲线编辑 (拖控制点)')


list_insertion_options = [
    ("BOTTOM", "菜单底部", "", 1),
    ("TOP", "菜单顶部", "", 2),
]

def on_preferences_update(self, context):
    preferences = bpy.context.preferences.addons[__package__].preferences
   
    bpy.types.VIEW3D_MT_edit_mesh_context_menu.remove(menu_func_context_menu)
    
    if preferences.add_to_rightclick_menu:
        if preferences.list_insertion_choice == 'BOTTOM':
            bpy.types.VIEW3D_MT_edit_mesh_context_menu.append(menu_func_context_menu)
        else:
            bpy.types.VIEW3D_MT_edit_mesh_context_menu.prepend(menu_func_context_menu)            
    

class Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    add_to_rightclick_menu: BoolProperty(name="添加到右键菜单", default=True, update=on_preferences_update)
    list_insertion_choice: EnumProperty(name="菜单位置", items=list_insertion_options, default=2, update=on_preferences_update)
    
    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False  # No animation.
        
        layout.label(text="界面选项")

        col = layout.column(heading="在右键菜单中显示")
        col.prop(self, "add_to_rightclick_menu", text="")
       
        row = col.row() 
        row.prop(self, "list_insertion_choice")
        row.enabled = self.add_to_rightclick_menu

class VIEW3D_MT_edit_mesh_set_flow(Menu):
    bl_label = "边流工具 (EdgeFlow)"

    def draw(self, context):
        layout = self.layout
        layout.operator_context = "INVOKE_DEFAULT"

        mesh_select_mode = context.scene.tool_settings.mesh_select_mode[:3]
        if mesh_select_mode == (True, False, False):
            layout.operator(op_interactive_nurbs.InteractiveNurbsCurveOP.bl_idname, text='原生路径曲线编辑 (拖控制点)')
        elif mesh_select_mode == (False, True, False):
            layout.operator(op_interactive_nurbs.InteractiveNurbsCurveOP.bl_idname, text='原生路径曲线编辑 (拖控制点)')
            layout.operator(op_set_edge_flow.SetEdgeFlowOP.bl_idname, text='设置边流 (Set Flow)')
            layout.operator(op_set_edge_curve.SetEdgeCurveOP.bl_idname, text='设置边曲线 (Set Curve)')
            layout.operator(op_set_edge_linear.SetEdgeLinearOP.bl_idname, text='设置边拉直 (Set Linear)')


class VIEW3D_PT_edgeflow(bpy.types.Panel):
    bl_label = "EdgeFlow 边流"
    bl_idname = "VIEW3D_PT_edgeflow"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Edit'

    @classmethod
    def poll(cls, context):
        if op_interactive_nurbs.is_session_active():
            return True
        obj = context.active_object
        return obj is not None and obj.type == 'MESH' and obj.mode == 'EDIT'

    def draw(self, context):
        layout = self.layout
        layout.operator_context = "INVOKE_DEFAULT"

        # Active live native NURBS Path editing controls!
        if op_interactive_nurbs.is_session_active():
            cnt = op_interactive_nurbs.get_session_chain_count()
            box = layout.box()
            box.label(text=f"原生路径曲线编辑中 ({cnt} 条线)", icon='CURVE_PATH')
            box.label(text="支持单拖或框选多条线控制点一起拖")

            props = context.scene.edgeflow_path_props
            col = box.column(align=True)
            col.prop(props, "order")
            col.prop(props, "mix")
            col.prop(props, "show_mesh_wire")
            col.prop(props, "space_evenly")
            col.prop(props, "pin_ends")

            row = box.row(align=True)
            op_dec = row.operator(op_interactive_nurbs.ResampleControlPointsOP.bl_idname, text="- 减少控制点", icon='REMOVE')
            op_dec.delta = -1
            op_inc = row.operator(op_interactive_nurbs.ResampleControlPointsOP.bl_idname, text="+ 增加控制点", icon='ADD')
            op_inc.delta = 1

            box.separator(factor=0.5)
            row = box.row(align=True)
            row.scale_y = 1.35
            row.operator(op_interactive_nurbs.ConfirmNurbsPathOP.bl_idname, text="确认应用回网格", icon='CHECKMARK')
            row.operator(op_interactive_nurbs.CancelNurbsPathOP.bl_idname, text="取消还原", icon='CANCEL')
            return

        props = context.scene.edgeflow_path_props
        col = layout.column(align=True)
        col.operator(op_interactive_nurbs.InteractiveNurbsCurveOP.bl_idname, text="原生路径曲线编辑 (拖控制点)", icon='CURVE_PATH')
        row = col.row(align=True)
        row.prop(props, "split_sharp_corners")
        if props.split_sharp_corners:
            col.prop(props, "corner_angle")

        layout.separator(factor=0.5)

        col = layout.column(align=True)
        col.operator(op_set_edge_flow.SetEdgeFlowOP.bl_idname, text="设置边流 (Set Flow)", icon='SMOOTHCURVE')
        col.operator(op_set_edge_curve.SetEdgeCurveOP.bl_idname, text="设置边曲线 (Set Curve)", icon='CURVE_BEZCURVE')
        col.operator(op_set_edge_linear.SetEdgeLinearOP.bl_idname, text="设置边拉直 (Set Linear)", icon='LINCURVE')


def menu_func_context_menu(self, context):
    preferences = bpy.context.preferences.addons[__package__].preferences
    
    mesh_select_mode = context.scene.tool_settings.mesh_select_mode[:3]    
    if mesh_select_mode == (True, False, False) or mesh_select_mode == (False, True, False):

        if preferences.list_insertion_choice == 'BOTTOM':
            self.layout.separator()
            
        self.layout.menu("VIEW3D_MT_edit_mesh_set_flow")

        if preferences.list_insertion_choice == 'TOP':
            self.layout.separator()


# stuff which needs to be registered in blender
classes = [
    Preferences,
    op_interactive_nurbs.EdgeFlowPathProps,
    op_set_edge_flow.SetEdgeFlowOP,
    op_set_edge_linear.SetEdgeLinearOP,
    op_set_edge_curve.SetEdgeCurveOP,
    op_interactive_nurbs.InteractiveNurbsCurveOP,
    op_interactive_nurbs.ConfirmNurbsPathOP,
    op_interactive_nurbs.CancelNurbsPathOP,
    op_interactive_nurbs.ResampleControlPointsOP,
    VIEW3D_MT_edit_mesh_set_flow,
    VIEW3D_PT_edgeflow,
]

def register():
    for c in classes:
        bpy.utils.register_class(c)

    bpy.types.Scene.edgeflow_path_props = bpy.props.PointerProperty(type=op_interactive_nurbs.EdgeFlowPathProps)

    preferences = bpy.context.preferences.addons[__package__].preferences
    
    bpy.types.VIEW3D_MT_edit_mesh_edges.append(menu_func_edges)
    bpy.types.VIEW3D_MT_edit_mesh_vertices.append(menu_func_vertices)

    if preferences.add_to_rightclick_menu:
        if preferences.list_insertion_choice == 'BOTTOM':
            bpy.types.VIEW3D_MT_edit_mesh_context_menu.append(menu_func_context_menu)
        else:
            bpy.types.VIEW3D_MT_edit_mesh_context_menu.prepend(menu_func_context_menu)

def unregister():
    op_interactive_nurbs.cleanup_session_handlers()

    preferences = bpy.context.preferences.addons[__package__].preferences

    if preferences.add_to_rightclick_menu:
        bpy.types.VIEW3D_MT_edit_mesh_context_menu.remove(menu_func_context_menu)
    
    bpy.types.VIEW3D_MT_edit_mesh_edges.remove(menu_func_edges)
    bpy.types.VIEW3D_MT_edit_mesh_vertices.remove(menu_func_vertices)

    if hasattr(bpy.types.Scene, "edgeflow_path_props"):
        del bpy.types.Scene.edgeflow_path_props

    for c in classes:
        bpy.utils.unregister_class(c)




