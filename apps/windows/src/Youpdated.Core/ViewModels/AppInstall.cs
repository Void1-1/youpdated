using System.Diagnostics;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using Youpdated.Core.Contract;

namespace Youpdated.Core.ViewModels;

/// <summary>Why the app can't replace itself</summary>
public enum InstallBlocker
{
    Development,

    /// <summary>Run from inside a .zip</summary>
    Temporary,

    /// <summary>This user can't write the folder the app's folder is in</summary>
    NotWritable,

    NoChecksum,
}

/// <summary>Replacing the app's folder with a downloaded update: checks, and the script to swaps once quit</summary>
public static class AppInstall
{
    public const string ExeName = "Youpdated.exe";
    public const string AssemblyFile = "Youpdated.dll";
    public const string StagedPrefix = ".Youpdated-update-";
    public const string PreviousName = ".Youpdated-previous";

    public static InstallBlocker? Blocker(string appFolder, bool development, string? temporary = null)
    {
        if (development)
        {
            return InstallBlocker.Development;
        }
        var folder = Path.TrimEndingDirectorySeparator(Path.GetFullPath(appFolder));
        var temp = Path.GetFullPath(temporary ?? Path.GetTempPath());
        if (folder.StartsWith(temp, StringComparison.OrdinalIgnoreCase))
        {
            return InstallBlocker.Temporary;
        }
        return CanWrite(Path.GetDirectoryName(folder)) && CanWrite(folder) ? null : InstallBlocker.NotWritable;
    }

    private static bool CanWrite(string? folder)
    {
        if (folder is null)
        {
            return false;
        }
        var probe = Path.Combine(folder, $".youpdated-write-{Guid.NewGuid():N}");
        try
        {
            File.WriteAllBytes(probe, []);
            File.Delete(probe);
            return true;
        }
        catch (Exception exc) when (exc is IOException or UnauthorizedAccessException)
        {
            return false;
        }
    }

    /// <summary>This platform's .zip in <paramref name="release"/></summary>
    public static AppReleaseAsset? Asset(AppRelease release, AppUpdate update) =>
        release.Assets.FirstOrDefault(asset => asset.Name == update.FileName && asset.Url.StartsWith("https://", StringComparison.Ordinal));

    /// <summary>Lowercase hex</summary>
    public static async Task<string> Sha256Async(string path, CancellationToken cancellationToken = default)
    {
        await using var stream = File.OpenRead(path);
        return Convert.ToHexStringLower(await SHA256.HashDataAsync(stream, cancellationToken).ConfigureAwait(false));
    }

    /// <summary>Unpacks <paramref name="zip"/> beside <paramref name="appFolder"/>, and checks the app in it</summary>
    public static StagedUpdate Stage(string zip, string appFolder, AppUpdate update)
    {
        var parent = Path.GetDirectoryName(Path.TrimEndingDirectorySeparator(Path.GetFullPath(appFolder)))
            ?? throw new IOException("The app's folder has no parent folder.");
        var staging = Path.Combine(parent, StagedPrefix + update.Version.ToString(3));
        if (Directory.Exists(staging))
        {
            Directory.Delete(staging, recursive: true);
        }
        ZipFile.ExtractToDirectory(zip, staging);
        var folders = Directory.GetDirectories(staging);
        var problem = folders.Length == 1 && Directory.GetFiles(staging).Length == 0
            ? Problem(folders[0], update.Version)
            : "The download has no Youpdated app in it.";
        if (problem is not null)
        {
            Directory.Delete(staging, recursive: true);
            throw new InvalidDataException(problem);
        }
        return new StagedUpdate(staging, folders[0]);
    }

    /// <summary>Why <paramref name="folder"/> isn't this app at <paramref name="version"/></summary>
    public static string? Problem(string folder, Version version)
    {
        var assembly = Path.Combine(folder, AssemblyFile);
        if (!File.Exists(Path.Combine(folder, ExeName)) || !File.Exists(assembly))
        {
            return "The download has no Youpdated app in it.";
        }
        AssemblyName name;
        try
        {
            name = AssemblyName.GetAssemblyName(assembly);
        }
        catch (Exception exc) when (exc is BadImageFormatException or IOException)
        {
            return "The app in the download can't be read.";
        }
        if (name.Name != "Youpdated")
        {
            return "The app in the download isn't Youpdated.";
        }
        if (name.Version is not { } found || new Version(found.Major, found.Minor, Math.Max(found.Build, 0)) != version)
        {
            return $"The download is Youpdated {name.Version?.ToString(3)}, not {version.ToString(3)}.";
        }
        return null;
    }

    /// <summary>Folders a failed or interrupted update left beside <paramref name="appFolder"/></summary>
    public static IReadOnlyList<string> Leftovers(string appFolder)
    {
        var parent = Path.GetDirectoryName(Path.TrimEndingDirectorySeparator(Path.GetFullPath(appFolder)));
        if (parent is null || !Directory.Exists(parent))
        {
            return [];
        }
        return Directory.GetDirectories(parent)
            .Where(path => Path.GetFileName(path) is { } name && (name.StartsWith(StagedPrefix, StringComparison.Ordinal) || name == PreviousName))
            .ToList();
    }

