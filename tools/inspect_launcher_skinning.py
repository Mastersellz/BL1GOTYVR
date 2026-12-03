"""Decode pinned first-LOD GPU streams and compare mag parts to gestalt triangles.

Static artifact evidence only; no target process, rendering or pose recovery.
Stripped chunk influence declarations are retained raw, NEVER used as weights.
"""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import struct
from inspect_ue3_engine_package import Cursor,Package,MAGIC,MAX_IMAGE
from inspect_launcher_parts import SHA256,skeletal_lod_header,skeletal_first_lod_prefix,tagged_struct_array


def load_package(path):
    raw=path.read_bytes()
    if len(raw)>MAX_IMAGE or hashlib.sha256(raw).hexdigest()!=SHA256:
        raise ValueError("Unsupported launcher package identity")
    cursor=Cursor(raw)
    if cursor.u32()!=MAGIC or cursor.unpack('<HH')!=(594,58):
        raise ValueError("Unsupported package version")
    cursor.i32();cursor.string();cursor.u32()
    tables=cursor.unpack('<6i');depends=cursor.i32()
    return Package(raw,{'tables':tables,'depends_offset':depends})


def read_stripped_chunks(cursor,bone_count):
    count=cursor.i32()
    if not 0<count<=256: raise ValueError("Invalid stripped chunk count")
    chunks=[]
    for _ in range(count):
        first,rigid_array,soft_array=cursor.unpack('<3i')
        if first<0 or rigid_array!=0 or soft_array!=0:
            raise ValueError("Expected stripped CPU arrays, not a guessed stride")
        n=cursor.i32()
        if not 0<n<=bone_count: raise ValueError("Invalid stripped bone map size")
        bone_map=list(cursor.unpack('<'+'H'*n))
        rigid,soft=cursor.unpack('<2i')
        declaration_offset=cursor.offset
        declaration=cursor.u32()
        if (len(set(bone_map))!=n or any(b>=bone_count for b in bone_map) or
                not 0<=rigid<=100000 or not 0<=soft<=100000 or rigid+soft==0):
            raise ValueError("Invalid stripped chunk map/counts")
        chunks.append({'firstVertex':first,'numRigid':rigid,'numSoft':soft,'boneMap':bone_map,
                       'influenceDeclarationOffset':declaration_offset,
                       'influenceDeclarationRaw':f'0x{declaration:08x}',
                       'influenceDeclarationMeaning':'unverified; not used to decode weights'})
    size,vertices=cursor.unpack('<2i')
    if size<0 or not 0<vertices<=100000: raise ValueError("Invalid stripped LOD size/vertices")
    return chunks,vertices


def validate_ranges(header,chunks,vertices):
    next_vertex=0
    for chunk in chunks:
        if chunk['firstVertex']!=next_vertex: raise ValueError("Chunk vertex gap/overlap")
        next_vertex+=chunk['numRigid']+chunk['numSoft']
    if next_vertex!=vertices: raise ValueError("Chunks do not cover vertex stream")
    indices=header['indices']
    if max(indices)>=vertices: raise ValueError("Triangle vertex out of range")
    next_index=0
    for section in header['sections']:
        if section['firstIndex']!=next_index or section['chunk']>=len(chunks):
            raise ValueError("Section gap/overlap or invalid chunk")
        end=next_index+3*section['triangles']
        if end>len(indices): raise ValueError("Section exceeds index buffer")
        chunk=chunks[section['chunk']]
        first=chunk['firstVertex'];last=first+chunk['numRigid']+chunk['numSoft']
        if any(not first<=i<last for i in indices[next_index:end]):
            raise ValueError("Section references another chunk's vertices")
        next_index=end
    if next_index!=len(indices): raise ValueError("Sections do not cover index buffer")


