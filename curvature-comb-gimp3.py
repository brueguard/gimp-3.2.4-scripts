#!/usr/bin/env python3
# GIMP 3.2.4 Python-Fu (GObject introspection API)
# Creates a Curvature Comb path showing curvature of the topmost selected path.


import gi
gi.require_version('Gimp', '3.0')
from gi.repository import Gimp
gi.require_version('GimpUi', '3.0')
from gi.repository import GimpUi
from gi.repository import GObject
from gi.repository import GLib
import sys
import math


# ---------------------- small vector math ----------------------
def v_add(a, b): return (a[0]+b[0], a[1]+b[1])
def v_mul(a, s): return (a[0]*s, a[1]*s)
def v_norm(a):
    n = math.hypot(a[0], a[1])
    return (0.0, 0.0) if n < 1e-12 else (a[0]/n, a[1]/n)

# ---------------------- cubic Bezier helpers ----------------------
def cubic_point(p0, p1, p2, p3, t):
    u = 1.0 - t
    return (u*u*u*p0[0] + 3*u*u*t*p1[0] + 3*u*t*t*p2[0] + t*t*t*p3[0],
            u*u*u*p0[1] + 3*u*u*t*p1[1] + 3*u*t*t*p2[1] + t*t*t*p3[1])

def cubic_d1(p0, p1, p2, p3, t):
    u = 1.0 - t
    return (3*u*u*(p1[0]-p0[0]) + 6*u*t*(p2[0]-p1[0]) + 3*t*t*(p3[0]-p2[0]),
            3*u*u*(p1[1]-p0[1]) + 6*u*t*(p2[1]-p1[1]) + 3*t*t*(p3[1]-p2[1]))

def cubic_d2(p0, p1, p2, p3, t):
    u = 1.0 - t
    return (6*u*(p2[0]-2*p1[0]+p0[0]) + 6*t*(p3[0]-2*p2[0]+p1[0]),
            6*u*(p2[1]-2*p1[1]+p0[1]) + 6*t*(p3[1]-2*p2[1]+p1[1]))

def curvature_signed(p0, p1, p2, p3, t):
    dx,  dy  = cubic_d1(p0, p1, p2, p3, t)
    ddx, ddy = cubic_d2(p0, p1, p2, p3, t)
    num = dx*ddy - dy*ddx
    den = (dx*dx + dy*dy)**1.5
    return 0.0 if den < 1e-12 else num/den

# ---------------------- tooth creation ----------------------
def add_tooth(path, P, Q):
    coords = [P[0],P[1], P[0],P[1], P[0],P[1],
              Q[0],Q[1], Q[0],Q[1], Q[0],Q[1]]
    path.stroke_new_from_points(Gimp.PathStrokeType.BEZIER, coords, False)

# ---------------------- segment extraction ----------------------
def _pairs_from_flat(vals):
    return [(vals[i], vals[i+1]) for i in range(0, len(vals), 2)]

def _segs_from_stroke(path, sid):
    _, points, closed = path.stroke_get_points(sid)
    pts = _pairs_from_flat(points)

    if len(pts) < 6:
        return []

    left_handles  = pts[0::3]
    anchors       = pts[1::3]
    right_handles = pts[2::3]
    segments = []

    for i in range(len(anchors) - 1):
        segments.append((anchors[i], right_handles[i],
                         left_handles[i + 1], anchors[i + 1]))

    if closed:
        segments.append((anchors[-1], right_handles[-1],
                         left_handles[0], anchors[0]))

    return segments


