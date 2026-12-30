#!/usr/bin/env python3
"""URDF (Booster K1) -> MJCF converter for the ROS2K MuJoCo sim bridge.

Reads a URDF with a floating `world_joint` (parent `world`) plus 22 revolute
joints and writes a MuJoCo MJCF (compiler angle=radian) with:
  - hierarchical bodies + dash inertials (fullinertia from URDF)
  - visual geoms (no collision) + collision geoms (hidden, group 3)
  - 22 `<motor>` actuators (one per revolute joint, in URDF order)
  - a floor plane, light and checker material

URDF kinematics are copied 1:1. Joint damping/frictionloss/armature are NOT
in the URDF; they are taken from the vendor reference model
`poc/mujoco_legswing/booster-k1/assets/K1_22dof.xml` (documented assumption).

Usage:
  python urdf_to_mjcf.py --urdf ../model/K1_22dof.urdf \
                         --out ../model/k1_mujoco.xml \
                         [--root-height 0.62]
"""
import argparse
import math
import os
import xml.etree.ElementTree as ET

# ---------------------------------------------------------------------------
# Assumed joint dynamics (not present in the URDF). Source: vendor reference
# MuJoCo XML poc/mujoco_legswing/booster-k1/assets/K1_22dof.xml:
#   <joint damping="1.0" armature="0.05" frictionloss="0.1"/>
# with per-joint armature overrides (hip/knee/ankle leg linkages).
# ---------------------------------------------------------------------------
DEFAULT_DAMPING = 1.0
DEFAULT_FRICTIONLOSS = 0.1
ARMATURE_RULES = [
    ("head", 0.002),
    ("shoulder", 0.001),
    ("elbow", 0.001),
    ("hip_pitch", 0.0478125),
    ("hip_roll", 0.0339552),
    ("hip_yaw", 0.0282528),
    ("knee", 0.095625),
    ("ankle", 0.0565),
]


def armature_for(joint_name):
    for key, val in ARMATURE_RULES:
        if key in joint_name:
            return val
    return 0.05


def fmt(x, nd=6):
    """Compact float formatting."""
    if abs(x) < 1e-12:
        return "0"
    s = f"{x:.{nd}g}"
    return s


def fmt_vec(vals):
    return " ".join(fmt(float(v)) for v in vals)


def rpy_to_quat(r, p, y):
    """URDF fixed-axis XYZ rpy (rad) -> MuJoCo wxyz quaternion."""
    cr, sr = math.cos(r / 2.0), math.sin(r / 2.0)
    cp, sp = math.cos(p / 2.0), math.sin(p / 2.0)
    cy, sy = math.cos(y / 2.0), math.sin(y / 2.0)
    w = cr * cp * cy + sr * sp * sy
    x = sr * cp * cy - cr * sp * sy
    y = cr * sp * cy + sr * cp * sy
    z = cr * cp * sy - sr * sp * cy
    return (w, x, y, z)


def rotate_inertia_to_body(inertia, rpy):
    """Rotate URDF inertia tensor (inertial frame) into the body frame.

    Returns [ixx, iyy, izz, ixy, ixz, iyz] (MuJoCo fullinertia order).
    """
    import numpy as np
    r, p, y = rpy
    cr, sr = math.cos(r), math.sin(r)
    cp, sp = math.cos(p), math.sin(p)
    cy, sy = math.cos(y), math.sin(y)
    rx = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]])
    ry = np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
    rz = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])
    rot = rz @ ry @ rx
    it = inertia
    im = np.array([[it["ixx"], it["ixy"], it["ixz"]],
                   [it["ixy"], it["iyy"], it["iyz"]],
                   [it["ixz"], it["iyz"], it["izz"]]])
    ib = rot @ im @ rot.T
    return [ib[0, 0], ib[1, 1], ib[2, 2], ib[0, 1], ib[0, 2], ib[1, 2]]


def parse_vec(text, default=(0.0, 0.0, 0.0)):
    if not text:
        return tuple(float(v) for v in default)
    return tuple(float(v) for v in text.split())