def read_gpu_stream(cursor,header,chunks,vertices):
    """Explicit pinned legacy position-first profile; never autodetect by scanning.

    UEViewer's pre-592 FGPUVert3Half/Float layout: position, two packed
    normals, four bone indices, four weights, one UV. The 594/58 header does
    not authorize using the later packed-position/extension/origin layout.
    CPU/GPU correspondence is checked separately on every original mag part.
    """
    required=cursor.i32()
    if not 0<required<=len(header['referenceSkeleton']): raise ValueError("Bad required bone count")
    required_bones=list(cursor.take(required))
    if len(set(required_bones))!=required or any(b>=len(header['referenceSkeleton']) for b in required_bones):
        raise ValueError("Invalid required bones")
    flags,elements,bulk_size,offset=cursor.unpack('<4i')
    if flags!=0 or not 0<=elements<=100000 or bulk_size!=elements*2 or offset!=cursor.offset:
        raise ValueError("Unsupported non-inline/compressed remap bulk")
    remap=list(cursor.unpack('<'+'H'*elements))
    precision=cursor.i32()
    stride,count=cursor.unpack('<2i')
    if precision not in (0,1) or stride!=(36 if precision else 32) or count!=vertices:
        raise ValueError("Unsupported GPU precision/stride/count")
    start=cursor.offset
    raw=cursor.take(stride*count)
    decoded=[]
    counts=Counter()
    chunk_index=0
    actual_max=[0]*len(chunks)
    for index in range(count):
        while chunk_index+1<len(chunks) and index>=chunks[chunk_index+1]['firstVertex']:
            chunk_index+=1
        at=index*stride
        point=list(struct.unpack_from('<3f',raw,at))
        uv=struct.unpack_from('<2f' if precision else '<2e',raw,at+28)
        slots=raw[at+20:at+24];weights=raw[at+24:at+28]
        if not all(math.isfinite(v) and abs(v)<100000 for v in point) or not all(math.isfinite(v) for v in uv):
            raise ValueError("Non-finite GPU position/UV")
        if sum(weights)!=255: raise ValueError("GPU weights do not sum to 255")
        influence=[]
        bone_map=chunks[chunk_index]['boneMap']
        for slot,weight in zip(slots,weights):
            if not weight: continue
            if slot>=len(bone_map): raise ValueError("Weighted GPU bone slot outside chunk map")
            influence.append((bone_map[slot],weight))
        if len({bone for bone,weight in influence})!=len(influence):
            raise ValueError("Duplicate weighted GPU bones")
        actual_max[chunk_index]=max(actual_max[chunk_index],len(influence))
        counts.update(bone for bone,weight in influence)
        decoded.append({'position':point,'influences':influence})
    # The pinned first LOD has no extra alternative-weight sets. Do not skip
    # unknown data in order to call the main GPU stream complete.
    if cursor.i32()!=0: raise ValueError("Alternative vertex influences unsupported")
    return decoded,{'profile':'legacy-position-first-1UV','vertices':count,'stride':stride,
                    'fullPrecisionUV':bool(precision),'streamOffset':start,'streamBytes':len(raw),
                    'streamSha256':hashlib.sha256(raw).hexdigest(),'requiredBones':required_bones,
                    'inlineRemapEntries':len(remap),'actualMaxInfluencesByChunk':actual_max,
                    'verticesInfluencedByBone':dict(counts),'firstLodEnd':cursor.offset,
                    'remainingMeshTailBytesNotDecoded':cursor.end-cursor.offset}


def triangle_counter(indices,vertices):
    """Exact float32 positions + global weights, preserving winding/multiplicity."""
    result=Counter()
    for at in range(0,len(indices),3):
        triangle=[]
        for index in indices[at:at+3]:
            vertex=vertices[index]
            triangle.append((struct.pack('<3f',*vertex['position']).hex(),tuple(vertex['influences'])))
        # Allow only cyclic vertex-order changes, not reversed winding.
        result[min(tuple(triangle[shift:]+triangle[:shift]) for shift in range(3))]+=1
    return result


