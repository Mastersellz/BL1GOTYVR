"""Passive candidate LocalAtoms/SpaceBases comparison for the pinned OLD DLL.

Caller selects an already-running PID and exact creation time. No process
launch, injection, input, target calls, writes, control disabling or deployment.
The +0x340/32-byte candidate is NOT authorized as a runtime launcher ABI.
"""
import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import struct
import time

DLL_SHA='1e4f3b343a65e3f114459a52444bce33671034b5dcd5b9b6c23236707bd99e98'
OBSERVER_SHA='24344ba3fc49a75413a99cb7ad54cf807be265d5f22ec4c9782eaa62bd8515b1'
LAYOUT_CAPTURE_SHA='4c5785f8e88d7f3032e6f53e7528caaada64e54ae9e593dd7eda42e1f5ab1dfc'


def decode_candidate_atoms(raw):
    if len(raw)!=6*32: raise ValueError('Expected exactly six candidate 32-byte atoms')
    result=[]
    for index in range(6):
        values=struct.unpack_from('<7fI',raw,index*32)
        q=values[:4];position=values[4:7]
        if (not all(math.isfinite(v) for v in q+position) or
                not .5<sum(v*v for v in q)<1.5 or any(abs(v)>100000 for v in position)):
            raise ValueError('Candidate atom is not a finite quaternion/translation')
        result.append({'index':index,'candidateQuaternion':q,'candidateTranslation':position,
                       'opaqueLastWordHex':f'0x{values[7]:08x}',
                       'lastWordNotAssumedScale':True})
    return result


def observe_pair(reader,sampler):
    component=sampler.field('hook','m_renderWeaponComponent','Q')
    header=reader.read(component+0x340,16)
    data,count,capacity=struct.unpack('<Qii',header)
    if data<0x10000 or count!=6 or not count<=capacity<=256:
        raise ValueError('Candidate LocalAtoms array invalid or not six bones')
    raw=reader.read(data,6*32)
    decoded=decode_candidate_atoms(raw)
    sample=sampler.launcher_sample()
    if sample['component']!=component or sample['count']!=6 or sample['bone']!=4 or sample['palette']==data:
        raise ValueError('Candidate local/component palette ownership mismatch')
    stable=(sample['bracketEqualNotAtomic'] and header==reader.read(component+0x340,16) and
            raw==reader.read(data,6*32) and sample['poseStampMs']==sampler.field('hook','m_renderWeaponStampUpdatedMs','Q') and
            sample['component']==sampler.field('hook','m_renderWeaponComponent','Q') and
            sample['weapon']==sampler.field('hook','m_renderWeaponIdentity','Q') and
            sample['mesh']==sampler.field('hook','m_renderWeaponMesh','Q') and
            bytes.fromhex(sample['allBoneMatricesRawHex'])==reader.read(sample['palette'],6*64))
    if not all(math.isfinite(v) for v in sample['componentMatrix']+sample['boneMatrix']):
        raise ValueError('Non-finite component/magazine matrix')
    sample.update(candidateLocalAtomsOffset=0x340,candidateAtomStride=32,
                  candidateLocalArray=data,candidateLocalAtomsRawHex=raw.hex(),candidateLocalAtoms=decoded,
                  bracketEqualNotAtomic=stable,notVerifiedLauncherLocalAtomAbi=True)
    return sample


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pid',type=int,required=True)
    parser.add_argument('--created',type=float,required=True)
    parser.add_argument('--observer-file',type=Path,required=True)
    parser.add_argument('--layout-capture',type=Path,required=True)
    parser.add_argument('--observed-text-sha256')
    parser.add_argument('--seconds',type=float,default=3.)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if not 0<args.seconds<=15 or args.output.exists() or not args.output.parent.is_dir():
        parser.error('Need bounded duration and new output path')
    if hashlib.sha256(args.observer_file.read_bytes()).hexdigest()!=OBSERVER_SHA:
        parser.error('Only the audited historical read-only observer is permitted')
    if hashlib.sha256(args.layout_capture.read_bytes()).hexdigest()!=LAYOUT_CAPTURE_SHA:
        parser.error('Only the hash-pinned installed-source compiled layout is permitted')
    historical=json.loads(args.layout_capture.read_text(encoding='utf-8'))
    if historical['addresses']['dllSha256']!=DLL_SHA or historical['kind']!='external-read-only-reload-pose-observation':
        parser.error('Wrong historical compiled-layout binding')
    spec=importlib.util.spec_from_file_location('pinned_readonly_observer',args.observer_file)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    reader=module.Reader(args.pid,args.created)
    try:
        layout=historical['layout']
        addresses=module.initialize(reader,layout,launcher_only=True,observed_text_sha256=args.observed_text_sha256)
        sampler=module.Sampler(reader,layout,addresses)
        deadline=time.monotonic()+args.seconds
        samples=[];errors=[]
        while time.monotonic()<deadline:
            try: samples.append(observe_pair(reader,sampler))
            except (OSError,ValueError) as error: errors.append(str(error))
            time.sleep(.02)
        report={'kind':'read-only-launcher-candidate-local-atoms-and-component-matrices',
                'pid':args.pid,'processStart':args.created,'addresses':addresses,'samples':samples,'errors':errors,
                'layoutCaptureSha256':hashlib.sha256(args.layout_capture.read_bytes()).hexdigest(),
                'observerSha256':OBSERVER_SHA,
                'limitations':['Candidate layout only; eighth word is opaque, not assumed scale.',
                               'No engine locks: bracket equality does not establish atomicity, control activation or visible pixels.',
                               'No target calls, input, writes, injection, launch/termination or installed-file changes.']}
        with args.output.open('x',encoding='utf-8') as stream: json.dump(report,stream,indent=2,allow_nan=False)
        print(json.dumps({'output':str(args.output),'samples':len(samples),
                          'stableBrackets':sum(bool(s['bracketEqualNotAtomic']) for s in samples),
                          'errors':sorted(set(errors))},indent=2))
    finally: reader.close()


if __name__=='__main__': main()
