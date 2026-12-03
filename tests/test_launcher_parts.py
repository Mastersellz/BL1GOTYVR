"""Bounded offline launcher metadata reader tests, no game or asset required."""
from pathlib import Path
import struct
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import inspect_launcher_parts as inspector
from inspect_ue3_engine_package import Package


class LauncherPartsTests(unittest.TestCase):
    def setUp(self):
        self.package=object.__new__(Package)
        self.package.names=["None","SkeletalMeshFragmentName","NameProperty","mag3","Parts","ArrayProperty"]
        self.package.exports=[]
        self.package.imports=[]

    def fname(self,index): return struct.pack("<2i",index,0)

    def item(self):
        return self.fname(1)+self.fname(2)+struct.pack("<2i",8,0)+self.fname(3)+self.fname(0)

    def test_name_reference_and_nested_parts_are_consumed_exactly(self):
        parts=struct.pack("<i",1)+self.item()
        root=self.fname(4)+self.fname(5)+struct.pack("<2i",len(parts),0)+parts+self.fname(0)
        decoded=inspector.tagged_struct_array(self.package,struct.pack("<i",1)+root)
        self.assertEqual(decoded[0][0]["decoded_tagged_structs"][0][0]["value"],"mag3")

    def test_truncated_or_trailing_array_is_rejected(self):
        good=struct.pack("<i",1)+self.item()
        for value in (good[:-1],good+b"tail",struct.pack("<i",1)):
            with self.subTest(value=value), self.assertRaises(ValueError):
                inspector.tagged_struct_array(self.package,value)

    def test_count_and_depth_budgets_are_enforced(self):
        for count in (-1,257):
            with self.subTest(count=count), self.assertRaises(ValueError):
                inspector.tagged_struct_array(self.package,struct.pack("<i",count))
        with self.assertRaises(ValueError):
            inspector.tagged_struct_array(self.package,struct.pack("<i",0),depth=4)

    def test_empty_array_is_valid(self):
        self.assertEqual(inspector.tagged_struct_array(self.package,struct.pack("<i",0)),[])

    def test_wrong_artifact_hash_fails_before_any_package_decode(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"not-the-game.upk"
            path.write_bytes(b"not executable and not a package")
            with self.assertRaisesRegex(ValueError,"identity"):
                inspector.inspect(path)

    def skeletal_fixture(self, bad_bone=False, bad_index=False):
        package=object.__new__(Package)
        package.names=["b_body","b_barrel","b_door1","b_door2","b_mag","b_handle"]
        package.path=lambda index: "Materials.test"
        data=struct.pack("<7fi",0,0,0,3,3,3,5,1)+struct.pack("<i3f3ii",1,0,0,0,0,0,0,6)
        for index in range(6):
            data+=struct.pack("<2iI7f2iI",index,0,0,0,0,0,1,0,0,index,
                              [4,0,0,0,1,0][index],[0,0,0,0,0,4][index],0xffffffff)
        data+=struct.pack("<3i",3,1,1)+struct.pack("<hhiH",0,0,0,1)
        data+=struct.pack("<2i3H",2,3,0,1,3 if bad_index else 2)
        data+=struct.pack("<i2H",2,4,5)+struct.pack("<3i",1,0,3)
        for index in range(3):
            data+=struct.pack("<3f3I2fB",index,0,0,0,0,0,0,0,7 if bad_bone else (index==2))
        data+=struct.pack("<2i2H5i",0,2,4,5,3,0,1,0,3)
        package.image=data
        return package,{"serial_offset":0,"serial_size":len(data),"name":"fixture","class_index":1}

    def test_cpu_rigid_bone_mapping_is_decoded_not_guessed_from_part_name(self):
        package,entry=self.skeletal_fixture()
        result=inspector.skeletal_first_lod_prefix(package,entry,0)
        self.assertEqual(result["rigidInfluencesByBone"],{"b_mag":2,"b_handle":1})
        self.assertEqual(result["triangleBoneGroups"],[{"bones":["b_mag","b_handle"],"triangles":1}])
        self.assertEqual(result["cpuRigidCoverage"],3)
        self.assertEqual(result["referencedRigidVertices"],3)
        self.assertNotIn("cpuRigidVertices",result)

    def test_explicit_cpu_fixture_retains_exact_indices_positions_and_weights(self):
        package,entry=self.skeletal_fixture()
        result=inspector.skeletal_first_lod_prefix(package,entry,0,include_cpu_vertices=True)
        self.assertEqual(result["cpuRigidVertices"],[
            {"index":0,"position":[0.,0.,0.],"bone":4},
            {"index":1,"position":[1.,0.,0.],"bone":4},
            {"index":2,"position":[2.,0.,0.],"bone":5}])

    def test_bad_vertex_bone_index_or_triangle_index_rejected(self):
        for arguments in ({"bad_bone":True},{"bad_index":True}):
            package,entry=self.skeletal_fixture(**arguments)
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                inspector.skeletal_first_lod_prefix(package,entry,0)


if __name__=="__main__": unittest.main()
