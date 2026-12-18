using System.IO.Compression;
using System.Text.Json;
using System.Text.Json.Nodes;
using Youpdated.Core.Contract;
using Youpdated.Core.ViewModels;

namespace Youpdated.Core.Tests;

public sealed class AppInstallTests : IDisposable
{
    private readonly string _folder = Path.Combine(Path.GetTempPath(), "youpdated-install-" + Guid.NewGuid().ToString("N"));

    private static readonly AppUpdate Update = new(new Version(0, 12, 0), "i_update", "https://github.com/Void1-1/youpdated/releases/tag/app-windows-v0.12.0");

    public AppInstallTests() => Directory.CreateDirectory(_folder);

    public void Dispose()
    {
        for (var attempt = 0; Directory.Exists(_folder); attempt++)
        {
            try
            {
                Directory.Delete(_folder, recursive: true);
            }
            catch (Exception exc) when (exc is IOException or UnauthorizedAccessException && attempt < 50)
            {
                Thread.Sleep(100);
            }
        }
    }

    private static AppRelease Release(params AppReleaseAsset[] assets) =>
        new("app-windows-v0.12.0", "Youpdated for Windows 0.12.0", "Notes", null, null, false, assets);

    [Fact]
    public void TheFixtureDecodesWithChecksums()
    {
        var reply = Fixtures.Get("app.release/found").Reply.ToElement().Deserialize(ContractJson.Default.AppReleaseReply)!;
        var asset = Assert.Single(reply.Release.Assets);
        Assert.Equal(64, asset.Sha256!.Length);
        Assert.NotNull(reply.Release.Published);
        Assert.Contains("### New", reply.Release.Notes);
    }

    [Fact]
    public void PicksThisPlatformsZipOverHttps()
    {
        var zip = new AppReleaseAsset(Update.FileName, "https://github.com/x/" + Update.FileName, 10, new string('a', 64));
        var dmg = new AppReleaseAsset("Youpdated-0.12.0-macOS.dmg", "https://github.com/x/y.dmg", 10, null);
        Assert.Equal(zip, AppInstall.Asset(Release(dmg, zip), Update));
        Assert.Null(AppInstall.Asset(Release(zip with { Url = "http://github.com/x" }), Update));
        Assert.Null(AppInstall.Asset(Release(dmg), Update));
    }

    [Fact]
    public void TheChecksumLineIsLeftOutOfTheNotes()
    {
        var blocks = Notes.ReleaseNotes("### New\n\n- A thing.\n\n**SHA-256** of `Youpdated-0.12.0-Windows-x64.zip`: `" + new string('a', 64) + "`");
        Assert.Equal(2, blocks.Count);
        Assert.Equal(NoteBlockKind.Heading, blocks[0].Kind);
    }

    [Fact]
    public async Task HashesAFile()
    {
        var file = Path.Combine(_folder, "abc");
        await File.WriteAllTextAsync(file, "abc", TestContext.Current.CancellationToken);
        Assert.Equal("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", await AppInstall.Sha256Async(file, TestContext.Current.CancellationToken));
    }

    /// <summary>A release zip: one Youpdated folder with the exe and the app assembly</summary>
    private string MakeZip(bool withApp = true)
    {
        var source = Path.Combine(_folder, "source", "Youpdated");
        Directory.CreateDirectory(source);
        if (withApp)
        {
            File.WriteAllBytes(Path.Combine(source, AppInstall.ExeName), [0x4D, 0x5A]);
        }
        var zip = Path.Combine(_folder, Update.FileName);
        ZipFile.CreateFromDirectory(Path.GetDirectoryName(source)!, zip);
        return zip;
    }

    [Fact]
    public void StagingRefusesADownloadWithoutTheApp()
    {
        var app = Path.Combine(_folder, "Youpdated");
        Directory.CreateDirectory(app);
        var zip = MakeZip(withApp: false);
        var problem = Assert.Throws<InvalidDataException>(() => AppInstall.Stage(zip, app, Update));
        Assert.Contains("no Youpdated app", problem.Message);
        Assert.Empty(AppInstall.Leftovers(app));
    }

    [Fact]
    public void AnAssemblyThatIsntYoupdatedIsRefused()
    {
        var folder = Path.Combine(_folder, "other");
        Directory.CreateDirectory(folder);
        File.WriteAllBytes(Path.Combine(folder, AppInstall.ExeName), [0x4D, 0x5A]);
        File.Copy(typeof(AppInstallTests).Assembly.Location, Path.Combine(folder, AppInstall.AssemblyFile));
        Assert.Contains("isn't Youpdated", AppInstall.Problem(folder, Update.Version));
    }

    [Fact]
    public void FindsLeftoversBesideTheApp()
    {
        var app = Path.Combine(_folder, "Youpdated");
        foreach (var name in new[] { "Youpdated", ".Youpdated-update-0.12.0", ".Youpdated-previous", "Other" })
        {
            Directory.CreateDirectory(Path.Combine(_folder, name));
        }
        Assert.Equal(
            [".Youpdated-previous", ".Youpdated-update-0.12.0"],
            AppInstall.Leftovers(app).Select(Path.GetFileName).Order());
    }

    [Fact]
    public void ReplacesOnlyWhereItCan()
    {
        var app = Path.Combine(_folder, "Youpdated");
        Directory.CreateDirectory(app);
        Assert.Null(AppInstall.Blocker(app, development: false, temporary: Path.Combine(_folder, "temp")));
        Assert.Equal(InstallBlocker.Development, AppInstall.Blocker(app, development: true));
        Assert.Equal(InstallBlocker.Temporary, AppInstall.Blocker(app, development: false, temporary: _folder));
    }

