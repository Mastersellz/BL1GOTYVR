"""Pinned original launcher UPK metadata. Never executes bytecode or reads a process."""
import argparse
import hashlib
import json
import copy
import math
import struct
from collections import Counter
from pathlib import Path
from inspect_ue3_engine_package import Cursor, Package, MAGIC, MAX_IMAGE

SHA256="514d7ee0958d60562e412889e15a2f1610abd99ac831149bf2d66750d3e160aa"


def tagged_struct_array(package, raw, depth=0):
    """Decode only a bounded, fully consumed array of tagged structs."""
    if depth>3:
        raise ValueError("Tagged struct depth exceeds inspection budget")
    cursor=Cursor(raw)
    count=cursor.i32()
    if not 0<=count<=256:
        raise ValueError("Unbounded tagged array")
    values=[]
    for _ in range(count):
        # Existing UObject property reader expects a net-index prefix; structs
        # have no such prefix. Supply it in a temporary read-only carrier.
        carrier=copy.copy(package)
        carrier.image=b"\0\0\0\0"+raw[cursor.offset:]
        record=carrier.default_properties({"serial_offset":0,"serial_size":len(carrier.image)})
        consumed=record["properties_end"]-4
        if consumed<=0:
            raise ValueError("Empty or invalid struct extent")
        cursor.take(consumed)
        for prop in record["properties"]:
            if prop["type"]=="NameProperty" and prop["size"]==8:
                prop["value"]=package.fname(Cursor(bytes.fromhex(prop["raw_hex"])))
            if prop["name"]=="Parts" and prop["type"]=="ArrayProperty":
                prop["decoded_tagged_structs"]=tagged_struct_array(package,bytes.fromhex(prop["raw_hex"]),depth+1)
        values.append(record["properties"])
    if cursor.offset!=cursor.end:
        raise ValueError("Tagged array has an unsupported native tail")
    return values


def skeletal_lod_header(package, entry, start):
    """Bounded original launcher header through active bones, before chunks."""
    cursor=Cursor(package.image,start,entry["serial_offset"]+entry["serial_size"])
    bounds=list(cursor.unpack("<7f"))
    material_count=cursor.i32()
    if not all(math.isfinite(x) for x in bounds) or not 0<material_count<=32:
        raise ValueError("Invalid mesh bounds/material count")
    materials=[package.path(cursor.i32()) for _ in range(material_count)]
    origin=list(cursor.unpack("<3f"))
    rotation=list(cursor.unpack("<3i"))
    count=cursor.i32()
    if count!=6:
        raise ValueError("Unexpected pinned launcher skeleton")
    bones=[]
    for index in range(count):
        name=package.fname(cursor)
        flags=cursor.u32()
        pose=list(cursor.unpack("<7f"))
        children,parent,extra=cursor.unpack("<iiI")
        if (not all(math.isfinite(x) for x in pose) or not .5<sum(x*x for x in pose[:4])<1.5 or
                not 0<=parent<=index or not 0<=children<count):
            raise ValueError("Invalid reference bone cross-links/pose")
        bones.append({"name":name,"flags":flags,"quaternion":pose[:4],"position":pose[4:],
                      "parent":parent,"children":children,"opaque_extra_word":extra})
    if [bone["name"] for bone in bones]!=["b_body","b_barrel","b_door1","b_door2","b_mag","b_handle"]:
        raise ValueError("Reference bone identities disagree with live rig")
    depth,lods=cursor.unpack("<2i")
    sections=cursor.i32()
    if not 0<depth<=32 or not 0<lods<=8 or not 0<sections<=256:
        raise ValueError("Invalid LOD/depth/section counts")
    section_rows=[]
    for _ in range(sections):
        material,chunk,first,triangles=cursor.unpack("<hhiH")
        if not 0<=material<material_count or not 0<=chunk<256 or first<0 or triangles<=0:
            raise ValueError("Unsupported skeletal section")
        section_rows.append({"material":material,"chunk":chunk,"firstIndex":first,"triangles":triangles})
    stride,index_count=cursor.unpack("<2i")
    if stride!=2 or not 0<index_count<=1_000_000 or index_count%3:
        raise ValueError("Unsupported index-buffer format")
    indices=list(cursor.unpack("<"+"H"*index_count))
    used_count=cursor.i32()
    if not 0<used_count<=count:
        raise ValueError("Invalid active bone count")
    used=list(cursor.unpack("<"+"H"*used_count))
    if any(b>=count for b in used):
        raise ValueError("Invalid active bone index")
    return {"bounds":bounds,"materials":materials,"origin":origin,"rotation":rotation,
            "referenceSkeleton":bones,"depth":depth,"lodCount":lods,
            "sections":section_rows,"indices":indices,"activeBones":used},cursor


