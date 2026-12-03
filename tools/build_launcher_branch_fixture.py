"""Extract exact mag1 CPU vertices/reference bones for OFFLINE branch math tests.

No asset replacement, runtime pose recovery, GPU skinning or game execution.
"""
import argparse
from pathlib import Path
from inspect_launcher_parts import SHA256, inspect


def build(package):
    report=inspect(package,include_cpu_vertices=True)
    entry=next(e for e in report["exports"] if e["index"]==40 and e["path"]=="mag.mag1")
    lod=entry["skeletal_first_lod_prefix"]
    vertices=lod["cpuRigidVertices"]
    if len(vertices)!=1023 or lod["referencedRigidVertices"]!=1023:
        raise ValueError("Pinned mag1 CPU coverage changed")
    rows=["BL1_LAUNCHER_CPU_V1",SHA256,"6 1023"]
    for bone in lod["referenceSkeleton"]:
        rows.append(" ".join([bone["name"],str(bone["parent"])] +
                             [format(v,".9g") for v in bone["quaternion"]+bone["position"]]))
    for vertex in vertices:
        rows.append(" ".join([str(vertex["index"]),str(vertex["bone"])] +
                             [format(v,".9g") for v in vertex["position"]]))
    return "\n".join(rows)+"\n"


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    data=build(args.package)
    with args.output.open("x",encoding="utf-8",newline="\n") as stream:
        stream.write(data)
    print(f"Offline fixture: {args.output}; 1023 CPU vertices, 6 reference bones; NOT a native pose")


if __name__=="__main__": main()
