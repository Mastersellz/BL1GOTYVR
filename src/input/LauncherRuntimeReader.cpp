#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include "LauncherRuntimeReader.hpp"
#include "WeaponAimSystem.hpp"
#include "../camera/CameraHook.hpp"
#include "../camera/UE3Scanner.hpp"
#include <Windows.h>
#include <array>
#include <algorithm>
#include <limits>
#include <string>
#include <string_view>
#include <vector>

namespace bl1gotyvr::input {
namespace {

// Only the audited UObject/UProperty metadata ABI is fixed here. All instance
// property offsets come from class-owned reflection, never the capture's VAs.
constexpr size_t kMetadataSize = 0xc0;
constexpr uintptr_t kSuper = 0x78, kDim = 0x68, kSize = 0x6c;
constexpr uintptr_t kOffset = 0x8c, kTypeLink = 0xb8;
constexpr uint64_t kFreshMs = 500, kRetryMs = 2000;
constexpr unsigned kMaxSchemaAttempts = 3;
constexpr uint64_t kRetryCooldownMs = 30000;
constexpr uintptr_t kMaxUserAddress = 0x00007fffffffffff;

bool Pointer(uintptr_t value) { return value >= 0x10000 && value <= kMaxUserAddress; }

bool Bytes(uintptr_t address, void* out, size_t size) {
    SIZE_T got = 0;
    return Pointer(address) && size && size <= kMaxUserAddress-address &&
        ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<const void*>(address),
                          out, size, &got) && got == size;
}
template<class T> bool Load(uintptr_t address, T& out) {
    return Bytes(address, &out, sizeof(out));
}
template<class T> T At(const std::array<unsigned char, kMetadataSize>& bytes, size_t offset) {
    T value{};
    std::memcpy(&value, bytes.data() + offset, sizeof(value));
    return value;
}
struct Array {
    uintptr_t data = 0;
    int32_t count = 0, capacity = 0;
    bool operator==(const Array&) const = default;
    bool Valid(int maxCount, int maxCapacity) const {
        return Pointer(data) && data <= kMaxUserAddress-uintptr_t(maxCapacity)*128 && count > 0 && count <= maxCount &&
            capacity >= count && capacity <= maxCapacity;
    }
};
static_assert(sizeof(Array) == 16);
struct Name {
    int32_t index = -1, number = 0;
    bool operator==(const Name&) const = default;
};
struct Node {
    uintptr_t object = 0, outer = 0, cls = 0;
    Name name;
    bool operator==(const Node&) const = default;
};
struct NameSeal {
    int32_t index = -1;
    uintptr_t entry = 0;
    std::array<char, 160> text{};
    size_t size = 0;
};
// One current selection only. Collected while doing the full semantic binding;
// subsequent write guards compare raw identities, never rebuild object paths.
struct RuntimeSeals {
    std::vector<Node> nodes;
    std::vector<std::pair<uintptr_t, uintptr_t>> supers;
    std::vector<NameSeal> names;
    bool valid = true;

    bool NodeSeen(const Node& node) {
        for (const auto& prior : nodes) if (prior.object == node.object)
            return valid = valid && prior == node;
        if (nodes.size() >= 128) return valid = false;
        nodes.push_back(node);
        return valid;
    }
    bool SuperSeen(uintptr_t cls, uintptr_t super) {
        for (const auto& prior : supers) if (prior.first == cls)
            return valid = valid && prior.second == super;
        if (supers.size() >= 128) return valid = false;
        supers.emplace_back(cls, super);
        return valid;
    }
    bool NameSeen(int32_t index, uintptr_t entry, const char* text, size_t size) {
        for (const auto& prior : names) if (prior.index == index)
            return valid = valid && prior.entry == entry && prior.size == size &&
                std::memcmp(prior.text.data(), text, size) == 0;
        if (names.size() >= 128 || size > NameSeal{}.text.size()) return valid = false;
        NameSeal seal;
        seal.index = index;
        seal.entry = entry;
        seal.size = size;
        std::memcpy(seal.text.data(), text, size);
        names.push_back(seal);
        return valid;
    }
};
bool SameLocal(const PlayerIdentitySnapshot& a, const PlayerIdentitySnapshot& b) {
    return a.pawnValid && a.weaponValid && b.pawnValid && b.weaponValid &&
        a.controller >= 0x10000 && a.pawn >= 0x10000 && a.weapon >= 0x10000 &&
        a.controller == b.controller && a.pawn == b.pawn && a.weapon == b.weapon &&
        a.generation == b.generation;
}
bool SameGlobals(const camera::UE3Globals& a, const camera::UE3Globals& b) {
    return a.gNamesValid && a.gObjectsValid && b.gNamesValid && b.gObjectsValid &&
        a.gNamesAddress == b.gNamesAddress && a.gObjectsAddress == b.gObjectsAddress &&
        a.gNameStringOffset == b.gNameStringOffset &&
        a.gObjectNameOffset == b.gObjectNameOffset && a.gObjectClassOffset == b.gObjectClassOffset;
}

struct Reflection {
    camera::UE3Globals globals;
    Array names;
    std::vector<Node> seals;
    RuntimeSeals* recording = nullptr;
    bool sealing = false, overflow = false;

