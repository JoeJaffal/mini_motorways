using System;
using System.Collections.Generic;
using System.Reflection;
using System.Runtime.CompilerServices;
using MotorwaysSim;

// A process-local copy of the managed, keyed OriginalReference world. Preserve aliases
// (including dictionary storage/order) without serializing private fields to disk.
internal static class WorldCheckpoint
{
    static readonly MethodInfo ShallowCopy = typeof(object).GetMethod("MemberwiseClone",
        BindingFlags.NonPublic | BindingFlags.Instance);
    static readonly Dictionary<Type, FieldInfo[]> Fields = new Dictionary<Type, FieldInfo[]>();
    static readonly Dictionary<Type, bool> ContainsReferences = new Dictionary<Type, bool>();

    static bool NeedsCopy(Type t)
    {
        if (t == typeof(string)) return false;
        if (!t.IsValueType) return true;
        if (!ContainsReferences.TryGetValue(t, out bool result))
        {
            result = (bool)typeof(RuntimeHelpers).GetMethod(nameof(RuntimeHelpers.IsReferenceOrContainsReferences))
                .MakeGenericMethod(t).Invoke(null, null);
            ContainsReferences.Add(t, result);
        }
        return result;
    }

    static FieldInfo[] ReferenceFields(Type t)
    {
        if (Fields.TryGetValue(t, out var result)) return result;
        var fields = new List<FieldInfo>();
        for (var level = t; level != null; level = level.BaseType)
            foreach (var f in level.GetFields(BindingFlags.Instance | BindingFlags.Public |
                                               BindingFlags.NonPublic | BindingFlags.DeclaredOnly))
                if (NeedsCopy(f.FieldType)) fields.Add(f);
        return Fields[t] = fields.ToArray();
    }

    static object Copy(object source, Dictionary<object, object> copies)
    {
        if (source == null || !NeedsCopy(source.GetType())) return source;
        if (copies.TryGetValue(source, out var existing)) return existing;
        if (source is Array array)
        {
            var clone = (Array)array.Clone();
            copies[source] = clone;
            if (NeedsCopy(array.GetType().GetElementType()))
            {
                if (array.Rank != 1) throw new NotSupportedException("Unsupported reference array in world");
                for (int i = 0; i < array.Length; ++i)
                    clone.SetValue(Copy(array.GetValue(i), copies), i);
            }
            return clone;
        }
        var t = source.GetType();
        if (t.Assembly != typeof(TrafficWorld).Assembly && t.Namespace != "System.Collections.Generic"
            && !(t.IsValueType && t.Namespace == "System"))
            throw new NotSupportedException($"Unsupported checkpoint type {t}");
        var copy = ShallowCopy.Invoke(source, null);
        copies[source] = copy;
        foreach (var field in ReferenceFields(t))
            field.SetValue(copy, Copy(field.GetValue(source), copies));
        return copy;
    }

    public static TrafficWorld Capture(TrafficWorld world)
    {
        if (!world.Rules.KeyedRandom || world.Rules.Version != GameVersion.OriginalReference)
            throw new InvalidOperationException("World checkpoints require keyed OriginalReference");
        return (TrafficWorld)Copy(world, new Dictionary<object, object>(ReferenceEqualityComparer.Instance));
    }
}