    [Fact]
    public void TheScriptGetsItsArguments()
    {
        var app = Path.Combine(_folder, "Youpdated");
        var work = Path.Combine(_folder, "work");
        var staged = new StagedUpdate(app + ".new", Path.Combine(app + ".new", "Youpdated"));
        var start = AppInstall.RelaunchCommand(Path.Combine(work, "update.ps1"), 42, app + Path.DirectorySeparatorChar, staged, work);
        Assert.Equal(work, start.WorkingDirectory);
        Assert.True(start.CreateNoWindow);
        var arguments = start.ArgumentList.ToList();
        Assert.Equal("42", arguments[arguments.IndexOf("-AppPid") + 1]);
        Assert.Equal(app, arguments[arguments.IndexOf("-App") + 1]);
        Assert.Equal(staged.Root, arguments[arguments.IndexOf("-Staging") + 1]);
        Assert.Contains("param([int]$AppPid, [string]$App, [string]$Staged, [string]$Staging, [string]$Work)", AppInstall.RelaunchScript);
    }

    [Fact]
    public async Task TheScriptSwapsTheFolders()
    {
        Assert.SkipUnless(OperatingSystem.IsWindows(), "PowerShell runs the swap on Windows");
        var app = Path.Combine(_folder, "Youpdated");
        var staged = new StagedUpdate(Path.Combine(_folder, AppInstall.StagedPrefix + "0.12.0"), "");
        staged = staged with { App = Path.Combine(staged.Root, "Youpdated") };
        var work = Path.Combine(_folder, "work");
        var standIn = Path.Combine(Environment.SystemDirectory, "whoami.exe");
        foreach (var (folder, marker) in new[] { (app, "old"), (staged.App, "new") })
        {
            Directory.CreateDirectory(folder);
            File.Copy(standIn, Path.Combine(folder, AppInstall.ExeName));
            File.WriteAllText(Path.Combine(folder, "marker"), marker);
        }
        Directory.CreateDirectory(work);
        var script = Path.Combine(work, "update.ps1");
        await File.WriteAllTextAsync(script, AppInstall.RelaunchScript, TestContext.Current.CancellationToken);

        using var gone = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(standIn) { UseShellExecute = false, RedirectStandardOutput = true })!;
        await gone.WaitForExitAsync(TestContext.Current.CancellationToken);
        var start = AppInstall.RelaunchCommand(script, gone.Id, app, staged, work);
        start.RedirectStandardError = true;
        using var swap = System.Diagnostics.Process.Start(start)!;
        var errors = await swap.StandardError.ReadToEndAsync(TestContext.Current.CancellationToken);
        await swap.WaitForExitAsync(TestContext.Current.CancellationToken);

        Assert.True(swap.ExitCode == 0, $"The script exited with {swap.ExitCode}: {errors}");
        Assert.Equal("new", File.ReadAllText(Path.Combine(app, "marker")));
        Assert.False(Directory.Exists(staged.Root));
        Assert.False(Directory.Exists(work));
        Assert.Empty(AppInstall.Leftovers(app));
    }

    [Fact]
    public void ProxiesForTheDownload()
    {
        using var plain = new HttpClient();
        Assert.Same(plain, AppInstall.Client(null, plain));
        Assert.Same(plain, AppInstall.Client(" ", plain));
        using var socks = AppInstall.Client("socks5h://127.0.0.1:9050", plain);
        Assert.NotSame(plain, socks);
        Assert.Throws<ProxyUnusableException>(() => AppInstall.Client("socks5://me:secret@host:1080", plain));
        Assert.Throws<ProxyUnusableException>(() => AppInstall.Client("ftp://host", plain));
    }

    [Theory]
    [InlineData("0.12.0", null, false, null, "Nothing")]
    [InlineData("0.12.0", null, true, null, "Updated")]
    [InlineData("0.12.0", "0.11.0", true, null, "Updated")]
    [InlineData("0.12.0", "0.12.0", true, null, "Nothing")]
    [InlineData("0.12.0", "0.11.0", true, "0.12.0", "Updated")]
    [InlineData("0.11.0", "0.11.0", true, "0.12.0", "UpdateFailed")]
    public void LaunchOutcomes(string current, string? last, bool launchedBefore, string? pending, string outcome) =>
        Assert.Equal(outcome, LaunchHistory.Of(Version.Parse(current), last, launchedBefore, pending).GetType().Name);

    [Fact]
    public void ContributorsMatchTheSharedList()
    {
        var shared = JsonNode.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "shared", "contributors.json")))!["contributors"]!.AsArray();
        Assert.Equal(
            shared.Select(person => (person!["name"]!.GetValue<string>(), person["github"]!.GetValue<string>(), person["role"]!.GetValue<string>())),
            Contributors.All.Select(person => (person.Name, person.Github, person.Role)));
    }

    [Fact]
    public void TheRunningVersionsItem()
    {
        var items = Fixtures.Get("inbox.list/ok").Reply.ToElement().Deserialize(ContractJson.Default.InboxListReply)!.Items;
        var self = items.Single(item => item.Starred);
        Assert.Equal(self, AppUpdate.ItemFor(new Version(1, 1, 0), items));
        Assert.Null(AppUpdate.ItemFor(new Version(1, 0, 0), items));
        Assert.Equal(self.Body, AppUpdate.From(self, new Version(1, 0, 0))!.Notes);
    }
}