    bool Init(const camera::UE3Globals& g) {
        globals = g;
        return g.gNamesValid && g.gObjectsValid && g.gObjectNameOffset >= 8 &&
            g.gObjectNameOffset <= 0xa0 && g.gObjectClassOffset >= 0 &&
            g.gObjectClassOffset <= 0xa0 && g.gNameStringOffset >= 0 &&
            g.gNameStringOffset <= 0x100 && Load(g.gNamesAddress, names) &&
            names.Valid(2000000, 2000000);
    }
    bool GetNode(uintptr_t object, Node& out) const {
        std::array<unsigned char, kMetadataSize> raw{};
        if (!Bytes(object, raw.data(), size_t(std::max(globals.gObjectNameOffset,
                                                      globals.gObjectClassOffset)) + 8)) return false;
        out = {object, At<uintptr_t>(raw, globals.gObjectNameOffset - 8),
            At<uintptr_t>(raw, globals.gObjectClassOffset), At<Name>(raw, globals.gObjectNameOffset)};
        return Pointer(out.cls) && (!out.outer || Pointer(out.outer)) &&
            out.name.index >= 0 && out.name.index < names.count && out.name.number >= 0 &&
            (!recording || recording->NodeSeen(out));
    }
    bool Remember(const Node& node) {
        if (!sealing) return true;
        for (const auto& prior : seals) if (prior.object == node.object) return prior == node;
        if (seals.size() >= 256) { overflow = true; return false; }
        seals.push_back(node);
        return true;
    }
    bool Text(Name name, std::string& out) const {
        uintptr_t entry = 0;
        char text[160]{};
        if (name.index < 0 || name.index >= names.count || name.number < 0 || name.number > 1000000 ||
            !Load(names.data + uintptr_t(name.index)*8, entry) || !Pointer(entry)) return false;
        const uintptr_t address = entry + uintptr_t(globals.gNameStringOffset);
        if (!Bytes(address, text, sizeof(text))) {
            // A short valid FNameEntry may end at a readable region boundary.
            // Do not require unrelated trailing bytes to exist.
            for (size_t i = 0; i < sizeof(text); ++i) {
                if (!Load(address+i, text[i])) return false;
                if (!text[i]) break;
            }
        }
        const auto end = std::find(std::begin(text), std::end(text), '\0');
        if (end == std::end(text) || end == std::begin(text)) return false;
        for (auto p = std::begin(text); p != end; ++p) if (*p < 0x20 || *p > 0x7e) return false;
        if (recording && !recording->NameSeen(name.index, entry, text, size_t(end-text)+1)) return false;
        out.assign(text, end);
        if (name.number) out += "_" + std::to_string(name.number - 1);
        return true;
    }
    bool ObjectName(uintptr_t object, std::string& out) {
        Node node;
        return GetNode(object, node) && Remember(node) && Text(node.name, out);
    }
    bool Path(uintptr_t object, std::string& out) {
        out.clear();
        std::array<uintptr_t, 32> seen{};
        for (size_t depth = 0; object; ++depth) {
            if (depth == seen.size() || std::find(seen.begin(), seen.begin()+depth, object) != seen.begin()+depth)
                return false;
            seen[depth] = object;
            Node node;
            std::string name;
            if (!GetNode(object, node) || !Remember(node) || !Text(node.name, name)) return false;
            out = out.empty() ? name : name + "." + out;
            if (out.size() > 768) return false;
            object = node.outer;
        }
        return !out.empty();
    }
    bool Kind(uintptr_t object, std::string_view kind) {
        Node node;
        std::string path;
        return GetNode(object, node) && Remember(node) && Path(node.cls, path) && path == "Core." + std::string(kind);
    }
    bool IsA(uintptr_t object, uintptr_t wanted) const {
        Node node;
        if (!wanted || !GetNode(object, node)) return false;
        std::array<uintptr_t, 32> seen{};
        uintptr_t cls = node.cls;
        for (size_t depth = 0; cls && depth < seen.size(); ++depth) {
            if (std::find(seen.begin(), seen.begin()+depth, cls) != seen.begin()+depth) return false;
            seen[depth] = cls;
            if (recording) {
                Node classNode;
                uintptr_t super = 0;
                if (!GetNode(cls, classNode) || !Load(cls+kSuper, super) ||
                    !recording->SuperSeen(cls, super)) return false;
            }
            if (cls == wanted) return true;
            if (!Load(cls + kSuper, cls)) return false;
        }
        return false;
    }
    bool Instance(uintptr_t object, uintptr_t cls) {
        std::string name;
        return IsA(object, cls) && ObjectName(object, name) && !name.starts_with("Default__") &&
            !name.starts_with("REINST_");
    }
    bool OuterIs(uintptr_t object, uintptr_t outer) const {
        Node node;
        return GetNode(object, node) && node.outer == outer;
    }
    bool OwnedThrough(uintptr_t object, uintptr_t ancestor) const {
        std::array<uintptr_t, 16> seen{};
        for (size_t depth = 0; object && depth < seen.size(); ++depth) {
            if (object == ancestor) return depth != 0;
            if (std::find(seen.begin(), seen.begin()+depth, object) != seen.begin()+depth) return false;
            seen[depth] = object;
            Node node;
            if (!GetNode(object, node)) return false;
            object = node.outer;
        }
        return false;
    }
    bool CheckSeals() const {
        Array currentNames;
        if (overflow || !SameGlobals(globals, camera::GetUE3GlobalsSnapshot()) ||
            !Load(globals.gNamesAddress, currentNames) || currentNames.data != names.data ||
            !currentNames.Valid(2000000, 2000000) || currentNames.count < names.count) return false;
        for (const auto& expected : seals) {
            Node actual;
            if (!GetNode(expected.object, actual) || actual != expected) return false;
        }
        return true;
    }
    bool CheckRuntime(const RuntimeSeals& proof) const {
        if (!proof.valid || !SameGlobals(globals, camera::GetUE3GlobalsSnapshot())) return false;
        Array currentNames;
        if (!Load(globals.gNamesAddress, currentNames) || currentNames.data != names.data ||
            !currentNames.Valid(2000000, 2000000) || currentNames.count < names.count) return false;
        for (const auto& expected : proof.nodes) {
            Node actual;
            if (!GetNode(expected.object, actual) || actual != expected) return false;
        }
        for (const auto& [cls, expected] : proof.supers) {
            uintptr_t actual = 0;
            if (!Load(cls+kSuper, actual) || actual != expected) return false;
        }
        for (const auto& expected : proof.names) {
            uintptr_t entry = 0;
            std::array<char, 160> text{};
            if (!Load(names.data+uintptr_t(expected.index)*8, entry) || entry != expected.entry ||
                !Bytes(entry+uintptr_t(globals.gNameStringOffset), text.data(), expected.size) ||
                std::memcmp(text.data(), expected.text.data(), expected.size)) return false;
        }
        return true;
    }
};

enum FieldId {
    First, Third, Mesh, Space, Local, Animations, Definition, Magazine, Fragment,
    Lists, ListInner, BoneName, ControlHead, ControlName, BoneScale, Strength,
    SpaceInner, LocalInner, Rotation, Translation, Scale, XPlane, YPlane, ZPlane, WPlane,
    FieldCount
};
struct Spec {
    const char* path;
    const char* kind;
    int size;
    int exactOffset = -1; // Only struct ABI fields whose C++ representation is used.
};
constexpr Spec kSpecs[FieldCount] = {
    {"Engine.Weapon.FirstPersonMesh", "ComponentProperty", 8},
    {"WillowGame.WillowWeapon.ThirdPersonMesh", "ComponentProperty", 8},
    {"Engine.SkeletalMeshComponent.SkeletalMesh", "ObjectProperty", 8},
    {"Engine.SkeletalMeshComponent.SpaceBases", "ArrayProperty", 16},
    {"Engine.SkeletalMeshComponent.LocalAtoms", "ArrayProperty", 16},
    {"Engine.SkeletalMeshComponent.Animations", "ObjectProperty", 8},
    {"WillowGame.WillowWeapon.DefinitionData", "StructProperty", 116},
    {"WillowGame.WillowWeaponTypes.WeaponDefinitionData.MagazinePartDefinition", "ObjectProperty", 8},
    {"WillowGame.WeaponPartDefinition.GestaltModeSkeletalMeshName", "NameProperty", 8},
    {"Engine.AnimTree.SkelControlLists", "ArrayProperty", 16},
    {"Engine.AnimTree.SkelControlLists.SkelControlLists", "StructProperty", 20, 0},
    {"Engine.AnimTree.SkelControlListHead.BoneName", "NameProperty", 8},
    {"Engine.AnimTree.SkelControlListHead.ControlHead", "ObjectProperty", 8},
    {"Engine.SkelControlBase.ControlName", "NameProperty", 8},
    {"Engine.SkelControlBase.BoneScale", "FloatProperty", 4},
    {"Engine.SkelControlBase.ControlStrength", "FloatProperty", 4},
    {"Engine.SkeletalMeshComponent.SpaceBases.SpaceBases", "StructProperty", 64, 0},
    {"Engine.SkeletalMeshComponent.LocalAtoms.LocalAtoms", "StructProperty", 32, 0},
    {"Engine.AnimNode.BoneAtom.Rotation", "StructProperty", 16, 0},
    {"Engine.AnimNode.BoneAtom.Translation", "StructProperty", 12, 16},
    {"Engine.AnimNode.BoneAtom.Scale", "FloatProperty", 4, 28},
    {"Core.Object.Matrix.XPlane", "StructProperty", 16, 0},
    {"Core.Object.Matrix.YPlane", "StructProperty", 16, 16},
    {"Core.Object.Matrix.ZPlane", "StructProperty", 16, 32},
    {"Core.Object.Matrix.WPlane", "StructProperty", 16, 48}
};
enum ClassId { WeaponClass, WillowWeaponClass, ComponentClass, MeshClass, TreeClass,
               SingleBoneClass, PartClass, ClassCount };
constexpr const char* kClasses[ClassCount] = {"Engine.Weapon", "WillowGame.WillowWeapon",
    "Engine.SkeletalMeshComponent", "Engine.SkeletalMesh", "Engine.AnimTree",
    "Engine.SkelControlSingleBone", "WillowGame.WeaponPartDefinition"};
struct Property {
    uintptr_t object = 0, link = 0;
    int offset = -1;
};
struct Schema {
    Reflection r;
    std::array<Property, FieldCount> fields{};
    std::array<uintptr_t, ClassCount> classes{};
    uintptr_t controlBaseClass = 0;
    std::vector<std::pair<uintptr_t, uintptr_t>> supers;

