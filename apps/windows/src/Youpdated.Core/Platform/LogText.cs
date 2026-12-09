using System.Text.RegularExpressions;

namespace Youpdated.Core.Platform;

/// <summary>Edited messages kept in the diagnostic log</summary>
public static partial class LogText
{
    // An address: scheme, login, host and path, query, fragment
    [GeneratedRegex(@"(?<![A-Za-z0-9+.\-])([A-Za-z][A-Za-z0-9+.\-]{0,31}://)(?:[^\s/?#@""'<>]*@)?([^\s?#""'<>]*)(\?[^\s#""'<>]*)?(#[^\s""'<>]*)?")]
    private static partial Regex Address();

    /// <summary><paramref name="message"/> with addresses missing a login, query, or fragment, which can
    /// hold tokens, and <paramref name="home"/> written as <c>~</c></summary>
    public static string Redact(string message, string home)
    {
        var text = Address().Replace(message, match =>
            match.Groups[1].Value + match.Groups[2].Value
            + (match.Groups[3].Success ? "?…" : "")
            + (match.Groups[4].Success ? "#…" : ""));
        if (string.IsNullOrEmpty(home))
        {
            return text;
        }
        return Regex.Replace(
            text,
            Regex.Escape(home) + @"(?=$|[\\/\s""'<>),;:])",
            "~",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    }
}