def parse_origin(elem):
    """Returns (xyz, rpy) from a child <origin> or defaults."""
    if elem is None:
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
    o = elem.find("origin")
    if o is None:
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
    return parse_vec(o.get("xyz")), parse_vec(o.get("rpy"))


def origin_attrs(elem):
    xyz, rpy = parse_origin(elem)
    attrs = []
    if any(abs(v) > 1e-12 for v in xyz):
        attrs.append(('pos', fmt_vec(xyz)))
    if any(abs(v) > 1e-12 for v in rpy):
        attrs.append(('quat', fmt_vec(rpy_to_quat(*rpy))))
    return attrs


def mesh_asset_name(filename):
    stem = os.path.splitext(os.path.basename(filename))[0]
    return "".join(c if (c.isalnum() or c == "_") else "_" for c in stem)


def parse_urdf(urdf_path):
    tree = ET.parse(urdf_path)
    root = tree.getroot()
    links = {}
    for link in root.findall("link"):
        name = link.get("name")
        inertial = None
        ine = link.find("inertial")
        if ine is not None:
            mass_el = ine.find("mass")
            inertia_el = ine.find("inertia")
            if mass_el is not None and inertia_el is not None:
                pos, rpy = parse_origin(ine)
                inertial = {
                    "pos": pos,
                    "rpy": rpy,
                    "mass": float(mass_el.get("value")),
                    "inertia": {k: float(inertia_el.get(k, 0.0))
                                for k in ("ixx", "ixy", "ixz", "iyy", "iyz", "izz")},
                }
        visuals = []
        for vis in link.findall("visual"):
            filename = vis.find("geometry/mesh").get("filename")
            col = vis.find("material/color")
            rgba = tuple(float(v) for v in col.get("rgba").split()) if col is not None else None
            visuals.append({"file": filename, "origin": parse_origin(vis), "rgba": rgba})
        collisions = []
        for coll in link.findall("collision"):
            mesh = coll.find("geometry/mesh")
            if mesh is None:
                continue
            collisions.append({"file": mesh.get("filename"), "origin": parse_origin(coll)})
        links[name] = {"name": name, "inertial": inertial,
                       "visuals": visuals, "collisions": collisions}

    joints = []
    for je in root.findall("joint"):
        jtype = je.get("type")
        xyz, rpy = parse_origin(je)
        axis_el = je.find("axis")
        limit_el = je.find("limit")
        joints.append({
            "name": je.get("name"),
            "type": jtype,
            "parent": je.find("parent").get("link"),
            "child": je.find("child").get("link"),
            "xyz": xyz,
            "quat": rpy_to_quat(*rpy),
            "axis": parse_vec(axis_el.get("xyz")) if axis_el is not None else (1.0, 0.0, 0.0),
            "lower": float(limit_el.get("lower")) if limit_el is not None and limit_el.get("lower") is not None else None,
            "upper": float(limit_el.get("upper")) if limit_el is not None and limit_el.get("upper") is not None else None,
            "effort": float(limit_el.get("effort")) if limit_el is not None and limit_el.get("effort") is not None else None,
        })
    return links, joints


