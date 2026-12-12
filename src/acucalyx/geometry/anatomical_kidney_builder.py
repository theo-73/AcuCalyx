"""
AcuCalyx High-Fidelity Anatomical Kidney Section & Micro-Nephron 3D Builder

Constructs medical-atlas-grade 3D anatomical models matching anatomical reference standards:
1. Renal Capsule: Glistening C-bean mahogany outer covering with sculpted medial hilum cleft.
2. Renal Cortex: Deep cortical parenchyma with Renal Columns of Bertin and organic lobulation.
3. Renal Medullary Pyramids: 7 radial fan-shaped striated lobes converging to conical papillae.
4. Renal Papillae & Calyces: Flared warm-ivory trumpet minor calyx cups embracing each papilla.
5. Renal Pelvis & Ureter: Funnel-shaped pelvis tapering smoothly medial to lower pole via UPJ.
6. Renal Hilum Vasculature:
   - Renal Artery: Curved hilum trunk dividing into segmental, interlobar, and arcuate arches
     curving over every pyramid base with fine cortical interlobular twigs.
   - Renal Vein: Azure venous trunk with pre-hilum division, interlobar, and arcuate arches.
   - Renal Nerve Plexus: Autonomic sympathetic filaments wrapping the arterial pedicle.
7. Nephron Functional Unit: Micro-anatomical glomerulus, Bowman's capsule, PCT, Henle, DCT, CD.
8. Optional Calculus Helper: Standalone calculus builder preserved for PCNL phantom studies.

All coordinates are continuous physical millimeters (LPS), dynamically scaled and
mathematically contained inside the target renal parenchyma surface.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Tuple
import numpy as np
from skimage.measure import marching_cubes
import trimesh


def _sample_catmull_rom(
    points: List[np.ndarray], radii: List[float], samples_per_segment: int = 5
) -> Tuple[List[np.ndarray], List[float]]:
    """Interpolates a smooth Catmull-Rom spline through 3D control points and radii."""
    if len(points) <= 2:
        return [np.asarray(p, dtype=np.float64) for p in points], [float(r) for r in radii]

    pts = [np.asarray(p, dtype=np.float64) for p in points]
    rads = [float(r) for r in radii]
    padded_pts = [2.0 * pts[0] - pts[1]] + pts + [2.0 * pts[-1] - pts[-2]]
    padded_rads = [rads[0]] + rads + [rads[-1]]

    out_pts: List[np.ndarray] = [pts[0]]
    out_rads: List[float] = [rads[0]]

    for i in range(1, len(padded_pts) - 2):
        p0, p1, p2, p3 = padded_pts[i - 1], padded_pts[i], padded_pts[i + 1], padded_pts[i + 2]
        r0, r1, r2, r3 = padded_rads[i - 1], padded_rads[i], padded_rads[i + 1], padded_rads[i + 2]
        for step in range(1, samples_per_segment + 1):
            t = step / samples_per_segment
            t2 = t * t
            t3 = t2 * t
            pos = 0.5 * (
                (2.0 * p1)
                + (-p0 + p2) * t
                + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * t2
                + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * t3
            )
            rad = max(
                0.05,
                0.5 * (
                    (2.0 * r1)
                    + (-r0 + r2) * t
                    + (2.0 * r0 - 5.0 * r1 + 4.0 * r2 - r3) * t2
                    + (-r0 + 3.0 * r1 - 3.0 * r2 + r3) * t3
                ),
            )
            out_pts.append(pos)
            out_rads.append(rad)

    return out_pts, out_rads


def _sweep_tube_numpy(
    points: List[np.ndarray],
    radii: List[float],
    sections: int = 16,
    cap_start: bool = True,
    cap_end: bool = True,
    recess_start_cuff: bool = False,
) -> trimesh.Trimesh:
    """
    Builds a smooth, watertight, continuous swept tubular mesh along 3D points in pure NumPy.
    Supports beveled open-lumen vessel cuffs on cut proximal ends when `recess_start_cuff=True`.
    """
    if len(points) < 2:
        return trimesh.Trimesh()

    pts = np.asarray(points, dtype=np.float64)
    rads = np.maximum(np.asarray(radii, dtype=np.float64), 1e-4)

    keep = [0]
    for idx in range(1, len(pts)):
        if np.linalg.norm(pts[idx] - pts[keep[-1]]) > 1e-4:
            keep.append(idx)
    if len(keep) < 2:
        return trimesh.Trimesh()
    pts = pts[keep]
    rads = rads[keep]
    m = len(pts)

    tangents = np.zeros_like(pts)
    tangents[0] = pts[1] - pts[0]
    tangents[-1] = pts[-1] - pts[-2]
    if m > 2:
        tangents[1:-1] = pts[2:] - pts[:-2]
    norms = np.linalg.norm(tangents, axis=1, keepdims=True)
    tangents = tangents / np.maximum(norms, 1e-8)

    normals = np.zeros_like(pts)
    binormals = np.zeros_like(pts)
    ref = np.array([1.0, 0.0, 0.0]) if abs(tangents[0, 0]) < 0.85 else np.array([0.0, 1.0, 0.0])
    n0 = np.cross(tangents[0], ref)
    n0 /= np.linalg.norm(n0)
    normals[0] = n0
    binormals[0] = np.cross(tangents[0], n0)
    for i in range(1, m):
        ni = normals[i - 1] - np.dot(normals[i - 1], tangents[i]) * tangents[i]
        n_len = float(np.linalg.norm(ni))
        if n_len < 1e-6:
            ni = np.cross(tangents[i], binormals[i - 1])
            n_len = max(float(np.linalg.norm(ni)), 1e-8)
        normals[i] = ni / n_len
        binormals[i] = np.cross(tangents[i], normals[i])

    angles = np.linspace(0.0, 2.0 * np.pi, sections, endpoint=False)
    cos_a = np.cos(angles)[None, :]
    sin_a = np.sin(angles)[None, :]

    rings = (
        pts[:, None, :]
        + rads[:, None, None]
        * (cos_a[:, :, None] * normals[:, None, :] + sin_a[:, :, None] * binormals[:, None, :])
    )

    if recess_start_cuff:
        # Insert an inner beveled rim ring + recessed lumen center for realistic cut-vessel ends
        inner_r = rads[0] * 0.68
        rim_inner = (
            pts[0:1, None, :]
            + inner_r
            * (cos_a[:, :, None] * normals[0:1, None, :] + sin_a[:, :, None] * binormals[0:1, None, :])
        )
        cuff_deep = (
            (pts[0:1] + tangents[0:1] * (0.9 * rads[0]))[:, None, :]
            + (rads[0] * 0.56)
            * (cos_a[:, :, None] * normals[0:1, None, :] + sin_a[:, :, None] * binormals[0:1, None, :])
        )
        rings = np.concatenate([cuff_deep, rim_inner, rings], axis=0)
        m += 2

    verts_list = [rings.reshape(-1, 3)]
    idx_i = np.arange(m - 1)[:, None]
    idx_k = np.arange(sections)[None, :]
    next_k = (idx_k + 1) % sections
    a = idx_i * sections + idx_k
    b = idx_i * sections + next_k
    c = (idx_i + 1) * sections + idx_k
    d = (idx_i + 1) * sections + next_k
    faces_list = [
        np.stack([a, b, d], axis=-1).reshape(-1, 3),
        np.stack([a, d, c], axis=-1).reshape(-1, 3),
    ]

    next_vert_idx = m * sections
    if cap_start:
        start_tip_idx = next_vert_idx
        next_vert_idx += 1
        start_base = pts[0] + tangents[0] * (0.9 * rads[0]) if recess_start_cuff else pts[0] - tangents[0] * (0.40 * rads[0])
        verts_list.append(start_base[None, :])
        k_arr = np.arange(sections)
        nk_arr = (k_arr + 1) % sections
        faces_list.append(np.stack([np.full(sections, start_tip_idx), nk_arr, k_arr], axis=-1))

    if cap_end:
        end_tip_idx = next_vert_idx
        end_tip = pts[-1] + tangents[-1] * (0.40 * rads[-1])
        verts_list.append(end_tip[None, :])
        k_arr = np.arange(sections)
        nk_arr = (k_arr + 1) % sections
        off = (m - 1) * sections
        faces_list.append(np.stack([np.full(sections, end_tip_idx), off + k_arr, off + nk_arr], axis=-1))

    verts = np.vstack(verts_list)
    faces = np.vstack(faces_list)
    mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
    if mesh.is_watertight and mesh.volume < 0:
        mesh.faces = mesh.faces[:, ::-1]
    return mesh


def _create_polyline_tube(
    points: List[np.ndarray],
    radii: List[float],
    sections: int = 16,
    samples_per_segment: int = 4,
    cap_ends: bool = True,
    recess_start_cuff: bool = False,
) -> trimesh.Trimesh:
    """Creates a smooth, gap-free continuous tubular spline through 3D points."""
    if len(points) < 2:
        return trimesh.Trimesh()
    s_pts, s_rads = (
        _sample_catmull_rom(points, radii, samples_per_segment=samples_per_segment)
        if len(points) >= 3 and samples_per_segment > 1
        else ([np.asarray(p, dtype=np.float64) for p in points], [float(r) for r in radii])
    )
    return _sweep_tube_numpy(
        s_pts,
        s_rads,
        sections=sections,
        cap_start=cap_ends,
        cap_end=cap_ends,
        recess_start_cuff=recess_start_cuff,
    )


def _create_fan_pyramid_mesh(
    apex: np.ndarray,
    base: np.ndarray,
    r_apex: float,
    rx_fan_base: float,
    ry_thick_base: float,
    fan_normal_hint: np.ndarray,
    sections: int = 28,
    rings_count: int = 10,
) -> trimesh.Trimesh:
    """
    Creates an anatomical fan-shaped striated renal medullary pyramid lobe:
    - Rounded conical renal papilla at `apex`
    - Flared broad coronal fan widening toward `base` (`rx_fan_base` > `ry_thick_base`)
    - Sculpted converging longitudinal striations with per-vertex dusky-rose color shading
    - Arched convex cortical dome at `base`
    """
    axis = base - apex
    height = float(np.linalg.norm(axis))
    if height < 1e-4:
        return trimesh.Trimesh()
    t_dir = axis / height

    # Orthonormal basis: in-plane coronal fan vector U, out-of-plane AP thickness vector V
    u_dir = np.cross(t_dir, fan_normal_hint)
    if float(np.linalg.norm(u_dir)) < 1e-5:
        u_dir = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    u_dir /= np.linalg.norm(u_dir)
    v_dir = np.cross(t_dir, u_dir)
    v_dir /= np.linalg.norm(v_dir)

    # Profile parameter s from 0.0 (papilla tip) to 1.0 (convex cortical dome apex)
    t_vals = np.linspace(0.06, 0.96, rings_count)
    phis = np.linspace(0.0, 2.0 * np.pi, sections, endpoint=False)
    cos_p = np.cos(phis)[None, :]
    sin_p = np.sin(phis)[None, :]
    striation_wave = np.cos(14.0 * phis)[None, :]

    ring_pts = np.zeros((rings_count, sections, 3), dtype=np.float64)
    ring_colors = np.zeros((rings_count, sections, 4), dtype=np.uint8)

    for idx_t, t in enumerate(t_vals):
        # Smooth fan flaring up to t=0.82, then rounding convexly to cortical dome at t=1.0
        if t <= 0.80:
            frac = t / 0.80
            dist_along = height * (frac * 0.92)
            half_u = r_apex + (rx_fan_base - r_apex) * (frac ** 0.72)
            half_v = r_apex + (ry_thick_base - r_apex) * (frac ** 0.82)
            stria_amp = 0.085 * np.sin(np.pi * frac)
        else:
            dome_t = (t - 0.80) / 0.20  # 0 -> 1 over dome cap
            dome_cos = np.cos(dome_t * (np.pi * 0.44))
            dome_sin = np.sin(dome_t * (np.pi * 0.44))
            dist_along = height * (0.92 + 0.14 * dome_sin)
            half_u = rx_fan_base * dome_cos
            half_v = ry_thick_base * dome_cos
            stria_amp = 0.025 * dome_cos

        center_pt = apex + t_dir * dist_along
        mod = 1.0 + stria_amp * striation_wave[0]
        ring_pts[idx_t] = (
            center_pt[None, :]
            + (half_u * mod * cos_p[0])[:, None] * u_dir[None, :]
            + (half_v * mod * sin_p[0])[:, None] * v_dir[None, :]
        )

        # Bake rich dusky-rose striated fiber colors (ridges warm terracotta-rose, grooves deep mauve-crimson)
        shade = 0.5 + 0.5 * striation_wave[0]
        r_col = np.clip(112 + 54 * shade + 14 * t, 0, 255).astype(np.uint8)
        g_col = np.clip(36 + 34 * shade + 8 * (1.0 - t), 0, 255).astype(np.uint8)
        b_col = np.clip(34 + 28 * shade + 6 * (1.0 - t), 0, 255).astype(np.uint8)
        ring_colors[idx_t, :, 0] = r_col
        ring_colors[idx_t, :, 1] = g_col
        ring_colors[idx_t, :, 2] = b_col
        ring_colors[idx_t, :, 3] = 255

    verts_body = ring_pts.reshape(-1, 3)
    cols_body = ring_colors.reshape(-1, 4)

    papilla_tip = (apex - t_dir * (0.35 * r_apex))[None, :]
    dome_tip = (apex + t_dir * (1.08 * height))[None, :]
    papilla_col = np.array([[182, 92, 86, 255]], dtype=np.uint8)
    dome_col = np.array([[162, 68, 62, 255]], dtype=np.uint8)

    verts = np.vstack([verts_body, papilla_tip, dome_tip])
    colors = np.vstack([cols_body, papilla_col, dome_col])

    idx_i = np.arange(rings_count - 1)[:, None]
    idx_k = np.arange(sections)[None, :]
    next_k = (idx_k + 1) % sections
    a = idx_i * sections + idx_k
    b = idx_i * sections + next_k
    c = (idx_i + 1) * sections + idx_k
    d = (idx_i + 1) * sections + next_k

    start_tip_idx = rings_count * sections
    end_tip_idx = start_tip_idx + 1
    k_arr = np.arange(sections)
    nk_arr = (k_arr + 1) % sections
    off = (rings_count - 1) * sections

    faces = np.vstack(
        [
            np.stack([a, b, d], axis=-1).reshape(-1, 3),
            np.stack([a, d, c], axis=-1).reshape(-1, 3),
            np.stack([np.full(sections, start_tip_idx), nk_arr, k_arr], axis=-1),
            np.stack([np.full(sections, end_tip_idx), off + k_arr, off + nk_arr], axis=-1),
        ]
    )

    mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
    if mesh.is_watertight and mesh.volume < 0:
        mesh.faces = mesh.faces[:, ::-1]
    mesh.visual.vertex_colors = colors
    return mesh


class AnatomicalKidneyBuilder:
    """
    Builds a medical-atlas-grade 3D anatomical kidney package referenced from
    realistic surgical anatomy plates: true C-bean silhouette, deep medial hilum,
    7 radial fan-shaped striated pyramids, warm ivory flared calyces/pelvis/ureter,
    and sinuous interlobar & arcuate arterial/venous arches.
    """

    def __init__(
        self,
        center: Tuple[float, float, float] = (20.0, 10.0, 50.0),
        radii: Tuple[float, float, float] = (19.0, 14.0, 44.0),
        stone_center: Optional[Tuple[float, float, float]] = None,
        stone_radius: float = 6.2,
        side: str = "left",
    ) -> None:
        self.center = np.array(center, dtype=np.float64)
        self.rx = max(6.0, float(radii[0]))
        self.ry = max(5.0, float(radii[1]))
        self.rz = max(10.0, float(radii[2]))
        self.sx = self.rx / 19.0
        self.sy = self.ry / 14.0
        self.sz = self.rz / 44.0
        self.s_rad = min(self.sx, self.sy, self.sz)
        self.side = str(side or "left").lower().strip()
        self.is_right = self.side == "right"
        if stone_center is not None:
            sc = np.array(stone_center, dtype=np.float64)
            if self.is_right:
                sc[0] = 2.0 * self.center[0] - sc[0]
            self.stone_center_override = sc
        else:
            self.stone_center_override = None
        self.stone_radius = max(1.5, float(stone_radius))

        # 7 anatomical radial lobe angles sweeping cleanly from superior to inferior pole
        self._lobe_angles_deg = [80.0, 53.0, 26.0, 0.0, -26.0, -53.0, -80.0]
        # True 3D Brödel/Hodson anterior (-Y) and posterior (+Y) calyceal/pyramidal rows
        # (index 5 at -53 deg is the posterior lower-pole calyx receiving PCNL calculi)
        self._lobe_y_offsets = [-2.6, 3.3, -3.4, 2.8, -3.4, 3.6, -2.5]

    def _pt(self, dx_ref: float, dy_ref: float, dz_ref: float) -> np.ndarray:
        """Maps adult reference kidney offset (dx, dy, dz) cleanly to current radii."""
        return self.center + np.array(
            [dx_ref * self.sx, dy_ref * self.sy, dz_ref * self.sz], dtype=np.float64
        )

    def _hilum_offset(self, dx: np.ndarray, dy: np.ndarray, dz: np.ndarray) -> np.ndarray:
        """
        Sculpts a true concave medial renal hilum cleft (kidney-bean indentation at dx < 0, dz ~ 0)
        plus gentle medial curving of upper/lower poles matching medical-atlas kidney silhouettes.
        Note: `dx_smooth = dx + hilum_offset(...)`. Making `hilum_offset < 0` on the medial
        center pulls the surface INWARD toward `+X` (forming a concave hilum bay).
        """
        w_medial = 1.0 / (1.0 + np.exp((dx - 0.5 * self.sx) / max(0.8, 2.8 * self.sx)))
        hilum_depth = 7.6 * self.sx
        hilum_cleft = hilum_depth * np.exp(
            -((dz / max(2.0, 14.0 * self.sz)) ** 2 + ((dy - 0.4 * self.sy) / max(1.5, 9.0 * self.sy)) ** 2)
        ) * w_medial
        # Upper & lower poles gently flare slightly medial (`+c_curve` -> more negative dx)
        pole_t = np.clip(np.abs(dz) / max(self.rz, 1e-4), 0.0, 1.0)
        c_curve = 2.2 * self.sx * (np.sin(np.pi * pole_t) ** 1.6) * w_medial
        return c_curve - hilum_cleft

    def _normalized_kidney_radius(self, pts: np.ndarray, *, canonical: bool = False) -> np.ndarray:
        """Evaluates hilum-aware normalized kidney coordinate (1.0 == renal cortex surface)."""
        dx = pts[:, 0] - self.center[0]
        if self.is_right and not canonical:
            dx = -dx
        dy = pts[:, 1] - self.center[1]
        dz = pts[:, 2] - self.center[2]
        dx_smooth = dx + self._hilum_offset(dx, dy, dz)
        return np.sqrt((dx_smooth / self.rx) ** 2 + (dy / self.ry) ** 2 + (dz / self.rz) ** 2)

    def _orient_mesh_for_side(self, mesh: trimesh.Trimesh) -> trimesh.Trimesh:
        """Mirrors canonical left-sided meshes across `center.x` when building a right kidney."""
        if self.is_right and len(mesh.vertices) > 0:
            verts = mesh.vertices.copy()
            verts[:, 0] = 2.0 * self.center[0] - verts[:, 0]
            mesh.vertices = verts
            if len(mesh.faces) > 0:
                mesh.faces = mesh.faces[:, ::-1]
            mesh.fix_normals()
        return mesh

    def _surface_point_at_angle(self, angle_deg: float, radial_fraction: float, y_bias: float = 0.0) -> np.ndarray:
        """Returns 3D point radiating cleanly from the medial renal sinus focal hub into the lobe."""
        rad = np.deg2rad(angle_deg)
        sinus_anchor = self.center + np.array([-3.2 * self.sx, 0.0, 0.0], dtype=np.float64)
        vx = np.cos(rad) * (self.rx * 1.15)
        vz = np.sin(rad) * self.rz
        pt = sinus_anchor + np.array(
            [vx * radial_fraction, y_bias * self.sy, vz * radial_fraction], dtype=np.float64
        )
        # Solve along ray from sinus_anchor so radial_fraction=1.0 hits the cortical surface
        for _ in range(4):
            r_cur = float(self._normalized_kidney_radius(pt[None, :], canonical=True)[0])
            if r_cur > 1e-5:
                scale = radial_fraction / r_cur
                rel = pt - sinus_anchor
                pt[0] = sinus_anchor[0] + rel[0] * scale
                pt[2] = sinus_anchor[2] + rel[2] * scale
        return pt

    def _contain_vertices_inside_cortex(
        self,
        mesh: trimesh.Trimesh,
        max_norm: float = 0.80,
        intrarenal_only_min_dx_ratio: Optional[float] = None,
    ) -> trimesh.Trimesh:
        """
        Ensures intrarenal vertices stay strictly inside `max_norm * cortex surface`
        without clipping extrarenal medial hilum pedicles (ureter / main artery & vein).
        """
        if len(mesh.vertices) == 0:
            return mesh

        verts = mesh.vertices.copy()
        for _ in range(3):
            r_norm = self._normalized_kidney_radius(verts, canonical=True)
            mask = r_norm > max_norm
            if intrarenal_only_min_dx_ratio is not None:
                dx = verts[:, 0] - self.center[0]
                dz = verts[:, 2] - self.center[2]
                is_pedicle = (dx < intrarenal_only_min_dx_ratio * self.rx) & (np.abs(dz) <= 0.36 * self.rz)
                mask &= ~is_pedicle
            if not np.any(mask):
                break
            rel = verts[mask] - self.center
            factor = (max_norm - 0.015) / r_norm[mask][:, None]
            verts[mask] = self.center + rel * factor

        mesh.vertices = verts
        mesh.fix_normals()
        return mesh

    def build_renal_capsule(self) -> trimesh.Trimesh:
        """
        Builds the smooth, dark mahogany-terracotta fibrous renal capsule as a continuous
        C-shaped outer hull via SDF marching cubes.
        """
        res = max(0.75, min(0.95, 0.060 * min(self.rx, self.ry)))
        pad_x = max(5.5, 7.5 * self.sx)
        pad_y = max(4.0, 5.5 * self.sy)
        pad_z = max(4.0, 5.5 * self.sz)
        x_range = np.arange(self.center[0] - self.rx - pad_x, self.center[0] + self.rx + pad_x, res)
        y_range = np.arange(self.center[1] - self.ry - pad_y, self.center[1] + self.ry + pad_y, res)
        z_range = np.arange(self.center[2] - self.rz - pad_z, self.center[2] + self.rz + pad_z, res)

        X, Y, Z = np.meshgrid(x_range, y_range, z_range, indexing="ij")
        dx = X - self.center[0]
        dy = Y - self.center[1]
        dz = Z - self.center[2]

        dx_smooth = dx + self._hilum_offset(dx, dy, dz)
        cap_rx = self.rx + max(0.5, 0.75 * self.s_rad)
        cap_ry = self.ry + max(0.5, 0.75 * self.s_rad)
        cap_rz = self.rz + max(0.5, 0.75 * self.s_rad)
        # Subtle organic surface lobular ripples matching anatomical capsule plates
        lobules = 0.010 * np.sin(2.8 * dz / max(4.0, 14.0 * self.sz)) * np.cos(
            2.4 * dy / max(3.5, 10.0 * self.sy)
        )
        sdf = np.sqrt((dx_smooth / cap_rx) ** 2 + (dy / cap_ry) ** 2 + (dz / cap_rz) ** 2) + lobules - 1.0

        padded = np.pad(sdf, 1, mode="constant", constant_values=1.0)
        verts, faces, normals, _ = marching_cubes(padded, level=0.0, spacing=(res, res, res))
        phys_verts = np.zeros_like(verts)
        phys_verts[:, 0] = (x_range[0] - res) + verts[:, 0]
        phys_verts[:, 1] = (y_range[0] - res) + verts[:, 1]
        phys_verts[:, 2] = (z_range[0] - res) + verts[:, 2]

        mesh = trimesh.Trimesh(vertices=phys_verts, faces=faces, vertex_normals=normals, process=True)
        mesh.fix_normals()
        if mesh.volume < 0:
            mesh.faces = mesh.faces[:, ::-1]
            mesh.fix_normals()
        if len(mesh.faces) > 0:
            trimesh.smoothing.filter_taubin(mesh, lamb=0.5, nu=0.5128, iterations=8)

        parts = trimesh.graph.split(mesh)
        if len(parts) > 1:
            mesh = max(parts, key=lambda p: len(p.faces))

        color = [148, 56, 48, 225]
        mesh.visual.vertex_colors = np.full((len(mesh.vertices), 4), color, dtype=np.uint8)
        return self._orient_mesh_for_side(mesh)

    def build_kidney_cortex(self, cutaway: bool = False) -> trimesh.Trimesh:
        """
        Builds the C-shaped reddish-terracotta renal cortex parenchyma via SDF marching cubes.
        """
        res = max(0.75, min(0.95, 0.060 * min(self.rx, self.ry)))
        pad_x = max(5.5, 7.5 * self.sx)
        pad_y = max(4.0, 5.5 * self.sy)
        pad_z = max(4.0, 5.5 * self.sz)
        x_range = np.arange(self.center[0] - self.rx - pad_x, self.center[0] + self.rx + pad_x, res)
        y_range = np.arange(self.center[1] - self.ry - pad_y, self.center[1] + self.ry + pad_y, res)
        z_range = np.arange(self.center[2] - self.rz - pad_z, self.center[2] + self.rz + pad_z, res)

        X, Y, Z = np.meshgrid(x_range, y_range, z_range, indexing="ij")
        dx = X - self.center[0]
        dy = Y - self.center[1]
        dz = Z - self.center[2]

        dx_smooth = dx + self._hilum_offset(dx, dy, dz)
        lobulation = 0.012 * np.sin(2.8 * dz / max(4.0, 14.0 * self.sz)) * np.cos(
            2.4 * dy / max(3.5, 10.0 * self.sy)
        )
        sdf = np.sqrt((dx_smooth / self.rx) ** 2 + (dy / self.ry) ** 2 + (dz / self.rz) ** 2) + lobulation - 1.0

        if cutaway:
            sdf = np.maximum(sdf, -(dy + 0.5 * self.sy) / self.ry)

        padded = np.pad(sdf, 1, mode="constant", constant_values=1.0)
        verts, faces, normals, _ = marching_cubes(padded, level=0.0, spacing=(res, res, res))
        phys_verts = np.zeros_like(verts)
        phys_verts[:, 0] = (x_range[0] - res) + verts[:, 0]
        phys_verts[:, 1] = (y_range[0] - res) + verts[:, 1]
        phys_verts[:, 2] = (z_range[0] - res) + verts[:, 2]

        mesh = trimesh.Trimesh(vertices=phys_verts, faces=faces, vertex_normals=normals, process=True)
        mesh.fix_normals()
        if mesh.volume < 0:
            mesh.faces = mesh.faces[:, ::-1]
            mesh.fix_normals()
        if len(mesh.faces) > 0:
            trimesh.smoothing.filter_taubin(mesh, lamb=0.5, nu=0.5128, iterations=8)

        parts = trimesh.graph.split(mesh)
        if len(parts) > 1:
            mesh = max(parts, key=lambda p: len(p.faces))

        color = [158, 62, 54, 255]
        mesh.visual.vertex_colors = np.full((len(mesh.vertices), 4), color, dtype=np.uint8)
        return self._orient_mesh_for_side(mesh)

    def build_sinus_adipose_tissue(self) -> trimesh.Trimesh:
        """
        Builds subtle delicate golden-ivory adipose pockets tucked deeply inside the
        renal sinus around the vascular hilum (never obstructing calyces or protruding).
        """
        res = max(0.60, min(0.85, 0.048 * self.rx))
        x_range = np.arange(self.center[0] - 5.5 * self.sx, self.center[0] + 5.0 * self.sx, res)
        y_range = np.arange(self.center[1] - 4.5 * self.sy, self.center[1] + 5.5 * self.sy, res)
        z_range = np.arange(self.center[2] - 13.0 * self.sz, self.center[2] + 13.0 * self.sz, res)

        X, Y, Z = np.meshgrid(x_range, y_range, z_range, indexing="ij")
        dx = X - self.center[0]
        dy = Y - self.center[1]
        dz = Z - self.center[2]

        dist_fat = (
            ((dx + 1.0 * self.sx) / max(1.2, 2.8 * self.sx)) ** 2
            + ((dy - 0.6 * self.sy) / max(1.2, 2.4 * self.sy)) ** 2
            + (dz / max(2.5, 9.0 * self.sz)) ** 2
        )
        lobules = 0.09 * np.sin(3.2 * dz / max(2.0, 4.0 * self.sz)) * np.cos(
            3.0 * dx / max(1.5, 3.0 * self.sx)
        )
        sdf = np.sqrt(np.maximum(dist_fat + lobules, 1e-6)) - 1.0

        padded = np.pad(sdf, 1, mode="constant", constant_values=1.0)
        verts, faces, normals, _ = marching_cubes(padded, level=0.0, spacing=(res, res, res))
        phys_verts = np.zeros_like(verts)
        phys_verts[:, 0] = (x_range[0] - res) + verts[:, 0]
        phys_verts[:, 1] = (y_range[0] - res) + verts[:, 1]
        phys_verts[:, 2] = (z_range[0] - res) + verts[:, 2]

        mesh = trimesh.Trimesh(vertices=phys_verts, faces=faces, vertex_normals=normals, process=True)
        mesh.fix_normals()
        if mesh.volume < 0:
            mesh.faces = mesh.faces[:, ::-1]
            mesh.fix_normals()
        if len(mesh.faces) > 0:
            trimesh.smoothing.filter_taubin(mesh, lamb=0.45, nu=0.46, iterations=6)
        self._contain_vertices_inside_cortex(mesh, max_norm=0.48)
        color = [238, 214, 152, 200]
        mesh.visual.vertex_colors = np.full((len(mesh.vertices), 4), color, dtype=np.uint8)
        return self._orient_mesh_for_side(mesh)

    def build_medullary_pyramids(self) -> trimesh.Trimesh:
        """
        Builds 7 broad fan-shaped striated renal medullary pyramids arrayed radially along the
        C-shaped kidney crescent, pointing smoothly into minor calyx papillae while leaving
        a clear cortical margin and Columns of Bertin.
        """
        s_p = self.s_rad
        s_vol = max(self.s_rad, 0.72 * min(self.sx, self.sy))
        meshes: List[trimesh.Trimesh] = []
        fan_hint = np.array([0.0, 1.0, 0.0], dtype=np.float64)

        for ang_deg, y_off in zip(self._lobe_angles_deg, self._lobe_y_offsets):
            apex = self._surface_point_at_angle(ang_deg, 0.40, y_bias=y_off)
            base = self._surface_point_at_angle(ang_deg, 0.72, y_bias=y_off * 0.78)
            # Plump 3D rounded fan cone filling anterior/posterior renal parenchyma volume
            pyr = _create_fan_pyramid_mesh(
                apex=apex,
                base=base,
                r_apex=1.10 * s_vol,
                rx_fan_base=4.7 * s_p,
                ry_thick_base=3.75 * self.sy,
                fan_normal_hint=fan_hint,
                sections=28,
                rings_count=12,
            )
            if len(pyr.vertices) > 0:
                meshes.append(pyr)

        pyramids_mesh = trimesh.util.concatenate(meshes)
        self._contain_vertices_inside_cortex(pyramids_mesh, max_norm=0.77)
        return self._orient_mesh_for_side(pyramids_mesh)

    def build_collecting_system(self) -> trimesh.Trimesh:
        """
        Builds the warm cream-ivory pelvicalyceal system in full 3D depth:
        7 flared trumpet minor calyx cups staggered across anterior & posterior rows,
        3D curved major calyces, broad rounded renal pelvis funnel, and a continuous ureter
        descending cleanly along the posterior-medial lower pole.
        """
        s_c = max(self.s_rad, 0.78 * min(self.sx, self.sy))
        pelvis_core = self._pt(-5.2, 0.8, 0.0)
        meshes: List[trimesh.Trimesh] = []

        # 1. Funnel Renal Pelvis -> UPJ -> smooth descending ureter posterior-medial to lower pole
        ureter_pts = [
            pelvis_core,
            self._pt(-8.5, 1.0, -2.0),
            self._pt(-12.5, 1.1, -6.5),
            self._pt(-16.5, 1.0, -14.0),
            self._pt(-19.0, 0.85, -24.5),
            self._pt(-19.5, 0.70, -36.0),
            self._pt(-19.0, 0.55, -47.0),
            self._pt(-18.2, 0.45, -56.0),
        ]
        ureter_rads = [
            4.5 * s_c,
            3.8 * s_c,
            3.0 * s_c,
            2.2 * s_c,
            1.85 * s_c,
            1.75 * s_c,
            1.68 * s_c,
            1.65 * s_c,
        ]
        meshes.append(_create_polyline_tube(ureter_pts, ureter_rads, sections=20, samples_per_segment=5))

        # 2. 3 Smooth curved Major Calyx stems -> 7 flared 3D Minor Calyx cups embracing papillae
        sup_hub = self._surface_point_at_angle(48.0, 0.24, y_bias=-0.4)
        mid_hub = self._surface_point_at_angle(0.0, 0.22, y_bias=0.3)
        inf_hub = self._surface_point_at_angle(-48.0, 0.24, y_bias=1.2)

        meshes.append(
            _create_polyline_tube(
                [pelvis_core, 0.5 * (pelvis_core + sup_hub) + np.array([0.0, -0.3 * self.sy, 2.0 * self.sz]), sup_hub],
                [3.3 * s_c, 2.5 * s_c, 2.0 * s_c],
                sections=16,
                samples_per_segment=4,
            )
        )
        meshes.append(
            _create_polyline_tube(
                [pelvis_core, mid_hub],
                [3.1 * s_c, 2.2 * s_c],
                sections=16,
                samples_per_segment=3,
            )
        )
        meshes.append(
            _create_polyline_tube(
                [pelvis_core, 0.5 * (pelvis_core + inf_hub) + np.array([0.0, 0.4 * self.sy, -2.0 * self.sz]), inf_hub],
                [3.4 * s_c, 2.6 * s_c, 2.1 * s_c],
                sections=16,
                samples_per_segment=4,
            )
        )

        # Match detected stone location to the closest calyx so calculi sit squarely inside a formed cup
        target_lobe_idx = -1
        papilla_pts = [
            self._surface_point_at_angle(ang_deg, 0.36, y_bias=y_off)
            for ang_deg, y_off in zip(self._lobe_angles_deg, self._lobe_y_offsets)
        ]
        if self.stone_center_override is not None and len(papilla_pts) > 0:
            dists = [float(np.linalg.norm(p - self.stone_center_override)) for p in papilla_pts]
            target_lobe_idx = int(np.argmin(dists))

        hubs = [sup_hub, sup_hub, mid_hub, mid_hub, mid_hub, inf_hub, inf_hub]
        for idx, (hub, papilla) in enumerate(zip(hubs, papilla_pts)):
            fornix_rad = 2.35 * s_c
            if idx == target_lobe_idx and self.stone_center_override is not None:
                stone_r = float(self._normalized_kidney_radius(self.stone_center_override[None, :], canonical=True)[0])
                cup_center = self.stone_center_override.copy()
                if stone_r > 0.50:
                    cup_center = self.center + (cup_center - self.center) * (0.50 / stone_r)
                papilla = cup_center
                fornix_rad = max(2.55 * s_c, min(3.6 * s_c, self.stone_radius * 1.18))

            rad_dir = papilla - hub
            dir_len = float(np.linalg.norm(rad_dir))
            unit = rad_dir / max(dir_len, 1e-6)
            neck = hub + unit * (dir_len * 0.45)
            fornix_rim = papilla + unit * (0.95 * s_c)
            cup = _create_polyline_tube(
                [hub, neck, papilla, fornix_rim],
                [1.8 * s_c, 1.35 * s_c, 2.05 * s_c, fornix_rad],
                sections=16,
                samples_per_segment=4,
                recess_start_cuff=False,
            )
            if len(cup.vertices) > 0:
                meshes.append(cup)

        system_mesh = trimesh.util.concatenate([m for m in meshes if len(m.vertices) > 0])
        verts = system_mesh.vertices.copy()
        r_norm = self._normalized_kidney_radius(verts, canonical=True)
        dx = verts[:, 0] - self.center[0]
        dz = verts[:, 2] - self.center[2]
        is_ureter_extrarenal = (dx < -0.48 * self.rx) & (dz < 0.05 * self.rz)
        clamp_mask = (r_norm > 0.64) & (~is_ureter_extrarenal)
        if np.any(clamp_mask):
            factor = 0.62 / r_norm[clamp_mask][:, None]
            verts[clamp_mask] = self.center + (verts[clamp_mask] - self.center) * factor
            system_mesh.vertices = verts
            system_mesh.fix_normals()

        # Warm anatomical ivory/cream urothelium matching atlas plates 2 & 3
        color = [234, 218, 184, 255]
        system_mesh.visual.vertex_colors = np.full((len(system_mesh.vertices), 4), color, dtype=np.uint8)
        return self._orient_mesh_for_side(system_mesh)

    def _build_interlobar_and_arcuate_vascular_branches(
        self,
        hilum_anchor: np.ndarray,
        caliber_scale: float,
        y_plane_shift: float,
        angular_offset_deg: float = 0.0,
        radial_offset: float = 0.0,
    ) -> List[trimesh.Trimesh]:
        """
        Generates sinuous interlobar branches winding cleanly through Columns of Bertin
        between adjacent pyramids and curving gracefully into paired arcuate arches over
        every pyramid base with short cortical twigs (side-by-side artery/vein separation).
        """
        s_v = max(self.s_rad, 0.78 * min(self.sx, self.sy)) * caliber_scale
        meshes: List[trimesh.Trimesh] = []

        # 3D staggered segmental trunks hugging anterior & posterior renal sinus
        seg_targets = [
            self._surface_point_at_angle(62.0 + angular_offset_deg, 0.28, y_bias=y_plane_shift * 0.8 + 2.0),
            self._surface_point_at_angle(14.0 + angular_offset_deg, 0.26, y_bias=y_plane_shift * 0.8 - 2.2),
            self._surface_point_at_angle(-14.0 + angular_offset_deg, 0.26, y_bias=y_plane_shift * 0.8 + 2.2),
            self._surface_point_at_angle(-62.0 + angular_offset_deg, 0.28, y_bias=y_plane_shift * 0.8 - 2.0),
        ]
        for seg_pt in seg_targets:
            mid_bend = 0.5 * (hilum_anchor + seg_pt) + np.array(
                [0.6 * self.sx, 0.4 * y_plane_shift * self.sy, 0.0], dtype=np.float64
            )
            meshes.append(
                _create_polyline_tube(
                    [hilum_anchor, mid_bend, seg_pt],
                    [1.55 * s_v, 1.22 * s_v, 0.92 * s_v],
                    sections=14,
                    samples_per_segment=4,
                )
            )

        cmj_r = 0.73 + radial_offset
        for i in range(len(self._lobe_angles_deg) - 1):
            inter_deg = 0.5 * (self._lobe_angles_deg[i] + self._lobe_angles_deg[i + 1]) + angular_offset_deg
            seg_origin = seg_targets[min(i // 2, 3)]
            y_a = self._lobe_y_offsets[i]
            y_b = self._lobe_y_offsets[i + 1]
            # Alternate anterior & posterior vascular columns so trunks curve across full 3D AP depth
            col_sign = 1.0 if (i % 2 == 0) else -1.0
            y_col = col_sign * 2.5 + y_plane_shift * 0.55

            p_sinus = self._surface_point_at_angle(inter_deg, 0.36, y_bias=y_col * 0.72)
            p_mid_col = self._surface_point_at_angle(inter_deg, 0.55, y_bias=y_col * 0.88)
            p_cmj = self._surface_point_at_angle(inter_deg, cmj_r, y_bias=y_col)
            meshes.append(
                _create_polyline_tube(
                    [seg_origin, p_sinus, p_mid_col, p_cmj],
                    [0.86 * s_v, 0.74 * s_v, 0.60 * s_v, 0.46 * s_v],
                    sections=12,
                    samples_per_segment=4,
                )
            )

            # Arcuate arches curve around BOTH flanking pyramid domes in full 3D Y depth
            for sweep, y_lobe in ((-11.0, y_a), (11.0, y_b)):
                y_arc_mid = 0.4 * y_col + 0.6 * y_lobe + y_plane_shift * 0.25
                y_arc_end = y_lobe * 0.90 + y_plane_shift * 0.20
                arc_mid = self._surface_point_at_angle(inter_deg + sweep * 0.55, cmj_r + 0.015, y_bias=y_arc_mid)
                arc_end = self._surface_point_at_angle(inter_deg + sweep, cmj_r + 0.005, y_bias=y_arc_end)
                meshes.append(
                    _create_polyline_tube(
                        [p_cmj, arc_mid, arc_end],
                        [0.44 * s_v, 0.35 * s_v, 0.23 * s_v],
                        sections=10,
                        samples_per_segment=3,
                    )
                )
                twig_tip = self._surface_point_at_angle(inter_deg + sweep * 0.6, cmj_r + 0.075, y_bias=y_arc_mid * 0.85)
                meshes.append(
                    _create_polyline_tube(
                        [arc_mid, twig_tip],
                        [0.23 * s_v, 0.13 * s_v],
                        sections=8,
                        samples_per_segment=2,
                    )
                )

        for pole_ang, pole_y, pole_seg, sweep in (
            (80.0, self._lobe_y_offsets[0], seg_targets[0], 14.0),
            (-80.0, self._lobe_y_offsets[-1], seg_targets[3], -14.0),
        ):
            a_col = pole_ang - sweep * 0.9 + angular_offset_deg
            p_col = self._surface_point_at_angle(a_col, 0.56, y_bias=pole_y * 0.6 + y_plane_shift * 0.3)
            p_cmj = self._surface_point_at_angle(a_col, cmj_r, y_bias=pole_y * 0.8 + y_plane_shift * 0.2)
            p_cap = self._surface_point_at_angle(pole_ang + angular_offset_deg, cmj_r + 0.01, y_bias=pole_y * 0.85)
            meshes.append(
                _create_polyline_tube(
                    [pole_seg, p_col, p_cmj, p_cap],
                    [0.76 * s_v, 0.58 * s_v, 0.42 * s_v, 0.25 * s_v],
                    sections=10,
                    samples_per_segment=3,
                )
            )

        return meshes

    def build_arterial_tree(self) -> trimesh.Trimesh:
        """
        Builds the curved crimson renal artery tree with open beveled proximal lumen cuff,
        pre-hilum divisions, and 3D interlobar & arcuate arches embracing anterior & posterior pyramids.
        """
        s_a = max(self.s_rad, 0.78 * min(self.sx, self.sy))
        aorta_origin = self._pt(-24.0, 1.0, 5.2)
        hilum_artery = self._pt(-9.5, 0.8, 2.2)

        main_trunk = _create_polyline_tube(
            [aorta_origin, self._pt(-18.5, 0.95, 4.4), self._pt(-14.0, 0.88, 3.2), hilum_artery],
            [2.25 * s_a, 2.10 * s_a, 1.92 * s_a, 1.75 * s_a],
            sections=20,
            samples_per_segment=5,
            recess_start_cuff=True,
        )
        pre_branch_sup = _create_polyline_tube(
            [self._pt(-16.0, 0.90, 3.8), self._pt(-12.2, 1.2, 6.2), self._surface_point_at_angle(62.0, 0.28, y_bias=0.8)],
            [1.38 * s_a, 1.15 * s_a, 0.88 * s_a],
            sections=14,
            samples_per_segment=4,
        )
        pre_branch_inf = _create_polyline_tube(
            [self._pt(-15.0, 0.85, 3.3), self._pt(-11.2, -0.8, -1.8), self._surface_point_at_angle(-62.0, 0.28, y_bias=-0.6)],
            [1.28 * s_a, 1.05 * s_a, 0.85 * s_a],
            sections=14,
            samples_per_segment=4,
        )

        branches = [main_trunk, pre_branch_sup, pre_branch_inf]
        branches.extend(
            self._build_interlobar_and_arcuate_vascular_branches(
                hilum_anchor=hilum_artery,
                caliber_scale=0.92,
                y_plane_shift=0.95,
                angular_offset_deg=2.2,
                radial_offset=0.02,
            )
        )

        artery_mesh = trimesh.util.concatenate([m for m in branches if len(m.vertices) > 0])
        self._contain_vertices_inside_cortex(artery_mesh, max_norm=0.86, intrarenal_only_min_dx_ratio=-0.28)
        color = [212, 40, 36, 255]
        artery_mesh.visual.vertex_colors = np.full((len(artery_mesh.vertices), 4), color, dtype=np.uint8)
        return self._orient_mesh_for_side(artery_mesh)

    def build_venous_tree(self) -> trimesh.Trimesh:
        """
        Builds the cobalt-blue renal venous drainage tree with anterior/inferior hilum entry,
        beveled proximal caval lumen cuff, and 3D anterior/posterior arcuate arches.
        """
        s_v = max(self.s_rad, 0.78 * min(self.sx, self.sy))
        vena_cava_origin = self._pt(-24.8, -1.4, -2.8)
        hilum_vein = self._pt(-9.0, -0.9, -1.0)

        main_vein = _create_polyline_tube(
            [vena_cava_origin, self._pt(-19.2, -1.25, -2.2), self._pt(-14.0, -1.05, -1.5), hilum_vein],
            [2.75 * s_v, 2.55 * s_v, 2.30 * s_v, 2.05 * s_v],
            sections=20,
            samples_per_segment=5,
            recess_start_cuff=True,
        )
        pre_vein_inf = _create_polyline_tube(
            [self._pt(-15.5, -1.10, -1.8), self._pt(-11.2, -1.3, -5.8), self._surface_point_at_angle(-62.0, 0.28, y_bias=-1.4)],
            [1.70 * s_v, 1.40 * s_v, 1.05 * s_v],
            sections=14,
            samples_per_segment=4,
        )
        pre_vein_sup = _create_polyline_tube(
            [self._pt(-14.8, -1.05, -1.4), self._pt(-10.5, 0.5, 3.2), self._surface_point_at_angle(62.0, 0.28, y_bias=-0.6)],
            [1.50 * s_v, 1.22 * s_v, 0.95 * s_v],
            sections=14,
            samples_per_segment=4,
        )

        branches = [main_vein, pre_vein_inf, pre_vein_sup]
        branches.extend(
            self._build_interlobar_and_arcuate_vascular_branches(
                hilum_anchor=hilum_vein,
                caliber_scale=0.98,
                y_plane_shift=-0.95,
                angular_offset_deg=-2.2,
                radial_offset=0.0,
            )
        )

        vein_mesh = trimesh.util.concatenate([m for m in branches if len(m.vertices) > 0])
        self._contain_vertices_inside_cortex(vein_mesh, max_norm=0.86, intrarenal_only_min_dx_ratio=-0.28)
        color = [36, 90, 196, 255]
        vein_mesh.visual.vertex_colors = np.full((len(vein_mesh.vertices), 4), color, dtype=np.uint8)
        return self._orient_mesh_for_side(vein_mesh)

    def build_nerve_plexus(self) -> trimesh.Trimesh:
        """
        Builds fine sympathetic & sensory renal nerve plexus filaments wrapping the arterial pedicle.
        """
        s_n = self.s_rad
        hilum_root = self._pt(-21.0, 0.8, 3.6)
        meshes = [
            _create_polyline_tube(
                [hilum_root, self._pt(-12.0, 1.6, 3.8), self._pt(-5.0, 1.8, 3.0), self._pt(1.0, 2.0, 4.5)],
                [0.48 * s_n, 0.40 * s_n, 0.32 * s_n, 0.22 * s_n],
                sections=10,
                samples_per_segment=4,
            ),
            _create_polyline_tube(
                [self._pt(-19.5, -0.6, 2.2), self._pt(-10.0, -0.4, 1.0), self._pt(-3.5, -0.2, 0.2), self._pt(1.5, -0.2, -3.0)],
                [0.42 * s_n, 0.36 * s_n, 0.28 * s_n, 0.20 * s_n],
                sections=10,
                samples_per_segment=4,
            ),
        ]
        nerve_mesh = trimesh.util.concatenate([m for m in meshes if len(m.vertices) > 0])
        self._contain_vertices_inside_cortex(nerve_mesh, max_norm=0.72, intrarenal_only_min_dx_ratio=-0.32)
        color = [234, 179, 8, 240]
        nerve_mesh.visual.vertex_colors = np.full((len(nerve_mesh.vertices), 4), color, dtype=np.uint8)
        return self._orient_mesh_for_side(nerve_mesh)

    def build_nephron_functional_unit(self) -> trimesh.Trimesh:
        """
        Builds a compact 3D micro-anatomy Nephron unit tucked smoothly inside the
        superior-lateral renal cortex without breaching the cortical wall.
        """
        s_m = self.s_rad
        glom_center = self._surface_point_at_angle(43.0, 0.78, y_bias=0.3)
        meshes = []

        glom = trimesh.creation.icosphere(subdivisions=2, radius=0.90 * s_m)
        glom.apply_translation(glom_center)
        glom.visual.vertex_colors = np.full((len(glom.vertices), 4), [220, 38, 38, 255], dtype=np.uint8)
        meshes.append(glom)

        bowman = trimesh.creation.icosphere(subdivisions=2, radius=1.25 * s_m)
        bowman.apply_translation(glom_center)
        bowman.visual.vertex_colors = np.full((len(bowman.vertices), 4), [250, 204, 21, 140], dtype=np.uint8)
        meshes.append(bowman)

        pct_points = [
            glom_center + np.array([0.8 * self.sx, 0.0, 0.0]),
            glom_center + np.array([1.4 * self.sx, 0.5 * self.sy, 0.3 * self.sz]),
            glom_center + np.array([1.0 * self.sx, 0.9 * self.sy, 0.7 * self.sz]),
            glom_center + np.array([0.4 * self.sx, 0.6 * self.sy, 0.9 * self.sz]),
            glom_center + np.array([0.0, 0.2 * self.sy, -0.3 * self.sz]),
        ]
        pct = _create_polyline_tube(pct_points, [0.24 * s_m] * len(pct_points), sections=10, samples_per_segment=3)
        if len(pct.vertices) > 0:
            pct.visual.vertex_colors = np.full((len(pct.vertices), 4), [245, 158, 11, 230], dtype=np.uint8)
            meshes.append(pct)

        medulla_apex = self._surface_point_at_angle(43.0, 0.42, y_bias=0.3)
        henle_mid = 0.5 * (glom_center + medulla_apex)
        henle_points = [
            glom_center + np.array([0.0, 0.2 * self.sy, -0.3 * self.sz]),
            henle_mid + np.array([0.0, 0.1 * self.sy, 0.2 * self.sz]),
            medulla_apex,
            medulla_apex + np.array([-0.5 * self.sx, 0.2 * self.sy, -0.3 * self.sz]),
            henle_mid + np.array([-0.4 * self.sx, 0.4 * self.sy, 0.4 * self.sz]),
            glom_center + np.array([-0.3 * self.sx, 0.5 * self.sy, 0.2 * self.sz]),
        ]
        henle = _create_polyline_tube(henle_points, [0.20 * s_m] * len(henle_points), sections=10, samples_per_segment=3)
        if len(henle.vertices) > 0:
            henle.visual.vertex_colors = np.full((len(henle.vertices), 4), [59, 130, 246, 230], dtype=np.uint8)
            meshes.append(henle)

        papilla_end = self._surface_point_at_angle(43.0, 0.36, y_bias=0.3)
        cd_points = [
            glom_center + np.array([-0.4 * self.sx, 0.5 * self.sy, 0.4 * self.sz]),
            henle_mid + np.array([-0.6 * self.sx, 0.3 * self.sy, 0.0]),
            papilla_end,
        ]
        cd = _create_polyline_tube(cd_points, [0.28 * s_m] * len(cd_points), sections=10, samples_per_segment=3)
        if len(cd.vertices) > 0:
            cd.visual.vertex_colors = np.full((len(cd.vertices), 4), [245, 158, 11, 235], dtype=np.uint8)
            meshes.append(cd)

        nephron_mesh = trimesh.util.concatenate(meshes)
        self._contain_vertices_inside_cortex(nephron_mesh, max_norm=0.84)
        return self._orient_mesh_for_side(nephron_mesh)

    def build_realistic_crystalline_calculus(
        self, stone_pos: Optional[np.ndarray] = None
    ) -> trimesh.Trimesh:
        """
        Builds a crystalline mineral kidney calculus (preserved for PCNL benchmark studies).
        """
        if stone_pos is None:
            stone_pos = (
                self.stone_center_override.copy()
                if self.stone_center_override is not None
                else self._surface_point_at_angle(-53.0, 0.36, y_bias=self._lobe_y_offsets[5])
            )

        sphere = trimesh.creation.icosphere(subdivisions=4, radius=self.stone_radius)
        v = sphere.vertices.copy()
        r = np.linalg.norm(v, axis=1, keepdims=True)
        unit_v = v / (r + 1e-6)

        amp = self.stone_radius / 6.2
        macro = amp * 0.70 * np.sin(2.5 * unit_v[:, 0:1]) * np.cos(2.5 * unit_v[:, 2:3])
        facets = amp * 0.30 * np.cos(5.0 * unit_v[:, 0:1] + 3.0 * unit_v[:, 1:2]) * np.sin(4.0 * unit_v[:, 2:3])
        micro = amp * 0.12 * np.sin(8.0 * unit_v[:, 0:1]) * np.cos(8.0 * unit_v[:, 1:2])

        sphere.vertices += unit_v * (macro + facets + micro)
        sphere.vertices[:, 0] *= 1.15
        sphere.vertices[:, 1] *= 0.95
        sphere.vertices[:, 2] *= 0.88
        sphere.apply_translation(stone_pos)

        color = [252, 211, 77, 255]
        sphere.visual.vertex_colors = np.full((len(sphere.vertices), 4), color, dtype=np.uint8)
        return self._orient_mesh_for_side(sphere)

    def build_complete_anatomical_package(
        self,
        output_dir: Path,
        *,
        include_exterior_meshes: bool = True,
        include_stone: bool = False,
    ) -> Dict[str, Path]:
        """
        Builds and exports the complete medical-atlas anatomical 3D package.
        - `include_exterior_meshes=False`: preserves voxel-segmented `kidney.glb` / `stones.glb`.
        - `include_stone=False` (default): keeps pure anatomical kidney showcase free of calculi.
        """
        output_dir.mkdir(parents=True, exist_ok=True)
        results: Dict[str, Path] = {}

        cortex_path = output_dir / "kidney.glb"
        if include_exterior_meshes or not cortex_path.is_file():
            cortex = self.build_kidney_cortex(cutaway=False)
            cortex.export(str(cortex_path), file_type="glb")
            cortex.export(str(output_dir / "kidney.stl"), file_type="stl")
        else:
            cortex = trimesh.load(str(cortex_path), force="mesh")
        results["kidney"] = cortex_path

        capsule = self.build_renal_capsule()
        capsule_path = output_dir / "renal_capsule.glb"
        capsule.export(str(capsule_path), file_type="glb")
        results["renal_capsule"] = capsule_path

        pyramids = self.build_medullary_pyramids()
        pyr_path = output_dir / "medulla_pyramids.glb"
        pyramids.export(str(pyr_path), file_type="glb")
        results["medulla_pyramids"] = pyr_path

        collecting = self.build_collecting_system()
        coll_path = output_dir / "collecting_system.glb"
        collecting.export(str(coll_path), file_type="glb")
        results["collecting_system"] = coll_path

        arteries = self.build_arterial_tree()
        art_path = output_dir / "renal_arteries.glb"
        arteries.export(str(art_path), file_type="glb")
        results["renal_arteries"] = art_path

        veins = self.build_venous_tree()
        vein_path = output_dir / "renal_veins.glb"
        veins.export(str(vein_path), file_type="glb")
        results["renal_veins"] = vein_path

        nerves = self.build_nerve_plexus()
        nerve_path = output_dir / "renal_nerves.glb"
        nerves.export(str(nerve_path), file_type="glb")
        results["renal_nerves"] = nerve_path

        nephron = self.build_nephron_functional_unit()
        neph_path = output_dir / "nephron_unit.glb"
        nephron.export(str(neph_path), file_type="glb")
        results["nephron_unit"] = neph_path

        sinus_fat = self.build_sinus_adipose_tissue()
        fat_path = output_dir / "renal_sinus_fat.glb"
        sinus_fat.export(str(fat_path), file_type="glb")
        results["renal_sinus_fat"] = fat_path

        scene_meshes = [cortex, capsule, pyramids, collecting, arteries, veins, nerves, nephron, sinus_fat]

        stone_path = output_dir / "stones.glb"
        if include_stone:
            if include_exterior_meshes or not stone_path.is_file():
                stone = self.build_realistic_crystalline_calculus()
                stone.export(str(stone_path), file_type="glb")
                stone.export(str(output_dir / "stones.stl"), file_type="stl")
            else:
                stone = trimesh.load(str(stone_path), force="mesh")
            results["stones"] = stone_path
            scene_meshes.append(stone)
        elif include_exterior_meshes:
            stone_path.unlink(missing_ok=True)
            (output_dir / "stones.stl").unlink(missing_ok=True)

        combined = trimesh.Scene([m for m in scene_meshes if isinstance(m, trimesh.Trimesh) and len(m.vertices) > 0])
        comb_path = output_dir / "combined_anatomical_kidney.glb"
        combined.export(str(comb_path), file_type="glb")
        results["combined"] = comb_path

        return results
