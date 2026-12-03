from pathlib import Path
import math
import struct
import sys
import tempfile
import unittest
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import inspect_launcher_pose_source as pose
import observe_launcher_local_atoms as observer


class LauncherPoseSourceTests(unittest.TestCase):
    def stream(self):
        return b''.join(struct.pack('<6f',i,2,3,.1,.2,.3) for i in range(6))

    def offsets(self):
        return [v for i in range(6) for v in (i*24,1,i*24+12,1)]

    def test_single_keys_keep_original_position_and_raw_quaternion_convention_explicit(self):
        result=pose.decode_single_key_tracks(self.stream(),pose.BONES,self.offsets())
        self.assertEqual(result[4]['bone'],'b_mag')
        self.assertEqual(result[4]['translation'],[4.,2.,3.])
        self.assertAlmostEqual(result[4]['positiveWForInspectionOnly'],math.sqrt(.86),places=6)
        self.assertGreater(result[4]['storedRotationXYZ'][0],0)

    def test_unknown_track_schema_overlap_or_nonconstant_keys_are_rejected(self):
        for fault in ('names','offset','count','tail'):
            names=list(pose.BONES);offsets=self.offsets();stream=self.stream()
            if fault=='names': names[4]='b_body'
            if fault=='offset': offsets[4]=0
            if fault=='count': offsets[1]=17
            if fault=='tail': stream+=b'tail'
            with self.subTest(fault=fault),self.assertRaises(ValueError):
                pose.decode_single_key_tracks(stream,names,offsets)

    def test_invalid_or_truncated_single_key_data_is_not_repaired(self):
        for stream in (self.stream()[:-1],struct.pack('<f',float('nan'))+self.stream()[4:],
                       self.stream()[:12]+struct.pack('<3f',1.,1.,1.)+self.stream()[24:]):
            with self.subTest(size=len(stream)),self.assertRaises(ValueError):
                pose.decode_single_key_tracks(stream,pose.BONES,self.offsets())

    def test_property_array_is_bounded_and_fully_consumed(self):
        for raw in (struct.pack('<i',257),struct.pack('<i',1),struct.pack('<2i',0,1)):
            with self.subTest(raw=raw),self.assertRaises(ValueError):
                pose.integer_array({'raw_hex':raw.hex()})

    def test_wrong_animation_package_is_rejected_before_object_decode(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'hands.upk';path.write_bytes(b'wrong-package')
            with self.assertRaisesRegex(ValueError,'identity'): pose.inspect(path)

    def test_candidate_atom_keeps_last_word_opaque_even_if_it_looks_like_one(self):
        for word in (0,0x3f800000,0x7fc00000):
            raw=struct.pack('<7fI',0,0,0,1,10,20,30,word)*6
            result=observer.decode_candidate_atoms(raw)
            self.assertEqual(result[4]['candidateTranslation'],(10.,20.,30.))
            self.assertEqual(result[4]['opaqueLastWordHex'],f'0x{word:08x}')
            self.assertTrue(result[4]['lastWordNotAssumedScale'])

    def test_candidate_atom_rejects_collapsed_quaternion_nonfinite_and_wrong_count(self):
        good=struct.pack('<7fI',0,0,0,1,10,20,30,0)*6
        for raw in (good[:-1],struct.pack('<7fI',0,0,0,0,10,20,30,0)*6,
                    struct.pack('<7fI',0,0,0,1,float('inf'),20,30,0)*6):
            with self.subTest(size=len(raw)),self.assertRaises(ValueError):
                observer.decode_candidate_atoms(raw)

    def pair_fixture(self):
        component,weapon,mesh,palette,local=0x20000,0x21000,0x22000,0x30000,0x40000
        raw=struct.pack('<7fI',0,0,0,1,10,20,30,0)*6
        matrices=struct.pack('<16f',1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1)*6
        sample={'component':component,'weapon':weapon,'mesh':mesh,'count':6,'bone':4,'palette':palette,
                'poseStampMs':100,'bracketEqualNotAtomic':True,'allBoneMatricesRawHex':matrices.hex(),
                'componentMatrix':[0.]*16,'boneMatrix':[0.]*16}
        memory={component+0x340:struct.pack('<Qii',local,6,6),local:raw,palette:matrices}
        reader=Mock()
        reader.read.side_effect=lambda address,size:memory[address][:size]
        sampler=Mock()
        fields={'m_renderWeaponComponent':component,'m_renderWeaponIdentity':weapon,
                'm_renderWeaponMesh':mesh,'m_renderWeaponStampUpdatedMs':100}
        sampler.field.side_effect=lambda obj,name,fmt:fields[name]
        sampler.launcher_sample.return_value=sample
        return reader,sampler,memory,fields,sample

    def test_pair_requires_unchanged_local_array_palette_identity_and_stamp(self):
        reader,sampler,memory,fields,sample=self.pair_fixture()
        self.assertTrue(observer.observe_pair(reader,sampler)['bracketEqualNotAtomic'])
        for fault in ('local','palette','identity','stamp'):
            reader,sampler,memory,fields,sample=self.pair_fixture()
            def change_after_local_read():
                if fault=='local': memory[0x40000]=b'x'+memory[0x40000][1:]
                if fault=='palette': memory[0x30000]=b'x'+memory[0x30000][1:]
                if fault=='identity': fields['m_renderWeaponMesh']+=1
                if fault=='stamp': fields['m_renderWeaponStampUpdatedMs']+=1
                return sample
            sampler.launcher_sample.side_effect=change_after_local_read
            with self.subTest(fault=fault):
                self.assertFalse(observer.observe_pair(reader,sampler)['bracketEqualNotAtomic'])

    def test_pair_rejects_aliasing_wrong_count_and_weapon_component_change(self):
        for fault in ('alias','count','component'):
            reader,sampler,memory,fields,sample=self.pair_fixture()
            if fault=='alias': sample['palette']=0x40000
            if fault=='count': sample['count']=7
            if fault=='component': sample['component']+=1
            with self.subTest(fault=fault),self.assertRaises(ValueError):
                observer.observe_pair(reader,sampler)


if __name__=='__main__': unittest.main()
