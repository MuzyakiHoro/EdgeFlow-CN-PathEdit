import bpy
import bmesh
from bpy.props import BoolProperty, IntProperty, FloatProperty
from mathutils import Vector

from . import op_set_nurbs_path as nurbs_util


# Global session state for active live multi-chain NURBS Path -> Mesh editing
_SESSION = {
    "active": False,
    "mesh_name": "",
    "curve_name": "",
    # list of dicts: {"vert_indices": [...], "orig_coords": [(x,y,z), ...], "is_cyclic": bool}
    "chains": [],
    # Cached reference sampled curves per spline so consecutive +/- clicks never accumulate drift!
    "resample_ref": {},
    "orig_show_wire": False,
    "orig_show_all_edges": False,
    "updating": False,
}


def eval_rational_de_boor(ctrl_4d, knots, degree, u):
    """Exact rational NURBS B-spline evaluation matching Blender's native Path curve."""
    n = len(ctrl_4d) - 1
    p = degree
    u_min = knots[p]
    u_max = knots[n + 1]
    if u <= u_min:
        c = ctrl_4d[0]
        w = c[3] if abs(c[3]) > 1e-12 else 1.0
        return Vector((c[0] / w, c[1] / w, c[2] / w))
    if u >= u_max:
        c = ctrl_4d[-1]
        w = c[3] if abs(c[3]) > 1e-12 else 1.0
        return Vector((c[0] / w, c[1] / w, c[2] / w))

    k = p
    for i in range(p, n + 1):
        if knots[i] <= u < knots[i + 1]:
            k = i
            break

    d = [list(ctrl_4d[j + k - p]) for j in range(p + 1)]
    for r in range(1, p + 1):
        for j in range(p, r - 1, -1):
            denom = knots[j + 1 + k - r] - knots[j + k - p]
            alpha = 0.0 if abs(denom) < 1e-12 else (u - knots[j + k - p]) / denom
            inv = 1.0 - alpha
            d[j] = [
                d[j - 1][0] * inv + d[j][0] * alpha,
                d[j - 1][1] * inv + d[j][1] * alpha,
                d[j - 1][2] * inv + d[j][2] * alpha,
                d[j - 1][3] * inv + d[j][3] * alpha,
            ]

    c = d[p]
    w = c[3] if abs(c[3]) > 1e-12 else 1.0
    return Vector((c[0] / w, c[1] / w, c[2] / w))


def sample_blender_nurbs_spline(spline, samples_per_seg=24):
    """Sample a native Blender NURBS spline (respecting order_u, weights, endpoint, cyclic)."""
    raw_pts = spline.points
    n = len(raw_pts)
    if n < 2:
        return [Vector((raw_pts[0].co.x, raw_pts[0].co.y, raw_pts[0].co.z))] if n == 1 else []
    if n == 2:
        p0 = Vector((raw_pts[0].co.x, raw_pts[0].co.y, raw_pts[0].co.z))
        p1 = Vector((raw_pts[1].co.x, raw_pts[1].co.y, raw_pts[1].co.z))
        return [p0.lerp(p1, i / 24.0) for i in range(25)]

    ctrl_4d = []
    for pt in raw_pts:
        w = pt.co.w if abs(pt.co.w) > 1e-6 else 1.0
        ctrl_4d.append((pt.co.x * w, pt.co.y * w, pt.co.z * w, w))

    is_cyclic = bool(spline.use_cyclic_u)
    k = max(2, min(int(spline.order_u), n))
    p = k - 1

    if not is_cyclic:
        if spline.use_endpoint_u:
            num_internal = n - k
            internal = [(i + 1) / (num_internal + 1) for i in range(num_internal)] if num_internal > 0 else []
            knots = [0.0] * k + internal + [1.0] * k
            u_start, u_end = 0.0, 1.0
        else:
            knots = [float(i) for i in range(n + k)]
            u_start, u_end = float(p), float(n)

        total_samples = max(48, (n - 1) * samples_per_seg)
        return [
            eval_rational_de_boor(ctrl_4d, knots, p, u_start + (u_end - u_start) * (s / total_samples))
            for s in range(total_samples + 1)
        ]
    else:
        # Phase-aligned periodic uniform B-spline (exact zero phase shift vs ctrl_4d[0]!)
        ext_pts = ctrl_4d + ctrl_4d + ctrl_4d
        m = len(ext_pts)
        knots = [float(i) for i in range(m + k)]
        u_start = float(n) + (p + 1) * 0.5
        u_end = u_start + float(n)
        total_samples = max(64, n * samples_per_seg)
        return [
            eval_rational_de_boor(ext_pts, knots, p, u_start + (u_end - u_start) * (s / total_samples))
            for s in range(total_samples + 1)
        ]


