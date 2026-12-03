// Standalone offline test: compile this file ONLY (it includes the implementation
// to replace RPM with an explicit synthetic-address-space backend). Never reads
// game memory, starts a runtime, or calls a native engine function.
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <Windows.h>
#include "../src/input/WeaponAimSystem.hpp"
#include "../src/camera/CameraHook.hpp"
#include "../src/camera/UE3Scanner.hpp"
#include <array>
#include <cstring>
#include <functional>
#include <iostream>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
std::map<uintptr_t, std::vector<unsigned char>> memory;
std::function<void(uintptr_t, size_t)> afterRead;
uintptr_t nextAddress = 0x100000, objectTable = 0;
size_t tableReads = 0;
bl1gotyvr::camera::UE3Globals testGlobals;
bl1gotyvr::input::PlayerIdentitySnapshot testLocal;

void Require(bool ok, const char* message) { if (!ok) throw std::runtime_error(message); }
uintptr_t Allocate(size_t size) {
    const uintptr_t address = nextAddress;
    nextAddress += (size+0xfff) & ~uintptr_t(0xfff);
    memory.emplace(address, std::vector<unsigned char>(size));
    return address;
}
bool Copy(uintptr_t address, void* out, size_t size) {
    auto found = memory.upper_bound(address);
    if (found == memory.begin()) return false;
    --found;
    if (address-found->first > found->second.size() || size > found->second.size()-(address-found->first)) return false;
    std::memcpy(out, found->second.data()+(address-found->first), size);
    return true;
}
void PutBytes(uintptr_t address, const void* data, size_t size) {
    auto found = memory.upper_bound(address);
    Require(found != memory.begin(), "invalid fake write");
    --found;
    Require(address-found->first <= found->second.size() && size <= found->second.size()-(address-found->first), "fake write range");
    std::memcpy(found->second.data()+(address-found->first), data, size);
}
template<class T> void Put(uintptr_t address, const T& value) { PutBytes(address, &value, sizeof(value)); }
BOOL WINAPI FakeReadProcessMemory(HANDLE, LPCVOID address, LPVOID out, SIZE_T size, SIZE_T* got) {
    const uintptr_t at = reinterpret_cast<uintptr_t>(address);
    if (at == objectTable) ++tableReads;
    const bool ok = Copy(at, out, size);
    if (got) *got = ok ? size : 0;
    if (ok && afterRead) afterRead(at, size);
    return ok ? TRUE : FALSE;
}
}

#define ReadProcessMemory FakeReadProcessMemory
#include "../src/input/LauncherRuntimeReader.cpp"
#undef ReadProcessMemory

namespace bl1gotyvr::camera {
UE3Globals GetUE3GlobalsSnapshot() { return testGlobals; }
}
namespace bl1gotyvr::input {
WeaponAimSystem& WeaponAimSystem::Instance() { static WeaponAimSystem system; return system; }
PlayerIdentitySnapshot WeaponAimSystem::GetPlayerIdentity() { return testLocal; }
}

namespace {
using namespace bl1gotyvr::input;
struct FakeObject { uintptr_t address = 0; std::string kind; };

struct Fixture {
    std::map<std::string, FakeObject> objects;
    std::map<std::string, int32_t> names;
    uintptr_t namesHeader = 0, namesData = 0, objectsHeader = 0;
    uintptr_t weapon = 0, target = 0, reference = 0, mesh = 0, part = 0, tree = 0, control = 0;
    uintptr_t targetSpace = 0, targetLocal = 0, referenceSpace = 0, referenceLocal = 0;
    uintptr_t skeleton = 0, listData = 0;
    MagazinePoseKey tracked;