    public const string RelaunchScript = """
        param([int]$AppPid, [string]$App, [string]$Staged, [string]$Staging, [string]$Work)
        $ErrorActionPreference = 'Stop'
        Wait-Process -Id $AppPid -Timeout 60 -ErrorAction SilentlyContinue
        if (Get-Process -Id $AppPid -ErrorAction SilentlyContinue) { exit 1 }
        # Windows PowerShell's Split-Path can't take -LiteralPath with -Parent or -Leaf
        $parent = [System.IO.Path]::GetDirectoryName($App)
        $previous = Join-Path $parent '.Youpdated-previous'
        Remove-Item -LiteralPath $previous -Recurse -Force -ErrorAction SilentlyContinue
        $moved = $false
        for ($try = 0; $try -lt 50 -and -not $moved; $try++) {
            try { Rename-Item -LiteralPath $App -NewName '.Youpdated-previous'; $moved = $true } catch { Start-Sleep -Milliseconds 200 }
        }
        if ($moved) {
            try { Move-Item -LiteralPath $Staged -Destination $App }
            catch { Rename-Item -LiteralPath $previous -NewName ([System.IO.Path]::GetFileName($App)) }
        }
        $exe = Join-Path $App 'Youpdated.exe'
        # the old copy goes only once an app is back in place
        if (Test-Path -LiteralPath $exe) {
            Start-Process -FilePath $exe -WorkingDirectory $App
            Remove-Item -LiteralPath $previous -Recurse -Force -ErrorAction SilentlyContinue
        }
        Remove-Item -LiteralPath $Staging -Recurse -Force -ErrorAction SilentlyContinue
        # this started in $Work, and neither PowerShell nor Windows deletes the folder it's in
        Set-Location -LiteralPath ([System.IO.Path]::GetTempPath())
        [System.IO.Directory]::SetCurrentDirectory([System.IO.Path]::GetTempPath())
        Remove-Item -LiteralPath $Work -Recurse -Force -ErrorAction SilentlyContinue
        """;

    /// <summary>Runs <see cref="RelaunchScript"/> saved at <paramref name="script"/>, hidden, from <paramref name="work"/> so it holds no file in the app's folder</summary>
    public static ProcessStartInfo RelaunchCommand(string script, int pid, string appFolder, StagedUpdate staged, string work)
    {
        var start = new ProcessStartInfo
        {
            FileName = Path.Combine(Environment.SystemDirectory, "WindowsPowerShell", "v1.0", "powershell.exe"),
            WorkingDirectory = work,
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        foreach (var argument in new[]
        {
            "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", script,
            "-AppPid", pid.ToString(System.Globalization.CultureInfo.InvariantCulture),
            "-App", Path.TrimEndingDirectorySeparator(appFolder), "-Staged", staged.App, "-Staging", staged.Root, "-Work", work,
        })
        {
            start.ArgumentList.Add(argument);
        }
        return start;
    }

    /// <summary>A client through <c>settings.privacy.proxy</c>, with no cookies, or the plain one without a proxy.</summary>
    public static HttpClient Client(string? proxy, HttpClient plain)
    {
        if (string.IsNullOrWhiteSpace(proxy))
        {
            return plain;
        }
        if (!Uri.TryCreate(proxy.Trim(), UriKind.Absolute, out var uri) || uri.UserInfo.Length > 0
            || uri.Scheme.ToLowerInvariant() is not ("http" or "https" or "socks5" or "socks5h" or "socks4" or "socks4a"))
        {
            throw new ProxyUnusableException();
        }
        var address = uri.Scheme.Equals("socks5h", StringComparison.OrdinalIgnoreCase) ? new UriBuilder(uri) { Scheme = "socks5" }.Uri : uri;
        return new HttpClient(new SocketsHttpHandler { Proxy = new WebProxy(address), UseProxy = true, UseCookies = false });
    }
}

/// <param name="Root">The folder unpacked beside the app's, deleted after the swap</param>
/// <param name="App">The new app's folder in it</param>
public sealed record StagedUpdate(string Root, string App);

public sealed class ProxyUnusableException(string message = "Updates can't be downloaded through the proxy in Settings → Privacy.")
    : Exception(message);

/// <summary>What Install and Restart did</summary>
public enum UpdateInstall
{
    /// <summary>The swap is waiting for the app to quit</summary>
    Restarting,

    /// <summary>It couldn't replace itself</summary>
    Shown,
}

/// <summary>The version the app runs now and the one it ran before</summary>
public static class LaunchHistory
{
    public abstract record Outcome
    {
        private Outcome() { }

        public sealed record Nothing : Outcome;

        public sealed record Updated(string? From) : Outcome;

        public sealed record UpdateFailed(string Version) : Outcome;
    }

    /// <param name="pending">The version an in-place update was installing</param>
    public static Outcome Of(InstalledVersion current, string? last, bool launchedBefore, string? pending)
    {
        if (pending is not null && Version.TryParse(pending, out var installing) && current.IsOlderThan(installing))
        {
            return new Outcome.UpdateFailed(pending);
        }
        if (last is null)
        {
            return launchedBefore ? new Outcome.Updated(null) : new Outcome.Nothing();
        }
        var before = InstalledVersion.FromAssembly(last, new Version(0, 0, 0));
        return before != current && before.IsOlderThan(current.Number) ? new Outcome.Updated(last) : new Outcome.Nothing();
    }
}

/// <summary>The people who made Youpdated. apps/shared/contributors.json for the list</summary>
public static class Contributors
{
    public sealed record Person(string Name, string Github, string Role)
    {
        public string Profile => "https://github.com/" + Github;
    }

    public static IReadOnlyList<Person> All { get; } =
    [
        new("Void", "Void1-1", "Creator and maintainer"),
    ];
}

/// <summary>Links the welcome and About give</summary>
public static class Links
{
    public const string Repository = "https://github.com/" + AppUpdate.Repository;
    public const string Docs = "https://void1-1.github.io/youpdated/";
    public const string WindowsApp = "https://void1-1.github.io/youpdated/windows-app/";
    public const string Configuration = "https://void1-1.github.io/youpdated/configuration/";
    public const string Privacy = "https://void1-1.github.io/youpdated/privacy/";
}