    int Offset(FieldId id) const { return fields[id].offset; }
    bool Check() const {
        if (!r.CheckSeals()) return false;
        for (size_t i = 0; i < fields.size(); ++i) {
            std::array<unsigned char, kMetadataSize> raw{};
            if (!Bytes(fields[i].object, raw.data(), fields[i].link ? raw.size() : 0x90) ||
                At<int>(raw, kDim) != 1 || At<int>(raw, kSize) != kSpecs[i].size ||
                At<int>(raw, kOffset) != fields[i].offset) return false;
            if (fields[i].link && At<uintptr_t>(raw, kTypeLink) != fields[i].link) return false;
        }
        for (const auto& [cls, expected] : supers) {
            uintptr_t actual = 0;
            if (!Load(cls + kSuper, actual) || actual != expected) return false;
        }
        return true;
    }
    bool Link(FieldId from, uintptr_t to) {
        uintptr_t actual = 0;
        if (!to || !Load(fields[from].object + kTypeLink, actual) || actual != to) return false;
        fields[from].link = actual;
        return true;
    }
    bool StructLink(FieldId from, std::string_view path) {
        uintptr_t ptr = 0;
        std::string actual;
        if (!Load(fields[from].object + kTypeLink, ptr) || !r.Kind(ptr, "ScriptStruct") ||
            !r.Path(ptr, actual) || actual != path) return false;
        fields[from].link = ptr;
        return true;
    }
    bool Discover(const camera::UE3Globals& globals) {
        if (!r.Init(globals)) return false;
        Array objects;
        if (!Load(globals.gObjectsAddress, objects) || !objects.Valid(250000, 250000)) return false;
        std::vector<uintptr_t> pointers(size_t(objects.count));
        if (!Bytes(objects.data, pointers.data(), pointers.size()*sizeof(uintptr_t))) return false;
        r.sealing = true;
        for (uintptr_t ptr : pointers) {
            if (ptr < 0x10000) continue;
            // Name prefilter before building paths. Never retain table entries.
            r.sealing = false;
            std::string name;
            if (!r.ObjectName(ptr, name)) continue;
            bool relevant = false;
            for (const auto& spec : kSpecs) {
                const std::string_view path(spec.path);
                relevant = relevant || name == path.substr(path.rfind('.')+1);
            }
            for (const char* cls : kClasses) {
                const std::string_view path(cls);
                relevant = relevant || name == path.substr(path.rfind('.')+1);
            }
            if (!relevant) continue;
            std::string path;
            // Seal only exact metadata matches, not unrelated objects sharing names.
            if (!r.Path(ptr, path)) continue;
            for (size_t i = 0; i < fields.size(); ++i) {
                if (path != kSpecs[i].path) continue;
                if (fields[i].object) return false; // Duplicate class-owned metadata.
                r.sealing = true;
                if (!r.Path(ptr, path) || !r.Kind(ptr, kSpecs[i].kind)) return false;
                std::array<unsigned char, kMetadataSize> raw{};
                if (!Bytes(ptr, raw.data(), 0x90) || At<int>(raw, kDim) != 1 ||
                    At<int>(raw, kSize) != kSpecs[i].size) return false;
                const int offset = At<int>(raw, kOffset);
                if (offset < 0 || offset > 0x4000 ||
                    (kSpecs[i].exactOffset >= 0 && offset != kSpecs[i].exactOffset)) return false;
                fields[i] = {ptr, 0, offset};
                r.sealing = false;
            }
            for (size_t i = 0; i < classes.size(); ++i) {
                if (path != kClasses[i]) continue;
                if (classes[i]) return false;
                r.sealing = true;
                if (!r.Path(ptr, path) || !r.Kind(ptr, "Class")) return false;
                classes[i] = ptr;
                r.sealing = false;
            }
        }
        r.sealing = true;
        for (const auto& p : fields) if (!p.object) return false;
        for (uintptr_t cls : classes) {
            if (!cls) return false;
            std::array<uintptr_t, 32> seen{};
            for (size_t depth = 0; cls; ++depth) {
                if (depth == seen.size() || std::find(seen.begin(), seen.begin()+depth, cls) != seen.begin()+depth)
                    return false;
                seen[depth] = cls;
                uintptr_t super = 0;
                std::string path;
                if (!r.Kind(cls, "Class") || !r.Path(cls, path) || !Load(cls+kSuper, super)) return false;
                const auto found = std::find_if(supers.begin(), supers.end(),
                    [cls](const auto& item) { return item.first == cls; });
                if (found == supers.end()) supers.emplace_back(cls, super);
                else if (found->second != super) return false;
                cls = super;
            }
        }
        if (!Link(Space, fields[SpaceInner].object) || !Link(Local, fields[LocalInner].object) ||
            !Link(Lists, fields[ListInner].object) ||
            !StructLink(SpaceInner, "Core.Object.Matrix") ||
            !StructLink(LocalInner, "Engine.AnimNode.BoneAtom") ||
            !StructLink(ListInner, "Engine.AnimTree.SkelControlListHead") ||
            !StructLink(Definition, "WillowGame.WillowWeaponTypes.WeaponDefinitionData") ||
            !StructLink(Rotation, "Core.Object.Quat") || !StructLink(Translation, "Core.Object.Vector")) return false;
        for (FieldId id : {XPlane, YPlane, ZPlane, WPlane})
            if (!StructLink(id, "Core.Object.Plane")) return false;
        // The nested members must fit the proven enclosing struct strides.
        if (Offset(Magazine)+8 > kSpecs[Definition].size || Offset(BoneName)+8 > 20 ||
            Offset(ControlHead)+8 > 20 || Offset(BoneName) == Offset(ControlHead)) return false;
        // Owner paths were exact above; also prove the struct-pointer/owner links.
        if (!r.OuterIs(fields[Magazine].object, fields[Definition].link) ||
            !r.OuterIs(fields[BoneName].object, fields[ListInner].link) ||
            !r.OuterIs(fields[ControlHead].object, fields[ListInner].link)) return false;
        if (!r.OuterIs(fields[First].object, classes[WeaponClass])) return false;
        for (FieldId id : {Third, Definition})
            if (!r.OuterIs(fields[id].object, classes[WillowWeaponClass])) return false;
        for (FieldId id : {Mesh, Space, Local, Animations})
            if (!r.OuterIs(fields[id].object, classes[ComponentClass])) return false;
        if (!r.OuterIs(fields[Fragment].object, classes[PartClass]) ||
            !r.OuterIs(fields[Lists].object, classes[TreeClass]) ||
            !r.OuterIs(fields[SpaceInner].object, fields[Space].object) ||
            !r.OuterIs(fields[LocalInner].object, fields[Local].object) ||
            !r.OuterIs(fields[ListInner].object, fields[Lists].object)) return false;
        Node baseField;
        std::string basePath;
        if (!r.GetNode(fields[BoneScale].object, baseField) || !r.Kind(baseField.outer, "Class") ||
            !r.Path(baseField.outer, basePath) || basePath != "Engine.SkelControlBase" ||
            !r.OuterIs(fields[ControlName].object, baseField.outer) ||
            !r.OuterIs(fields[Strength].object, baseField.outer)) return false;
        controlBaseClass = baseField.outer;
        for (FieldId id : {Rotation, Translation, Scale})
            if (!r.OuterIs(fields[id].object, fields[LocalInner].link)) return false;
        for (FieldId id : {XPlane, YPlane, ZPlane, WPlane})
            if (!r.OuterIs(fields[id].object, fields[SpaceInner].link)) return false;
        r.sealing = false;
        Array after;
        return !r.overflow && Load(globals.gObjectsAddress, after) && after == objects && Check();
    }
};

struct RigLayout {
    uintptr_t mesh = 0;
    int arrayOffset = -1, stride = 0, parentOffset = 0;
};
struct RigProof {
    Array header;
    std::array<Name, 6> names{};
    std::array<int32_t, 6> parents{};
    bool operator==(const RigProof&) const = default;
};
constexpr const char* kBoneNames[] = {"b_body", "b_barrel", "b_door1", "b_door2", "b_mag", "b_handle"};
constexpr int kParents[] = {0, 0, 0, 0, 0, 4};
bool ReadRigRaw(const RigLayout& layout, RigProof& out) {
    if (!Load(layout.mesh + uintptr_t(layout.arrayOffset), out.header) ||
        !out.header.Valid(6, 256) || out.header.count != 6) return false;
    std::array<unsigned char, 6*0x60> raw{};
    if (!Bytes(out.header.data, raw.data(), size_t(6*layout.stride))) return false;
    for (int i = 0; i < 6; ++i) {
        std::memcpy(&out.names[i], raw.data()+i*layout.stride, sizeof(Name));
        std::memcpy(&out.parents[i], raw.data()+i*layout.stride+layout.parentOffset, sizeof(int32_t));
    }
    Array after;
    return Load(layout.mesh + uintptr_t(layout.arrayOffset), after) && after == out.header;
}
bool ReadRig(Reflection& r, const RigLayout& layout, RigProof& out) {
    if (!ReadRigRaw(layout, out)) return false;
    for (int i = 0; i < 6; ++i) {
        std::string name;
        if (!r.Text(out.names[i], name) || name != kBoneNames[i] || out.parents[i] != kParents[i]) return false;
    }
    return true;
}
bool DiscoverRig(Reflection& r, uintptr_t mesh, RigLayout& out) {
    RigLayout found;
    unsigned matches = 0;
    // Same bounded native FMeshBone discovery family as FindMagBoneIndex/ArmIK.
    for (int offset = 0x40; offset <= 0x800; offset += 4) {
        Array header;
        if (!Load(mesh + uintptr_t(offset), header) || !header.Valid(6, 256) || header.count != 6) continue;
        for (int stride : {0x40, 0x50, 0x58, 0x30, 0x28, 0x60}) {
            for (int parent : {8, 12, 0x28, 0x40, 0x44}) {
                if (parent+4 > stride) continue;
                RigLayout candidate{mesh, offset, stride, parent};
                RigProof proof;
                if (!ReadRig(r, candidate, proof)) continue;
                found = candidate;
                if (++matches > 1) return false;
            }
        }
    }
    if (matches != 1) return false;
    out = found;
    return true;
}

struct Binding {
    uintptr_t controller = 0, pawn = 0, weapon = 0;
    uint64_t localGeneration = 0;
    uintptr_t target = 0, reference = 0, mesh = 0, part = 0, tree = 0, control = 0;
    Name fragment, controlName;
    std::array<Array, 4> arrays{}; // target SpaceBases/LocalAtoms, reference likewise.
    Array lists;
    std::array<unsigned char, 64*20> listBytes{};
    RigProof rig;
    bool operator==(const Binding&) const = default;
};
struct Sample {
    Binding binding;
    LauncherBoneAtom targetAtoms[6]{}, referenceAtoms[6]{};
    float targetFrames[6][16]{}, referenceFrames[6][16]{};
};
bool PoseEqual(const Sample& a, const Sample& b, bool writing) {
    if (a.binding != b.binding || std::memcmp(a.targetAtoms, b.targetAtoms, sizeof(a.targetAtoms)) ||
        std::memcmp(a.referenceAtoms, b.referenceAtoms, sizeof(a.referenceAtoms))) return false;
    if (!writing) return !std::memcmp(a.targetFrames, b.targetFrames, sizeof(a.targetFrames)) &&
        !std::memcmp(a.referenceFrames, b.referenceFrames, sizeof(a.referenceFrames));
    if (std::memcmp(a.targetFrames[0], b.targetFrames[0], sizeof(a.targetFrames[0]))) return false;
    for (int i : {0, 4, 5})
        if (std::memcmp(a.referenceFrames[i], b.referenceFrames[i], sizeof(a.referenceFrames[i]))) return false;
    return true;
}

} // namespace

