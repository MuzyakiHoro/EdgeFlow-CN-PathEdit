import math
import bpy
from bpy.props import BoolProperty, IntProperty, FloatProperty
import bmesh
from collections import defaultdict


def split_cyclic_at_sharp_corners(bm, vert_indices, angle_threshold_deg=55.0, eval_coords=None):
    """
    Split a closed (cyclic) loop into open curves at sharp turning corners
    (e.g. hair strand root & tip where two boundary edges meet at a sharp point).
    Uses `eval_coords` (post-modifier visual positions) when available so
    Shrinkwrap/deform modifiers with on_cage match what the user sees!
    """
    n = len(vert_indices)
    if n < 3:
        return [(vert_indices, True)]

    def get_co(v_idx):
        if eval_coords is not None and 0 <= v_idx < len(eval_coords):
            return eval_coords[v_idx]
        return bm.verts[v_idx].co

    corners = []
    for i in range(n):
        p_prev = get_co(vert_indices[(i - 1) % n])
        p_curr = get_co(vert_indices[i])
        p_next = get_co(vert_indices[(i + 1) % n])
        v1 = p_curr - p_prev
        v2 = p_next - p_curr
        if v1.length > 1e-8 and v2.length > 1e-8:
            ang = math.degrees(v1.angle(v2))
            if ang >= angle_threshold_deg:
                corners.append(i)

    if not corners:
        return [(vert_indices, True)]

    if len(corners) == 1:
        c = corners[0]
        # Open curve starting and ending at the sharp corner (teardrop shape)
        chain = [vert_indices[(c + k) % n] for k in range(n)] + [vert_indices[c]]
        return [(chain, False)]

    # >= 2 sharp corners -> split into independent open segments between consecutive corners
    result = []
    m = len(corners)
    for k in range(m):
        start_i = corners[k]
        end_i = corners[(k + 1) % m]
        seg = []
        idx = start_i
        while True:
            seg.append(vert_indices[idx])
            if idx == end_i:
                break
            idx = (idx + 1) % n
        if len(seg) >= 2:
            result.append((seg, False))
    return result if result else [(vert_indices, True)]


def extract_ordered_chains(bm, split_sharp_corners=False, corner_angle_deg=55.0, eval_coords=None):
    """
    Extract ordered vertex chains from selected edges (works for BOTH
    mesh surface edges AND standalone wire edges with zero faces!).
    Returns list of (vert_indices, is_cyclic).
    """
    bm.verts.index_update()
    bm.edges.index_update()
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()

    # Respect exact edge selection first so adjacent parallel selected rows
    # NEVER accidentally pick up unselected vertical connecting edges!
    selected_edges = [e for e in bm.edges if e.select]
    if not selected_edges:
        # Fallback only if vertices were selected without flushing to edges
        selected_edges = [
            e for e in bm.edges
            if e.verts[0].select and e.verts[1].select
        ]
    if not selected_edges:
        return []

    adj = defaultdict(list)
    for e in selected_edges:
        u, v = e.verts[0].index, e.verts[1].index
        adj[u].append((v, e.index))
        adj[v].append((u, e.index))

    visited_edges = set()
    chains = []

    def walk_from(start_v, first_edge=None):
        chain = [start_v]
        curr = start_v
        while True:
            next_step = None
            for nb, e_idx in adj[curr]:
                if e_idx in visited_edges:
                    continue
                if first_edge is not None and curr == start_v and e_idx != first_edge:
                    continue
                next_step = (nb, e_idx)
                break
            if next_step is None:
                break
            nb, e_idx = next_step
            visited_edges.add(e_idx)
            if nb == start_v and len(chain) >= 3:
                return chain, True
            chain.append(nb)
            curr = nb
            # Stop at branch junctions (degree > 2) so branches don't tangle
            if len(adj[curr]) != 2:
                break
        return chain, False

    # 1. Start from open endpoints / branch junctions (degree != 2)
    for v_idx, neighbors in adj.items():
        if len(neighbors) != 2:
            for nb, e_idx in neighbors:
                if e_idx not in visited_edges:
                    chain, is_cyc = walk_from(v_idx, first_edge=e_idx)
                    if len(chain) >= 3:
                        chains.append((chain, is_cyc))

    # 2. Remaining unvisited edges form closed loops (all degree == 2)
    for e in selected_edges:
        if e.index not in visited_edges:
            start_v = e.verts[0].index
            chain, is_cyc = walk_from(start_v, first_edge=e.index)
            if len(chain) >= 3:
                if is_cyc and split_sharp_corners:
                    chains.extend(split_cyclic_at_sharp_corners(bm, chain, corner_angle_deg, eval_coords=eval_coords))
                else:
                    chains.append((chain, is_cyc))

    return chains


