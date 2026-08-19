#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# GIMP 3.2.4+ (Python 3)
# Create an n-cubic Mortensen-style circle centered on (xO, yO)
# with radius r (pixels), non-Mortensen for values of n > 8.
#
# radius / xO / yO are STRING arguments so you can type an expression
# ("184 + 26.3") instead of a bare number. Each is parsed with a
# restricted arithmetic evaluator (no eval(), no attribute/name access).

import gi
gi.require_version('Gimp', '3.0')
from gi.repository import Gimp
from gi.repository import GObject
from gi.repository import GLib
import ast
import operator
import math
import sys


def _get_c_for_n(n):
    if   n == 2: return 1.3157397401
    elif n == 3: return 0.7680874104
    elif n == 4: return 0.5519150245
    elif n == 5: return 0.4331101162
    elif n == 6: return 0.3572199520
    elif n == 7: return 0.3043037991
    elif n == 8: return 0.2652058963
    else: return (4.0 / 3.0) * math.tan(math.pi / (2.0 * n))


# --- Restricted arithmetic evaluator -----------------------------------
# Supports + - * / ** unary +/- and parentheses on numeric literals only.
# Deliberately does NOT support names, attribute access, calls, or
# subscripting, so it can't be abused into arbitrary code execution.

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def eval_numeric_expr(expr):
    # Evaluates a restricted arithmetic expression string to a float.
    # Raises ValueError on anything unsupported or unparsable.
    try:
        node = ast.parse(expr, mode='eval').body
    except SyntaxError as e:
        raise ValueError(f"Could not parse '{expr}': {e}")

    def _eval(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in _BIN_OPS:
            return _BIN_OPS[type(n.op)](_eval(n.left), _eval(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _UNARY_OPS:
            return _UNARY_OPS[type(n.op)](_eval(n.operand))
        raise ValueError(f"Unsupported expression: '{expr}'")

    return _eval(node)


def eval_numeric_field(expr, field_label):
    # Evaluates a field's expression to a float.
    # Returns (value, error_message). error_message is None on success.
    try:
        value = eval_numeric_expr(expr)
    except (ValueError, ZeroDivisionError, OverflowError) as e:
        return None, f"{field_label}: could not evaluate '{expr}' ({e})"

    # ** on a negative base with a fractional exponent yields a complex
    # number in Python rather than raising, so check for that before
    # calling math.isfinite() (which raises TypeError on complex input).
    if isinstance(value, complex):
        return None, f"{field_label}: '{expr}' evaluated to a complex (non-real) number"

    # Ordinary float overflow (e.g. 1e308 * 10) silently produces inf/nan
    # rather than raising OverflowError, so this needs its own check.
    if not math.isfinite(value):
        return None, f"{field_label}: '{expr}' evaluated to a non-finite value ({value})"

    return value, None


def mortensen_circle(procedure, run_mode, image, drawables, config, data):
    if run_mode == Gimp.RunMode.INTERACTIVE:
        gi.require_version('GimpUi', '3.0')
        from gi.repository import GimpUi

        GimpUi.init('mortensen-circle-gimp3')
        dialog = GimpUi.ProcedureDialog.new(procedure, config, "Mortensen n-Circle")
        dialog.fill(None)
        if not dialog.run():
            dialog.destroy()
            return procedure.new_return_values(Gimp.PDBStatusType.CANCEL, GLib.Error())
        dialog.destroy()

    radius_str = config.get_property("radius")
    xO_str     = config.get_property("xO")
    yO_str     = config.get_property("yO")
    new_name   = config.get_property("new-name")
    set_name   = config.get_property("set-name")
    n          = config.get_property("n-segments")

    r, err = eval_numeric_field(radius_str, "Radius")
    if err:
        return procedure.new_return_values(Gimp.PDBStatusType.CALLING_ERROR, GLib.Error(err))

    xO, err = eval_numeric_field(xO_str, "Circle origin x")
    if err:
        return procedure.new_return_values(Gimp.PDBStatusType.CALLING_ERROR, GLib.Error(err))

    yO, err = eval_numeric_field(yO_str, "Circle origin y")
    if err:
        return procedure.new_return_values(Gimp.PDBStatusType.CALLING_ERROR, GLib.Error(err))

    if r <= 0:
        return procedure.new_return_values(Gimp.PDBStatusType.CALLING_ERROR,
                                            GLib.Error("Radius must be positive."))

    c = _get_c_for_n(n)

    # Work in math coords (origin at center, y up), then convert to GIMP.
    theta = math.radians(360.0 / n)
    angles = [math.radians(i * 360.0 / n) for i in range(n)]

    # Anchors on unit circle scaled by radius r (math coords).
    anchors = []
    for ang in angles:
        x = r * math.cos(ang)
        y = r * math.sin(ang)
        anchors.append((x, y))

    # Base arc in math coords, radius r, from 360°/n to 0°.
    P0 = anchors[0]
    P1 = (r, c * r)
    P2 = (r * math.cos(theta) + r * c * math.cos(theta - math.pi / 2.0),
          r * math.sin(theta) + r * c * math.sin(theta - math.pi / 2.0))
    P3 = anchors[1]

    # For each θ° arc, rotate the base θ° arc by the END angle.
    Q1 = [None] * n
    Q2 = [None] * n
    for i in range(n):
        j = (i + 1) % n
        phi = angles[i]
        cos_phi = math.cos(phi)
        sin_phi = math.sin(phi)

        def rot(pt):
            x, y = pt
            return (cos_phi * x - sin_phi * y,
                    sin_phi * x + cos_phi * y)

        Q1[i] = rot(P1)
        Q2[j] = rot(P2)

    # Convert math coords (x, y_up) to GIMP coords (x, y_down).
    def to_gimp(pt):
        x, y = pt
        return (xO + x, yO - y)

    anchors_g = [to_gimp(p) for p in anchors]
    Q1_g      = [to_gimp(p) for p in Q1]
    Q2_g      = [to_gimp(p) for p in Q2]

    pts = []
    for i in range(n):
        Q_in = Q2_g[i]
        anch = anchors_g[i]
        Qout = Q1_g[i]
        pts.extend([Q_in[0], Q_in[1],
                    anch[0], anch[1],
                    Qout[0], Qout[1]])

    image.undo_group_start()
    try:
        name = "circle r=%g origin=(%g,%g) arcs=%s" % (r, xO, yO, n)
        if set_name and new_name.strip():name = new_name
        path = Gimp.Path.new(image, name)

        # Insert above the first currently selected path, if any.
        selected_paths = image.get_selected_paths()
        pos = image.get_item_position(selected_paths[0]) if selected_paths else 0
        image.insert_path(path, None, pos)

        path.stroke_new_from_points(Gimp.PathStrokeType.BEZIER, pts, True)

        image.set_selected_paths([path])
        path.set_visible(True)

    finally:
        image.undo_group_end()
        Gimp.displays_flush()

    return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, None)


class MortensenCircle(Gimp.PlugIn):
    def do_query_procedures(self):
        return ["mortensen-circle-gimp3"]

    def do_create_procedure(self, name):
        procedure = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN,
                                            mortensen_circle, None)
        procedure.set_image_types("*")
        procedure.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.NO_DRAWABLES |
                                       Gimp.ProcedureSensitivityMask.DRAWABLE     |
                                       Gimp.ProcedureSensitivityMask.DRAWABLES)
        procedure.set_menu_label("Mortensen Circ_le...")
        procedure.add_menu_path("<Image>/_Design")
        procedure.set_documentation(
            "Create an n-cubic Mortensen-style circle.",
            "Create an n-cubic Mortensen-style circle centered on (xO, yO) "
            "with radius r (pixels), non-Mortensen for values of n > 8. "
            "Radius, xO, and yO accept arithmetic expressions (e.g. '184 + 26.3').",
            name)
        procedure.set_attribution("Zach Krueger", "Zach Krueger", "2026")

        procedure.add_string_argument("radius", "_Radius (pixels)", None,
                                      "100.0", GObject.ParamFlags.READWRITE)
        procedure.add_string_argument("xO", "Circle origin _x", None,
                                      "100.0", GObject.ParamFlags.READWRITE)
        procedure.add_string_argument("yO", "Circle origin _y", None,
                                      "100.0", GObject.ParamFlags.READWRITE)
        procedure.add_string_argument("new-name", "Custom path _name", None,
                                      "circle #1", GObject.ParamFlags.READWRITE)
        procedure.add_boolean_argument("set-name", "_Set custom name?", None,
                                       False, GObject.ParamFlags.READWRITE)
        procedure.add_int_argument("n-segments", "Number of Bézier _arcs", None,
                                   2, 360, 4, GObject.ParamFlags.READWRITE)

        return procedure

Gimp.main(MortensenCircle.__gtype__, sys.argv)