def is_session_active():
    if not _SESSION["active"]:
        return False
    mesh_obj = bpy.data.objects.get(_SESSION["mesh_name"])
    curve_obj = bpy.data.objects.get(_SESSION["curve_name"])
    if mesh_obj is None or curve_obj is None or curve_obj.type != 'CURVE':
        cleanup_session_handlers()
        return False
    return True


def get_session_chain_count():
    return len(_SESSION["chains"]) if is_session_active() else 0


def sync_mesh_from_curve(scene=None):
    """Sync all selected edge chains in original mesh in real time from their native NURBS splines."""
    if _SESSION["updating"] or not is_session_active():
        return

    mesh_obj = bpy.data.objects.get(_SESSION["mesh_name"])
    curve_obj = bpy.data.objects.get(_SESSION["curve_name"])
    if not mesh_obj or not curve_obj or not curve_obj.data.splines:
        return

    _SESSION["updating"] = True
    try:
        c2m = mesh_obj.matrix_world.inverted() @ curve_obj.matrix_world
        scn = scene or bpy.context.scene
        props = getattr(scn, "edgeflow_path_props", None)
        space_evenly = props.space_evenly if props else False
        mix = props.mix if props else 1.0
        pin_ends = props.pin_ends if props else False

        me = mesh_obj.data
        verts = me.vertices
        v_len = len(verts)

        splines = curve_obj.data.splines
        chains = _SESSION["chains"]
        pair_count = min(len(splines), len(chains))

        # Collect candidate updates per vertex so shared corner endpoints
        # (from split cyclic loops like hair root/tip) never overwrite a moved point!
        vert_updates = {}  # v_idx -> list of (orig_co, new_co)

        for idx in range(pair_count):
            spline = splines[idx]
            chain = chains[idx]
            if len(spline.points) < 2:
                continue

            polyline_curve = sample_blender_nurbs_spline(spline, samples_per_seg=24)
            polyline = [c2m @ p for p in polyline_curve]

            orig_pts = [Vector(c) for c in chain["orig_coords"]]
            vis_pts = [Vector(c) for c in chain.get("visual_coords", chain["orig_coords"])]
            mod_offsets = [Vector(c) for c in chain.get("mod_offsets", [(0.0, 0.0, 0.0)] * len(orig_pts))]
            is_cyclic = bool(spline.use_cyclic_u)
            v_indices = chain["vert_indices"]

            # Map using visual coordinates so Shrinkwrap/deform modifiers stay 100% aligned!
            mapped_vis = nurbs_util.remap_loop_onto_polyline(vis_pts, polyline, is_cyclic, space_evenly)
            if not is_cyclic and not pin_ends and len(polyline) >= 2:
                mapped_vis[0] = polyline[0].copy()
                mapped_vis[-1] = polyline[-1].copy()

            # Convert visual target positions back into raw mesh vertex space by removing modifier offset
            for v_idx, orig_co, new_vis, m_off in zip(v_indices, orig_pts, mapped_vis, mod_offsets):
                if 0 <= v_idx < v_len:
                    new_raw = new_vis - m_off
                    vert_updates.setdefault(v_idx, []).append((orig_co, new_raw))

        for v_idx, candidates in vert_updates.items():
            if len(candidates) == 1:
                orig_co, new_co = candidates[0]
                verts[v_idx].co = orig_co.lerp(new_co, mix)
            else:
                # Shared vertex (e.g. hair root/tip corner): prefer any moved endpoint(s)
                orig_co = candidates[0][0]
                moved = [nc for oc, nc in candidates if (nc - oc).length > 1e-5]
                if moved:
                    avg_co = sum(moved, Vector((0, 0, 0))) / float(len(moved))
                    verts[v_idx].co = orig_co.lerp(avg_co, mix)
                else:
                    verts[v_idx].co = orig_co.copy()

        me.update()
    finally:
        _SESSION["updating"] = False


