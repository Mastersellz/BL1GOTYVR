"""Freeze the exact, reversible source delta against accepted launcher 091b6b126add.

Offline review artifact only; never imports game/SDK code or changes installation.
The verifier never regenerates this artifact automatically to make tests pass.
"""
import difflib
import argparse
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
FILES=('src/camera/CameraHook.cpp','src/input/InputHook.cpp','src/input/XRInput.cpp','src/input/XRInput.hpp',
       'src/xr/FrameLoop.cpp','src/xr/FrameLoop.hpp','src/xr/OpenXRContext.cpp','src/xr/OpenXRContext.hpp')

def sha(text):return hashlib.sha256(text.encode()).hexdigest()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-root',type=Path,required=True,
                        help='Explicit source snapshot of accepted launcher 091b6b126add; not needed to run tests')
    baseline=parser.parse_args().baseline_root
    review={'baselineSourceId':'091b6b126add','kind':'reversible-stable-world-center-source-review','files':{}}
    diff=[]
    for path in FILES:
        before=(baseline/path).read_text(encoding='utf-8-sig');after=(ROOT/path).read_text(encoding='utf-8-sig')
        old=before.splitlines(keepends=True);new=after.splitlines(keepends=True)
        patches=[]
        for group in difflib.SequenceMatcher(a=old,b=new,autojunk=False).get_grouped_opcodes(3):
            old_text=''.join(old[group[0][1]:group[-1][2]])
            new_text=''.join(new[group[0][3]:group[-1][4]])
            if not new_text or after.count(new_text)!=1:raise ValueError('Ambiguous reverse hunk: '+path)
            patches.append({'before':old_text,'after':new_text})
        projected=after
        for patch in patches:
            if projected.count(patch['after'])!=1:raise ValueError('Overlapping reverse hunk: '+path)
            projected=projected.replace(patch['after'],patch['before'],1)
        if projected!=before:raise ValueError('Projection does not recover exact baseline: '+path)
        review['files'][path]={'beforeSha256':sha(before),'afterSha256':sha(after),'hunks':patches}
        diff.extend(difflib.unified_diff(old,new,fromfile='accepted/'+path,tofile='candidate/'+path))
    with (ROOT/'tests/world-center-review.json').open('x',encoding='utf-8') as out:
        json.dump(review,out,indent=2);out.write('\n')
    with (ROOT/'tests/world-center-review.diff').open('x',encoding='utf-8') as out:out.writelines(diff)
    print(json.dumps({path:len(value['hunks']) for path,value in review['files'].items()},indent=2))

if __name__=='__main__':main()