    Name Token(const std::string& text) {
        const auto existing = names.find(text);
        if (existing != names.end()) return {existing->second, 0};
        const int32_t index = int32_t(names.size());
        names.emplace(text, index);
        const uintptr_t entry = Allocate(256);
        PutBytes(entry+0x10, text.c_str(), text.size()+1);
        Put(namesData+uintptr_t(index)*8, entry);
        Put(namesHeader, Array{namesData, int32_t(names.size()), 2048});
        return {index, 0};
    }
    uintptr_t Object(const std::string& path, const std::string& kind = "Class") {
        const auto found = objects.find(path);
        if (found != objects.end()) return found->second.address;
        const auto dot = path.rfind('.');
        if (dot != std::string::npos) Object(path.substr(0, dot));
        const uintptr_t address = Allocate(0x3000);
        objects.emplace(path, FakeObject{address, dot == std::string::npos ? "Package" : kind});
        Token(dot == std::string::npos ? path : path.substr(dot+1));
        return address;
    }
    uintptr_t PropertyAddress(FieldId id) const { return objects.at(kSpecs[id].path).address; }
    int Offset(FieldId id) const {
        int value = -1;
        Require(Copy(PropertyAddress(id)+kOffset, &value, sizeof(value)), "property offset");
        return value;
    }
    void WriteNodes() {
        // Object() has completed the metadata graph before writing class pointers.
        for (const auto& [path, info] : objects) {
            const auto dot = path.rfind('.');
            const uintptr_t outer = dot == std::string::npos ? 0 : objects.at(path.substr(0, dot)).address;
            const uintptr_t cls = objects.at("Core."+info.kind).address;
            Put(info.address+0x40, outer);
            Put(info.address+0x48, Token(dot == std::string::npos ? path : path.substr(dot+1)));
            Put(info.address+0x50, cls);
            if (info.kind == "Class") Put(info.address+kSuper, objects.at("Core.Object").address);
        }
        Put(objects.at("Core.Object").address+kSuper, uintptr_t(0));
        Put(objects.at("WillowGame.WillowWeapon").address+kSuper, objects.at("Engine.Weapon").address);
        Put(objects.at("Engine.SkelControlSingleBone").address+kSuper, objects.at("Engine.SkelControlBase").address);
    }
    void LinkType(FieldId id, const std::string& path) {
        Put(PropertyAddress(id)+kTypeLink, objects.at(path).address);
    }
    Fixture() {
        memory.clear();
        afterRead = {};
        nextAddress = 0x100000;
        objectTable = 0;
        tableReads = 0;
        namesHeader = Allocate(16);
        namesData = Allocate(2048*8);
        objectsHeader = Allocate(16);
        testGlobals = {namesHeader, objectsHeader, 0, 0x10, 0x48, 0x50, true, true};
        for (const char* kind : {"Class", "Package", "Object", "ScriptStruct", "ComponentProperty",
             "ObjectProperty", "ArrayProperty", "StructProperty", "NameProperty", "FloatProperty"})
            Object(std::string("Core.")+kind);
        for (const char* cls : kClasses) Object(cls);
        for (const auto& spec : kSpecs) Object(spec.path, spec.kind);
        for (const char* path : {"Core.Object.Matrix", "Core.Object.Quat", "Core.Object.Vector", "Core.Object.Plane",
             "Engine.AnimNode.BoneAtom", "Engine.AnimTree.SkelControlListHead",
             "WillowGame.WillowWeaponTypes.WeaponDefinitionData"}) {
            Object(path, "ScriptStruct");
            objects.at(path).kind = "ScriptStruct"; // May have been created as a parent of a field.
        }
        // Runtime class names may live outside Core; override these pointers below.
        weapon = Object("Transient.LocalWeapon", "Object");
        target = Object("Transient.LocalWeapon.FirstComponent", "Object");
        reference = Object("Transient.LocalWeapon.ThirdComponent", "Object");
        tree = Object("Transient.LocalWeapon.FirstComponent.Tree", "Object");
        control = Object("Transient.LocalWeapon.FirstComponent.Tree.MagControl", "Object");
        mesh = Object("Transient.gestalt_weap_rocket_launcher_GestaltSkeletalMesh", "Object");
        part = Object("gd_weap_rocket_launcher.mag.mag1", "Object");
        Object("gd_weap_rocket_launcher.mag.mag2", "Object");
        const uintptr_t controller = Object("Transient.LocalController", "Object");
        const uintptr_t pawn = Object("Transient.LocalPawn", "Object");
        WriteNodes();
        Put(weapon+0x50, objects.at("WillowGame.WillowWeapon").address);
        Put(target+0x50, objects.at("Engine.SkeletalMeshComponent").address);
        Put(reference+0x50, objects.at("Engine.SkeletalMeshComponent").address);
        Put(mesh+0x50, objects.at("Engine.SkeletalMesh").address);
        Put(tree+0x50, objects.at("Engine.AnimTree").address);
        Put(control+0x50, objects.at("Engine.SkelControlSingleBone").address);
        Put(part+0x50, objects.at("WillowGame.WeaponPartDefinition").address);
        Put(objects.at("gd_weap_rocket_launcher.mag.mag2").address+0x50, objects.at("WillowGame.WeaponPartDefinition").address);
        constexpr int offsets[FieldCount] = {0x44c, 0x67c, 0x2b4, 0x330, 0x340, 0x2f4, 0x808, 0x2c, 0x180,
            0x164, 0, 0, 8, 0x98, 0xdc, 0xa0, 0, 0, 0, 16, 28, 0, 16, 32, 48};
        for (int i = 0; i < FieldCount; ++i) {
            const uintptr_t p = PropertyAddress(FieldId(i));
            Put(p+kDim, 1);
            Put(p+kSize, kSpecs[i].size);
            Put(p+kOffset, offsets[i]);
        }
        LinkType(Space, kSpecs[SpaceInner].path);
        LinkType(Local, kSpecs[LocalInner].path);
        LinkType(Lists, kSpecs[ListInner].path);
        LinkType(SpaceInner, "Core.Object.Matrix");
        LinkType(LocalInner, "Engine.AnimNode.BoneAtom");
        LinkType(ListInner, "Engine.AnimTree.SkelControlListHead");
        LinkType(Definition, "WillowGame.WillowWeaponTypes.WeaponDefinitionData");
        LinkType(Rotation, "Core.Object.Quat");
        LinkType(Translation, "Core.Object.Vector");
        for (FieldId id : {XPlane, YPlane, ZPlane, WPlane}) LinkType(id, "Core.Object.Plane");
        Put(weapon+Offset(First), target);
        Put(weapon+Offset(Third), reference);
        Put(weapon+Offset(Definition)+Offset(Magazine), part);
        Put(part+Offset(Fragment), Token("mag1"));
        Put(objects.at("gd_weap_rocket_launcher.mag.mag2").address+Offset(Fragment), Token("mag2"));
        Put(target+Offset(Mesh), mesh);
        Put(reference+Offset(Mesh), mesh);
        targetSpace = Allocate(6*64);
        targetLocal = Allocate(6*32);
        referenceSpace = Allocate(6*64);
        referenceLocal = Allocate(6*32);
        Put(target+Offset(Space), Array{targetSpace, 6, 6});
        Put(target+Offset(Local), Array{targetLocal, 6, 6});
        Put(reference+Offset(Space), Array{referenceSpace, 6, 6});
        Put(reference+Offset(Local), Array{referenceLocal, 6, 6});
        for (int i = 0; i < 6; ++i) {
            LauncherBoneAtom atom;
            atom.rotation[3] = atom.scale = 1;
            Put(referenceLocal+uintptr_t(i)*32, atom);
            if (i == 4) atom.scale = 0;
            Put(targetLocal+uintptr_t(i)*32, atom);
            float frame[16]{};
            frame[0] = frame[5] = frame[10] = frame[15] = 1;
            Put(referenceSpace+uintptr_t(i)*64, frame);
            if (i >= 4) frame[0] = frame[5] = frame[10] = 0;
            Put(targetSpace+uintptr_t(i)*64, frame);
        }
        skeleton = Allocate(6*0x50);
        auto& skeletonBytes = memory.at(skeleton);
        std::fill(skeletonBytes.begin(), skeletonBytes.end(), static_cast<unsigned char>(0xee));
        for (int i = 0; i < 6; ++i) {
            Put(skeleton+uintptr_t(i)*0x50, Token(kBoneNames[i]));
            Put(skeleton+uintptr_t(i)*0x50+0x40, kParents[i]);
        }
        Put(mesh+0x100, Array{skeleton, 6, 6});
        Put(target+Offset(Animations), tree);
        listData = Allocate(3*20);
        Put(tree+Offset(Lists), Array{listData, 3, 3});
        Put(listData, Token("Bip01"));
        Put(listData+20, Token("b_mag"));
        Put(listData+28, control);
        Put(listData+40, Token("b_barrel"));
        Put(control+Offset(ControlName), Token("mag_scale"));
        Put(control+Offset(BoneScale), 0.f);
        Put(control+Offset(Strength), 1.f);
        std::vector<uintptr_t> pointers;
        for (const auto& [path, info] : objects) { (void)path; pointers.push_back(info.address); }
        objectTable = Allocate(pointers.size()*8);
        PutBytes(objectTable, pointers.data(), pointers.size()*8);
        Put(objectsHeader, Array{objectTable, int32_t(pointers.size()), int32_t(pointers.size())});
        testLocal = {controller, pawn, weapon, 17, true, true};
        tracked = {weapon, target, mesh, targetSpace, 4, 6};
    }
};

void HappyPathAndWriterException() {
    Fixture f;
    LauncherRuntimeReader reader;
    LauncherRuntimeSnapshot first, second;
    Require(reader.Read(testLocal, f.tracked, 1000, first), "initial reflected read");
    Require(first.gate.Valid() && first.observedMs == 1000, "published gate");
    Require(first.target.componentFrames[4][0] == 0, "raw hidden target retained");
    Require(first.reference.componentFrames[4][0] == 1, "resident source retained");
    const size_t discoveryReads = tableReads;
    Require(discoveryReads > 0, "schema scanned object table");
    Require(reader.Read(testLocal, f.tracked, 1001, second), "cached read");
    Require(tableReads == discoveryReads, "no per-frame object table scan");
    Require(second.gate.poseEpoch > first.gate.poseEpoch &&
        second.gate.target.selectionGeneration == first.gate.target.selectionGeneration, "epoch vs selection generation");
    LauncherBranchWriteGate gate;
    Require(!reader.Revalidate(first, 1001, gate), "old epoch rejected");
    Require(reader.Revalidate(second, 1001, gate) && gate == second.gate, "unchanged revalidation");
    Put(f.targetSpace+4*64, 9.f);
    Put(f.targetSpace+5*64+12*4, 123.f);
    Require(reader.Revalidate(second, 1002, gate), "own target 4/5 not compared");
    LauncherRuntimeSnapshot substituted = second;
    substituted.target.componentFrames[4][0] = 42;
    substituted.target.componentFrames[5][0] = 42;
    Require(reader.Revalidate(substituted, 1002, gate), "planner-only target pair substitution allowed");
    Require(reader.Read(testLocal, f.tracked, 1003, first), "overridden target still readable");
    Require(first.target.componentFrames[4][0] == 9, "override returned raw, never synthesized");
    Require(!reader.Revalidate(first, 1002, gate), "future timestamp rejected");
    Require(!reader.Revalidate(first, 1504, gate), "expired snapshot rejected");
    Require(reader.Revalidate(first, 1503, gate), "500ms inclusive boundary");
    Put(f.targetSpace, 2.f);
    Require(!reader.Revalidate(first, 1004, gate) && !gate.Valid(), "target body changes reject");
    Require(!reader.Revalidate(first, 1004, gate), "failed live validation invalidates old snapshot");
}

void RejectionCases() {
    using Mutate = std::function<void(Fixture&)>;
    const std::vector<std::pair<const char*, Mutate>> cases = {
        {"aliased roles", [](Fixture& f) { Put(f.weapon+f.Offset(Third), f.target); }},
        {"foreign component owner", [](Fixture& f) { Put(f.reference+0x40, f.target); }},
        {"skeletal asset mismatch", [](Fixture& f) { Put(f.reference+f.Offset(Mesh), f.weapon); }},
        {"aliased pose arrays", [](Fixture& f) { Put(f.reference+f.Offset(Space), Array{f.targetSpace, 6, 6}); }},
        {"overlapping pose arrays", [](Fixture& f) { Put(f.reference+f.Offset(Space), Array{f.targetSpace+64, 6, 6}); }},
        {"wrong count", [](Fixture& f) { Put(f.target+f.Offset(Local), Array{f.targetLocal, 5, 6}); }},
        {"unbounded capacity", [](Fixture& f) { Put(f.target+f.Offset(Space), Array{f.targetSpace, 6, 257}); }},
        {"wrong bone hierarchy", [](Fixture& f) { Put(f.skeleton+5*0x50+0x40, 0); }},
        {"ambiguous skeleton", [](Fixture& f) { Put(f.mesh+0x110, Array{f.skeleton, 6, 6}); }},
        {"wrong part fragment", [](Fixture& f) { Put(f.part+f.Offset(Fragment), f.Token("mag2")); }},
        {"foreign tree owner", [](Fixture& f) { Put(f.tree+0x40, f.reference); }},
        {"foreign control owner", [](Fixture& f) { Put(f.control+0x40, f.reference); }},
        {"wrong control name", [](Fixture& f) { Put(f.control+f.Offset(ControlName), f.Token("barrel_reload")); }},
        {"wrong control scale", [](Fixture& f) { Put(f.control+f.Offset(BoneScale), 1.f); }},
        {"inactive control", [](Fixture& f) { Put(f.control+f.Offset(Strength), 0.f); }},
        {"duplicate b_mag control", [](Fixture& f) { Put(f.listData+40, f.Token("b_mag")); }},
        {"wrong property owner", [](Fixture& f) { Put(f.PropertyAddress(First)+0x40, f.objects.at("Core.Object").address); }},
        {"wrong array inner", [](Fixture& f) { Put(f.PropertyAddress(Local)+kTypeLink, f.PropertyAddress(SpaceInner)); }},
        {"wrong atom ABI", [](Fixture& f) { Put(f.PropertyAddress(Scale)+kOffset, 24); }},
        {"default weapon", [](Fixture& f) { Put(f.weapon+0x48, f.Token("Default__WillowWeapon")); }},
    };
    for (const auto& [name, mutate] : cases) {
        Fixture f;
        mutate(f);
        LauncherRuntimeReader reader;
        LauncherRuntimeSnapshot snapshot;
        Require(!reader.Read(testLocal, f.tracked, 1000, snapshot), name);
        Require(!snapshot.gate.Valid() && !snapshot.observedMs, "failure clears output");
    }
}

void MutationAndReset() {
    const std::vector<std::function<void(Fixture&)>> changes = {
        [](Fixture& f) { Put(f.targetLocal+4*32+16, 3.f); },
        [](Fixture& f) { Put(f.referenceLocal+5*32+28, 2.f); },
        [](Fixture& f) { Put(f.referenceSpace+4*64, 2.f); },
        [](Fixture& f) { Put(f.referenceSpace+5*64, 2.f); },
        [](Fixture& f) { Put(f.referenceSpace, 2.f); },
        [](Fixture& f) { Put(f.PropertyAddress(First)+kOffset, f.Offset(First)+8); },
        [](Fixture& f) { Put(f.target+f.Offset(Local), Array{f.targetLocal, 6, 7}); },
        [](Fixture& f) { Put(f.control+f.Offset(Strength), 0.f); },
        [](Fixture&) { ++testLocal.generation; },
    };
    for (const auto& change : changes) {
        Fixture f;
        LauncherRuntimeReader reader;
        LauncherRuntimeSnapshot snapshot;
        LauncherBranchWriteGate gate;
        Require(reader.Read(testLocal, f.tracked, 1000, snapshot), "mutation baseline");
        change(f);
        Require(!reader.Revalidate(snapshot, 1001, gate), "changed bytes/roles/schema rejected");
    }
    {
        Fixture f;
        const uintptr_t shortEntry = Allocate(0x10+6);
        PutBytes(shortEntry+0x10, "Scale", 6);
        Put(f.namesData+uintptr_t(f.names.at("Scale"))*8, shortEntry);
        LauncherRuntimeReader reader;
        LauncherRuntimeSnapshot snapshot;
        Require(reader.Read(testLocal, f.tracked, 1000, snapshot), "short readable FName entry does not require padding");
    }
    {
        Fixture f;
        LauncherRuntimeReader reader;
        LauncherRuntimeSnapshot first, second;
        LauncherBranchWriteGate gate;
        Require(reader.Read(testLocal, f.tracked, 1000, first), "selection baseline");
        const uintptr_t newPart = f.objects.at("gd_weap_rocket_launcher.mag.mag2").address;
        Put(f.weapon+f.Offset(Definition)+f.Offset(Magazine), newPart);
        Require(!reader.Revalidate(first, 1001, gate), "old selection gate rejected");
        Require(reader.Read(testLocal, f.tracked, 1002, second), "new selected part");
        Require(second.gate.target.magazinePart == newPart &&
            second.gate.target.selectionGeneration > first.gate.target.selectionGeneration, "selection generation advanced");
        reader.Reset();
        Require(!reader.Revalidate(second, 1002, gate), "reset invalidates gate");
        Require(reader.Read(testLocal, f.tracked, 1003, first), "read after reset");
        Require(first.gate.poseEpoch > second.gate.poseEpoch &&
            first.gate.target.selectionGeneration > second.gate.target.selectionGeneration, "reset never recycles identity");
    }
    {
        Fixture f;
        LauncherRuntimeReader reader;
        LauncherRuntimeSnapshot snapshot;
        bool changed = false;
        afterRead = [&](uintptr_t at, size_t) {
            if (at == f.targetLocal && !changed) { changed = true; Put(f.targetLocal+16, 7.f); }
        };
        Require(!reader.Read(testLocal, f.tracked, 1000, snapshot) && changed, "torn atoms rejected by double bracket");
        afterRead = {};
    }
    {
        Fixture f;
        Put(f.PropertyAddress(Scale)+kOffset, 24);
        LauncherRuntimeReader reader;
        LauncherRuntimeSnapshot snapshot;
        Require(!reader.Read(testLocal, f.tracked, 1000, snapshot), "bad schema fails");
        const size_t reads = tableReads;
        Require(!reader.Read(testLocal, f.tracked, 1001, snapshot) && tableReads == reads, "schema retry backoff");
        Require(!reader.Read(testLocal, f.tracked, 3000, snapshot), "second schema attempt");
        Require(!reader.Read(testLocal, f.tracked, 5000, snapshot), "third schema attempt");
        const size_t boundedReads = tableReads;
        Require(!reader.Read(testLocal, f.tracked, 7000, snapshot) && tableReads == boundedReads, "schema retries bounded");
        Put(f.PropertyAddress(Scale)+kOffset, 28);
        Require(reader.Read(testLocal,f.tracked,35000,snapshot),"schema eventually retries after exhausted burst cooldown");
    }
    {
        Fixture f;
        LauncherRuntimeReader reader;
        LauncherRuntimeSnapshot first,second;
        LauncherBranchWriteGate gate;
        Require(reader.Read(testLocal,f.tracked,1000,first),"retry identity baseline");
        Put(f.control+f.Offset(Strength),0.f);
        Require(!reader.Revalidate(first,1001,gate),"temporary unavailable proof revoked");
        Put(f.control+f.Offset(Strength),1.f);
        Require(reader.Read(testLocal,f.tracked,1002,second),"same native binding retries after transient failure");
        Require(second.target.identity==first.target.identity && second.gate.poseEpoch>first.gate.poseEpoch,
                "transient proof failure destroyed the same carried-mag identity");
    }
}
}

int main() {
    try {
        HappyPathAndWriterException();
        RejectionCases();
        MutationAndReset();
        std::cout << "LauncherRuntimeReader offline tests passed\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "LauncherRuntimeReader test failed: " << error.what() << '\n';
        return 1;
    }
}