def depsgraph_handler(scene, depsgraph):
    if not _SESSION["active"] or _SESSION["updating"]:
        return
    if not is_session_active():
        return
    curve_obj = bpy.data.objects.get(_SESSION["curve_name"])
    if not curve_obj:
        return
    for upd in depsgraph.updates:
        orig_id = getattr(upd.id, "original", upd.id)
        if orig_id == curve_obj or orig_id == curve_obj.data:
            # User edited the curve manually -> invalidate resample reference cache
            _SESSION["resample_ref"].clear()
            sync_mesh_from_curve(scene)
            return


def install_session_handlers():
    if depsgraph_handler not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(depsgraph_handler)


def cleanup_session_handlers():
    if depsgraph_handler in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(depsgraph_handler)
    _SESSION["active"] = False
    _SESSION["mesh_name"] = ""
    _SESSION["curve_name"] = ""
    _SESSION["chains"] = []
    _SESSION["resample_ref"] = {}
    _SESSION["updating"] = False


def on_path_prop_update(self, context):
    if not is_session_active():
        return
    curve_obj = bpy.data.objects.get(_SESSION["curve_name"])
    if curve_obj and curve_obj.data.splines:
        for sp in curve_obj.data.splines:
            target_order = max(2, min(self.order, len(sp.points)))
            if sp.order_u != target_order:
                sp.order_u = target_order
    sync_mesh_from_curve(context.scene)


def apply_mesh_wire_display(mesh_obj, enabled):
    if not mesh_obj:
        return
    if hasattr(mesh_obj, "show_wire"):
        mesh_obj.show_wire = bool(enabled)
    if hasattr(mesh_obj, "show_all_edges"):
        mesh_obj.show_all_edges = bool(enabled)


def on_wire_prop_update(self, context):
    if not is_session_active():
        return
    mesh_obj = bpy.data.objects.get(_SESSION["mesh_name"])
    apply_mesh_wire_display(mesh_obj, self.show_mesh_wire)


class EdgeFlowPathProps(bpy.types.PropertyGroup):
    order: IntProperty(
        name="曲线阶数 (Order)",
        default=4,
        min=2,
        max=6,
        description="控制所有路径曲线的平滑阶数（默认 4，数值越大曲率越平滑）",
        update=on_path_prop_update,
    )
    mix: FloatProperty(
        name="混合强度",
        default=1.0,
        min=0.0,
        max=1.0,
        subtype='FACTOR',
        description="控制网格顶点贴合蓝色路径曲线的强度",
        update=on_path_prop_update,
    )
    space_evenly: BoolProperty(
        name="顶点沿蓝线均匀分布",
        default=False,
        description="勾选后网格顶点沿蓝线弧长等距排列；不勾选则保持原本的疏密间距",
        update=on_path_prop_update,
    )
    pin_ends: BoolProperty(
        name="锁定首尾端点不动",
        default=False,
        description="勾选后即使拖动首尾控制点，原网格的首尾两个顶点仍钉在原位",
        update=on_path_prop_update,
    )
    show_mesh_wire: BoolProperty(
        name="显示原网格线框",
        default=True,
        description="在路径曲线编辑时叠加显示原物体的整体网格线，方便对照周围布线调整曲率（退出后自动恢复原设置）",
        update=on_wire_prop_update,
    )
    split_sharp_corners: BoolProperty(
        name="首尾闭合环遇尖角自动拆线",
        default=True,
        description="选中首尾相连的闭合环（如头发发根/发梢汇合的尖角）时，自动在急折角处拆分为独立开放曲线，避免尖角被拉圆或扭曲",
    )
    corner_angle: IntProperty(
        name="尖角拆分角度 (°)",
        default=55,
        min=25,
        max=160,
        description="闭合环中转折角大于该角度的顶点将被识别为尖角并自动拆开（圆环等平滑闭环不受影响）",
    )


