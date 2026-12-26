using System.ComponentModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Youpdated.Core.Contract;
using Youpdated.Core.Engine;
using Youpdated.Core.Platform;
using Youpdated.Core.Scheduling;

namespace Youpdated.Core.ViewModels;

public enum TrayState
{
    Idle,
    Checking,
    Locked,
    Paused,
    Offline,
    Problems,
}

public enum AppPage
{
    Updates,
    Following,
    Problems,
    Settings,
}

public enum WindowState
{
    Starting,
    /// <summary>The engine couldn't start, and hasn't yet; see <see cref="AppViewModel.EngineFailure"/></summary>
    EngineFailed,
    Locked,
    Welcome,
    Feed,
}

/// <summary>What view models need</summary>
public sealed record AppServices(
    IUiDispatcher Ui,
    TimeProvider Time,
    ICredentialStore Credentials,
    IStartupRegistration Startup,
    IUrlSchemeRegistration UrlScheme,
    INotificationPresenter Notifications,
    IShell Shell,
    ILocalStateStore LocalState,
    IIdleClock Idle,
    IDataRemover DataRemover,
    HttpClient Http,
    InstalledVersion AppVersion);

public sealed partial class AppViewModel : ObservableObject, IAsyncDisposable
{
    /// <summary>Snooze on a notification</summary>
    public const int SnoozeMinutes = 60;

    /// <summary>Updates listed in the tray menu</summary>
    public const int TrayItems = 3;

    private readonly EngineHost _host;
    private readonly AppServices _services;
    private readonly EngineClient _engine;
    private readonly Dictionary<string, ITimer> _snoozes = [];
    /// <summary>Items whose snooze ended while they weren't loaded</summary>
    private readonly HashSet<string> _missedSnoozes = [];
    private bool _whatsNewShown;
    private readonly TaskCompletionSource _ready = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private readonly ConfigScope _scope;
    private readonly AppPreferences _preferences;
    private int _launches;
    private int _syncing;
    private TaskCompletionSource _settled = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private FileSystemWatcher? _configWatcher;
    private ITimer? _configSettle;
    /// <summary>The setup's key from <c>key.get</c>, to unlock an engine that restarts. Never the passphrase</summary>
    private string? _key;
    /// <summary>Locked with Lock, by hand or automatically</summary>
    private bool _lockedByUser;
    private readonly IdleWatch _idleWatch = new();
    private ITimer? _idleLooks;
    /// <summary>The engine has <c>lock</c></summary>
    private bool _engineLocks;
    /// <summary>The engine has <c>key.get</c></summary>
    private bool _engineKeys;

    public AppViewModel(
        EngineHost host, AppServices services, AppPreferences? preferences = null, EngineTarget? target = null, ConfigName? name = null)
    {
        _host = host;
        _services = services;
        _preferences = preferences ?? new AppPreferences(services.LocalState);
        Target = target ?? new EngineTarget();
        _scope = new ConfigScope(services, name ?? ConfigName.Default);
        _engine = new EngineClient(host);
        Scheduler = new CheckScheduler(services.Time, services.Ui, _scope, ScheduledCheckAsync, DigestAsync,
            () => ResolvePendingAsync());
        Inbox = new InboxViewModel(_engine, services.Shell, _scope.Withdraw);
        Sources = new SourcesViewModel(_engine, services.Time, services.Ui);
        Feed = new FeedViewModel(Inbox, services.Shell, services.Time, services.Ui, services.AppVersion) { App = this };
        Following = new FollowingViewModel(Sources, services.AppVersion) { App = this };
        Icons = new IconCache(_engine);
        Problems = new ProblemsViewModel(_engine);
        Settings = new SettingsViewModel(
            _engine, services.Startup, _scope, () => _key, services.AppVersion, _preferences);
        Unlock = new UnlockViewModel(UnlockAsync);
        Inbox.IsLockedNow = () => IsLocked || !IsRunning;
        Sources.IsLockedNow = () => IsLocked || !IsRunning;
        Settings.UserAgentConfirmed += () => _ = RefreshStatusAsync();
        Settings.PropertyChanged += (_, args) =>
        {
            if (args.PropertyName == nameof(SettingsViewModel.LockIdleMinutes))
            {
                WatchIdle();
            }
        };
        Downloader = new UpdateDownloader(services.Http);

        _host.Started += hello => _services.Ui.Post(() => _ = OnEngineStartedAsync(hello));
        _host.Crashed += problem => _services.Ui.Post(() => OnEngineCrashed(problem));
        _host.Progress += progress => _services.Ui.Post(() => OnProgress(progress));
        _host.IconArrived += target => _services.Ui.Post(() => Icons.Arrived(target));

        Feed.View = _preferences.View;
        Feed.PropertyChanged += (_, args) =>
        {
            if (args.PropertyName == nameof(FeedViewModel.View))
            {
                _preferences.View = Feed.View;
            }
        };
        _preferences.PropertyChanged += OnPreferencesChanged;
        Inbox.UnreadChanged += _ => UpdateTray();
        Inbox.PriorityChanged += () => _ = Sources.RefreshAsync();
        Inbox.ShowRequested += () => ShowRequested?.Invoke(AppPage.Updates);
        Inbox.ItemsChanged += _ => UpdateWindowState();
        Sources.Added += targets => _ = AddedAsync(targets);
        Sources.PendingAdded += Scheduler.PendingAdded;
        Sources.PropertyChanged += (_, args) =>
        {
            if (args.PropertyName == nameof(SourcesViewModel.Pending))
            {
                Scheduler.HasPending = Sources.HasWaiting;
                Feed.Pending = Sources.Pending.Count;
            }
        };
        Sources.FiltersSaved += target => _ = CheckAsync([target.AsKey()]);
        Sources.Removed += () => _ = Inbox.RefreshAsync();
        Following.PropertyChanged += (_, args) =>
        {
            if (args.PropertyName == nameof(FollowingViewModel.NothingFollowed))
            {
                UpdateWindowState();
            }
        };
        Following.ShowInUpdates += target =>
        {
            Feed.TargetFilter = new TargetRef(target.Source, target.Key, target.Display);
            ShowRequested?.Invoke(AppPage.Updates);
        };
        Settings.Changed += settings =>
        {
            Scheduler.Configure(TimeSpan.FromHours(settings.CheckIntervalHours), settings.Digest);
            Icons.Configure(settings.ShowIcons, settings.ContributorIcons);
            var addButtons = settings.AddButtons == true;
            if (Feed.ShowsAddButtons && !addButtons)
            {
                _ = Inbox.RefreshAsync();
            }
            Feed.ShowsAddButtons = addButtons;
        };
        Scheduler.Changed += () => _services.Ui.Post(() =>
        {
            Feed.LastCheck = Scheduler.LastCheck;
            UpdateTray();
        });
        Scheduler.ConnectionKnown += () => Sources.Add.ExpectsNoConnection = Scheduler.Connection != Connection.Online;
        Problems.PropertyChanged += (_, args) =>
        {
            if (args.PropertyName == nameof(ProblemsViewModel.Problems))
            {
                UpdateTray();
            }
        };
    }

