"""Bounded GPU stream/stripped chunk decoding without game files or a runtime."""
from pathlib import Path
import struct
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import inspect_launcher_skinning as skin
from inspect_ue3_engine_package import Cursor


class LauncherSkinningTests(unittest.TestCase):
    def header(self):
        return {'referenceSkeleton':[{}]*6,'indices':[0,1,2],
                'sections':[{'firstIndex':0,'triangles':1,'chunk':0,'material':0}]}

    def chunks(self):
        return [{'firstVertex':0,'numRigid':3,'numSoft':0,'boneMap':[4,5]}]

    def stream(self,precision=0,weights=(255,0,0,0),slot=0):
        data=struct.pack('<i6B4i',6,0,1,2,3,4,5,0,3,6,26)
        data+=struct.pack('<3H',0,1,2)
        data+=struct.pack('<3i',precision,36 if precision else 32,3)
        for i in range(3):
            data+=struct.pack('<3f2I4B4B',i,2,3,0x80808080,0xffffffff,
                              slot if i<2 else 1,0,0,0,*weights)
            data+=struct.pack('<2f' if precision else '<2e',.25,.5)
        return data+struct.pack('<i',0)

    def test_both_uv_profiles_decode_actual_weights_through_chunk_map(self):
        for precision in (0,1):
            with self.subTest(precision=precision):
                vertices,summary=skin.read_gpu_stream(Cursor(self.stream(precision)),self.header(),self.chunks(),3)
                self.assertEqual([v['influences'] for v in vertices],[[(4,255)],[(4,255)],[(5,255)]])
                self.assertEqual(vertices[2]['position'],[2.,2.,3.])
                self.assertEqual(summary['actualMaxInfluencesByChunk'],[1])
                self.assertEqual(summary['remainingMeshTailBytesNotDecoded'],0)

    def test_stripped_declaration_is_preserved_not_treated_as_weight_count(self):
        for word in (1,0x3f7fffff,0x00340033):
            data=struct.pack('<5i2H2iI2i',1,0,0,0,2,4,5,3,0,word,0,3)
            chunks,n=skin.read_stripped_chunks(Cursor(data),6)
            self.assertEqual(n,3)
            self.assertEqual(chunks[0]['influenceDeclarationRaw'],f'0x{word:08x}')
            self.assertIn('unverified',chunks[0]['influenceDeclarationMeaning'])
            skin.validate_ranges(self.header(),chunks,n)
            self.assertEqual(skin.read_gpu_stream(Cursor(self.stream()),self.header(),chunks,n)[1]
                             ['actualMaxInfluencesByChunk'],[1])

    def test_stripped_profile_never_skips_nonempty_cpu_arrays(self):
        data=struct.pack('<4i',1,0,1,0)
        with self.assertRaisesRegex(ValueError,'stripped CPU arrays'):
            skin.read_stripped_chunks(Cursor(data),6)

    def test_invalid_weights_and_weighted_slots_are_rejected(self):
        for kwargs in ({'weights':(0,0,0,0)},{'weights':(254,0,0,0)},{'slot':2},
                       {'weights':(128,127,0,0)}):
            # Last case has duplicate bone slots, not two valid influences.
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                skin.read_gpu_stream(Cursor(self.stream(**kwargs)),self.header(),self.chunks(),3)

    def test_unweighted_unused_slots_do_not_override_real_binding(self):
        data=bytearray(self.stream())
        data[44+21]=255  # First vertex, unused slot 1, weight zero.
        vertices,_=skin.read_gpu_stream(Cursor(bytes(data)),self.header(),self.chunks(),3)
        self.assertEqual(vertices[0]['influences'],[(4,255)])

    def test_bad_precision_stride_count_and_bulk_are_rejected(self):
        # Header positions: bulk flags10, count14, size18, offset22;
        # remap26..31, precision32, stride36, vertex count40.
        for offset,value in ((10,1),(14,-1),(18,7),(22,999),(32,2),(36,40),(40,4)):
            data=bytearray(self.stream());struct.pack_into('<i',data,offset,value)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                skin.read_gpu_stream(Cursor(bytes(data)),self.header(),self.chunks(),3)

    def test_nonfinite_position_and_uv_are_rejected(self):
        for offset,value in ((44,float('nan')),(44+28,float('inf'))):
            data=bytearray(self.stream(precision=1));struct.pack_into('<f',data,offset,value)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                skin.read_gpu_stream(Cursor(bytes(data)),self.header(),self.chunks(),3)

    def test_truncation_or_unknown_alternative_weight_set_is_not_ignored(self):
        for data in (self.stream()[:-1],self.stream()[:-4]+struct.pack('<i',1)):
            with self.subTest(length=len(data)), self.assertRaises(ValueError):
                skin.read_gpu_stream(Cursor(data),self.header(),self.chunks(),3)

    def test_chunk_gap_overlap_and_incomplete_cover_are_rejected(self):
        for first,count in ((1,3),(0,2),(0,4)):
            chunks=self.chunks();chunks[0].update(firstVertex=first,numRigid=count)
            with self.subTest(first=first,count=count), self.assertRaises(ValueError):
                skin.validate_ranges(self.header(),chunks,3)

    def test_section_gap_wrong_chunk_and_out_of_range_triangle_are_rejected(self):
        for fault in ('first','chunk','index','cross-chunk'):
            header=self.header();chunks=self.chunks()
            if fault=='first': header['sections'][0]['firstIndex']=3
            if fault=='chunk': header['sections'][0]['chunk']=1
            if fault=='index': header['indices'][2]=3
            if fault=='cross-chunk':
                chunks[0]['numRigid']=2
                chunks.append({'firstVertex':2,'numRigid':1,'numSoft':0,'boneMap':[0]})
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                skin.validate_ranges(header,chunks,3)

    def test_triangle_correspondence_preserves_winding_and_multiplicity(self):
        vertices=[{'position':[float(i),0.,0.],'influences':[(4,255)]} for i in range(3)]
        reference=skin.triangle_counter([0,1,2],vertices)
        self.assertEqual(reference,skin.triangle_counter([1,2,0],vertices))
        self.assertNotEqual(reference,skin.triangle_counter([0,2,1],vertices))
        self.assertNotEqual(reference,skin.triangle_counter([0,1,2,0,1,2],vertices))

    def test_global_weight_change_cannot_hide_behind_same_triangle_positions(self):
        vertices=[{'position':[float(i),0.,0.],'influences':[(4,255)]} for i in range(3)]
        reference=skin.triangle_counter([0,1,2],vertices)
        vertices[0]['influences']=[(0,255)]
        self.assertNotEqual(reference,skin.triangle_counter([0,1,2],vertices))

    def test_wrong_package_hash_fails_before_geometry_decode(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'fixture.upk';path.write_bytes(b'not-the-game')
            with self.assertRaisesRegex(ValueError,'identity'): skin.inspect(path)


if __name__=='__main__': unittest.main()