def get_deform_only_eval_coords(context, mesh_obj):
    """
    Evaluate vertex positions after deform-only viewport modifiers (e.g. Shrinkwrap,
    Lattice, Armature, SimpleDeform) while temporarily bypassing topology-changing
    modifiers (Subsurf, Mirror, Solidify, Bevel, etc.) so vertex indices match 1-to-1.
    Must be called in OBJECT mode.
    """
    topo_types = {'SUBSURF', 'MULTIRES', 'MIRROR', 'SOLIDIFY', 'BEVEL', 'ARRAY', 'BOOLEAN', 'REMESH', 'DECIMATE', 'WELD', 'TRIANGULATE', 'NODES'}
    deform_active = any(m.show_viewport and m.type not in topo_types for m in mesh_obj.modifiers)
    if not deform_active:
        return None

    saved = []
    for m in mesh_obj.modifiers:
        if m.show_viewport and m.type in topo_types:
            saved.append((m, m.show_viewport))
            m.show_viewport = False

    eval_coords = None
    try:
        depsgraph = context.evaluated_depsgraph_get()
        depsgraph.update()
        ev_obj = mesh_obj.evaluated_get(depsgraph)
        ev_me = ev_obj.to_mesh()
        if ev_me is not None and len(ev_me.vertices) == len(mesh_obj.data.vertices):
            eval_coords = [v.co.copy() for v in ev_me.vertices]
        if ev_me is not None:
            ev_obj.to_mesh_clear()
    finally:
        for m, st in saved:
            m.show_viewport = st
        if saved:
            context.evaluated_depsgraph_get().update()

    return eval_coords


class InteractiveNurbsCurveOP(bpy.types.Operator):
    bl_idname = "mesh.interactive_nurbs_curve"
    bl_label = "原生路径曲线编辑 (实验性)"
    bl_options = {'REGISTER', 'UNDO'}
    bl_description = (
        "将选中的单条或多条不相邻边线生成原生 Blender 路径曲线（带黄绿控制点与蓝色曲率线）：\n"
        "• 支持一次选中多条不相邻平行边，框选控制点同步拉动或逐条微调\n"
        "• 直接使用原生三轴移动箭头 / G / R / S / 衰减编辑，底层网格实时同步变形\n"
        "• 调满意后在右侧 EdgeFlow 面板点击「确认应用回网格」即可"
    )

    @classmethod
    def poll(cls, context):
        return (
            not is_session_active()
            and context.active_object is not None
            and context.active_object.type == 'MESH'
            and context.active_object.mode == 'EDIT'
        )

    def execute(self, context):
        mesh_obj = context.active_object
        bm = bmesh.from_edit_mesh(mesh_obj.data)
        bm.verts.index_update()
        bm.edges.index_update()
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()

        props = context.scene.edgeflow_path_props
        # First extract raw unsplit chains while still in Edit Mode
        raw_unsplit = nurbs_util.extract_ordered_chains(bm, split_sharp_corners=False)

        if not raw_unsplit:
            self.report({'WARNING'}, "路径曲线编辑：请先选中至少 1 条由 3 个以上连续顶点组成的边线")
            return {'CANCELLED'}

        # Exit mesh edit mode FIRST so we can evaluate true viewport deform modifiers (Shrinkwrap, etc.)
        bpy.ops.object.mode_set(mode='OBJECT')

        eval_coords = get_deform_only_eval_coords(context, mesh_obj)

        # Now split cyclic loops at sharp corners using post-modifier visual positions!
        raw_chains = []
        if props.split_sharp_corners:
            bm_tmp = bmesh.new()
            bm_tmp.from_mesh(mesh_obj.data)
            bm_tmp.verts.ensure_lookup_table()
            for vert_indices, is_cyclic in raw_unsplit:
                if is_cyclic:
                    raw_chains.extend(
                        nurbs_util.split_cyclic_at_sharp_corners(
                            bm_tmp, vert_indices, float(props.corner_angle), eval_coords=eval_coords
                        )
                    )
                else:
                    raw_chains.append((vert_indices, False))
            bm_tmp.free()
        else:
            raw_chains = raw_unsplit

        me_verts = mesh_obj.data.vertices
        session_chains = []
        for vert_indices, is_cyclic in raw_chains:
            orig_coords = [tuple(me_verts[i].co) for i in vert_indices]
            if eval_coords is not None:
                visual_coords = [tuple(eval_coords[i]) for i in vert_indices]
                mod_offsets = [tuple(eval_coords[i] - me_verts[i].co) for i in vert_indices]
            else:
                visual_coords = list(orig_coords)
                mod_offsets = [(0.0, 0.0, 0.0) for _ in vert_indices]
            session_chains.append({
                "vert_indices": list(vert_indices),
                "orig_coords": orig_coords,
                "visual_coords": visual_coords,
                "mod_offsets": mod_offsets,
                "is_cyclic": bool(is_cyclic),
            })

        # Create ONE native Blender NURBS Path Curve object containing ALL splines!
        curve_data = bpy.data.curves.new(name="_EdgeFlow_PathCurve", type='CURVE')
        curve_data.dimensions = '3D'
        curve_data.resolution_u = 24

        for ch in session_chains:
            vis_coords = ch["visual_coords"]
            is_cyclic = ch["is_cyclic"]
            spline = curve_data.splines.new(type='NURBS')
            spline.points.add(len(vis_coords) - 1)
            for pt, co in zip(spline.points, vis_coords):
                pt.co = (co[0], co[1], co[2], 1.0)
            spline.use_cyclic_u = is_cyclic
            spline.use_endpoint_u = not is_cyclic
            spline.order_u = max(2, min(props.order, len(vis_coords)))

        curve_obj = bpy.data.objects.new(name="_EdgeFlow_PathCurve", object_data=curve_data)
        curve_obj.matrix_world = mesh_obj.matrix_world.copy()
        curve_obj.show_in_front = True

        target_col = mesh_obj.users_collection[0] if mesh_obj.users_collection else context.scene.collection
        target_col.objects.link(curve_obj)

        # Save session state (including original wireframe display flags to restore cleanly on exit)
        _SESSION["active"] = True
        _SESSION["mesh_name"] = mesh_obj.name
        _SESSION["curve_name"] = curve_obj.name
        _SESSION["chains"] = session_chains
        _SESSION["orig_show_wire"] = bool(getattr(mesh_obj, "show_wire", False))
        _SESSION["orig_show_all_edges"] = bool(getattr(mesh_obj, "show_all_edges", False))
        _SESSION["updating"] = False

        apply_mesh_wire_display(mesh_obj, props.show_mesh_wire)

        install_session_handlers()

        # Perform immediate initial sync so all selected chains snap onto their smooth blue curves
        sync_mesh_from_curve(context.scene)

        # Enter native Curve Edit Mode (supports Gizmo, box select across multiple splines, G/R/S!)
        bpy.ops.object.select_all(action='DESELECT')
        curve_obj.select_set(True)
        context.view_layer.objects.active = curve_obj
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.curve.select_all(action='DESELECT')

        cnt = len(session_chains)
        self.report({'INFO'}, f"已进入原生路径曲线编辑（共 {cnt} 条边线）！可用三轴箭头或框选控制点同步拖动")
        return {'FINISHED'}