def skeletal_first_lod_prefix(package, entry, start, include_cpu_vertices=False):
    """Pinned UE3 594/58 prefix through CPU chunks, never a runtime ABI.

    Format reference: UEViewer UnMesh.h and UnMesh3.cpp, Borderlands >=57.
    This strict CPU reader still rejects out-of-range influence declarations.
    The separate GPU reader retains stripped declarations as unknown raw words
    and independently validates every actual GPU weight and section/chunk range.
    """
    header,cursor=skeletal_lod_header(package,entry,start)
    bounds,materials,origin,rotation=(header[k] for k in ("bounds","materials","origin","rotation"))
    bones=header["referenceSkeleton"]
    depth,lods=header["depth"],header["lodCount"]
    section_rows,indices,used=(header[k] for k in ("sections","indices","activeBones"))
    count,material_count,index_count=len(bones),len(materials),len(indices)
    chunks=cursor.i32()
    if not 0<chunks<=256:
        raise ValueError("Invalid chunk count")
    chunk_rows=[]
    rigid_vertices={}
    influence_counts=Counter()
    for _ in range(chunks):
        first=cursor.i32()
        rigid_count=cursor.i32()
        if first<0 or not 0<=rigid_count<=100000:
            raise ValueError("Invalid rigid vertex array")
        rigid_data=cursor.take(rigid_count*33)
        soft_count=cursor.i32()
        if not 0<=soft_count<=100000:
            raise ValueError("Invalid soft vertex array")
        cursor.take(soft_count*40)
        bone_count=cursor.i32()
        if not 0<bone_count<=count:
            raise ValueError("Invalid chunk bone map count")
        bone_map=list(cursor.unpack("<"+"H"*bone_count))
        n_rigid,n_soft,influences=cursor.unpack("<3i")
        if any(b>=count for b in bone_map) or min(n_rigid,n_soft)<0 or not 1<=influences<=4:
            raise ValueError(f"Invalid chunk map/counts in {package.path(entry['class_index'])}:{entry['name']} at {cursor.offset}: first={first} arrays={rigid_count}/{soft_count} map={bone_map} counts={n_rigid}/{n_soft} influences={influences}")
        chunk_rows.append({"firstVertex":first,"rigidArrayCount":rigid_count,"softArrayCount":soft_count,
                           "numRigid":n_rigid,"numSoft":n_soft,"maxInfluences":influences,
                           "boneMap":bone_map,"boneNames":[bones[b]["name"] for b in bone_map]})
        if rigid_count and rigid_count!=n_rigid:
            raise ValueError("CPU rigid vertices disagree with chunk count")
        for i in range(rigid_count):
            position=list(struct.unpack_from("<3f",rigid_data,i*33))
            local_bone=rigid_data[i*33+32]
            if local_bone>=bone_count or not all(math.isfinite(v) and abs(v)<100000 for v in position):
                raise ValueError("Invalid CPU rigid vertex/bone binding")
            global_bone=bone_map[local_bone]
            rigid_vertices[first+i]={"position":position,"bone":global_bone}
            influence_counts[bones[global_bone]["name"]]+=1
    size,num_vertices=cursor.unpack("<2i")
    if not 0<num_vertices<=100000 or max(indices)>=num_vertices or any(s["chunk"]>=chunks or
            s["firstIndex"]+3*s["triangles"]>index_count for s in section_rows):
        raise ValueError("LOD indices/sections exceed vertices")
    triangle_groups=Counter()
    if len(rigid_vertices)==num_vertices:
        for first in range(0,index_count,3):
            triangle_groups[tuple(sorted({rigid_vertices[indices[first+j]]["bone"] for j in range(3)}))]+=1
    referenced=set(indices)
    magazine_points=[v["position"] for i,v in rigid_vertices.items() if i in referenced and v["bone"] in (4,5)]
    magazine_bounds=None
    if magazine_points:
        magazine_bounds={"min":[min(p[i] for p in magazine_points) for i in range(3)],
                         "max":[max(p[i] for p in magazine_points) for i in range(3)]}
    result={"coverage":"first LOD CPU rigid vertices/indices/chunk maps; GPU vertex stream/tail NOT decoded",
            "bounds":bounds,"materials":materials,"origin":origin,"rotation":rotation,
            "referenceSkeleton":bones,"depth":depth,"lodCount":lods,"sections":section_rows,
            "indexCount":index_count,"activeBones":used,"chunks":chunk_rows,"numVertices":num_vertices,
            "opaqueLodSize":size,"prefixEnd":cursor.offset,
            "rigidInfluencesByBone":dict(influence_counts),"cpuRigidCoverage":len(rigid_vertices),
            "referencedRigidVertices":len(referenced.intersection(rigid_vertices)),
            "triangleBoneGroups":[{"bones":[bones[b]["name"] for b in group],"triangles":n} for group,n in sorted(triangle_groups.items())],
            "magazineBranchBounds":magazine_bounds}
    if include_cpu_vertices:
        result["cpuRigidVertices"]=[{"index":i,**v} for i,v in sorted(rigid_vertices.items())]
    return result