# --------------------------- main plug-in ---------------------------
def curvature_comb(procedure, run_mode, image, drawables, config, data):
    if run_mode == Gimp.RunMode.INTERACTIVE:
        GimpUi.init("curvature-comb-gimp3")
        dialog = GimpUi.ProcedureDialog.new(procedure, config, "Curvature Comb")
        dialog.fill(None)
        if not dialog.run():
            dialog.destroy()
            return procedure.new_return_values(Gimp.PDBStatusType.CANCEL, GLib.Error())
        dialog.destroy()

    samples_per_segment = config.get_property("samples-per-segment")
    scale_px_per_kappa  = config.get_property("scale-px-per-kappa")
    min_tooth_length    = config.get_property("min-tooth-length")
    max_tooth_length    = config.get_property("max-tooth-length")

    image.undo_group_start()
    try:
        paths = image.get_selected_paths()
        if not paths:
            Gimp.message("There is no active path to make a comb of.")
            return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, None)

        path = paths[0]

        if "Curvature Comb" in path.get_name():
            Gimp.message("You really don't want to make a curvature comb "
                         "of a curvature comb.")
            return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, None)

        pos = image.get_item_position(path)
        overlay_name = "Curvature Comb " + path.get_name()
        overlay = Gimp.Path.new(image, overlay_name)

        smpls = samples_per_segment
        scale = scale_px_per_kappa
        minL  = min_tooth_length
        maxL  = max(minL, max_tooth_length)

        stroke_ids = path.get_strokes()

        for sid in stroke_ids:
            segments = _segs_from_stroke(path, sid)
            direction = -1.0
            for (p0, p1, p2, p3) in segments:
                for i in range(smpls):
                    t  = (i + 0.5)/smpls
                    P  = cubic_point(p0, p1, p2, p3, t)
                    d1 = cubic_d1(p0, p1, p2, p3, t)
                    n  = v_norm((-d1[1], d1[0]))
                    if n == (0.0, 0.0):
                        continue
                    k  = curvature_signed(p0, p1, p2, p3, t)
                    L  = min(maxL, max(minL, abs(k)*scale))
                    if L <= 1e-6:
                        continue
                    if   k >=  1e-6:
                        direction = -1.0
                    elif k <= -1e-6:
                        direction =  1.0
                    Q = v_add(P, v_mul(n, L*direction))
                    add_tooth(overlay, P, Q)

        image.insert_path(overlay, None, pos)
        overlay.set_visible(True)
        Gimp.displays_flush()
    finally:
        image.undo_group_end()

    return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, None)



# ---------------------- plug-in registration ----------------------
class CurvatureComb(Gimp.PlugIn):
    def do_query_procedures(self):
        return ["curvature-comb-gimp3"]

    def do_create_procedure(self, name):
        procedure = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN,
                                            curvature_comb, None)
        procedure.set_image_types("*")
        procedure.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.NO_DRAWABLES |
                                       Gimp.ProcedureSensitivityMask.DRAWABLE     |
                                       Gimp.ProcedureSensitivityMask.DRAWABLES)
        procedure.set_menu_label("_Curvature Comb...")
        procedure.add_menu_path("<Image>/_Design")
        procedure.set_documentation(
            "Draw a curvature comb for the active path.",
            "Creates a 'Curvature Comb' path with teeth proportional "
            "to curvature along the active path.",
            name
        )
        procedure.set_attribution("Zach Krueger", "Zach Krueger", "2026")

        procedure.add_int_argument("samples-per-segment", "_Samples per segment",
                                   "Samples per segment", 5, 500, 200,
                                   GObject.ParamFlags.READWRITE)
        procedure.add_double_argument("scale-px-per-kappa", "Scale (_px per curvature)",
                                      "Scale (px per curvature)", 0.0, 1000000.0, 6000.0,
                                      GObject.ParamFlags.READWRITE)
        procedure.add_double_argument("min-tooth-length", "Mi_n tooth length (px)",
                                      "Min tooth length (px)", 0.0, 1000000.0, 2.0,
                                      GObject.ParamFlags.READWRITE)
        procedure.add_double_argument("max-tooth-length", "Ma_x tooth length (px)",
                                      "Max tooth length (px)", 0.0, 1000000.0, 100.0,
                                      GObject.ParamFlags.READWRITE)

        return procedure

Gimp.main(CurvatureComb.__gtype__, sys.argv)