def _finish_session(context, revert=False):
    mesh_obj = bpy.data.objects.get(_SESSION["mesh_name"])
    curve_obj = bpy.data.objects.get(_SESSION["curve_name"])
    chains = list(_SESSION["chains"])
    orig_show_wire = _SESSION["orig_show_wire"]
    orig_show_all_edges = _SESSION["orig_show_all_edges"]

    if not revert:
        sync_mesh_from_curve(context.scene)

    cleanup_session_handlers()

    if context.active_object and context.active_object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')

    # Restore original mesh wireframe display flags cleanly
    if mesh_obj:
        if hasattr(mesh_obj, "show_wire"):
            mesh_obj.show_wire = orig_show_wire
        if hasattr(mesh_obj, "show_all_edges"):
            mesh_obj.show_all_edges = orig_show_all_edges

    # Revert all chains if cancelled
    if revert and mesh_obj and mesh_obj.type == 'MESH':
        verts = mesh_obj.data.vertices
        v_len = len(verts)
        for ch in chains:
            for v_idx, co in zip(ch["vert_indices"], ch["orig_coords"]):
                if 0 <= v_idx < v_len:
                    verts[v_idx].co = Vector(co)
        mesh_obj.data.update()

    # Delete temporary curve object & data
    if curve_obj:
        c_data = curve_obj.data
        bpy.data.objects.remove(curve_obj, do_unlink=True)
        if c_data and c_data.users == 0:
            bpy.data.curves.remove(c_data)

    # Restore original mesh and return to Edit Mode with all original chains re-selected
    if mesh_obj:
        bpy.ops.object.select_all(action='DESELECT')
        mesh_obj.select_set(True)
        context.view_layer.objects.active = mesh_obj
        bpy.ops.object.mode_set(mode='EDIT')
        bm = bmesh.from_edit_mesh(mesh_obj.data)
        bm.verts.ensure_lookup_table()
        for v in bm.verts:
            v.select = False
        for e in bm.edges:
            e.select = False
        for f in bm.faces:
            f.select = False

        sel_mode = context.scene.tool_settings.mesh_select_mode[:3]
        for ch in chains:
            v_indices = ch["vert_indices"]
            if sel_mode[1]:  # Edge mode: select ONLY exact edges without flushing cross-edges
                for i in range(len(v_indices) - 1):
                    a, b = v_indices[i], v_indices[i + 1]
                    va = bm.verts[a]
                    for e in va.link_edges:
                        if e.other_vert(va).index == b:
                            e.select_set(True)
                            break
                if ch["is_cyclic"] and len(v_indices) >= 3:
                    va = bm.verts[v_indices[-1]]
                    for e in va.link_edges:
                        if e.other_vert(va).index == v_indices[0]:
                            e.select_set(True)
                            break
            else:
                for v_idx in v_indices:
                    if 0 <= v_idx < len(bm.verts):
                        bm.verts[v_idx].select_set(True)
        if not sel_mode[1]:
            bm.select_flush_mode()
        bmesh.update_edit_mesh(mesh_obj.data)