struct LauncherRuntimeReader::Impl {
    Schema schema;
    bool schemaReady = false, active = false;
    unsigned schemaAttempts = 0, rigAttempts = 0;
    uint64_t schemaRetryAt = 0, rigRetryAt = 0, selectionGeneration = 0, poseEpoch = 0;
    RigLayout rig;
    uintptr_t rigAttemptMesh = 0;
    PlayerIdentitySnapshot local;
    MagazinePoseKey tracked;
    Sample saved;
    RuntimeSeals runtimeSeals;
    LauncherRuntimeSnapshot snapshot;

    bool EnsureSchema(uint64_t now) {
        if (schemaReady) {
            if (schema.Check()) return true;
            schemaReady = false;
            schemaRetryAt = RetryAt(now, kRetryMs);
            return false;
        }
        if (now < schemaRetryAt) return false;
        if (schemaAttempts >= kMaxSchemaAttempts) schemaAttempts = 0;
        ++schemaAttempts;
        schemaRetryAt = RetryAt(now, schemaAttempts == kMaxSchemaAttempts ? kRetryCooldownMs : kRetryMs);
        Schema candidate;
        if (!candidate.Discover(camera::GetUE3GlobalsSnapshot())) return false;
        schema = std::move(candidate);
        schemaReady = true;
        return true;
    }
    bool EnsureRig(uintptr_t mesh, uint64_t now) {
        if (rig.mesh == mesh) return true;
        if (rigAttemptMesh != mesh) {
            rig = {};
            rigAttemptMesh = mesh;
            rigAttempts = 0;
        }
        if (now < rigRetryAt) return false;
        if (rigAttempts >= kMaxSchemaAttempts) rigAttempts = 0;
        ++rigAttempts;
        rigRetryAt = RetryAt(now, rigAttempts == kMaxSchemaAttempts ? kRetryCooldownMs : kRetryMs);
        return DiscoverRig(schema.r, mesh, rig);
    }
    static uint64_t RetryAt(uint64_t now, uint64_t delay) {
        return now > UINT64_MAX-delay ? UINT64_MAX : now+delay;
    }
    template<class T> bool Field(uintptr_t object, FieldId id, T& out) const {
        const uintptr_t offset = uintptr_t(schema.Offset(id));
        return Pointer(object) && object <= kMaxUserAddress-offset && Load(object+offset, out);
    }
    bool Bind(const PlayerIdentitySnapshot& expected, const MagazinePoseKey& key, Binding& b) {
        auto& r = schema.r;
        // GetPlayerIdentity itself re-reads controller.Pawn, pawn.Controller,
        // pawn.Weapon and weapon.Owner via its discovered reflected offsets.
        const auto current = WeaponAimSystem::Instance().GetPlayerIdentity();
        if (!SameLocal(expected, current) || !key.Valid() || key.weapon != current.weapon ||
            key.bone != 4 || key.count != 6) return false;
        b.controller = current.controller;
        b.pawn = current.pawn;
        b.weapon = current.weapon;
        b.localGeneration = current.generation;
        if (!r.Instance(b.weapon, schema.classes[WillowWeaponClass]) ||
            !r.IsA(b.weapon, schema.classes[WeaponClass]) ||
            !Field(b.weapon, First, b.target) || b.target != key.component ||
            !Field(b.weapon, Third, b.reference) || b.target == b.reference) return false;
        for (uintptr_t component : {b.target, b.reference})
            if (!r.Instance(component, schema.classes[ComponentClass]) || !r.OuterIs(component, b.weapon)) return false;
        uintptr_t referenceMesh = 0;
        std::string meshName;
        if (!Field(b.target, Mesh, b.mesh) || b.mesh != key.mesh ||
            !Field(b.reference, Mesh, referenceMesh) || referenceMesh != b.mesh ||
            !r.Instance(b.mesh, schema.classes[MeshClass]) || !r.ObjectName(b.mesh, meshName) ||
            meshName != "gestalt_weap_rocket_launcher_GestaltSkeletalMesh" ||
            rig.mesh != b.mesh || !ReadRig(r, rig, b.rig)) return false;
        const uintptr_t definitionOffset = uintptr_t(schema.Offset(Definition));
        if (b.weapon > UINTPTR_MAX-definitionOffset ||
            !Field(b.weapon+definitionOffset, Magazine, b.part) ||
            !r.Instance(b.part, schema.classes[PartClass]) || !Field(b.part, Fragment, b.fragment)) return false;
        std::string fragment, partPath;
        if (!r.Text(b.fragment, fragment) || fragment.size() != 4 || !fragment.starts_with("mag") ||
            fragment[3] < '1' || fragment[3] > '5' || !r.Path(b.part, partPath) ||
            partPath != "gd_weap_rocket_launcher.mag."+fragment) return false;
        if (!Field(b.target, Space, b.arrays[0]) || !Field(b.target, Local, b.arrays[1]) ||
            !Field(b.reference, Space, b.arrays[2]) || !Field(b.reference, Local, b.arrays[3]) ||
            b.arrays[0].data != key.poseData) return false;
        for (size_t i = 0; i < b.arrays.size(); ++i) {
            if (!b.arrays[i].Valid(6, 256) || b.arrays[i].count != 6) return false;
            const size_t size = (i%2 == 0) ? 6*64 : 6*32;
            if (b.arrays[i].data > UINTPTR_MAX-size) return false;
            for (size_t j = 0; j < i; ++j) {
                const size_t otherSize = (j%2 == 0) ? 6*64 : 6*32;
                if (b.arrays[i].data < b.arrays[j].data+otherSize &&
                    b.arrays[j].data < b.arrays[i].data+size) return false;
            }
        }
        if (!Field(b.target, Animations, b.tree) || !r.Instance(b.tree, schema.classes[TreeClass]) ||
            !r.OwnedThrough(b.tree, b.target) || !Field(b.tree, Lists, b.lists) ||
            !b.lists.Valid(64, 64) || !Bytes(b.lists.data, b.listBytes.data(), size_t(b.lists.count)*20)) return false;
        unsigned matches = 0;
        for (int i = 0; i < b.lists.count; ++i) {
            Name bone;
            std::memcpy(&bone, b.listBytes.data()+i*20+schema.Offset(BoneName), sizeof(bone));
            std::string name;
            if (!r.Text(bone, name)) return false;
            if (name != "b_mag") continue;
            if (++matches != 1) return false;
            std::memcpy(&b.control, b.listBytes.data()+i*20+schema.Offset(ControlHead), sizeof(b.control));
        }
        float scale = -1, strength = -1;
        std::string controlName;
        if (matches != 1 || !r.Instance(b.control, schema.classes[SingleBoneClass]) ||
            !r.IsA(b.control, schema.controlBaseClass) ||
            !r.OwnedThrough(b.control, b.tree) || !r.OwnedThrough(b.control, b.target) ||
            !Field(b.control, ControlName, b.controlName) || !r.Text(b.controlName, controlName) ||
            controlName != "mag_scale" || !Field(b.control, BoneScale, scale) || scale != 0.f ||
            !Field(b.control, Strength, strength) || strength != 1.f) return false;
        return SameLocal(expected, WeaponAimSystem::Instance().GetPlayerIdentity());
    }
    bool CaptureBinding(const PlayerIdentitySnapshot& expected, const MagazinePoseKey& key,
                        Binding& out, RuntimeSeals& proof) {
        struct RecordingScope {
            Reflection& r;
            ~RecordingScope() { r.recording = nullptr; }
        } scope{schema.r};
        schema.r.recording = &proof;
        return Bind(expected, key, out) && proof.valid;
    }
    bool DirectBinding(const PlayerIdentitySnapshot& expected, const Binding& b) const {
        if (!SameLocal(expected, WeaponAimSystem::Instance().GetPlayerIdentity())) return false;
        uintptr_t first = 0, third = 0, firstMesh = 0, thirdMesh = 0, part = 0, tree = 0;
        const uintptr_t definition = b.weapon+uintptr_t(schema.Offset(Definition));
        if (!Field(b.weapon, First, first) || first != b.target ||
            !Field(b.weapon, Third, third) || third != b.reference ||
            !Field(b.target, Mesh, firstMesh) || firstMesh != b.mesh ||
            !Field(b.reference, Mesh, thirdMesh) || thirdMesh != b.mesh ||
            !Field(definition, Magazine, part) || part != b.part ||
            !Field(b.target, Animations, tree) || tree != b.tree) return false;
        Name fragment, controlName;
        float scale = -1, strength = -1;
        if (!Field(b.part, Fragment, fragment) || fragment != b.fragment ||
            !Field(b.control, ControlName, controlName) || controlName != b.controlName ||
            !Field(b.control, BoneScale, scale) || scale != 0.f ||
            !Field(b.control, Strength, strength) || strength != 1.f) return false;
        std::array<Array, 4> arrays;
        Array lists;
        std::array<unsigned char, 64*20> listBytes{};
        RigProof currentRig;
        if (!Field(b.target, Space, arrays[0]) || !Field(b.target, Local, arrays[1]) ||
            !Field(b.reference, Space, arrays[2]) || !Field(b.reference, Local, arrays[3]) || arrays != b.arrays ||
            !Field(b.tree, Lists, lists) || lists != b.lists ||
            !Bytes(lists.data, listBytes.data(), size_t(lists.count)*20) || listBytes != b.listBytes ||
            !ReadRigRaw(rig, currentRig) || currentRig != b.rig) return false;
        return SameLocal(expected, WeaponAimSystem::Instance().GetPlayerIdentity());
    }
    bool ObserveDirect(const PlayerIdentitySnapshot& expected, const Binding& binding, Sample& out) const {
        if (!DirectBinding(expected, binding)) return false;
        out.binding = binding;
        const auto& arrays = out.binding.arrays;
        if (!Bytes(arrays[0].data, out.targetFrames, sizeof(out.targetFrames)) ||
            !Bytes(arrays[1].data, out.targetAtoms, sizeof(out.targetAtoms)) ||
            !Bytes(arrays[2].data, out.referenceFrames, sizeof(out.referenceFrames)) ||
            !Bytes(arrays[3].data, out.referenceAtoms, sizeof(out.referenceAtoms))) return false;
        return DirectBinding(expected, binding);
    }
    bool ObservePair(const PlayerIdentitySnapshot& expected, const Binding& binding,
                     const RuntimeSeals& proof, Sample& first, Sample& second, bool writing) const {
        return schema.r.CheckRuntime(proof) && ObserveDirect(expected, binding, first) &&
            ObserveDirect(expected, binding, second) && PoseEqual(first, second, writing) &&
            schema.r.CheckRuntime(proof);
    }
    bool MatchesSaved(const LauncherRuntimeSnapshot& expected) const {
        if (expected.gate != snapshot.gate || expected.observedMs != snapshot.observedMs ||
            expected.target.identity != snapshot.target.identity ||
            expected.reference.identity != snapshot.reference.identity ||
            expected.target.localData != snapshot.target.localData ||
            expected.reference.localData != snapshot.reference.localData ||
            std::memcmp(expected.target.atoms, snapshot.target.atoms, sizeof(expected.target.atoms)) ||
            std::memcmp(expected.reference.atoms, snapshot.reference.atoms, sizeof(expected.reference.atoms)) ||
            std::memcmp(expected.target.componentFrames[0], snapshot.target.componentFrames[0], 64)) return false;
        for (int i : {0, 4, 5})
            if (std::memcmp(expected.reference.componentFrames[i], snapshot.reference.componentFrames[i], 64)) return false;
        return true;
    }
};

