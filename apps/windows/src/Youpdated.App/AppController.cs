using System.Reflection;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.Windows.AppLifecycle;
using Microsoft.Windows.AppNotifications;
using Youpdated.App.Platform;
using Youpdated.App.Tray;
using Youpdated.Core.Engine;
using Youpdated.Core.Platform;
using Youpdated.Core.ViewModels;

namespace Youpdated.App;

public interface IMainWindow
{
    event Action? Closed;

    /// <summary>Show and bring forward, on <paramref name="page"/></summary>
    void ShowPage(AppPage page);

    /// <summary>A config is locked: focus the passphrase field if it's on screen</summary>
    void ShowUnlock(AppViewModel locked, bool wasOpen = false);

    void ShowNotice(Notice notice);

    /// <summary>Open + flyout, for a config or the one on screen</summary>
    void OpenAdd(AppViewModel? into = null);

    Task<XamlRoot?> DialogRootAsync();

    void Close();
}

public enum Notice
{
    /// <summary>"Watch Youpdated for app updates?"</summary>
    SelfWatch,

    /// <summary>"Add Youpdated to the Start menu?"</summary>
    StartMenu,
}

internal sealed class AppController
{
    private readonly Func<ConfigsViewModel, IMainWindow> _createWindow;
    private readonly HashSet<Notice> _pending = [];
    private ConfigsViewModel? _configs;
    private TrayIcon? _tray;
    private ToastPresenter? _toasts;
    private PowerEvents? _power;
    private NetworkEvents? _network;
    private SessionEvents? _session;
    private IMainWindow? _window;
    private DispatcherQueue? _queue;
    private bool _quitting;

    public AppController(Func<ConfigsViewModel, IMainWindow> createWindow)
    {
        _createWindow = createWindow;
    }

    public static AppController? Current { get; private set; }

    public ConfigsViewModel Configs => _configs ?? throw new InvalidOperationException("not launched");

    public AppViewModel App => Configs.Primary;

    public string Exe { get; } = Environment.ProcessPath ?? Path.Combine(AppContext.BaseDirectory, "Youpdated.exe");

    // The informational version keeps a beta's label (0.11.0-beta.1), which the assembly version drops
    public static InstalledVersion AppVersion { get; } = InstalledVersion.FromAssembly(
        typeof(AppController).Assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion,
        typeof(AppController).Assembly.GetName().Version);