def build_mjcf(urdf_path, root_height):
    links, joints = parse_urdf(urdf_path)
    by_parent = {}
    root_joint = None
    for j in joints:
        if j["parent"] == "world":
            root_joint = j
            continue
        by_parent.setdefault(j["parent"], []).append(j)

    # The shipped K1_22dof.urdf has the `world_joint` floating joint commented
    # out (root link is `trunk`). In that case synthesize a freejoint on the
    # root link so the robot can move freely in MuJoCo.
    root_link = None
    if root_joint is None:
        child_links = {j["child"] for j in joints}
        candidates = [name for name in links if name not in child_links]
        if len(candidates) != 1:
            raise ValueError(f"cannot determine URDF root link: {candidates}")
        root_link = candidates[0]
        root_joint = {"name": "world_joint", "type": "floating", "parent": "world",
                      "child": root_link, "xyz": (0.0, 0.0, 0.0), "quat": (1.0, 0.0, 0.0, 0.0),
                      "axis": (0.0, 1.0, 0.0), "lower": None, "upper": None, "effort": None}

    # Collect mesh assets (both visual and collision files)
    assets = {}
    for link in links.values():
        for item in link["visuals"] + link["collisions"]:
            fn = item["file"]
            assets[mesh_asset_name(fn)] = fn

    mj = ET.Element("mujoco", {"model": "booster_k1"})
    ET.SubElement(mj, "compiler", {"angle": "radian", "autolimits": "true"})
    ET.SubElement(mj, "option", {"timestep": "0.005", "gravity": "0 0 -9.81"})

    asset_el = ET.SubElement(mj, "asset")
    for name, fn in sorted(assets.items()):
        ET.SubElement(asset_el, "mesh", {"name": name, "file": fn})
    ET.SubElement(asset_el, "texture", {
        "name": "grid", "type": "2d", "builtin": "checker",
        "rgb1": "0.25 0.32 0.40", "rgb2": "0.14 0.18 0.24",
        "width": "512", "height": "512"})
    ET.SubElement(asset_el, "material", {
        "name": "ground", "texture": "grid", "texrepeat": "20 20", "reflectance": "0.1"})
    ET.SubElement(asset_el, "material", {"name": "robot_body", "rgba": "0.75 0.76 0.78 1"})

    world = ET.SubElement(mj, "worldbody")
    ET.SubElement(world, "light", {
        "name": "key", "directional": "true", "pos": "0 0 3", "dir": "0 0 -1",
        "diffuse": "0.8 0.8 0.8", "specular": "0.3 0.3 0.3"})
    ET.SubElement(world, "geom", {
        "name": "floor", "type": "plane", "size": "0 0 0.05", "material": "ground"})

    hinge_joints = []  # in URDF declaration order (= JointIndexK1 order)

    def emit_body(link_name, joint):
        link = links[link_name]
        attrs = {"name": link_name}
        if joint is not None:
            if joint["parent"] == "world":
                # Free root body: place it at the requested standing height.
                attrs["pos"] = f"0 0 {fmt(root_height)}"
            elif any(abs(v) > 1e-12 for v in joint["xyz"]):
                attrs["pos"] = fmt_vec(joint["xyz"])
            if joint["parent"] != "world" and any(abs(v) > 1e-12 for v in joint["quat"][1:]):
                attrs["quat"] = fmt_vec(joint["quat"])
        else:
            attrs["pos"] = f"0 0 {fmt(root_height)}"
        body = ET.SubElement(world if joint is None or joint["parent"] == "world" else current_parent[0], "body", attrs)

        if joint is not None:
            if joint["type"] == "floating":
                ET.SubElement(body, "freejoint", {"name": joint["name"]})
            elif joint["type"] == "revolute":
                hinge_joints.append(joint)
                ja = {
                    "name": joint["name"],
                    "type": "hinge",
                    "axis": fmt_vec(joint["axis"]),
                    "limited": "true" if joint["lower"] is not None and joint["upper"] is not None else "false",
                    "damping": fmt(DEFAULT_DAMPING),
                    "frictionloss": fmt(DEFAULT_FRICTIONLOSS),
                    "armature": fmt(armature_for(joint["name"])),
                }
                if ja["limited"] == "true":
                    ja["range"] = f"{fmt(joint['lower'])} {fmt(joint['upper'])}"
                ET.SubElement(body, "joint", ja)
            elif joint["type"] == "fixed":
                pass
            else:
                raise ValueError(f"unsupported joint type {joint['type']} ({joint['name']})")

        # inertial: URDF tensor is in the inertial frame (origin rpy); MuJoCo
        # cannot combine `quat` with `fullinertia`, so rotate the tensor into
        # the body frame and emit fullinertia without quat.
        inr = link["inertial"]
        if inr is not None:
            full = rotate_inertia_to_body(inr["inertia"], inr["rpy"])
            ia = {"pos": fmt_vec(inr["pos"]), "mass": fmt(inr["mass"]),
                  "fullinertia": fmt_vec(full)}
            ET.SubElement(body, "inertial", ia)

        # visual geoms (no collision)
        for vis in link["visuals"]:
            ga = {"type": "mesh", "mesh": mesh_asset_name(vis["file"]),
                  "material": "robot_body", "contype": "0", "conaffinity": "0",
                  "group": "2"}
            for k, v in origin_attrs_for(vis["origin"]):
                ga[k] = v
            ET.SubElement(body, "geom", ga)

        # collision geoms (hidden group 3, active collision)
        for coll in link["collisions"]:
            ga = {"type": "mesh", "mesh": mesh_asset_name(coll["file"]),
                  "contype": "1", "conaffinity": "1", "group": "3",
                  "condim": "3", "friction": "1 0.005 0.0001"}
            for k, v in origin_attrs_for(coll["origin"]):
                ga[k] = v
            ET.SubElement(body, "geom", ga)

        # children
        for cj in by_parent.get(link_name, []):
            current_parent[0] = body
            emit_body(cj["child"], cj)

    def origin_attrs_for(origin):
        xyz, rpy = origin
        out = []
        if any(abs(v) > 1e-12 for v in xyz):
            out.append(("pos", fmt_vec(xyz)))
        if any(abs(v) > 1e-12 for v in rpy):
            out.append(("quat", fmt_vec(rpy_to_quat(*rpy))))
        return out

    current_parent = [world]
    if root_joint is None:
        raise ValueError("URDF has no floating root joint (parent 'world')")
    emit_body(root_joint["child"], root_joint)

    # Virtual test stand (sim bridge only): weld trunk to world at the pose
    # given by the model's initial root position (qpos0). Inactive by default;
    # sim_core.py toggles data.eq_active[0] while the robot is on the stand.
    equality_el = ET.SubElement(mj, "equality")
    ET.SubElement(equality_el, "weld", {
        "name": "stand_weld", "body1": "trunk", "body2": "world",
        "solref": "0.02 1", "active": "false"})

    # actuators: one motor per hinge joint, URDF order (== JointIndexK1)
    actuator_el = ET.SubElement(mj, "actuator")
    for j in hinge_joints:
        ma = {"name": "m_" + j["name"], "joint": j["name"], "gear": "1"}
        if j["effort"] is not None:
            ma["ctrllimited"] = "true"
            ma["ctrlrange"] = f"{fmt(-j['effort'])} {fmt(j['effort'])}"
        ET.SubElement(actuator_el, "motor", ma)

    visual_el = ET.SubElement(mj, "visual")
    ET.SubElement(visual_el, "headlight", {"diffuse": "0.6 0.6 0.6", "ambient": "0.3 0.3 0.3",
                                           "specular": "0 0 0"})
    ET.SubElement(visual_el, "map", {"znear": "0.01", "zfar": "100"})
    return mj, hinge_joints


