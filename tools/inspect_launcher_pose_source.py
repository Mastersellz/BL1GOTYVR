"""Pinned authored launcher scale-control chain and unscaled constant tracks.

Reads original data only. Does NOT play reload/fire, disable controls, recover
live SpaceBases, run behaviors or authorize native writes/scale overrides.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
from inspect_ue3_engine_package import Cursor,Package,MAGIC,MAX_IMAGE
from inspect_launcher_parts import tagged_struct_array

SHA256='ed755867e672ec652d08189a4add5ecee86f607baf09d7d1a71e70949a74027a'
BONES=['b_body','b_barrel','b_door1','b_door2','b_mag','b_handle']


def props(package,index,expected_path,expected_class):
    entry=package.entry(index)
    if package.path(index)!=expected_path or package.path(entry['class_index'])!=expected_class:
        raise ValueError('Pinned object path/class mismatch')
    record=package.default_properties(entry)
    if record['remaining_serial_bytes'] and expected_class!='Engine.AnimSequence':
        raise ValueError('Unexpected native tail')
    result={p['name']:dict(p) for p in record['properties']}
    if len(result)!=len(record['properties']): raise ValueError('Ambiguous duplicate properties')
    for p in result.values():
        if p['type']=='NameProperty': p['value']=package.fname(Cursor(bytes.fromhex(p['raw_hex'])))
    return result,record,entry


def integer_array(prop):
    cursor=Cursor(bytes.fromhex(prop['raw_hex']))
    count=cursor.i32()
    if not 0<=count<=256: raise ValueError('Integer array count exceeds budget')
    result=list(cursor.unpack('<'+'i'*count))
    if cursor.offset!=cursor.end: raise ValueError('Integer array tail')
    return result


def decode_single_key_tracks(stream,names,offsets):
    if len(names)!=6 or len(offsets)!=24 or names!=BONES:
        raise ValueError('Wrong launcher track schema')
    result=[]
    expected_offset=0
    for index,name in enumerate(names):
        t,nt,r,nr=offsets[index*4:index*4+4]
        if (nt,nr)!=(1,1) or t!=expected_offset or r!=t+12 or r+12>len(stream):
            raise ValueError('Not a fully consumed constant-key stream')
        position=list(struct.unpack_from('<3f',stream,t))
        xyz=list(struct.unpack_from('<3f',stream,r))
        if not all(math.isfinite(v) for v in position+xyz) or sum(v*v for v in xyz)>1.000001:
            raise ValueError('Invalid single-key position/quaternion')
        # Keep stored XYZ explicit. Choosing positive W for inspection is not
        # proof of the engine's quaternion-to-SpaceBases convention.
        w=math.sqrt(max(0.,1.-sum(v*v for v in xyz)))
        result.append({'bone':name,'translation':position,'storedRotationXYZ':xyz,
                       'positiveWForInspectionOnly':w})
        expected_offset=r+12
    if expected_offset!=len(stream): raise ValueError('Unconsumed constant-key stream tail')
    return result


def inspect(path):
    raw=path.read_bytes()
    if len(raw)>MAX_IMAGE or hashlib.sha256(raw).hexdigest()!=SHA256:
        raise ValueError('Unsupported hands animation package identity')
    cursor=Cursor(raw)
    if cursor.u32()!=MAGIC or cursor.unpack('<HH')!=(594,58): raise ValueError('Unsupported version')
    cursor.i32();cursor.string();cursor.u32()
    tables=cursor.unpack('<6i');depends=cursor.i32()
    package=Package(raw,{'tables':tables,'depends_offset':depends})
    prefix='Animation.anim_weapon_rocket_launcher'
    aset,_,_=props(package,456,prefix,'Engine.AnimSet')
    cursor=Cursor(bytes.fromhex(aset['TrackBoneNames']['raw_hex']))
    count=cursor.i32()
    if count!=6: raise ValueError('Unexpected launcher track count')
    names=[package.fname(cursor) for _ in range(count)]
    if names!=BONES or cursor.offset!=cursor.end: raise ValueError('Unverified launcher bone names')
    if integer_array(aset['Sequences'])!=[419,418]: raise ValueError('Wrong sequence ownership list')
    if aset['bAnimRotationOnly']['value'] is not False: raise ValueError('Translation retargeting unresolved')
    sequences=[]
    for index,expected_name in ((418,'Reload_01'),(419,'fire_01')):
        values,record,entry=props(package,index,prefix+('.AnimSequence_0' if index==418 else '.AnimSequence_1'),
                                  'Engine.AnimSequence')
        if entry['outer']!=456 or values['SequenceName']['value']!=expected_name:
            raise ValueError('Sequence name/owner mismatch')
        offsets=integer_array(values['CompressedTrackOffsets'])
        cursor=Cursor(raw,record['properties_end'],entry['serial_offset']+entry['serial_size'])
        if cursor.i32()!=0: raise ValueError('Nonempty raw animation data unsupported')
        size=cursor.i32()
        if not 0<size<=65536: raise ValueError('Animation stream budget exceeded')
        stream=cursor.take(size)
        if cursor.offset!=cursor.end: raise ValueError('Sequence tail not understood')
        row={'index':index,'name':expected_name,'frames':values['NumFrames']['value'],
             'sequenceLength':values['SequenceLength']['value'],
             'translationFormat':values['TranslationCompressionFormat']['value'],
             'rotationFormat':values['RotationCompressionFormat']['value'],
             'streamBytes':len(stream),'streamSha256':hashlib.sha256(stream).hexdigest(),
             'compressedTrackOffsets':offsets}
        if index==419: row['constantUnscaledTracks']=decode_single_key_tracks(stream,names,offsets)
        else:
            if len(offsets)!=24 or any(v<0 for v in offsets): raise ValueError('Bad reload track descriptors')
            row['compressedKeysDecoded']=False
            notifies=tagged_struct_array(package,bytes.fromhex(values['Notifies']['raw_hex']))
            decoded=[]
            for notify in notifies:
                fields={p['name']:p for p in notify}
                target=fields['Notify']['object_index']
                e=package.entry(target)
                if e['outer']!=418: raise ValueError('Notify owner mismatch')
                value={'time':fields['Time']['value'],'comment':fields['Comment']['value'],
                       'object':package.path(target),'class':package.path(e['class_index'])}
                if target in (195,196):
                    np,_,_=props(package,target,package.path(target),'WillowGame.AnimNotify_UseBehavior')
                    behavior=integer_array(np['Behaviors'])
                    if len(behavior)!=1: raise ValueError('Ambiguous behavior chain')
                    at=behavior[0];be=package.entry(at)
                    if be['outer']!=target: raise ValueError('Behavior owner mismatch')
                    bp,_,_=props(package,at,package.path(at),'Engine.Behavior_SetSkelControlActive')
                    value['behavior']={'object':package.path(at),'control':bp['SkelControlName']['value'],
                                       'bActiveSerialized':bp.get('bActive',{}).get('value'),
                                       'missingTagDoesNotResolveDefault':True}
                decoded.append(value)
            row['authoredNotifiesNotExecuted']=decoded
        sequences.append(row)
    tree='AnimTree.rocket_launcher_animtree'
    tp,_,_=props(package,464,tree,'Engine.AnimTree')
    controls=tagged_struct_array(package,bytes.fromhex(tp['SkelControlLists']['raw_hex']))
    bindings=[{p['name']:p.get('value') for p in row} for row in controls]
    # Validate the serialized object index independently of the printable path.
    matching=[row for row in controls if any(p['name']=='BoneName' and p.get('value')=='b_mag' for p in row)]
    if len(matching)!=1: raise ValueError('Magazine control binding missing/ambiguous')
    heads=[p['object_index'] for p in matching[0] if p['type']=='ObjectProperty']
    if heads!=[520] or package.entry(520)['outer']!=464: raise ValueError('Magazine control head/owner mismatch')
    control,_,_=props(package,520,tree+'.SkelControlSingleBone_258','Engine.SkelControlSingleBone')
    if control['ControlName']['value']!='mag_scale' or control['BoneScale']['value']!=0.:
        raise ValueError('Unexpected authored magazine scale control')
    return {'kind':'authored-launcher-scale-control-and-constant-track-evidence','sha256':SHA256,
            'trackBones':names,'animTreeBindings':bindings,
            'magazineControl':{'index':520,'path':package.path(520),'bone':'b_mag',
                               'controlName':'mag_scale','serializedBoneScale':0.},
            'sequences':sequences,
            'limitations':['Original authored control/notify data, not live control activation or execution.',
                           'Missing bActive serialized value is unresolved, not assumed false.',
                           'Reload compressed keys, runtime root transform and native quaternion conversion remain unverified.',
                           'Single-key fire data provides original unscaled local pose values, not permission to play fire/reload or impose unit scale.',
                           'No live SpaceBases recovered, scale control modified, target memory accessed or reload fallback added.']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir(): parser.error('Need a new output path')
    result=inspect(args.package)
    with args.output.open('x',encoding='utf-8') as stream: json.dump(result,stream,indent=2)
    print(json.dumps({'output':str(args.output),'magazineControl':result['magazineControl'],
                      'sequenceNames':[r['name'] for r in result['sequences']]},indent=2))


if __name__=='__main__': main()
