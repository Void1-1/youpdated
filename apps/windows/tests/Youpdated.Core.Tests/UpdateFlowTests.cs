using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Reflection.Emit;
using Youpdated.Core.Contract;
using Youpdated.Core.Platform;
using Youpdated.Core.ViewModels;

namespace Youpdated.Core.Tests;

/// <summary>Install and Restart, the Downloads fallback</summary>
public sealed class UpdateFlowTests : IDisposable
{
    private static CancellationToken Token => TestContext.Current.CancellationToken;

    private readonly string _folder = Path.Combine(Path.GetTempPath(), "youpdated-flow-" + Guid.NewGuid().ToString("N"));

    public UpdateFlowTests() => Directory.CreateDirectory(_folder);

    public void Dispose()
    {
        if (Directory.Exists(_folder))
        {
            Directory.Delete(_folder, recursive: true);
        }
    }

    /// <summary>Serves one body for every request</summary>
    private sealed class Serve(byte[] body) : HttpMessageHandler
    {
        public List<Uri> Requested { get; } = [];

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Requested.Add(request.RequestUri!);
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent(body) });
        }
    }

    /// <summary>A release zip of Youpdated <paramref name="version"/>: one folder with the exe and a real Youpdated assembly</summary>
    private byte[] ReleaseZip(Version version)
    {
        var source = Path.Combine(_folder, "zip-" + Guid.NewGuid().ToString("N"));
        var app = Path.Combine(source, "Youpdated");
        Directory.CreateDirectory(app);
        File.WriteAllBytes(Path.Combine(app, AppInstall.ExeName), [0x4D, 0x5A]);
        var assembly = new PersistedAssemblyBuilder(new AssemblyName("Youpdated") { Version = version }, typeof(object).Assembly);
        assembly.DefineDynamicModule("Youpdated");
        assembly.Save(Path.Combine(app, AppInstall.AssemblyFile));
        var zip = source + ".zip";
        ZipFile.CreateFromDirectory(source, zip);
        return File.ReadAllBytes(zip);
    }

    private static AppRelease Release(AppUpdate update, string? sha256) =>
        new(update.Tag, "Youpdated for Windows", "### New\n\n- Things.", update.ReleaseUrl, null, false,
            [new AppReleaseAsset(update.FileName, "https://github.com/Void1-1/youpdated/releases/download/" + update.Tag + "/" + update.FileName, null, sha256)]);

    private static string Sha256(byte[] bytes) => Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(bytes));

    [Fact]
    public async Task InstallAndRestartStagesTheCheckedUpdate()
    {
        var zip = ReleaseZip(new Version(1, 1, 0));
        var serve = new Serve(zip);
        await using var test = new TestApp(http: serve);
        await test.StartAsync();
        var update = test.App.AvailableUpdate!;
        var app = Path.Combine(_folder, "Youpdated");
        Directory.CreateDirectory(app);

        var result = await test.App.InstallUpdateAsync(update, Release(update, Sha256(zip)), app, blocker: null, cancellationToken: Token);

        Assert.Equal(UpdateInstall.Restarting, result);
        Assert.Equal("https", Assert.Single(serve.Requested).Scheme);
        var start = Assert.Single(test.Shell.Started);
        var arguments = start.ArgumentList.ToList();
        var staged = arguments[arguments.IndexOf("-Staged") + 1];
        Assert.True(File.Exists(Path.Combine(staged, AppInstall.AssemblyFile)));
        Assert.Equal(Path.GetDirectoryName(app), Path.GetDirectoryName(Path.GetDirectoryName(staged)));
        Assert.True(File.Exists(Path.Combine(start.WorkingDirectory, "update.ps1")));
        Assert.Equal("1.1.0", test.LocalState.State.PendingUpdate);
        Assert.Contains(update.ItemId, test.Engine.RequestsFor("inbox.mark").Single()["ids"]!.AsArray().Select(id => id!.GetValue<string>()));
        Directory.Delete(start.WorkingDirectory, recursive: true);
    }

    [Fact]
    public async Task ADownloadThatDoesntMatchIsDeleted()
    {
        await using var test = new TestApp(http: new Serve(ReleaseZip(new Version(1, 1, 0))));
        await test.StartAsync();
        var update = test.App.AvailableUpdate!;
        var app = Path.Combine(_folder, "Youpdated");
        Directory.CreateDirectory(app);

        await Assert.ThrowsAsync<InvalidDataException>(() =>
            test.App.InstallUpdateAsync(update, Release(update, new string('0', 64)), app, blocker: null, cancellationToken: Token));

        Assert.Empty(test.Shell.Started);
        Assert.Null(test.LocalState.State.PendingUpdate);
        Assert.Empty(AppInstall.Leftovers(app));
    }

    [Fact]
    public async Task AnUpdateOfAnotherVersionIsRefused()
    {
        var zip = ReleaseZip(new Version(1, 0, 5));
        await using var test = new TestApp(http: new Serve(zip));
        await test.StartAsync();
        var update = test.App.AvailableUpdate!;
        var app = Path.Combine(_folder, "Youpdated");
        Directory.CreateDirectory(app);

        var refused = await Assert.ThrowsAsync<InvalidDataException>(() =>
            test.App.InstallUpdateAsync(update, Release(update, Sha256(zip)), app, blocker: null, cancellationToken: Token));

        Assert.Contains("1.0.5", refused.Message);
        Assert.Empty(test.Shell.Started);
        Assert.Empty(AppInstall.Leftovers(app));
    }

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task WhenItCantReplaceItselfTheZipIsShown(bool hasChecksum)
    {
        var zip = ReleaseZip(new Version(1, 1, 0));
        await using var test = new TestApp(http: new Serve(zip));
        await test.StartAsync();
        var update = test.App.AvailableUpdate!;
        var blocker = hasChecksum ? InstallBlocker.NotWritable : (InstallBlocker?)null;

        var result = await test.App.InstallUpdateAsync(
            update, Release(update, hasChecksum ? Sha256(zip) : null), _folder, blocker, cancellationToken: Token);

        Assert.Equal(UpdateInstall.Shown, result);
        var shown = Assert.Single(test.Shell.Revealed);
        Assert.Equal(Path.Combine(test.Shell.DownloadsFolder, update.FileName), shown);
        Assert.Equal(shown, test.LocalState.State.DownloadedInstaller);
        Assert.Empty(test.Shell.Started);
        File.Delete(shown);
    }

    [Fact]
    public async Task TheFirstLaunchWelcomes()
    {
        await using var test = new TestApp();
        var welcomed = 0;
        var whatsNew = 0;
        test.App.WelcomeNeeded += () => welcomed++;
        test.App.WhatsNewNeeded += () => whatsNew++;
        await test.StartAsync();

        Assert.Equal(1, welcomed);
        Assert.Equal(0, whatsNew);
        Assert.Equal("1.0.0", test.LocalState.State.LastVersion);
    }

    [Fact]
    public async Task AfterAnUpdateWhatsNewIsShownAndTheZipDeleted()
    {
        var installer = Path.Combine(_folder, "Youpdated-1.0.0-Windows-x64.zip");
        File.WriteAllBytes(installer, [1]);
        await using var test = new TestApp();
        test.LocalState.Save(new LocalState { SetUp = true, LastVersion = "0.9.0", DownloadedInstaller = installer });
        var welcomed = 0;
        var whatsNew = 0;
        test.App.WelcomeNeeded += () => welcomed++;
        test.App.WhatsNewNeeded += () => whatsNew++;
        await test.StartAsync();

        Assert.Equal(0, welcomed);
        Assert.Equal(1, whatsNew);
        Assert.False(File.Exists(installer));
        Assert.Null(test.LocalState.State.DownloadedInstaller);
        Assert.Equal("1.0.0", test.LocalState.State.LastVersion);
    }

    [Fact]
    public async Task AnUpdateThatDidntTakeIsReported()
    {
        await using var test = new TestApp();
        test.LocalState.Save(new LocalState { SetUp = true, LastVersion = "1.0.0", PendingUpdate = "1.1.0" });
        var failed = new List<string>();
        test.App.UpdateFailed += failed.Add;
        await test.StartAsync();

        Assert.Equal(["1.1.0"], failed);
        Assert.Null(test.LocalState.State.PendingUpdate);
    }

    [Fact]
    public async Task TheUpdateNotificationOpensSoftwareUpdate()
    {
        await using var test = new TestApp();
        await test.StartAsync();
        var requested = new List<AppUpdate>();
        test.App.UpdateRequested += requested.Add;

        await test.App.HandleNotificationAsync(NotificationAction.Download, [test.App.AvailableUpdate!.ItemId]);

        Assert.Equal(new Version(1, 1, 0), Assert.Single(requested).Version);
        Assert.Empty(test.Shell.Revealed);
    }

    [Fact]
    public async Task ReleasesAreLookedUpByTag()
    {
        await using var test = new TestApp();
        await test.StartAsync();

        var release = await test.App.LookUpReleaseAsync("app-windows-v1.1.0", Token);

        Assert.NotNull(release);
        Assert.Equal("app-windows-v1.1.0", test.Engine.RequestsFor("app.release").Single()["tag"]!.GetValue<string>());
    }
}