    public async Task LaunchAsync(AppActivationArguments activation)
    {
        Current = this;
        // Closing the window keeps the app running
        Application.Current.DispatcherShutdownMode = DispatcherShutdownMode.OnExplicitShutdown;
        _queue = DispatcherQueue.GetForCurrentThread();
        var ui = new DispatcherQueueUi(_queue);
        var directory = AppContext.BaseDirectory;
        _toasts = new ToastPresenter(AppVersion);
        var startup = new StartupRegistration(Exe);
        var services = new AppServices(
            ui, TimeProvider.System, new CredentialStore(), startup, new UrlSchemeRegistration(Exe), _toasts,
            new Shell(), AppLog.State, new IdleClock(), new EngineDataRemover(directory), new HttpClient(), AppVersion);
        EngineHost Host(EngineTarget target) => new(
            () => ProcessTransport.Start(EngineCommand.Resolve(directory, Environment.GetEnvironmentVariable, target.Files), Log),
            new ClientInfo("Youpdated", AppVersion.Display, "windows"),
            TimeProvider.System,
            Log);
        var preferences = new AppPreferences(services.LocalState);
        var configs = _configs = new ConfigsViewModel(
            (target, name) => new AppViewModel(Host(target), services, preferences, target, name),
            files => Host(new EngineTarget(files)),
            services, preferences, EngineCommand.AllowsMultipleConfigs(Environment.GetEnvironmentVariable));
        configs.Added += Follow;
        configs.ShowRequested += app => Show(AppPage.Updates, app);
        configs.CloseWindowRequested += () => _window?.Close();
        var app = configs.Primary;
        Follow(app);
        app.WhatsNewNeeded += () => _ = ShowDialogAsync(root => UpdateDialogs.ShowWhatsNewAsync(root, app));
        app.UpdateFailed += version => _ = ShowDialogAsync(root => UpdateDialogs.ShowUpdateFailedAsync(root, app, version));
        app.WelcomeNeeded += () => _ = ShowDialogAsync(async root =>
        {
            if (await UpdateDialogs.ShowWelcomeAsync(root, app))
            {
                StartFollowing();
            }
        });
        app.StartMenuOfferNeeded += () =>
        {
            if (!StartMenuShortcut.Exists)
            {
                Notify(Notice.StartMenu);
            }
        };

        // Clicks first, then the registration for delivery
        _toasts.Register((action, ids, config) => ui.Post(() => _ = configs.RespondAsync(action, ids, config)));
        AppInstance.GetCurrent().Activated += (_, redirected) => ui.Post(() => _ = OnActivatedAsync(redirected, launch: false));

        if (startup.IsEnabled)
        {
            startup.Enable();
        }
        TryPlatform(() => JumpList.Update(Exe, Program.AppUserModelId));

        _tray = new TrayIcon(configs, Show, () => _ = QuitAsync());
        _power = new PowerEvents(() => ui.Post(configs.SystemResumed), () => ui.Post(configs.SystemSuspending));
        _session = new SessionEvents(() => _ = configs.ScreenLockedAsync(), Log);
        // Before the launch's check, which waits when there's no network
        _network = new NetworkEvents(available => ui.Post(() => configs.NetworkChanged(available)));

        var background = Environment.GetCommandLineArgs().Contains(StartupRegistration.BackgroundArgument);
        if (!background && activation.Kind != ExtendedActivationKind.AppNotification)
        {
            Show(AppPage.Updates);
        }

        await configs.LaunchAsync();
        if (app.LaunchOutcome is not LaunchHistory.Outcome.Nothing)
        {
            TryPlatform(() =>
            {
                foreach (var folder in AppInstall.Leftovers(AppContext.BaseDirectory))
                {
                    Directory.Delete(folder, recursive: true);
                }
            });
        }
        await OnActivatedAsync(activation, launch: true);
    }

    /// <summary>What a config asks the app to show</summary>
    private void Follow(AppViewModel app)
    {
        app.Feed.Text = Views.FeedView.FeedWords();
        app.Following.BrowsersLabel = Text.Get("SourceBrowsers");
        app.ShowRequested += page => Show(page, app);
        app.UnlockNeeded += wasOpen => _window?.ShowUnlock(app, wasOpen);
        app.SelfWatchOfferNeeded += () => Notify(Notice.SelfWatch);
        app.UserAgentConfirmationNeeded += () => Show(AppPage.Updates, app);
        app.AddRequested += _ =>
        {
            Show(AppPage.Updates, app);
            _window?.OpenAdd(app);
        };
        app.UpdateRequested += update => _ = ShowDialogAsync(root => UpdateDialogs.ShowUpdateAsync(root, app, update, QuitAsync));
    }

    /// <summary>The window up, then <paramref name="show"/> in it</summary>
    private async Task ShowDialogAsync(Func<XamlRoot, Task> show)
    {
        Show(AppPage.Updates);
        if (_window is { } window && await window.DialogRootAsync() is { } root)
        {
            await show(root);
        }
    }

    /// <summary>The welcome's Start Following: the Add field</summary>
    public void StartFollowing()
    {
        Show(AppPage.Updates);
        _window?.OpenAdd();
    }

    public void Show(AppPage page) => Show(page, null);