def eval_de_boor(ctrl_pts, knots, degree, u):
    """Evaluate a B-spline curve at parameter u using de Boor's algorithm."""
    n = len(ctrl_pts) - 1
    p = degree

    u_min = knots[p]
    u_max = knots[n + 1]
    if u <= u_min:
        return ctrl_pts[0].copy()
    if u >= u_max:
        return ctrl_pts[-1].copy()

    k = p
    for i in range(p, n + 1):
        if knots[i] <= u < knots[i + 1]:
            k = i
            break

    d = [ctrl_pts[j + k - p].copy() for j in range(p + 1)]
    for r in range(1, p + 1):
        for j in range(p, r - 1, -1):
            denom = knots[j + 1 + k - r] - knots[j + k - p]
            alpha = 0.0 if abs(denom) < 1e-12 else (u - knots[j + k - p]) / denom
            d[j] = d[j - 1].lerp(d[j], alpha)

    return d[p]


def sample_nurbs_path(pts, order, is_cyclic, samples_per_seg=16):
    """
    Compute points along an endpoint-clamped uniform NURBS Path curve
    (matching Blender's Path Curve with use_endpoint_u=True), or a periodic
    B-spline when the loop is cyclic.
    """
    n = len(pts)
    if n < 3:
        return [p.copy() for p in pts]

    k = max(2, min(order, n))
    p = k - 1

    if not is_cyclic:
        num_internal = n - k
        internal = [(i + 1) / (num_internal + 1) for i in range(num_internal)] if num_internal > 0 else []
        knots = [0.0] * k + internal + [1.0] * k

        total_samples = max(32, (n - 1) * samples_per_seg)
        return [eval_de_boor(pts, knots, p, s / total_samples) for s in range(total_samples + 1)]
    else:
        # Phase-aligned periodic uniform B-spline:
        # Basis peak for middle copy ctrl[0] (index n) is strictly at u = n + (p + 1) / 2.0!
        ext_pts = pts + pts + pts
        m = len(ext_pts)
        knots = [float(i) for i in range(m + k)]
        u_start = float(n) + (p + 1) * 0.5
        u_end = u_start + float(n)
        total_samples = max(48, n * samples_per_seg)
        return [
            eval_de_boor(ext_pts, knots, p, u_start + (u_end - u_start) * (s / total_samples))
            for s in range(total_samples + 1)
        ]


def remap_loop_onto_polyline(pts, polyline, is_cyclic, space_evenly):
    """Map vertices onto the sampled NURBS curve by arc-length proportion."""
    n = len(pts)
    if n < 3 or len(polyline) < 2:
        return [p.copy() for p in pts]

    curve_arc = [0.0]
    for i in range(1, len(polyline)):
        curve_arc.append(curve_arc[-1] + (polyline[i] - polyline[i - 1]).length)
    total_curve_len = curve_arc[-1]
    if total_curve_len < 1e-9:
        return [p.copy() for p in pts]

    if space_evenly:
        denom = float(n if is_cyclic else (n - 1))
        targets = [i / denom for i in range(n)]
    else:
        orig_arc = [0.0]
        for i in range(1, n):
            orig_arc.append(orig_arc[-1] + (pts[i] - pts[i - 1]).length)
        total_orig_len = orig_arc[-1] + ((pts[0] - pts[-1]).length if is_cyclic else 0.0)
        if total_orig_len < 1e-9:
            denom = float(n if is_cyclic else (n - 1))
            targets = [i / denom for i in range(n)]
        else:
            targets = [a / total_orig_len for a in orig_arc]

    result = []
    seg_idx = 0
    max_seg = len(polyline) - 2
    for idx, t in enumerate(targets):
        if not is_cyclic and idx == 0:
            result.append(pts[0].copy())
            continue
        if not is_cyclic and idx == n - 1:
            result.append(pts[-1].copy())
            continue

        target_len = t * total_curve_len
        while seg_idx < max_seg and curve_arc[seg_idx + 1] < target_len:
            seg_idx += 1
        l0 = curve_arc[seg_idx]
        l1 = curve_arc[seg_idx + 1]
        frac = 0.0 if (l1 - l0) < 1e-12 else (target_len - l0) / (l1 - l0)
        frac = max(0.0, min(1.0, frac))
        result.append(polyline[seg_idx].lerp(polyline[seg_idx + 1], frac))

    return result