def decode_mesh(package,index):
    entry=package.entry(index)
    start=package.default_properties(entry)['properties_end']
    header,cursor=skeletal_lod_header(package,entry,start)
    if header['lodCount']!=1: raise ValueError("Only one original LOD supported")
    cpu=None
    if index==34:
        chunks,vertices=read_stripped_chunks(cursor,len(header['referenceSkeleton']))
    else:
        cpu=skeletal_first_lod_prefix(package,entry,start,include_cpu_vertices=True)
        chunks=cpu['chunks'];vertices=cpu['numVertices']
        cursor.offset=cpu['prefixEnd']
    validate_ranges(header,chunks,vertices)
    gpu,summary=read_gpu_stream(cursor,header,chunks,vertices)
    if cpu:
        if len(cpu['cpuRigidVertices'])!=vertices: raise ValueError("Incomplete CPU correspondence")
        for vertex in cpu['cpuRigidVertices']:
            other=gpu[vertex['index']]
            if vertex['position']!=other['position'] or other['influences']!=[(vertex['bone'],255)]:
                raise ValueError("CPU/GPU position or global rigid-weight disagreement")
        summary['cpuGpuVerticesExactlyMatched']=vertices
    return {'index':index,'path':package.path(index),'header':header,'chunks':chunks,'gpu':gpu,'summary':summary}


def inspect(path):
    package=load_package(path)
    meshes={index:decode_mesh(package,index) for index in (34,40,41,42,43,44)}
    entry=package.entry(2)
    props=package.default_properties(entry)['properties']
    info=next(prop for prop in props if prop['name']=='GestaltInfos')
    gestalt=tagged_struct_array(package,bytes.fromhex(info['raw_hex']))
    if len(gestalt)!=1: raise ValueError("Unsupported multiple gestalt LOD metadata")
    rows=next(p for p in gestalt[0] if p['name']=='Parts')['decoded_tagged_structs']
    combined=meshes[34]
    comparisons=[]
    for index in (40,41,42,43,44):
        part=meshes[index];name=part['path'].split('.')[-1]
        records=[{p['name']:p.get('value') for p in row} for row in rows]
        matches=[r for r in records if r.get('SkeletalMeshFragmentName')==name]
        if not matches: raise ValueError("Part range missing")
        indices=combined['header']['indices']
        selected_indices=[]
        previous_end=0
        for row in sorted(matches,key=lambda row:row['FirstIndex']):
            first,n=row['FirstIndex'],row['NumPrimitives']
            if type(first) is not int or type(n) is not int or first<previous_end or n<=0:
                raise ValueError("Invalid/overlapping part index range")
            end=first+3*n
            if first%3 or end>len(indices): raise ValueError("Part range exceeds combined triangles")
            if not any(section['material']==row['MaterialIndex'] and first>=section['firstIndex'] and
                       end<=section['firstIndex']+3*section['triangles'] for section in combined['header']['sections']):
                raise ValueError("Part material/range disagrees with section")
            selected_indices.extend(indices[first:end])
            previous_end=end
        expected=triangle_counter(part['header']['indices'],part['gpu'])
        actual=triangle_counter(selected_indices,combined['gpu'])
        if actual!=expected: raise ValueError(f"{name} gestalt triangle/weight multiset disagrees with original part")
        selected=set(selected_indices)
        bones=Counter(b for v in selected for b,w in combined['gpu'][v]['influences'])
        comparisons.append({'part':name,'ranges':matches,'triangles':len(selected_indices)//3,
                            'referencedCombinedVertices':len(selected),'exactTriangleMultisetMatch':True,
                            'verticesInfluencedByBone':dict(bones)})
    return {'kind':'pinned-offline-launcher-first-lod-gpu-and-cpu-correspondence','sha256':SHA256,
            'meshes':[{'index':m['index'],'path':m['path'],'referenceSkeleton':m['header']['referenceSkeleton'],
                       'chunks':m['chunks'],'gpu':m['summary']} for m in meshes.values()],
            'partComparisons':comparisons,
            'limitations':['Serialized original buffers, not live combined mesh identity or GPU observations.',
                           'Triangle correspondence compares float32 positions, global bone weights and winding; packed normals/UV equality is not established.',
                           'Stripped chunk influence declaration words remain uninterpreted; actual weights are decoded independently.',
                           'Mesh tail after the first LOD is retained by size only, not decoded.',
                           'No native animation/bind-pose convention, zero-scale recovery, target writes or successful reload established.']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir(): parser.error('Need a new output path')
    result=inspect(args.package)
    with args.output.open('x',encoding='utf-8') as stream: json.dump(result,stream,indent=2)
    print(json.dumps({'output':str(args.output),'partComparisons':result['partComparisons']},indent=2))


if __name__=='__main__': main()
