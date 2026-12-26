using Microsoft.UI.Xaml;
using Youpdated.Core.Contract;

namespace Youpdated.App.Views;

/// <summary>Shared small conversions for views and x:Bind expressions</summary>
public static class Bind
{
    public static Visibility Show(bool visible) => visible ? Visibility.Visible : Visibility.Collapsed;

    public static Visibility ShowIf(object? value) => value is null ? Visibility.Collapsed : Visibility.Visible;

    public static Visibility ShowText(string? value) => string.IsNullOrEmpty(value) ? Visibility.Collapsed : Visibility.Visible;

    public static Visibility Hide(bool hidden) => hidden ? Visibility.Collapsed : Visibility.Visible;

    public static bool NotNull(object? value) => value is not null;

    public static Visibility HideIf(object? value) => value is null ? Visibility.Visible : Visibility.Collapsed;

    public static bool Not(bool value) => !value;

    /// <summary>Segoe Fluent Icons glyph for a source, for the icon's badge</summary>
    public static string SourceGlyph(string source) => source switch
    {
        "git" => "\uE943", // Code
        "npm" or "pypi" or "homebrew" or "crates" or "go" or "rubygems" or "packagist" or "nuget" or "maven" => "\uE7B8", // Package
        "sparkle" or "appstore" or "flathub" or "fdroid" or "winget" => "\uE719", // Shop
        "steam" or "itch" or "gog" or "modrinth" => "\uE7FC", // Game
        "youtube" => "\uE714", // Video
        "browser" => "\uE774", // Globe
        "feed" => "\uE8A1", // PreviewLink
        "webpage" => "\uE7C3", // Page
        "json" => "\uE8A5", // Document
        _ => "\uE789", // Updates
    };

    public static string ProblemGlyph(string kind) => kind switch
    {
        Problem.NotifyKind => "\uEA8F", // Ringer
        Problem.ConfigKind => "\uE713", // Setting
        Problem.EngineKind or Problem.ProxyKind => "\uE7BA", // Warning
        _ => "\uE783", // Error
    };

    /// <summary>The target and label</summary>
    public static string ProblemTitle(Problem problem) => problem switch
    {
        { Kind: Problem.EngineKind } => "Youpdated",
        { Kind: Problem.ProxyKind } => Text.Get("ProblemCheckUnfinished"),
        { Kind: Problem.NotifyKind } => problem.Target,
        { Target: "-" or "" } => Text.Label(problem.Source, problem.Key),
        _ => $"{problem.Target}  ·  {Text.Label(problem.Source, problem.Key)}",
    };

    /// <summary>The progress line fills from the engine's progress events</summary>
    public static double Progress(int done, int of) => of == 0 ? 0 : 100.0 * done / of;
}