class ConfirmNurbsPathOP(bpy.types.Operator):
    bl_idname = "mesh.confirm_nurbs_path_edit"
    bl_label = "确认并应用回网格"
    bl_options = {'REGISTER', 'UNDO'}
    bl_description = "将所有蓝色曲率线的结果确认应用到原网格，删除临时路径曲线并回到网格编辑模式"

    @classmethod
    def poll(cls, context):
        return is_session_active()

    def execute(self, context):
        cnt = len(_SESSION["chains"])
        _finish_session(context, revert=False)
        self.report({'INFO'}, f"已将 {cnt} 条路径曲线的曲率应用回网格！")
        return {'FINISHED'}


class CancelNurbsPathOP(bpy.types.Operator):
    bl_idname = "mesh.cancel_nurbs_path_edit"
    bl_label = "取消并还原"
    bl_options = {'REGISTER', 'UNDO'}
    bl_description = "放弃路径曲线修改，将所有原网格顶点还原回编辑前的原始位置并回到网格编辑模式"

    @classmethod
    def poll(cls, context):
        return is_session_active()

    def execute(self, context):
        _finish_session(context, revert=True)
        self.report({'INFO'}, "已取消路径曲线编辑并还原所有原始顶点位置")
        return {'FINISHED'}


def _bspline_basis_all(n_ctrl, degree, knots, u):
    """Evaluate all B-spline basis functions N_{0..n_ctrl-1, degree}(u) via exact Cox-de Boor."""
    p = degree
    u_min = knots[p]
    u_max = knots[n_ctrl]

    if u <= u_min:
        N = [0.0] * n_ctrl
        N[0] = 1.0
        return N
    if u >= u_max:
        N = [0.0] * n_ctrl
        N[n_ctrl - 1] = 1.0
        return N

    # Degree 0 has m = len(knots) - 1 = n_ctrl + p spans; each elevation shrinks by 1 -> n_ctrl
    m = len(knots) - 1
    N = [1.0 if (knots[i] <= u < knots[i + 1]) else 0.0 for i in range(m)]

    for d in range(1, p + 1):
        cnt = m - d
        N_next = [0.0] * cnt
        for i in range(cnt):
            d1 = knots[i + d] - knots[i]
            d2 = knots[i + d + 1] - knots[i + 1]
            v1 = ((u - knots[i]) / d1) * N[i] if (d1 > 1e-12 and N[i] != 0.0) else 0.0
            v2 = ((knots[i + d + 1] - u) / d2) * N[i + 1] if (d2 > 1e-12 and N[i + 1] != 0.0) else 0.0
            N_next[i] = v1 + v2
        N = N_next
    return N