def inspect(path, include_cpu_vertices=False):
    raw=path.read_bytes()
    if len(raw)>MAX_IMAGE or hashlib.sha256(raw).hexdigest()!=SHA256:
        raise ValueError("Unsupported launcher package identity")
    cursor=Cursor(raw)
    if cursor.u32()!=MAGIC or cursor.unpack("<HH")!=(594,58):
        raise ValueError("Unsupported package version")
    header=cursor.i32()
    group=cursor.string()
    flags=cursor.u32()
    tables=cursor.unpack("<6i")
    depends=cursor.i32()
    cursor.i32(); cursor.take(16)
    generations=cursor.i32()
    if not 1<=generations<=32:
        raise ValueError("Unbounded package generations")
    for _ in range(generations): cursor.unpack("<3i")
    engine,cooker,compression,chunks=cursor.unpack("<4I")
    if compression!=0 or chunks!=0 or not cursor.offset<=header<=len(raw):
        raise ValueError("Expected pinned uncompressed package")
    package=Package(raw,{"tables":tables,"depends_offset":depends})
    result=[]
    for index in (2,34,40,41,42,43,44):
        entry=package.entry(index)
        record={"index":index,"path":package.path(index),"class":package.path(entry["class_index"]),
                "serial_offset":entry["serial_offset"],"serial_size":entry["serial_size"],
                "defaults":package.default_properties(entry)}
        payload=record["defaults"]["properties_end"]
        for prop in record["defaults"]["properties"]:
            if index==2 and prop["name"] in ("GestaltInfos","GestaltSocketMappings"):
                prop["decoded_tagged_structs"]=tagged_struct_array(package,bytes.fromhex(prop["raw_hex"]))
        record["native_payload_prefix_hex_not_decoded"]=raw[payload:min(payload+160,entry["serial_offset"]+entry["serial_size"])].hex()
        if index!=2:
            try:
                record["skeletal_first_lod_prefix"]=skeletal_first_lod_prefix(package,entry,payload,include_cpu_vertices)
            except ValueError as error:
                # Metadata remains useful, but unsupported mesh layouts are
                # retained as unknown; never force the decoder past a mismatch.
                record["skeletal_first_lod_prefix_error"]=str(error)
        result.append(record)
    return {"kind":"offline-original-launcher-metadata-and-partial-cpu-geometry",
            "artifact":str(path.resolve()),"sha256":SHA256,"exports":result,
            "format_references":["https://github.com/gildor2/UEViewer/blob/master/Unreal/UnrealMesh/UnMesh.h",
                                 "https://github.com/gildor2/UEViewer/blob/master/Unreal/UnrealMesh/UnMesh3.cpp"],
            "limitations":["Part meshes: first LOD CPU rigid vertices, indices and chunk maps only; GPU stream/tail not decoded.",
                           "Gestalt combined mesh chunk layout is unsupported and retained as an explicit error, never forced.",
                           "No runtime part selection, GPU buffer identity or successful physical detachment is established by this static report.",
                           "Candidate mag meshes are not automatically authorized physical replacements."]}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("Need a new output path in an existing directory")
    result=inspect(args.package)
    with args.output.open("x",encoding="utf-8") as stream: json.dump(result,stream,indent=2)
    print(json.dumps({"output":str(args.output),"exports":[{"path":e["path"],"properties":[p["name"] for p in e["defaults"]["properties"]]} for e in result["exports"]]},indent=2))


if __name__=="__main__": main()
