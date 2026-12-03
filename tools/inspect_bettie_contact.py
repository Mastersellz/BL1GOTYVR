"""Bounded, read-only inspector for one pinned BL1E mesh, not a general loader.

Layout reference: UEViewer UnMesh3.cpp (StaticMesh vertex/UV streams, BL1 LOD).
Unknown fields are retained explicitly. No SDK/process or package execution.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
from inspect_ue3_engine_package import Cursor,Package,MAGIC

PACKAGE_SHA256="f184ef57fbc732911b1f333345c10537a85d9a484c212fb37a944ef73af8ed1c"


def inspect(path):
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=PACKAGE_SHA256:
        raise ValueError("Unsupported Bettie package identity")
    header=Cursor(raw)
    if header.u32()!=MAGIC or header.unpack("<HH")!=(594,58):
        raise ValueError("Unsupported package version")
    header_size=header.i32(); header.string(); header.u32()
    tables=header.unpack("<6i"); depends=header.i32(); header.i32(); header.take(16)
    generations=header.i32()
    if not 1<=generations<=32: raise ValueError("Invalid generation count")
    header.take(generations*12)
    engine,cooker,compression,chunks=header.unpack("<4I")
    if compression or chunks or not 0<header_size<len(raw):
        raise ValueError("Pinned uncompressed package required")
    package=Package(raw,{"tables":tables,"depends_offset":depends})
    mesh=package.entry(249)
    if package.path(249)!="Mesh.Mesh_BouncingBettyGrenade" or package.path(mesh["class_index"])!="Engine.StaticMesh":
        raise ValueError("Mesh export identity mismatch")
    props=package.default_properties(mesh)
    cursor=Cursor(raw,props["properties_end"],mesh["serial_offset"]+mesh["serial_size"])
    serialized_bounds=cursor.unpack("<7f"); body_index=cursor.i32()
    for expected_stride in (32,8):
        stride,count=cursor.unpack("<2i")
        if stride!=expected_stride or not 0<count<10000: raise ValueError("Unsupported kDOP array")
        cursor.take(stride*count)
    version,unknown_word,lods=cursor.unpack("<3i")
    if (version,unknown_word,lods)!=(18,0,1): raise ValueError("Unsupported native LOD prefix")
    bulk=cursor.unpack("<4i")
    if bulk[:3]!=(0,0,0) or bulk[3]!=cursor.offset: raise ValueError("Expected empty inline source bulk")
    if cursor.i32()!=1: raise ValueError("Expected one material section")
    section=cursor.unpack("<9i")
    pairs=cursor.i32()
    if pairs!=1 or cursor.unpack("<2i")!=(0,764): raise ValueError("Unexpected section range")
    if section!=(103,1,1,1,0,764,0,769,0): raise ValueError("Unexpected material/index/vertex section")
    stride,vertices,bulk_stride,bulk_count=cursor.unpack("<4i")
    if (stride,vertices,bulk_stride,bulk_count)!=(12,770,12,770): raise ValueError("Unsupported position stream")
    positions_offset=cursor.offset
    position_bytes=cursor.take(vertices*stride)
    positions=list(struct.iter_unpack("<3f",position_bytes))
    if not all(math.isfinite(x) and abs(x)<100 for p in positions for x in p): raise ValueError("Invalid positions")
    uv_prefix=cursor.unpack("<6i")
    if uv_prefix!=(2,20,770,0,20,770): raise ValueError("Unsupported UV stream")
    cursor.take(20*770)
    if cursor.i32()!=770 or cursor.unpack("<2i")!=(2,764*3): raise ValueError("Invalid index buffer declaration")
    index_bytes=cursor.take(764*3*2)
    indices=[v[0] for v in struct.iter_unpack("<H",index_bytes)]
    if min(indices)<0 or max(indices)>=vertices: raise ValueError("Index exceeds position buffer")
    used=[positions[i] for i in sorted(set(indices))]
    minimum=[min(v[i] for v in used) for i in range(3)]
    maximum=[max(v[i] for v in used) for i in range(3)]
    center=[(a+b)*.5 for a,b in zip(minimum,maximum)]
    extents=[(b-a)*.5 for a,b in zip(minimum,maximum)]
    if max(abs(a-b) for a,b in zip((*center,*extents),serialized_bounds[:6]))>1e-5:
        raise ValueError("Render extrema disagree with serialized asset Bounds")
    body_props=package.default_properties(package.entry(body_index))
    aggregate=bytes.fromhex(next(p["raw_hex"] for p in body_props["properties"] if p["name"]=="AggGeom"))
    a=Cursor(aggregate)
    if package.fname(a)!="ConvexElems" or package.fname(a)!="ArrayProperty": raise ValueError("Unsupported aggregate prefix")
    size,index=a.unpack("<2i")
    if index or not 0<size<=len(aggregate): raise ValueError("Invalid convex array extent")
    convex=Cursor(a.take(size))
    if convex.i32()!=1 or package.fname(convex)!="VertexData" or package.fname(convex)!="ArrayProperty":
        raise ValueError("Unsupported convex VertexData")
    size,index=convex.unpack("<2i")
    if size!=100 or index or convex.i32()!=8: raise ValueError("Unsupported collision vertex count")
    collision_bytes=convex.take(96)
    collision=list(struct.iter_unpack("<3f",collision_bytes))
    collision_center=[(min(v[i] for v in collision)+max(v[i] for v in collision))*.5 for i in range(3)]
    collision_extents=[(max(v[i] for v in collision)-min(v[i] for v in collision))*.5 for i in range(3)]
    return {"mode":"offline-pinned-static-contact-evidence-not-runtime-execution",
        "package":str(path.resolve()),"packageSha256":PACKAGE_SHA256,"meshExport":249,
        "mesh":"item_grenade_programmable.Mesh.Mesh_BouncingBettyGrenade",
        "positionOffset":positions_offset,"vertices":vertices,"indexedVertices":len(set(indices)),"triangles":764,
        "positionSha256":hashlib.sha256(position_bytes).hexdigest(),"indexSha256":hashlib.sha256(index_bytes).hexdigest(),
        "renderCenter":center,"renderHalfExtents":extents,"serializedBounds":serialized_bounds,
        "bodySetup":package.path(body_index),"collisionVertexSha256":hashlib.sha256(collision_bytes).hexdigest(),
        "collisionCenter":collision_center,"collisionHalfExtents":collision_extents,
        "unparsedNativeWordBeforeLods":unknown_word,"unparsedTrailingBytes":cursor.end-cursor.offset,
        "limitations":["Single pinned file, partial native serialization; not a general mesh loader.",
            "Static asset identity is not proof of a live render vertex buffer.",
            "Collision envelope and render AABB are not exact hand/skin contact surfaces."]}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir(): parser.error("A new output file is required")
    result=inspect(args.package)
    args.output.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(result,indent=2))


if __name__=="__main__": main()