    /// <param name="app">Its tab, unless the combined view already shows it</param>
    public void Show(AppPage page, AppViewModel? app)
    {
        if (_quitting || _configs is not { } configs)
        {
            return;
        }
        if (app is not null && configs.IsOn && !(configs.IsCombined && configs.Shown.Contains(app)))
        {
            configs.Select(app);
        }
        if (_window is null)
        {
            var window = _window = _createWindow(configs);
            window.Closed += () =>
            {
                if (_window == window)
                {
                    _window = null;
                    _ = configs.WindowClosedAsync();
                }
            };
        }
        _window.ShowPage(page);
        foreach (var notice in _pending)
        {
            _window.ShowNotice(notice);
        }
        _pending.Clear();
        if (configs.Front is { IsLocked: true } front)
        {
            _window.ShowUnlock(front);
        }
    }

    public void AddToStartMenu()
    {
        TryPlatform(() => StartMenuShortcut.Create(Exe, Program.AppUserModelId));
        App.StartMenuOffered();
    }

    /// <summary>Settings → Remove Youpdated from this PC</summary>
    public async Task<bool> RemoveFromThisPcAsync(bool alsoData)
    {
        var removed = await Configs.RemoveFromThisPcAsync(alsoData);
        TryPlatform(() => JumpList.Remove(Program.AppUserModelId));
        TryPlatform(StartMenuShortcut.Remove);
        AppLog.Delete();
        return removed;
    }

    /// <summary>Quit: checks stop while closed</summary>
    public async Task QuitAsync()
    {
        if (_quitting)
        {
            return;
        }
        _quitting = true;
        _power?.Dispose();
        _network?.Dispose();
        _session?.Dispose();
        _tray?.Dispose();
        _window?.Close();
        if (_configs is not null)
        {
            await _configs.DisposeAsync();
        }
        Application.Current.Exit();
    }

    private void Notify(Notice notice)
    {
        if (_window is not null)
        {
            _window.ShowNotice(notice);
        }
        else
        {
            _pending.Add(notice);
        }
    }

    private async Task OnActivatedAsync(AppActivationArguments activation, bool launch)
    {
        switch (activation.Kind)
        {
            case ExtendedActivationKind.AppNotification when activation.Data is AppNotificationActivatedEventArgs clicked:
                if (ToastPresenter.Parse(clicked.Argument) is { } parsed)
                {
                    await RespondAtLaunchAsync(parsed.Action, parsed.Ids, parsed.Config);
                }
                break;
            case ExtendedActivationKind.Protocol when activation.Data is Windows.ApplicationModel.Activation.IProtocolActivatedEventArgs protocol:
                await OnLinkAsync(YoupdatedLink.Parse(protocol.Uri.AbsoluteUri));
                break;
            case ExtendedActivationKind.Launch when activation.Data is Windows.ApplicationModel.Activation.ILaunchActivatedEventArgs started:
                var link = YoupdatedLink.FromArguments(EngineCommand.SplitCommandLine(started.Arguments ?? ""));
                if (link is not null)
                {
                    await OnLinkAsync(link);
                }
                else if (!launch)
                {
                    Show(AppPage.Updates);
                }
                break;
        }
    }

    private async Task OnLinkAsync(YoupdatedLink? link)
    {
        if (link is null || _configs is not { } configs)
        {
            return;
        }
        if (link is YoupdatedLink.Open)
        {
            Show(AppPage.Updates);
            return;
        }
        await configs.HandleLinkAsync(link);
    }

    private async Task RespondAtLaunchAsync(NotificationAction action, IReadOnlyList<string> ids, ConfigName config)
    {
        if (_configs is { } configs)
        {
            // The other configs are only known once the first is loaded
            await configs.Primary.Settled;
            await configs.RespondAsync(action, ids, config);
        }
    }

    private static void TryPlatform(Action action)
    {
        try
        {
            action();
        }
        catch (Exception exc) when (exc is System.Runtime.InteropServices.COMException or UnauthorizedAccessException or IOException)
        {
            Log(exc.Message);
        }
    }

    private static void Log(string message) => AppLog.Write(message);
}