class SetNurbsPathOP(bpy.types.Operator):
    bl_idname = "mesh.set_edge_nurbs_path"
    bl_label = "路径曲线平滑"
    bl_options = {'REGISTER', 'UNDO'}
    bl_description = (
        "将选中的连续边/顶点作为 NURBS 路径曲线（Path）控制点生成平滑曲率线，"
        "再将原顶点精准落回该曲线上（支持网格边与纯裸露折线，首尾端点不动）\n"
        "按住 ALT 点击：复用上次设置"
    )

    mix: FloatProperty(
        name="混合",
        default=1.0,
        min=0.0,
        max=1.0,
        subtype='FACTOR',
        description="在原始顶点位置与路径曲线目标位置之间进行插值",
    )
    order: IntProperty(
        name="曲线阶数 (Order)",
        default=4,
        min=3,
        max=8,
        description="NURBS 路径曲线的阶数（Blender 默认路径曲线为 4~5；数值越大曲线越平缓顺滑）",
    )
    iterations: IntProperty(
        name="迭代次数",
        default=1,
        min=1,
        soft_max=10,
        max=32,
        description="重复套用路径曲线平滑的次数（1 次即标准路径曲线蓝线效果）",
    )
    space_evenly: BoolProperty(
        name="均匀分布",
        default=False,
        description="勾选后沿路径曲线弧长等距排列顶点；不勾选则尽量保留原顶点疏密间距",
    )

    @classmethod
    def poll(cls, context):
        return (
            context.active_object is not None
            and context.active_object.type == 'MESH'
            and context.active_object.mode == 'EDIT'
        )

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        col = layout.column(align=True)
        col.prop(self, "mix")
        col.prop(self, "order")
        col.prop(self, "iterations")
        col.separator()
        col.prop(self, "space_evenly")

    def invoke(self, context, event):
        if event and not event.alt:
            self.mix = 1.0
            self.order = 4
            self.iterations = 1
            self.space_evenly = False
        return self.execute(context)

    def execute(self, context):
        objs = [o for o in (context.selected_editable_objects or [context.active_object])
                if o and o.type == 'MESH' and o.mode == 'EDIT']

        total_chains = 0
        for obj in objs:
            bm = bmesh.from_edit_mesh(obj.data)
            bm.verts.ensure_lookup_table()
            chains = extract_ordered_chains(bm)
            if not chains:
                continue

            for v_indices, is_cyclic in chains:
                total_chains += 1
                orig_pts = [bm.verts[i].co.copy() for i in v_indices]
                pts = [p.copy() for p in orig_pts]

                for _ in range(self.iterations):
                    polyline = sample_nurbs_path(pts, self.order, is_cyclic)
                    pts = remap_loop_onto_polyline(pts, polyline, is_cyclic, self.space_evenly)

                for i, orig_co, new_co in zip(v_indices, orig_pts, pts):
                    bm.verts[i].co = orig_co.lerp(new_co, self.mix)

            bm.normal_update()
            bmesh.update_edit_mesh(obj.data)

        if total_chains == 0:
            self.report({'WARNING'}, "路径曲线平滑：请至少选中 3 个连续顶点（至少 2 条相连边）")
            return {'CANCELLED'}

        return {'FINISHED'}
