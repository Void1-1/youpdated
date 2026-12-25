using System.Text.Json;
using System.Text.Json.Serialization;

namespace Youpdated.Core.ViewModels;

[JsonConverter(typeof(ConfigNameConverter))]
public sealed record ConfigName : IComparable<ConfigName>
{
    public const int MaxLength = 32;

    public static ConfigName Default { get; } = new("default");

    private ConfigName(string value) => Value = value;

    public string Value { get; }

    public string Display => char.ToUpperInvariant(Value[0]) + Value[1..];

    public static ConfigName? Parse(string? typed)
    {
        var name = typed?.Trim().ToLowerInvariant() ?? "";
        return name.Length is > 0 and <= MaxLength && char.IsAsciiLetterOrDigit(name[0])
            && name.All(c => char.IsAsciiLetterOrDigit(c) || c is '-' or '_')
            ? new ConfigName(name)
            : null;
    }

    public static ConfigName? FromPath(string path) =>
        Path.GetExtension(path) == ".yaml" && Path.GetFileName(Path.GetDirectoryName(path)) == "configs"
            ? Parse(Path.GetFileNameWithoutExtension(path))
            : null;

    public int CompareTo(ConfigName? other) =>
        other is null ? 1
        : Equals(other) ? 0
        : this == Default ? -1
        : other == Default ? 1
        : string.CompareOrdinal(Value, other.Value);

    public override string ToString() => Value;
}

internal sealed class ConfigNameConverter : JsonConverter<ConfigName>
{
    public override ConfigName Read(ref Utf8JsonReader reader, Type type, JsonSerializerOptions options) =>
        ConfigName.Parse(reader.GetString()) ?? throw new JsonException("not a config name");

    public override void Write(Utf8JsonWriter writer, ConfigName value, JsonSerializerOptions options) =>
        writer.WriteStringValue(value.Value);
}