def indent(elem, level=0):
    pad = "\n" + "  " * level
    if len(elem):
        if not elem.text or not elem.text.strip():
            elem.text = pad + "  "
        for i, child in enumerate(elem):
            indent(child, level + 1)
            if not child.tail or not child.tail.strip():
                child.tail = pad + ("  " if i < len(elem) - 1 else "")
    if level and (not elem.tail or not elem.tail.strip()):
        elem.tail = pad


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description="URDF -> MJCF converter for Booster K1")
    ap.add_argument("--urdf", default=os.path.join(here, "..", "model", "K1_22dof.urdf"))
    ap.add_argument("--out", default=os.path.join(here, "..", "model", "k1_mujoco.xml"))
    ap.add_argument("--root-height", type=float, default=0.0,
                    help="initial trunk z in the world (set after check_model.py)")
    args = ap.parse_args()

    mj, hinge_joints = build_mjcf(args.urdf, args.root_height)
    indent(mj)
    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    xml_text = '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(mj, encoding="unicode") + "\n"
    with open(out, "w", encoding="utf-8") as f:
        f.write(xml_text)
    print(f"wrote {out}")
    print(f"bodies: {len(mj.findall('.//body'))}  hinges: {len(hinge_joints)}  actuators: {len(mj.findall('.//actuator/motor'))}")
    print("joint order:")
    for i, j in enumerate(hinge_joints):
        print(f"  {i:2d}  {j['name']}")


if __name__ == "__main__":
    main()