def _solve_linear_3d(A, rhs_xyz):
    """Solve m x m linear system A * X = rhs_xyz (3 columns: X, Y, Z) with partial pivoting."""
    m = len(A)
    M = [row[:] + [rhs_xyz[i][0], rhs_xyz[i][1], rhs_xyz[i][2]] for i, row in enumerate(A)]

    for col in range(m):
        # Partial pivot
        pivot = max(range(col, m), key=lambda r: abs(M[r][col]))
        if abs(M[pivot][col]) < 1e-12:
            return None
        if pivot != col:
            M[col], M[pivot] = M[pivot], M[col]

        piv_val = M[col][col]
        for j in range(col, m + 3):
            M[col][j] /= piv_val

        for r in range(m):
            if r == col:
                continue
            factor = M[r][col]
            if abs(factor) > 1e-15:
                for j in range(col, m + 3):
                    M[r][j] -= factor * M[col][j]

    return [Vector((M[i][m], M[i][m + 1], M[i][m + 2])) for i in range(m)]


def fit_nurbs_control_points(sampled, new_count, order_u, is_cyclic):
    """
    Least-squares NURBS control-point fitting with iterative parameter refinement
    so increasing or decreasing the control-point count preserves the exact blue
    curve shape & curvature instead of shrinking/flattening it!
    """
    if len(sampled) < 2 or new_count < 2:
        return [p.copy() for p in sampled[:new_count]]

    # Use dense uniformly-parameterized points directly from the current NURBS curve
    # (preserving natural parametric speed avoids artificial distortion when refitting!)
    if is_cyclic and len(sampled) > 2 and (sampled[0] - sampled[-1]).length < 1e-6:
        Q = [p.copy() for p in sampled[:-1]]
    else:
        Q = [p.copy() for p in sampled]

    M = len(Q)
    K = new_count
    k = max(2, min(order_u, K))
    p = k - 1

    if not is_cyclic:
        P0 = Q[0].copy()
        Pn = Q[-1].copy()
        if K == 2:
            return [P0, Pn]

        num_internal = K - k
        internal = [(i + 1) / (num_internal + 1) for i in range(num_internal)] if num_internal > 0 else []
        knots = [0.0] * k + internal + [1.0] * k
        params = [s / float(M - 1) for s in range(M)]

        def solve_open(u_list):
            m_inner = K - 2
            ATA = [[0.0] * m_inner for _ in range(m_inner)]
            ATR = [[0.0, 0.0, 0.0] for _ in range(m_inner)]
            for s in range(1, M - 1):
                N = _bspline_basis_all(K, p, knots, u_list[s])
                res = Q[s] - P0 * N[0] - Pn * N[K - 1]
                for a in range(m_inner):
                    na = N[a + 1]
                    if na == 0.0:
                        continue
                    ATR[a][0] += na * res.x
                    ATR[a][1] += na * res.y
                    ATR[a][2] += na * res.z
                    for b in range(a, m_inner):
                        nb = N[b + 1]
                        if nb != 0.0:
                            ATA[a][b] += na * nb
            for a in range(m_inner):
                ATA[a][a] += 1e-8
                for b in range(a + 1, m_inner):
                    ATA[b][a] = ATA[a][b]
            sol = _solve_linear_3d(ATA, ATR)
            return None if sol is None else ([P0] + sol + [Pn])

        ctrl = solve_open(params)
        if ctrl is None:
            return [Q[round(i * (M - 1) / (K - 1))].copy() for i in range(K)]

        # 2 rounds of closest-point parameter refinement (dramatically reduces error when reducing CPs!)
        for _ in range(2):
            eval_n = max(96, M)
            eval_u = [i / float(eval_n) for i in range(eval_n + 1)]
            eval_pts = [nurbs_util.eval_de_boor(ctrl, knots, p, u) for u in eval_u]
            new_params = [0.0]
            for s in range(1, M - 1):
                qs = Q[s]
                best_i = min(range(eval_n + 1), key=lambda i: (eval_pts[i] - qs).length_squared)
                new_params.append(eval_u[best_i])
            new_params.append(1.0)
            refined = solve_open(new_params)
            if refined is not None:
                ctrl = refined
                params = new_params
        return ctrl
    else:
        # Phase-aligned periodic uniform B-spline fitting matching sample_blender_nurbs_spline!
        n_ext = 3 * K
        knots = [float(i) for i in range(n_ext + k)]
        u_start = float(K) + (p + 1) * 0.5
        span = float(K)

        ATA = [[0.0] * K for _ in range(K)]
        ATR = [[0.0, 0.0, 0.0] for _ in range(K)]

        for s in range(M):
            u = u_start + span * (s / float(M))
            N_ext = _bspline_basis_all(n_ext, p, knots, u)
            N = [0.0] * K
            for r in range(n_ext):
                N[r % K] += N_ext[r]
            qs = Q[s]
            for a in range(K):
                na = N[a]
                if na == 0.0:
                    continue
                ATR[a][0] += na * qs.x
                ATR[a][1] += na * qs.y
                ATR[a][2] += na * qs.z
                for b in range(a, K):
                    nb = N[b]
                    if nb != 0.0:
                        ATA[a][b] += na * nb

        for a in range(K):
            ATA[a][a] += 1e-8
            for b in range(a + 1, K):
                ATA[b][a] = ATA[a][b]

        sol = _solve_linear_3d(ATA, ATR)
        if sol is None:
            return [Q[round(i * M / K) % M].copy() for i in range(K)]
        return sol