LauncherRuntimeReader::LauncherRuntimeReader() : m_impl(std::make_unique<Impl>()) {}
LauncherRuntimeReader::~LauncherRuntimeReader() = default;

bool LauncherRuntimeReader::Read(const PlayerIdentitySnapshot& local, const MagazinePoseKey& tracked,
                                 uint64_t nowMs, LauncherRuntimeSnapshot& out) {
    out = {};
    auto& s = *m_impl;
    s.active = false; // A failed/new observation invalidates every prior write gate.
    if (!nowMs || !SameLocal(local, local) || !tracked.Valid() || tracked.bone != 4 || tracked.count != 6 ||
        tracked.weapon != local.weapon || !s.EnsureSchema(nowMs) || !s.EnsureRig(tracked.mesh, nowMs)) return false;
    Sample first, second;
    RuntimeSeals proof;
    const bool sameRequest=SameLocal(local,s.local) && tracked==s.tracked && !s.runtimeSeals.nodes.empty();
    bool captured=false;
    if (sameRequest) {
        proof=s.runtimeSeals;
        captured=s.ObservePair(local,s.saved.binding,proof,first,second,false);
    }
    if (!captured) {
        Binding binding;
        proof={};
        if (!s.CaptureBinding(local,tracked,binding,proof) ||
                !s.ObservePair(local,binding,proof,first,second,false)) return false;
    }
    // Transient read/pose failures revoke receipts, not magazine identity. A
    // manual retry keeps the same captured piece when all role seals/keys still
    // match. Reset or a genuine role/part/array change advances the generation.
    const bool oldRolesStillSame=s.selectionGeneration && first.binding==s.saved.binding &&
        !s.runtimeSeals.nodes.empty() && s.schema.r.CheckRuntime(s.runtimeSeals);
    if (!oldRolesStillSame) {
        if (s.selectionGeneration == UINT64_MAX) return false;
        ++s.selectionGeneration;
    }
    if (s.poseEpoch == UINT64_MAX) return false;
    ++s.poseEpoch;
    LauncherRuntimeSnapshot result;
    auto fill = [&](LauncherNativeBranchView& view, bool reference) {
        const auto& b = first.binding;
        const int index = reference ? 2 : 0;
        view.identity = {{b.weapon, reference ? b.reference : b.target, b.mesh, b.arrays[index].data, 4, 6},
            b.part, s.selectionGeneration};
        view.localData = b.arrays[index+1].data;
        std::memcpy(view.atoms, reference ? first.referenceAtoms : first.targetAtoms, sizeof(view.atoms));
        std::memcpy(view.componentFrames, reference ? first.referenceFrames : first.targetFrames, sizeof(view.componentFrames));
    };
    fill(result.target, false);
    fill(result.reference, true);
    result.gate = {result.target.identity, result.reference.identity, result.target.localData,
        result.reference.localData, first.binding.tree, first.binding.control, s.poseEpoch};
    result.observedMs = nowMs;
    if (!result.gate.Valid()) return false;
    // Deliberately no geometry rejection/synthesis: target 4/5 may be the
    // caller's exact owned override. The native-reference planner owns geometry.
    s.local = local;
    s.tracked = tracked;
    s.saved = first;
    s.runtimeSeals=std::move(proof);
    s.snapshot = result;
    s.active = true;
    out = result;
    return true;
}

bool LauncherRuntimeReader::Revalidate(const LauncherRuntimeSnapshot& expected, uint64_t nowMs,
                                       LauncherBranchWriteGate& out) {
    out = {};
    auto& s = *m_impl;
    if (!s.active || !expected.gate.Valid() || !expected.observedMs || nowMs < expected.observedMs ||
        nowMs-expected.observedMs > kFreshMs || !s.MatchesSaved(expected)) return false;
    Sample first, second;
    if (!s.schema.Check() ||
        !s.ObservePair(s.local,s.saved.binding,s.runtimeSeals,first,second,true) ||
        !PoseEqual(first, s.saved, true)) {
        s.active = false;
        return false;
    }
    out = s.snapshot.gate;
    return true;
}

void LauncherRuntimeReader::Reset() {
    auto& s = *m_impl;
    s.active = false;
    s.local = {};
    s.tracked = {};
    s.saved = {};
    s.snapshot = {};
    // Keep the bounded metadata and rig caches, and never recycle generation or
    // epoch values. Reset is frequently called when no launcher is selected.
}

} // namespace bl1gotyvr::input