    private void OnPreferencesChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs args)
    {
        Feed.View = _preferences.View;
        Settings.ApplyPreferences();
    }

    public ConfigName ConfigName
    {
        get => _scope.Name;
        internal set
        {
            if (_scope.Name != value)
            {
                _scope.Name = value;
                Settings.ReadRemembered();
                OnPropertyChanged();
            }
        }
    }

    public AppPreferences Preferences => _preferences;

    public EngineTarget Target { get; }

    [ObservableProperty]
    public partial bool IsDefault { get; internal set; } = true;

    [ObservableProperty]
    public partial bool IsRunning { get; private set; }

    internal bool CreatesConfig { get; set; } = true;

    internal Func<Task>? Connected { get; set; }

    /// <summary>A snooze ended while its engine is stopped</summary>
    internal Action? SnoozeMissed { get; set; }

    public Task Settled => _settled.Task;

    internal string? UnlockedKey => IsLocked ? null : _key;

    internal EngineClient? Engine => _host.State == EngineState.Running ? _engine : null;

    internal string? StoredKey => _scope.ReadKey();

    internal static void MoveKey(ICredentialStore credentials, ConfigName from, ConfigName to)
    {
        if (credentials.Read(from) is { } key)
        {
            credentials.Write(key, to);
            credentials.Delete(from);
        }
    }

    /// <summary>The passphrase is needed -> show the unlock prompt. True if it was unlocked until now, so it may be on screen</summary>
    public event Action<bool>? UnlockNeeded;

    /// <summary>An existing config without Youpdated's entry</summary>
    public event Action? SelfWatchOfferNeeded;

    /// <summary>A scheduled CLI check is also running</summary>
    public event Action? CliNoticeNeeded;

    /// <summary><c>user_agent: youpdated</c> on an encrypted, proxied setup isn't confirmed</summary>
    public event Action? UserAgentConfirmationNeeded;

    /// <summary>First launch: offer "Add to Start menu"</summary>
    public event Action? StartMenuOfferNeeded;

    /// <summary>Bring the window up on a page</summary>
    public event Action<AppPage>? ShowRequested;

    /// <summary>Software Update for this update: its notes, then Install and Restart</summary>
    public event Action<AppUpdate>? UpdateRequested;

    /// <summary>The first launch's welcome, once unlocked</summary>
    public event Action? WelcomeNeeded;

    /// <summary>After an update, once the inbox has loaded: what's new in this version</summary>
    public event Action? WhatsNewNeeded;

    public event Action<string>? UpdateFailed;

    /// <summary>Open Add flyout, filled in with a value when there is one: paste, dropped link, <c>youpdated://add</c>, Jump List</summary>
    public event Action<string?>? AddRequested;

    public InboxViewModel Inbox { get; }

    /// <summary>Updates view</summary>
    public FeedViewModel Feed { get; }

    public FollowingViewModel Following { get; }

    public IconCache Icons { get; }

    public SourcesViewModel Sources { get; }

    public ProblemsViewModel Problems { get; }

    public SettingsViewModel Settings { get; }

    public UnlockViewModel Unlock { get; }

    public CheckScheduler Scheduler { get; }

    public UpdateDownloader Downloader { get; }

    public EngineHost Host => _host;

    public Task Ready => _ready.Task;

    /// <summary>Waits until it's loaded and unlocked, or false once it's stopped</summary>
    internal async Task<bool> BecomesReadyAsync()
    {
        var done = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        void Look(object? sender, PropertyChangedEventArgs? args)
        {
            if (IsReady || !IsRunning)
            {
                done.TrySetResult(IsReady);
            }
        }
        PropertyChanged += Look;
        try
        {
            Look(this, null);
            return await done.Task;
        }
        finally
        {
            PropertyChanged -= Look;
        }
    }

    [ObservableProperty]
    public partial TrayState TrayState { get; private set; } = TrayState.Idle;

    [ObservableProperty]
    public partial int Unread { get; private set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(CanLock))]
    public partial bool IsLocked { get; private set; }

    /// <summary>When the setup is encrypted and the engine can forget its key without restarting</summary>
    public bool OffersLock => _engineLocks && Status?.Encrypted is { } encrypted && (encrypted.Config || encrypted.History);

    /// <summary>Lock is offered and Youpdated is unlocked</summary>
    public bool CanLock => OffersLock && !IsLocked && Status?.Locked == false;

    /// <summary>Unlocked, synced: pages have something to show</summary>
    [ObservableProperty]
    public partial bool IsReady { get; private set; }

    [ObservableProperty]
    public partial string? EngineFailure { get; private set; }

    [ObservableProperty]
    public partial bool IsChecking { get; private set; }

    [ObservableProperty]
    public partial int ProgressDone { get; private set; }

    [ObservableProperty]
    public partial int ProgressOf { get; private set; }

    /// <summary>The newest unread updates</summary>
    [ObservableProperty]
    public partial IReadOnlyList<InboxItem> RecentUnread { get; private set; } = [];

    /// <summary>A newer Youpdated app version</summary>
    [ObservableProperty]
    public partial AppUpdate? AvailableUpdate { get; private set; }

    [ObservableProperty]
    public partial StatusReply? Status { get; private set; }

    [ObservableProperty]
    public partial WindowState WindowState { get; private set; } = WindowState.Starting;

    /// <summary>Checks are paused until then (MaxValue: until resumed)</summary>
    [ObservableProperty]
    public partial DateTimeOffset? PausedUntil { get; private set; }

    /// <summary>From what Windows says and how the last check went</summary>
    [ObservableProperty]
    public partial Connection Connection { get; private set; }

    /// <summary>"Checks are also running from the command line" notice</summary>
    [ObservableProperty]
    public partial bool ShowCliNotice { get; private set; }

    /// <summary><c>user_agent: youpdated</c> on an encrypted, proxied setup isn't confirmed</summary>
    [ObservableProperty]
    public partial bool NeedsUserAgentConfirmation { get; private set; }

    partial void OnStatusChanged(StatusReply? value)
    {
        OnPropertyChanged(nameof(OffersLock));
        OnPropertyChanged(nameof(CanLock));
        Settings.OffersAutoLock = OffersLock;
        var needs = value?.NamedUserAgent == NamedUserAgent.Unconfirmed;
        if (needs == NeedsUserAgentConfirmation)
        {
            return;
        }
        NeedsUserAgentConfirmation = needs;
        if (needs)
        {
            Scheduler.Stop();
            UserAgentConfirmationNeeded?.Invoke();
        }
        else if (IsReady)
        {
            Scheduler.Start();
        }
        UpdateTray();
    }

    /// <summary>The user agreed to send requests as Youpdated</summary>
    public async Task<string?> ConfirmUserAgentAsync()
    {
        try
        {
            await _engine.PrivacySetAsync(new PrivacyPatch().ConfirmUserAgent());
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            return exc.Message;
        }
        await Settings.LoadPrivacyAsync();
        await RefreshStatusAsync();
        return null;
    }

    private async Task RefreshStatusAsync()
    {
        try
        {
            Status = await _engine.StatusAsync();
            Settings.SetStatus(Status);
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            // the next status read catches up
        }
    }

    public LaunchHistory.Outcome LaunchOutcome { get; private set; } = new LaunchHistory.Outcome.Nothing();

    /// <summary>Launch: register the link handler and start the engine</summary>
    public async Task StartAsync(CancellationToken cancellationToken = default)
    {
        var local = _services.LocalState.Load();
        LaunchOutcome = LaunchHistory.Of(_services.AppVersion, local.LastVersion, local.SetUp, local.PendingUpdate);
        var installer = LaunchOutcome is LaunchHistory.Outcome.Updated ? local.DownloadedInstaller : null;
        _services.LocalState.Save(local with
        {
            LastVersion = _services.AppVersion.Display,
            PendingUpdate = null,
            DownloadedInstaller = installer is null ? local.DownloadedInstaller : null,
        });
        if (installer is not null)
        {
            try
            {
                File.Delete(installer);
            }
            catch (Exception exc) when (exc is IOException or UnauthorizedAccessException)
            {
            }
        }
        if (LaunchOutcome is LaunchHistory.Outcome.UpdateFailed failed)
        {
            UpdateFailed?.Invoke(failed.Version);
        }
        _services.UrlScheme.Register();
        await LaunchAsync(cancellationToken);
    }

    internal Task LaunchAsync(CancellationToken cancellationToken = default)
    {
        if (IsRunning)
        {
            return Task.CompletedTask;
        }
        _launches++;
        if (_settled.Task.IsCompleted)
        {
            _settled = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        }
        IsRunning = true;
        WatchIdle();
        UpdateTray();
        UpdateWindowState();
        return _host.StartAsync(cancellationToken);
    }

    internal async Task StopAsync(bool locking)
    {
        if (locking)
        {
            _lockedByUser |= Status?.Encrypted.Any == true;
            _key = null;
        }
        IsRunning = false;
        IsReady = false;
        IsLocked = false;
        EngineFailure = null;
        Scheduler.Stop();
        StopWatching();
        Forget();
        Status = null;
        Settings.Apply(Contract.Settings.Defaults);
        Scheduler.LastRunWas(null);
        UpdateTray();
        UpdateWindowState();
        _settled.TrySetResult();
        await _host.StopAsync();
    }

    internal void ForgetKeyInMemory()
    {
        _key = null;
        _lockedByUser = false;
    }

    internal void Failed(string message)
    {
        EngineFailure = message;
        UpdateWindowState();
    }

    internal async Task ReloadAsync()
    {
        await ConfigChangedAsync();
        await Sources.RefreshPendingAsync();
    }

    private void StopWatching()
    {
        _configWatcher?.Dispose();
        _configWatcher = null;
        _configSettle?.Dispose();
        _configSettle = null;
        _idleLooks?.Dispose();
        _idleLooks = null;
    }

    /// <summary>"Check now" in tray and window</summary>
    [RelayCommand]
    private Task CheckNow() => CheckAsync();

    /// <summary>Check everything, or only <paramref name="targets"/> after adding them</summary>
    public async Task<bool> CheckAsync(IReadOnlyList<TargetKey>? targets = null, IReadOnlyList<string>? sources = null)
    {
        if (IsChecking && targets is null && sources is null)
        {
            return true;
        }
        IsChecking = true;
        ProgressDone = 0;
        ProgressOf = 0;
        Feed.Checking = new CheckProgress(0, 0);
        UpdateTray();
        try
        {
            var reply = await _engine.CheckAsync(targets, sources: sources);
            if (IsLocked)
            {
                return false;
            }
            var everything = targets is null && sources is null;
            Problems.ClearEngineProblems();
            Problems.SetProxyProblem(null);
            if (reply.Unreachable)
            {
                // The engine recorded nothing, so the last check and its problems are unchanged
                if (!everything && Scheduler.Connection == Connection.Online)
                {
                    Problems.AddUnreachable(reply.Errors);
                }
                else
                {
                    Scheduler.CouldNotConnect();
                }
                return false;
            }
            if (everything)
            {
                Scheduler.Checked(reply.CheckedAt);
            }
            else
            {
                Scheduler.Connected();
            }
            if (sources is null)
            {
                Problems.Checked(targets);
            }
            PostAlerts(reply.Alerts, reply.Items);
            await RefreshAsync();
            return true;
        }
        catch (EngineException exc) when (exc.Is(ErrorCodes.Busy))
        {
            // Already running; result will show
            return true;
        }
        catch (EngineException exc) when (exc.Is(ErrorCodes.Locked))
        {
            Locked(wasOpen: true);
            return false;
        }
        catch (EngineException exc) when (exc.Is(ErrorCodes.StaleKey))
        {
            ForgetKey();
            await RefreshStatusAsync();
            Locked(wasOpen: true);
            return false;
        }
        catch (EngineException exc) when (exc.Is(ErrorCodes.UserAgentUnconfirmed))
        {
            await RefreshStatusAsync();
            return false;
        }
        catch (EngineException exc) when (exc.Is(ErrorCodes.ProxyUnreachable))
        {
            if (Scheduler.HasNetwork)
            {
                Problems.SetProxyProblem(exc.Message);
            }
            Scheduler.ProxyCouldNotConnect();
            return false;
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            return false;
        }
        finally
        {
            IsChecking = false;
            Feed.Checking = null;
            UpdateTray();
        }
    }

    [RelayCommand]
    public void PauseForHour() => Scheduler.PauseFor(TimeSpan.FromHours(1));

    [RelayCommand]
    public void PauseUntilTomorrow() => Scheduler.PauseUntilTomorrow();

    [RelayCommand]
    public void PauseUntilResumed() => Scheduler.PauseUntilResumed();

    [RelayCommand]
    public void Resume() => Scheduler.Resume();

    /// <summary>After sleep: lock if it went unused long enough</summary>
    public void SystemResumed()
    {
        if (Settings.AutoLock.IdleLimit is { } limit && _idleWatch.Woke(_services.Time.GetUtcNow(), limit))
        {
            _ = LockAsync();
        }
        Scheduler.SystemResumed();
    }

    /// <summary>Before sleep, so time asleep counts toward Lock when unused</summary>
    public void SystemSuspending() => _idleWatch.Sleeping(_services.Time.GetUtcNow(), _services.Idle.IdleTime);

    /// <summary>Windows locked: lock too, if enabled</summary>
    public async Task ScreenLockedAsync()
    {
        if (Settings.AutoLock.OnScreenLock)
        {
            await LockAsync();
        }
    }

    public static readonly TimeSpan IdleLookInterval = TimeSpan.FromMinutes(1);

    /// <summary>Locks once the PC has gone unused for Lock when unused's time</summary>
    public async Task LookForIdleAsync()
    {
        if (Settings.AutoLock.IdleLimit is { } limit && _idleWatch.Look(_services.Time.GetUtcNow(), _services.Idle.IdleTime, limit))
        {
            await LockAsync();
        }
    }

    private void WatchIdle()
    {
        _idleLooks?.Dispose();
        _idleLooks = null;
        if (!IsRunning || Settings.AutoLock.IdleLimit is null)
        {
            return;
        }
        _idleLooks = _services.Time.CreateTimer(
            _ => _services.Ui.Post(() => _ = LookForIdleAsync()), null, IdleLookInterval, IdleLookInterval);
    }

    /// <summary>Windows gained, lost, or changed networks</summary>
    public void NetworkChanged(bool available) => Scheduler.NetworkChanged(available);

    /// <summary>Retry a pending addition that couldn't be added</summary>
    public Task RetryPendingAsync(PendingItem item) => Scheduler.RunPendingAsync(() => ResolvePendingAsync(item));

    /// <summary>The additions at the top of Following</summary>
    public void ShowPending()
    {
        Following.Filter = "";
        ShowRequested?.Invoke(AppPage.Following);
    }

    /// <summary>True when some still wait for a connection</summary>
    private async Task<bool> ResolvePendingAsync(PendingItem? only = null)
    {
        var resolved = await Sources.ResolvePendingAsync(only);
        if (resolved.Connected)
        {
            Scheduler.Connected();
        }
        if (resolved.Added.Count > 0)
        {
            await CheckAsync(resolved.Added);
        }
        return Sources.HasWaiting;
    }

    /// <summary>A notification or its buttons</summary>
    public async Task HandleNotificationAsync(NotificationAction action, IReadOnlyList<string> ids)
    {
        switch (action)
        {
            case NotificationAction.Open:
                if (ids.Count == 0)
                {
                    ShowRequested?.Invoke(AppPage.Updates);
                    return;
                }
                await Inbox.OpenItemsAsync(ids);
                break;
            case NotificationAction.MarkRead:
                await Inbox.MarkAsync(ids, read: true);
                break;
            case NotificationAction.Snooze:
                await SnoozeAsync(ids);
                break;
            case NotificationAction.Download:
                var update = Inbox.Items.Where(item => ids.Contains(item.Id))
                    .Select(item => AppUpdate.From(item, _services.AppVersion))
                    .OfType<AppUpdate>()
                    .MaxBy(found => found.Version);
                if (update is not null)
                {
                    UpdateRequested?.Invoke(update);
                }
                break;
        }
        UpdateTray();
    }

    /// <summary><c>youpdated://</c> links, Jump List, second launch</summary>
    public async Task HandleLinkAsync(YoupdatedLink link)
    {
        switch (link)
        {
            case YoupdatedLink.Add add:
                await AddAsync(add.Value);
                break;
            case YoupdatedLink.Open:
                ShowRequested?.Invoke(AppPage.Updates);
                break;
            case YoupdatedLink.Check:
                await CheckAsync();
                break;
        }
    }

    /// <summary>Open Add, previewing <paramref name="value"/></summary>
    public async Task AddAsync(string? value = null)
    {
        ShowRequested?.Invoke(AppPage.Updates);
        if (IsLocked)
        {
            return;
        }
        AddRequested?.Invoke(value);
        if (!string.IsNullOrWhiteSpace(value))
        {
            await Sources.Add.StartAsync(value.Trim());
        }
        else
        {
            Sources.Add.Reset();
        }
    }

    public async Task<bool> PasteAsync(string? clipboard)
    {
        if (PasteToAdd.Accept(clipboard) is not { } value)
        {
            return false;
        }
        await AddAsync(value);
        return true;
    }

    public static bool CanRetry(Problem problem) => problem.Kind != Problem.NotifyKind;

    /// <summary>Retry: check that target, by the problem key</summary>
    public async Task<bool> RetryAsync(Problem problem)
    {
        switch (problem.Kind)
        {
            case Problem.EngineKind:
                await _host.StartAsync();
                return _host.State == EngineState.Running;
            case Problem.ProxyKind:
                return await CheckAsync();
            case Problem.NotifyKind:
                return false;
        }
        return problem.Key is { } key
            ? await CheckAsync([new TargetKey(problem.Source, key)])
            : await CheckAsync(sources: [problem.Source]);
    }

    public void ShowInFollowing(TargetKey target)
    {
        Following.Filter = Sources.Targets.FirstOrDefault(t => t.AsKey() == target)?.Display ?? target.Key;
        ShowRequested?.Invoke(AppPage.Following);
    }

    /// <summary>CLI bar dismissed</summary>
    public async Task DismissCliNoticeAsync()
    {
        ShowCliNotice = false;
        await CliNoticeShownAsync();
    }

    /// <summary>"Watch Youpdated for app updates?" -> Add or Not now</summary>
    public async Task AnswerSelfWatchOfferAsync(bool watch)
    {
        try
        {
            if (watch)
            {
                await _engine.ConfigInitAsync(selfWatch: true);
                await Sources.RefreshAsync();
            }
            else
            {
                var reply = await _engine.SettingsSetAsync(new SettingsPatch().SelfWatchDeclined(true));
                Settings.Apply(reply.Settings);
            }
            Status = await _engine.StatusAsync();
            Settings.SetStatus(Status);
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            // Ask again next launch
        }
    }

    /// <summary>The CLI notice was shown</summary>
    public async Task CliNoticeShownAsync()
    {
        try
        {
            var reply = await _engine.SettingsSetAsync(new SettingsPatch().CliNoticeShown(true));
            Settings.Apply(reply.Settings);
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            // Shown again next launch
        }
    }

    public void StartMenuOffered()
    {
        _services.LocalState.Save(_services.LocalState.Load() with { StartMenuOffered = true });
    }

    /// <summary>Software Update for the newest version, if there is one</summary>
    public void RequestUpdate(AppUpdate? update = null)
    {
        if ((update ?? AvailableUpdate) is { } shown)
        {
            UpdateRequested?.Invoke(shown);
        }
    }

    public bool CanLookUpReleases => _host.Hello?.Ops.Contains("app.release") == true;

    /// <summary>An app's release in full, or null without <c>app.release</c>, while locked, or if it can't be looked up</summary>
    public async Task<AppRelease?> LookUpReleaseAsync(string tag, CancellationToken cancellationToken = default)
    {
        if (!CanLookUpReleases || IsLocked)
        {
            return null;
        }
        try
        {
            return (await _engine.AppReleaseAsync(tag, cancellationToken)).Release;
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            return null;
        }
    }

    public InstalledVersion AppVersion => _services.AppVersion;

    /// <summary>
    /// Install and Restart: downloads the release's .zip, checks its SHA-256, unpacks it beside <paramref name="appFolder"/>,
    /// and starts the script to swaps the folders once quit</summary>
    /// <param name="release">From <see cref="LookUpReleaseAsync"/>: its checksums</param>
    public async Task<UpdateInstall> InstallUpdateAsync(
        AppUpdate update, AppRelease? release, string appFolder, InstallBlocker? blocker,
        IProgress<double>? progress = null, CancellationToken cancellationToken = default)
    {
        var asset = release is null ? null : AppInstall.Asset(release, update);
        blocker ??= asset?.Sha256 is null ? InstallBlocker.NoChecksum : null;
        var proxy = await DownloadProxyAsync(cancellationToken);
        if (blocker is null)
        {
            var work = Directory.CreateTempSubdirectory("youpdated-update-").FullName;
            try
            {
                var zip = await Downloader.DownloadAsync(new Uri(asset!.Url), Path.Combine(work, update.FileName), progress, cancellationToken, proxy);
                await VerifyAsync(zip, asset.Sha256!, cancellationToken);
                var staged = AppInstall.Stage(zip, appFolder, update);
                File.Delete(zip);
                var script = Path.Combine(work, "update.ps1");
                await File.WriteAllTextAsync(script, AppInstall.RelaunchScript, cancellationToken);
                await Inbox.MarkAsync([update.ItemId], read: true);
                SavePendingUpdate(update.Version.ToString(3));
                try
                {
                    _services.Shell.Start(AppInstall.RelaunchCommand(script, Environment.ProcessId, appFolder, staged, work));
                }
                catch
                {
                    SavePendingUpdate(null);
                    Directory.Delete(staged.Root, recursive: true);
                    throw;
                }
                return UpdateInstall.Restarting;
            }
            catch
            {
                try
                {
                    Directory.Delete(work, recursive: true);
                }
                catch (Exception exc) when (exc is IOException or UnauthorizedAccessException)
                {
                }
                throw;
            }
        }
        var path = await Downloader.DownloadAsync(
            asset is null ? update.DownloadUrl : new Uri(asset.Url), Path.Combine(_services.Shell.DownloadsFolder, update.FileName),
            progress, cancellationToken, proxy);
        if (asset?.Sha256 is { } sha256)
        {
            await VerifyAsync(path, sha256, cancellationToken);
        }
        _services.LocalState.Save(_services.LocalState.Load() with { DownloadedInstaller = path });
        _services.Shell.Reveal(path);
        await Inbox.MarkAsync([update.ItemId], read: true);
        return UpdateInstall.Shown;
    }

    private void SavePendingUpdate(string? version) =>
        _services.LocalState.Save(_services.LocalState.Load() with { PendingUpdate = version });

    /// <summary>The config's proxy, which a download never skips: no download if Settings → Privacy can't be read</summary>
    private async Task<string?> DownloadProxyAsync(CancellationToken cancellationToken)
    {
        if (Settings.Privacy is null)
        {
            await Settings.LoadPrivacyAsync(cancellationToken);
        }
        return Settings.Privacy is { } privacy ? privacy.Proxy : throw new ProxyUnusableException(
            "Youpdated couldn't read Settings → Privacy, so it won't download the update outside your proxy.");
    }

    /// <summary>Deletes a download that doesn't match the checksum in its release</summary>
    private static async Task VerifyAsync(string path, string sha256, CancellationToken cancellationToken)
    {
        if (await AppInstall.Sha256Async(path, cancellationToken) != sha256.ToLowerInvariant())
        {
            File.Delete(path);
            throw new InvalidDataException("The download doesn't match the SHA-256 in its release, so it was deleted.");
        }
    }

    /// <summary>Run key, <c>youpdated://</c>, notification registration, stored key, and optionally the config and history</summary>
    public async Task<bool> RemoveFromThisPcAsync(bool alsoData)
    {
        Scheduler.Stop();
        IsRunning = false;
        _services.Startup.Disable();
        _services.UrlScheme.Unregister();
        _services.Notifications.Unregister();
        _scope.DeleteKey();
        _services.LocalState.Delete();
        await _host.StopAsync();
        return !alsoData || await _services.DataRemover.RemoveDataAsync();
    }

    /// <summary>The config changed on disk, engine re-reads on every op: the pages need reloading</summary>
    public async Task ConfigChangedAsync()
    {
        if (!IsReady)
        {
            return;
        }
        try
        {
            Status = await _engine.StatusAsync();
            Settings.SetStatus(Status);
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            return;
        }
        await Settings.LoadPrivacyAsync();
        if (Settings.Notify is not null)
        {
            await Settings.LoadNotifyAsync();
        }
        await RefreshAsync();
    }

    /// <summary>Quit: checks stop while closed</summary>
    public async ValueTask DisposeAsync()
    {
        _preferences.PropertyChanged -= OnPreferencesChanged;
        IsRunning = false;
        StopWatching();
        foreach (var timer in _snoozes.Values)
        {
            timer.Dispose();
        }
        _snoozes.Clear();
        Scheduler.Dispose();
        _settled.TrySetResult();
        await _host.StopAsync();
    }

    /// <summary>Reload the pages</summary>
    public async Task RefreshAsync()
    {
        await Inbox.RefreshAsync();
        await Sources.RefreshAsync();
        await Problems.RefreshAsync();
        ScheduleSnoozes();
        UpdateTray();
    }

    private async Task OnEngineStartedAsync(HelloReply hello)
    {
        if (!IsRunning || _host.Hello != hello)
        {
            return;
        }
        EngineFailure = null;
        _engineLocks = hello.Ops.Contains("lock");
        _engineKeys = hello.Ops.Contains("key.get");
        Settings.CanRemember = _engineKeys;
        var encrypts = hello.Ops.Contains("encryption.enable");
        Settings.CanEncrypt = encrypts && hello.Encryption;
        Settings.LacksCryptography = encrypts && !hello.Encryption;
        OnPropertyChanged(nameof(OffersLock));
        OnPropertyChanged(nameof(CanLock));
        Settings.OffersAutoLock = OffersLock;
        Settings.SetEngine(hello);
        Sources.SetEngine(hello);
        Inbox.SetEngine(hello);
        await SyncAsync();
    }

    private async Task SyncAsync()
    {
        var launch = _launches;
        if (_syncing == launch)
        {
            return;
        }
        _syncing = launch;
        bool Stopped() => !IsRunning || launch != _launches;
        try
        {
            StatusReply status;
            try
            {
                status = await _engine.StatusAsync();
            }
            catch (EngineException exc)
            {
                if (!Stopped() && Connected is { } connect)
                {
                    await connect();
                }
                if (!Stopped())
                {
                    Failed(exc.Message);
                }
                return;
            }
            if (Stopped())
            {
                return;
            }
            if (status.ConfigPath is { } path)
            {
                ConfigName = ConfigName.FromPath(path) ?? ConfigName.Default;
            }
            Status = status;
            Settings.SetStatus(status);
            if (Connected is { } connected)
            {
                await connected();
                if (Stopped())
                {
                    return;
                }
            }
            if (!status.ConfigExists)
            {
                if (!CreatesConfig)
                {
                    Failed($"There's no config named {ConfigName} anymore.");
                    return;
                }
                await _engine.ConfigInitAsync(selfWatch: IsDefault);
                status = await _engine.StatusAsync();
                if (Stopped())
                {
                    return;
                }
                Status = status;
                Settings.SetStatus(status);
            }

            if (!status.Locked)
            {
                await UnlockedAsync(status);
            }
            else if (await TryKnownKeyAsync())
            {
                await UnlockedAsync();
            }
            else
            {
                Locked(wasOpen: IsReady);
            }
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            // A crash restarts the engine, which syncs again
        }
        finally
        {
            if (_syncing == launch)
            {
                _syncing = 0;
                _settled.TrySetResult();
            }
        }
    }

    /// <summary>The key in memory or Credential Manager</summary>
    private async Task<bool> TryKnownKeyAsync()
    {
        // After Lock, the remembered key waits until the passphrase is typed again
        var remembered = _lockedByUser ? null : _scope.ReadKey();
        foreach (var (key, stored) in new[] { (_key, false), (remembered, true) })
        {
            if (key is null)
            {
                continue;
            }
            try
            {
                await _engine.UnlockWithKeyAsync(key);
                _key = key;
                return true;
            }
            catch (EngineException exc) when (
                exc.Is(ErrorCodes.StaleKey) || exc.Is(ErrorCodes.WrongPassphrase) || exc.Is(ErrorCodes.BadRequest))
            {
                ForgetKey();
            }
        }
        return false;
    }

    /// <summary>What <c>key.get</c> gives, or null from an engine without it</summary>
    private async Task<string?> KeyAsync() => _engineKeys ? (await _engine.KeyGetAsync()).Key : null;

    /// <summary>Forgets the key, here and in Credential Manager</summary>
    private void ForgetKey()
    {
        if (_scope.ReadKey() is not null)
        {
            _scope.DeleteKey();
            Settings.Forgotten();
            Unlock.Remember = true;
        }
        _key = null;
    }

    /// <summary>The unlock prompt: null when unlocked, otherwise why not</summary>
    private async Task<string?> UnlockAsync(string passphrase, bool remember)
    {
        try
        {
            await _engine.UnlockAsync(passphrase);
        }
        catch (EngineException exc)
        {
            return exc.Message;
        }
        catch (Exception exc) when (exc is EngineUnavailableException or EngineExitedException)
        {
            return exc.Message;
        }
        _lockedByUser = false;
        try
        {
            _key = await KeyAsync();
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException)
        {
            _key = null;
        }
        if (remember && _key is not null)
        {
            _scope.WriteKey(_key);
            Settings.Remembered();
        }
        else if (!remember && _scope.ReadKey() is not null)
        {
            _scope.DeleteKey();
            Settings.Forgotten();
        }
        Unlock.Remember = false;
        await UnlockedAsync();
        return null;
    }

    /// <summary>Encrypts the setup. <paramref name="remember"/> stores the key</summary>
    public Task<EncryptionOutcome> EncryptAsync(string passphrase, bool remember) => ChangingEncryptionAsync(async () =>
    {
        await _engine.EncryptionEnableAsync(passphrase);
        _key = await KeyAsync();
        Remember(remember);
    });

    /// <summary>A new passphrase and key</summary>
    public Task<EncryptionOutcome> ChangePassphraseAsync(string current, string newPassphrase) =>
        ChangingEncryptionAsync(async () =>
        {
            await _engine.EncryptionChangeAsync(current, newPassphrase);
            var remembered = _scope.ReadKey() is not null;
            _key = await KeyAsync();
            Remember(remembered);
        });

    /// <summary>Writes the config and history back in plain text and forgets the key</summary>
    public Task<EncryptionOutcome> DecryptAsync(string passphrase) => ChangingEncryptionAsync(async () =>
    {
        await _engine.EncryptionDisableAsync(passphrase);
        _key = null;
        Remember(false);
    });

    private void Remember(bool remember)
    {
        if (remember && _key is not null)
        {
            _scope.WriteKey(_key);
            Settings.Remembered();
        }
        else
        {
            _scope.DeleteKey();
            Settings.Forgotten();
        }
    }

    private async Task<EncryptionOutcome> ChangingEncryptionAsync(Func<Task> change)
    {
        try
        {
            await change();
        }
        catch (EngineException exc) when (exc.Is(ErrorCodes.WrongPassphrase))
        {
            return new EncryptionOutcome(EncryptionResult.WrongPassphrase);
        }
        catch (EngineException exc) when (exc.Is(ErrorCodes.Busy))
        {
            return new EncryptionOutcome(EncryptionResult.Busy);
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException)
        {
            return new EncryptionOutcome(EncryptionResult.Failed, exc.Message);
        }
        await RefreshStatusAsync();
        return new EncryptionOutcome(EncryptionResult.Done);
    }

    /// <summary>
    /// Hides everything from the config and history, and has the engine forget the key.
    /// A check that's running finishes in the engine, and what it found shows after unlocking
    /// </summary>
    [RelayCommand]
    public async Task LockAsync()
    {
        if (!CanLock)
        {
            return;
        }
        _lockedByUser = true;
        _key = null;
        Locked(wasOpen: true);
        Forget();
        try
        {
            await _engine.LockAsync();
        }
        catch (EngineException)
        {
            try
            {
                await _engine.ShutdownAsync();
            }
            catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
            {
            }
        }
        catch (Exception exc) when (exc is EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            // Gone already, and a new engine starts locked
        }
        await RefreshStatusAsync();
    }

    /// <summary>Clears what was read from the config and history once unlocked</summary>
    private void Forget()
    {
        Inbox.Forget();
        Sources.Forget();
        Icons.Forget();
        Problems.Forget();
        Settings.Forget();
        Feed.SourceFilter = null;
        Feed.TargetFilter = null;
        Following.Filter = "";
        ShowCliNotice = false;
        UpdateTray();
    }

    /// <param name="status">The status already read, when it was read unlocked</param>
    private async Task UnlockedAsync(StatusReply? status = null)
    {
        IsLocked = false;
        status ??= await _engine.StatusAsync();
        Status = status;
        Settings.SetStatus(status);
        if (!IsRunning)
        {
            return;
        }
        WatchConfig(status.ConfigPath);
        await Settings.LoadAsync();
        await Settings.LoadPrivacyAsync();
        Scheduler.LastRunWas(status.LastRun);

        var local = _services.LocalState.Load();
        if (!local.SetUp)
        {
            // Start at login defaults on
            _services.Startup.Enable();
            Settings.StartAtLogin = _services.Startup.IsEnabled;
            _services.LocalState.Save(local with { SetUp = true });
            WelcomeNeeded?.Invoke();
        }
        if (!local.StartMenuOffered)
        {
            StartMenuOfferNeeded?.Invoke();
        }
        if (IsDefault && status.SelfWatch == SelfWatch.Absent && !Settings.Current.SelfWatchDeclined && !Settings.HideSelfWatchSuggestions)
        {
            SelfWatchOfferNeeded?.Invoke();
        }
        if (status.LastRunBy == RunBy.Cli && !Settings.Current.CliNoticeShown)
        {
            ShowCliNotice = true;
            CliNoticeNeeded?.Invoke();
        }

        await RefreshAsync();
        await Sources.RefreshPendingAsync();
        if (!IsRunning || IsLocked)
        {
            return;
        }
        IsReady = true;
        UpdateWindowState();
        ShowMissedSnoozes();
        if (LaunchOutcome is LaunchHistory.Outcome.Updated && !_whatsNewShown)
        {
            _whatsNewShown = true;
            WhatsNewNeeded?.Invoke();
        }
        if (!NeedsUserAgentConfirmation)
        {
            Scheduler.Start();
        }
        // Last, so anything waiting on Ready sees the finished window
        _ready.TrySetResult();
    }

    private void WatchConfig(string? path)
    {
        if (path is null || _configWatcher?.Filter == Path.GetFileName(path) && _configWatcher.Path == Path.GetDirectoryName(path))
        {
            return;
        }
        _configWatcher?.Dispose();
        _configWatcher = null;
        if (Path.GetDirectoryName(path) is not { } folder || !Directory.Exists(folder))
        {
            return;
        }
        var watcher = new FileSystemWatcher(folder, Path.GetFileName(path))
        {
            NotifyFilter = NotifyFilters.LastWrite | NotifyFilters.FileName | NotifyFilters.Size,
        };
        watcher.Changed += OnConfigFileChanged;
        watcher.Created += OnConfigFileChanged;
        watcher.Renamed += OnConfigFileChanged;
        watcher.EnableRaisingEvents = true;
        _configWatcher = watcher;
    }

    /// <summary>Edits are several events in a row, wait</summary>
    private void OnConfigFileChanged(object sender, FileSystemEventArgs args)
    {
        _configSettle?.Dispose();
        _configSettle = _services.Time.CreateTimer(
            _ => _services.Ui.Post(() => _ = ConfigChangedAsync()), null, TimeSpan.FromMilliseconds(500), Timeout.InfiniteTimeSpan);
    }

    private void Locked(bool wasOpen)
    {
        IsLocked = true;
        IsReady = false;
        Scheduler.Stop();
        UpdateTray();
        UpdateWindowState();
        UnlockNeeded?.Invoke(wasOpen);
    }

    private void OnEngineCrashed(Problem problem)
    {
        if (!IsRunning)
        {
            return;
        }
        Scheduler.Stop();
        Problems.AddEngineProblem(problem);
        UpdateTray();
        // else the window waits on a spinner while it retries
        if (!IsReady)
        {
            EngineFailure = problem.Message;
            UpdateWindowState();
            _settled.TrySetResult();
        }
    }

    /// <summary>"Try again" on the failed-engine page, without waiting out the backoff</summary>
    [RelayCommand]
    private async Task RetryEngine()
    {
        EngineFailure = null;
        UpdateWindowState();
        if (_host.State == EngineState.Running)
        {
            await SyncAsync();
        }
        else
        {
            await _host.RetryNowAsync();
        }
    }

    private void OnProgress(ProgressEvent progress)
    {
        ProgressDone = progress.Done;
        ProgressOf = progress.Of;
        if (IsChecking)
        {
            Feed.Checking = new CheckProgress(progress.Done, progress.Of);
        }
    }

    private async Task AddedAsync(IReadOnlyList<TargetRef> targets)
    {
        await Sources.RefreshAsync();
        if (targets.Count > 0)
        {
            // A new target's first check records a baseline: its newest item shows, already read
            await CheckAsync([.. targets.Select(target => target.AsKey())]);
        }
    }

    private Task<bool> ScheduledCheckAsync() => CheckAsync();

    private async Task<bool> DigestAsync()
    {
        try
        {
            var reply = await _engine.DigestSendAsync(wait: Sources.Add.CanAddPending && !Scheduler.DigestLastTry);
            if (reply.Unreachable)
            {
                Scheduler.DigestCouldNotConnect();
                return false;
            }
            PostAlerts(reply.Alerts, reply.Items);
            await Problems.RefreshAsync();
            return true;
        }
        catch (EngineException exc) when (exc.Is(ErrorCodes.UserAgentUnconfirmed))
        {
            await RefreshStatusAsync();
            return false;
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            return false;
        }
    }

    private void PostAlerts(IReadOnlyList<Alert> alerts, IReadOnlyList<InboxItem> items)
    {
        var known = items.ToDictionary(item => item.Id);
        foreach (var alert in alerts)
        {
            if (NotificationRequest.FromAlert(alert, known) is { } request)
            {
                _scope.Show(request);
            }
        }
    }

    private async Task SnoozeAsync(IReadOnlyList<string> ids)
    {
        try
        {
            await _engine.InboxSnoozeAsync(ids, SnoozeMinutes);
            await Inbox.RefreshAsync();
            ScheduleSnoozes();
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            // The notification is dismissed; the item unread in inbox
        }
    }

    /// <summary>Show snoozed items after timer ends</summary>
    private void ScheduleSnoozes()
    {
        var now = _services.Time.GetUtcNow();
        var due = Inbox.Items
            .Where(item => !item.Read && item.SnoozedUntil is { } until && until > now)
            .GroupBy(item => item.SnoozedUntil!.Value);
        foreach (var group in due)
        {
            var key = $"{group.Key:O}|{string.Join(',', group.Select(item => item.Id).Order(StringComparer.Ordinal))}";
            if (_snoozes.ContainsKey(key))
            {
                continue;
            }
            var ids = group.Select(item => item.Id).ToHashSet();
            _snoozes[key] = _services.Time.CreateTimer(
                _ => _services.Ui.Post(() => SnoozeEnded(key, ids)), null, group.Key - now, Timeout.InfiniteTimeSpan);
        }
    }

    private void SnoozeEnded(string key, HashSet<string> ids)
    {
        if (_snoozes.Remove(key, out var timer))
        {
            timer.Dispose();
        }
        if (!IsReady)
        {
            _missedSnoozes.UnionWith(ids);
            if (!IsRunning)
            {
                SnoozeMissed?.Invoke();
            }
            return;
        }
        ShowSnoozed(ids);
    }

    private void ShowMissedSnoozes()
    {
        var now = _services.Time.GetUtcNow();
        // One snoozed again has a timer of its own
        var again = Inbox.Items.Where(item => item.SnoozedUntil > now).Select(item => item.Id);
        var ids = _missedSnoozes.Except(again).ToHashSet();
        _missedSnoozes.Clear();
        ShowSnoozed(ids);
    }

    private void ShowSnoozed(HashSet<string> ids)
    {
        var items = Inbox.Items.Where(item => ids.Contains(item.Id) && !item.Read).ToList();
        if (items.Count == 0 || !Settings.OsNotifications)
        {
            return;
        }
        var target = items.Select(item => item.TargetKey).Distinct().Count() == 1
            ? new TargetRef(items[0].Source, items[0].Target, items[0].Display)
            : null;
        _scope.Show(new NotificationRequest(
            target is null ? AlertPriority.Normal : AlertPriority.High, target, items, NotificationRequest.GroupOf(items)));
    }

    private void UpdateWindowState()
    {
        WindowState = IsLocked ? WindowState.Locked
            : !IsReady ? (EngineFailure is null ? WindowState.Starting : WindowState.EngineFailed)
            : Following.NothingFollowed && Feed.SelfUpdate is null ? WindowState.Welcome
            : WindowState.Feed;
    }

    private void UpdateTray()
    {
        PausedUntil = Scheduler.PausedUntil;
        Feed.PausedUntil = PausedUntil;
        Connection = Scheduler.Connection;
        Feed.Connection = Connection;
        Unread = Inbox.Unread;
        RecentUnread = Inbox.NewestUnread(TrayItems);
        AvailableUpdate = AppUpdate.Newest(Inbox.Items, _services.AppVersion);
        TrayState = IsLocked ? TrayState.Locked
            : IsChecking ? TrayState.Checking
            : Scheduler.IsPaused ? TrayState.Paused
            : Problems.AnyEngine || NeedsUserAgentConfirmation ? TrayState.Problems
            : Connection != Connection.Online ? TrayState.Offline
            : Problems.Any ? TrayState.Problems
            : TrayState.Idle;
    }
}

public enum EncryptionResult { Done, WrongPassphrase, Busy, Failed }

/// <param name="Message">Why it failed, for <see cref="EncryptionResult.Failed"/></param>
public sealed record EncryptionOutcome(EncryptionResult Result, string? Message = null);