class ResampleControlPointsOP(bpy.types.Operator):
    bl_idname = "mesh.resample_nurbs_path_controls"
    bl_label = "调整控制点数量"
    bl_options = {'REGISTER', 'UNDO'}
    bl_description = "增减路径曲线的控制点数量并自动反求控制点以保持当前曲率不变（选中某条线时仅调整选中线；未选中则调整全部线）"

    delta: IntProperty(default=1)

    @classmethod
    def poll(cls, context):
        return is_session_active()

    def execute(self, context):
        curve_obj = bpy.data.objects.get(_SESSION["curve_name"])
        if not curve_obj or not curve_obj.data.splines:
            return {'CANCELLED'}

        # Determine which splines have selected control points (if none selected, affect ALL splines!)
        selected_spline_idxs = set()
        for s_idx, sp in enumerate(curve_obj.data.splines):
            if any(pt.select for pt in sp.points):
                selected_spline_idxs.add(s_idx)
        affect_all = (len(selected_spline_idxs) == 0)

        rebuilt_specs = []
        changed = False
        for s_idx, sp in enumerate(curve_obj.data.splines):
            is_cyclic = bool(sp.use_cyclic_u)
            cur_order = sp.order_u
            cur_count = len(sp.points)

            if affect_all or s_idx in selected_spline_idxs:
                new_count = max(3, min(20, cur_count + self.delta))
            else:
                new_count = cur_count

            if new_count == cur_count:
                pts = [Vector((pt.co.x, pt.co.y, pt.co.z)) for pt in sp.points]
                rebuilt_specs.append((pts, is_cyclic, cur_order))
                continue

            changed = True
            # Use cached reference blue curve across consecutive +/- clicks (zero cumulative drift!)
            ref_cache = _SESSION["resample_ref"]
            if s_idx not in ref_cache:
                ref_cache[s_idx] = sample_blender_nurbs_spline(sp, samples_per_seg=32)
            sampled = ref_cache[s_idx]
            new_order = max(2, min(cur_order, new_count))
            new_pts = fit_nurbs_control_points(sampled, new_count, new_order, is_cyclic)
            rebuilt_specs.append((new_pts, is_cyclic, new_order))

        if not changed:
            return {'CANCELLED'}

        was_edit = (context.active_object == curve_obj and curve_obj.mode == 'EDIT')
        _SESSION["updating"] = True
        try:
            if was_edit:
                bpy.ops.object.mode_set(mode='OBJECT')

            curve_obj.data.splines.clear()
            for pts, is_cyclic, order_u in rebuilt_specs:
                new_sp = curve_obj.data.splines.new('NURBS')
                new_sp.points.add(len(pts) - 1)
                for pt, co in zip(new_sp.points, pts):
                    pt.co = (co.x, co.y, co.z, 1.0)
                new_sp.use_cyclic_u = is_cyclic
                new_sp.use_endpoint_u = not is_cyclic
                new_sp.order_u = order_u

            if was_edit:
                bpy.ops.object.mode_set(mode='EDIT')
                bpy.ops.curve.select_all(action='DESELECT')
        finally:
            _SESSION["updating"] = False

        sync_mesh_from_curve(context.scene)
        return {'FINISHED'}
