using System.ComponentModel;
using CommunityToolkit.Mvvm.ComponentModel;
using Youpdated.Core.Contract;
using Youpdated.Core.Engine;
using Youpdated.Core.Platform;
using Youpdated.Core.Scheduling;

namespace Youpdated.Core.ViewModels;

public sealed class ConfigChangeException(string message) : Exception(message);

public sealed class ConfigNotAwakeException(string message) : Exception(message);

public sealed partial class ConfigsViewModel : ObservableObject, IAsyncDisposable
{
    public const int Shortcuts = 9;

    private static readonly TimeSpan SettleDelay = TimeSpan.FromMilliseconds(500);

    private readonly Func<EngineTarget, ConfigName, AppViewModel> _make;
    private readonly Func<EngineFiles, EngineHost> _helper;
    private readonly AppServices _services;
    private readonly bool _allowed;
    private readonly List<FileSystemWatcher> _watchers = [];
    private ITimer? _settle;
    private EngineFiles? _named;
    private ConfigName _defaultName = ConfigName.Default;
    private bool _changing;
    private int _changes;
    private bool _started;
    private bool _disposed;

    public ConfigsViewModel(
        Func<EngineTarget, ConfigName, AppViewModel> make, Func<EngineFiles, EngineHost> helper, AppServices services,
        AppPreferences preferences, bool allowed = true)
    {
        _make = make;
        _helper = helper;
        _services = services;
        _allowed = allowed;
        Preferences = preferences;
        IsOn = allowed && services.LocalState.Load().UsesMultipleConfigs;
        Primary = Selected = make(new EngineTarget(), ConfigName.Default);
        Models = [Primary];
        Follow(Primary);
        preferences.PropertyChanged += (_, _) =>
        {
            if (IsCombined && !CanCombine)
            {
                Select(Front);
            }
            Arrange();
        };
    }

    public event Action? Changed;

    public event Action<AppViewModel>? Added;

    public event Action<AppViewModel>? ShowRequested;

    public event Action? CloseWindowRequested;

    public AppPreferences Preferences { get; }

    public bool IsOn { get; private set; }

    public IReadOnlyList<AppViewModel> Models { get; private set; }

    public AppViewModel Primary { get; private set; }

    private List<AppViewModel> _tabs = [];

    public IReadOnlyList<AppViewModel> Tabs => [.. Models.Where(_tabs.Contains)];

    public AppViewModel Selected { get; private set; }

    public bool IsCombined { get; private set; }

    public IReadOnlyList<ConfigInfo> Configs { get; private set; } = [];

    public string? DefaultError { get; private set; }

    public string DefaultTitle => _defaultName.Display;

    public bool IsAvailable => _allowed && Configs.Count > 0;

    public bool HasSeveral => IsOn && Models.Count > 1;

    public bool CanCombine => HasSeveral && Preferences.ShowsCombined;

    public IReadOnlyList<AppViewModel> Addable => [.. Models.Where(model => model.IsRunning && model.IsReady)];

    public IReadOnlyList<AppViewModel> LockedConfigs => [.. Models.Where(IsLocked)];

    public IReadOnlyList<AppViewModel> Shown => IsCombined ? Addable : [Selected];

    public AppViewModel Front =>
        !IsCombined || Addable is not { Count: > 0 } addable || addable.Contains(Selected) ? Selected : addable[0];

    public AppViewModel? Named(ConfigName name) => Models.FirstOrDefault(model => model.ConfigName == name);

    public ConfigInfo? Info(AppViewModel model) => Configs.FirstOrDefault(info => info.Name == model.ConfigName.Value);

    public bool HasTab(AppViewModel model) => _tabs.Contains(model);

    public string Title(AppViewModel model) => IsOn ? model.ConfigName.Display : "Youpdated";

    public int? Shortcut(AppViewModel model) =>
        Models.ToList().IndexOf(model) is var at and >= 0 and < Shortcuts ? at + 1 : null;

    public async Task LaunchAsync()
    {
        _tabs = [Primary];
        await Primary.StartAsync();
    }

    public async ValueTask DisposeAsync()
    {
        _disposed = true;
        _settle?.Dispose();
        StopWatching();
        await Task.WhenAll(Models.Select(model => model.DisposeAsync().AsTask()));
    }

    private void Follow(AppViewModel model)
    {
        model.Connected = async () =>
        {
            if (model == Primary && !_started)
            {
                _started = true;
                await RefreshAsync(starting: true);
            }
        };
        model.SnoozeMissed = () => _ = ShowMissedSnoozeAsync(model);
        model.Settings.HasContributorIconsSwitch = () => IsOn;
        model.PropertyChanged += OnModelChanged;
        model.Feed.PropertyChanged += OnFeedChanged;
    }

    /// <summary>A closed config's snooze ended</summary>
    private async Task ShowMissedSnoozeAsync(AppViewModel model)
    {
        if (!IsOn || _changing || _disposed || !Models.Contains(model) || IsEncrypted(model))
        {
            return;
        }
        try
        {
            await AwakeAsync(model, _ => Task.CompletedTask);
        }
        catch (ConfigNotAwakeException)
        {
        }
    }

    private async Task LetGoAsync(AppViewModel model)
    {
        model.PropertyChanged -= OnModelChanged;
        model.Feed.PropertyChanged -= OnFeedChanged;
        await model.StopAsync(locking: true);
        await model.DisposeAsync();
    }

    private void OnModelChanged(object? sender, PropertyChangedEventArgs args)
    {
        switch (args.PropertyName)
        {
            case nameof(AppViewModel.ConfigName):
            case nameof(AppViewModel.IsRunning):
            case nameof(AppViewModel.IsReady):
            case nameof(AppViewModel.IsLocked):
            case nameof(AppViewModel.CanLock):
            case nameof(AppViewModel.OffersLock):
            case nameof(AppViewModel.Status):
            case nameof(AppViewModel.TrayState):
            case nameof(AppViewModel.Unread):
            case nameof(AppViewModel.RecentUnread):
            case nameof(AppViewModel.AvailableUpdate):
            case nameof(AppViewModel.Connection):
                Arrange();
                break;
        }
    }

    private void OnFeedChanged(object? sender, PropertyChangedEventArgs args)
    {
        if (args.PropertyName == nameof(FeedViewModel.Expanded) && IsCombined && sender is FeedViewModel { Expanded: not null } feed)
        {
            foreach (var other in Models.Where(model => model.Feed != feed))
            {
                other.Feed.Collapse();
            }
        }
    }

    private void Arrange()
    {
        foreach (var model in Models)
        {
            model.Feed.Ungrouped = IsCombined && Preferences.GroupsCombinedByConfig;
        }
        Changed?.Invoke();
    }

    public Task RefreshAsync() => _changing ? Task.CompletedTask : RefreshAsync(starting: false);

    private async Task RefreshAsync(bool starting)
    {
        if (!_allowed || _disposed || AnyEngine() is not { Lists: true } found)
        {
            return;
        }
        var before = _changes;
        try
        {
            var reply = await found.Engine.ConfigsListAsync();
            if (before == _changes && !_disposed)
            {
                await ApplyAsync(reply, starting);
            }
        }
        catch (Exception exc) when (IsEngineFailure(exc))
        {
        }
    }

    private static bool IsEngineFailure(Exception exc) =>
        exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException;

    private (EngineClient Engine, bool Lists)? AnyEngine(AppViewModel? except = null)
    {
        foreach (var model in Models.Prepend(Primary).Where(model => model != except))
        {
            if (model.Engine is { } engine)
            {
                return (engine, model.Host.Hello?.Ops.Contains("configs.list") == true);
            }
        }
        return null;
    }

    private async Task ApplyAsync(ConfigsReply reply, bool starting)
    {
        _named = reply.Configs.FirstOrDefault(info => info.Name == ConfigName.Default.Value) is { } named ? new EngineFiles(named) : _named;
        Watch();
        DefaultError = reply.DefaultError;
        _defaultName = ConfigName.Parse(reply.Default) ?? ConfigName.Default;
        Configs = [.. reply.Configs.Where(info => info.Exists || info.Default)];
        if (IsOn)
        {
            await MatchModelsAsync(starting);
        }
        else if (DefaultError is { } error)
        {
            if (Primary.Status is null)
            {
                Primary.Failed(error);
            }
        }
        else if (!starting && Primary.IsRunning && (Primary.ConfigName != _defaultName || Primary.Status is null))
        {
            await Primary.StopAsync(locking: false);
            Primary.ForgetKeyInMemory();
            Start(Primary);
        }
        Arrange();
    }

    private async Task MatchModelsAsync(bool starting)
    {
        var gone = Models.ToList();
        var matched = new List<AppViewModel>();
        var added = new List<AppViewModel>();
        foreach (var info in Configs)
        {
            if (ConfigName.Parse(info.Name) is not { } name)
            {
                continue;
            }
            if (Named(name) is { } known)
            {
                gone.Remove(known);
                matched.Add(known);
                known.Target.Files = new EngineFiles(info);
            }
            else
            {
                var model = Make(name, new EngineFiles(info));
                matched.Add(model);
                added.Add(model);
            }
        }
        if (matched.Count == 0)
        {
            return;
        }
        var before = Primary;
        var replaced = gone.Contains(Primary);
        var hadTab = HasTab(Primary);
        var order = Tabs;
        Models = InOrder(matched);
        Primary = matched.FirstOrDefault(model => model.ConfigName == _defaultName) ?? matched[0];
        foreach (var model in matched)
        {
            model.IsDefault = model == Primary;
            model.CreatesConfig = model == Primary;
        }
        _tabs.RemoveAll(gone.Contains);
        foreach (var model in added)
        {
            if (starting && OpensAtLaunch(model))
            {
                OpenTab(model);
            }
            else if (IsNeeded(model))
            {
                Start(model);
            }
        }
        if (replaced && hadTab)
        {
            OpenTab(Primary);
        }
        var closesPrimary = starting && !replaced && !OpensAtLaunch(Primary) && (_tabs.Count > 1 || !_windowOpen);
        if (closesPrimary)
        {
            _tabs.Remove(Primary);
        }
        KeepSelection(order);
        Arrange();
        if (closesPrimary && !ChecksWhenClosed(Primary))
        {
            await Primary.StopAsync(locking: false);
        }
        // Its engine was started on the default config, which is missing
        if (DefaultError is not null && Primary == before && Primary.IsRunning && Primary.Status is null
            && (starting || Primary.EngineFailure is not null))
        {
            await Primary.StopAsync(locking: false);
            Start(Primary);
        }
        foreach (var model in gone)
        {
            await LetGoAsync(model);
        }
    }

    private void KeepSelection(IReadOnlyList<AppViewModel> order)
    {
        if (!HasTab(Selected))
        {
            var at = order.ToList().IndexOf(Selected);
            var left = Tabs;
            if (left.Count == 0 && _windowOpen)
            {
                OpenTab(Primary);
                left = [Primary];
            }
            Selected = left.Count > 0 ? left[Math.Clamp(at, 0, left.Count - 1)] : Primary;
        }
        if (IsCombined && !CanCombine)
        {
            IsCombined = false;
        }
    }

    private AppViewModel Make(ConfigName name, EngineFiles files)
    {
        var model = _make(new EngineTarget(files), name);
        model.IsDefault = false;
        model.CreatesConfig = false;
        model.NetworkChanged(Primary.Scheduler.HasNetwork);
        Follow(model);
        Added?.Invoke(model);
        return model;
    }

    private static void Start(AppViewModel model) => _ = model.LaunchAsync();

    private bool IsNeeded(AppViewModel model) =>
        HasTab(model) || ChecksWhenClosed(model) || (IsCombined && !IsEncrypted(model));

    public static async Task WakeAsync(AppViewModel model)
    {
        await model.LaunchAsync();
        await model.Settled;
    }

    public Task RestAsync(AppViewModel model) =>
        IsOn && model.IsRunning && Models.Contains(model) && !IsNeeded(model) ? model.StopAsync(locking: true) : Task.CompletedTask;

    public async Task AwakeAsync(AppViewModel model, Func<AppViewModel, Task> body)
    {
        await WakeAsync(model);
        try
        {
            if (!model.IsReady)
            {
                throw new ConfigNotAwakeException(model.EngineFailure ?? $"{model.ConfigName.Display} is locked.");
            }
            await body(model);
        }
        finally
        {
            await RestAsync(model);
        }
    }

    public async Task RespondAsync(NotificationAction action, IReadOnlyList<string> ids, ConfigName config)
    {
        if (Named(config) is not { } model)
        {
            if (action == NotificationAction.Open)
            {
                ShowRequested?.Invoke(Primary);
            }
            return;
        }
        if (!IsOn)
        {
            await model.Ready;
            await model.HandleNotificationAsync(action, ids);
            return;
        }
        try
        {
            await AwakeAsync(model, awake => awake.HandleNotificationAsync(action, ids));
        }
        catch (ConfigNotAwakeException)
        {
            ShowRequested?.Invoke(model);
        }
    }

    private int _links;

    public async Task HandleLinkAsync(YoupdatedLink link)
    {
        var mine = ++_links;
        if (!Front.IsReady)
        {
            await Primary.Settled;
        }
        var app = Front.IsReady ? Front : Primary;
        if (!app.IsReady)
        {
            Select(app);
            ShowRequested?.Invoke(app);
            if (!await app.BecomesReadyAsync())
            {
                return;
            }
        }
        if (mine == _links)
        {
            await app.HandleLinkAsync(link);
        }
    }

    private bool _windowOpen;

    private void OpenTab(AppViewModel model)
    {
        if (!_tabs.Contains(model))
        {
            _tabs.Add(model);
        }
        Start(model);
    }

    public void Select(AppViewModel model)
    {
        if (!Models.Contains(model))
        {
            return;
        }
        OpenTab(model);
        Selected = model;
        SetCombined(false);
    }

    public void OpenBehind(AppViewModel model)
    {
        if (IsOn && Models.Contains(model))
        {
            OpenTab(model);
            Arrange();
        }
    }

    public void WindowOpened()
    {
        _windowOpen = true;
        if (_tabs.Count == 0)
        {
            Select(Models.Contains(Selected) ? Selected : Primary);
        }
    }

    public async Task WindowClosedAsync()
    {
        _windowOpen = false;
        if (!IsOn)
        {
            return;
        }
        _tabs = [];
        IsCombined = false;
        Arrange();
        foreach (var model in Models.ToList())
        {
            await RestAsync(model);
        }
    }

    public void Combine()
    {
        if (CanCombine)
        {
            SetCombined(true);
        }
    }

    private void SetCombined(bool on)
    {
        var changed = IsCombined != on;
        IsCombined = on;
        Arrange();
        if (!changed)
        {
            return;
        }
        foreach (var model in Models.ToList())
        {
            if (on)
            {
                model.Feed.TargetFilter = null;
                model.Following.Filter = "";
                if (IsNeeded(model))
                {
                    Start(model);
                }
            }
            else
            {
                _ = RestAsync(model);
            }
        }
    }

    public async Task CloseTabAsync(AppViewModel model)
    {
        if (!IsOn || !HasTab(model))
        {
            return;
        }
        if (_tabs.Count == 1)
        {
            if (_windowOpen)
            {
                CloseWindowRequested?.Invoke();
                return;
            }
        }
        var order = Tabs;
        _tabs.Remove(model);
        KeepSelection(order);
        Arrange();
        await RestAsync(model);
    }

    public async Task CloseOthersAsync(AppViewModel model)
    {
        Select(model);
        foreach (var other in Tabs.Where(tab => tab != model).ToList())
        {
            await CloseTabAsync(other);
        }
    }

    public Task CloseFrontAsync()
    {
        if (IsCombined)
        {
            Select(Selected);
            return Task.CompletedTask;
        }
        return CloseTabAsync(Selected);
    }

    public void Step(int steps)
    {
        var tabs = Tabs.ToList();
        if (tabs.Count == 0)
        {
            return;
        }
        if (IsCombined)
        {
            Select(steps > 0 ? tabs[0] : tabs[^1]);
        }
        else if (tabs.Count > 1)
        {
            Select(tabs[(((tabs.IndexOf(Selected) + steps) % tabs.Count) + tabs.Count) % tabs.Count]);
        }
    }

    private List<AppViewModel> InOrder(IEnumerable<AppViewModel> models)
    {
        var order = _services.LocalState.Load().ConfigOrder.ToList();
        return
        [
            .. models.OrderBy(model => order.IndexOf(model.ConfigName.Value) is var at and >= 0 ? at : order.Count)
                .ThenBy(model => model.ConfigName),
        ];
    }

    public void Move(AppViewModel model, int to)
    {
        var models = Models.ToList();
        var from = models.IndexOf(model);
        if (from < 0 || to < 0 || to >= models.Count || from == to)
        {
            return;
        }
        models.RemoveAt(from);
        models.Insert(to, model);
        Models = models;
        SaveOrder(_ => models.Select(each => each.ConfigName.Value));
        Arrange();
    }

    private void SaveOrder(Func<IReadOnlyList<string>, IEnumerable<string>> change)
    {
        var state = _services.LocalState.Load();
        _services.LocalState.Save(state with { ConfigOrder = [.. change(state.ConfigOrder)] });
    }

    private void SaveOptions(ConfigName name, Func<ConfigOptions, ConfigOptions> change) =>
        _services.LocalState.Save(_services.LocalState.Load().With(name, change));

    public bool OpensAtLaunch(AppViewModel model) =>
        _services.LocalState.Load().For(model.ConfigName).OpensAtLaunch ?? model.ConfigName == _defaultName;

    public void SetOpensAtLaunch(AppViewModel model, bool on)
    {
        SaveOptions(model.ConfigName, options => options with { OpensAtLaunch = on });
        Arrange();
    }

    public bool ChecksWhenClosed(AppViewModel model) =>
        _services.LocalState.Load().For(model.ConfigName).ChecksWhenClosed ?? !IsEncrypted(model);

    public async Task SetChecksWhenClosedAsync(AppViewModel model, bool on)
    {
        SaveOptions(model.ConfigName, options => options with { ChecksWhenClosed = on });
        Arrange();
        if (on)
        {
            Start(model);
        }
        else
        {
            await RestAsync(model);
        }
    }

    public bool IsEncrypted(AppViewModel model) => model.Status?.Encrypted.Any ?? Info(model)?.Encrypted ?? false;

    public bool IsLocked(AppViewModel model) => model.IsRunning ? model.IsLocked : IsEncrypted(model);

    public int Unread => Models.Where(model => model.IsRunning && !model.IsLocked).Sum(model => model.Unread);

    public TrayState TrayState
    {
        get
        {
            if (!IsOn)
            {
                return Primary.TrayState;
            }
            var states = Models.Where(model => model.IsRunning).Select(model => model.TrayState).ToList();
            foreach (var state in new[] { TrayState.Checking, TrayState.Paused, TrayState.Offline, TrayState.Problems })
            {
                if (states.Contains(state))
                {
                    return state;
                }
            }
            return states.Count == 0 || states.Contains(TrayState.Idle) ? TrayState.Idle : TrayState.Locked;
        }
    }

    public (AppUpdate Update, AppViewModel Model)? AvailableUpdate
    {
        get
        {
            foreach (var model in Models.Prepend(Primary))
            {
                if (model.AvailableUpdate is { } update)
                {
                    return (update, model);
                }
            }
            return null;
        }
    }

    public bool OffersLock => Models.Any(model => model.OffersLock);

    public bool CanLock => Models.Any(model => model.CanLock);

    public bool OffersSelfWatch => !Models.Any(model => model != Primary && model.Sources.WatchingSelf);

    public Task LockAllAsync() => Task.WhenAll(Models.Select(model => model.LockAsync()));

    public Task CheckAllAsync() =>
        Task.WhenAll(Models.Where(model => model.IsRunning && !model.IsLocked).Select(model => model.CheckAsync()));

    public void Pause(Action<CheckScheduler> pause)
    {
        foreach (var model in Models)
        {
            pause(model.Scheduler);
        }
    }

    public void NetworkChanged(bool available)
    {
        foreach (var model in Models)
        {
            model.NetworkChanged(available);
        }
    }

    public void SystemSuspending()
    {
        foreach (var model in Models)
        {
            model.SystemSuspending();
        }
    }

    public void SystemResumed()
    {
        foreach (var model in Models)
        {
            model.SystemResumed();
        }
    }

    public Task ScreenLockedAsync() => Task.WhenAll(Models.Select(model => model.ScreenLockedAsync()));

    public bool FetchesContributorPictures => Primary.Settings.ContributorIcons;

    public async Task SetFetchesContributorPicturesAsync(bool on)
    {
        foreach (var model in Addable.Where(model => model.Settings.ContributorIcons != on))
        {
            await model.Settings.SetContributorIconsAsync(on);
        }
    }

    public async Task<bool> RemoveFromThisPcAsync(bool alsoData)
    {
        _changing = true;
        StopWatching();
        foreach (var model in Models.Where(model => model != Primary))
        {
            await model.StopAsync(locking: true);
        }
        foreach (var name in Configs.Select(info => ConfigName.Parse(info.Name)).OfType<ConfigName>())
        {
            _services.Credentials.Delete(name);
        }
        return await Primary.RemoveFromThisPcAsync(alsoData);
    }

    public async Task TurnOnAsync()
    {
        if (!_allowed || IsOn)
        {
            return;
        }
        IsOn = true;
        _services.LocalState.Save(_services.LocalState.Load() with { UsesMultipleConfigs = true });
        await RefreshAsync(starting: false);
        Arrange();
    }

    public IReadOnlyList<AppViewModel> OtherTabs => [.. Tabs.Where(model => model != Primary)];

    public async Task TurnOffAsync()
    {
        if (!IsOn)
        {
            return;
        }
        IsOn = false;
        IsCombined = false;
        _services.LocalState.Save(_services.LocalState.Load() with { UsesMultipleConfigs = false });
        var others = Models.Where(model => model != Primary).ToList();
        Models = [Primary];
        Primary.Target.Files = null;
        _tabs = [Primary];
        Selected = Primary;
        Start(Primary);
        Arrange();
        await Task.WhenAll(others.Select(LetGoAsync));
    }

    public async Task MakeDefaultAsync(ConfigName name)
    {
        var before = Primary;
        var pictures = FetchesContributorPictures;
        await UsingAsync(null, engine => engine.ConfigsSetDefaultAsync(name));
        await RefreshAsync(starting: false);
        if (IsOn && !Primary.IsRunning && ChecksWhenClosed(Primary))
        {
            Start(Primary);
        }
        if (IsOn && Primary != before && Addable.Contains(Primary))
        {
            await SetFetchesContributorPicturesAsync(pictures);
        }
    }

    public ConfigName Check(string typed, AppViewModel? renaming = null)
    {
        var name = ConfigName.Parse(typed) ?? throw new ConfigChangeException(
            $"Use up to {ConfigName.MaxLength} letters, numbers, hyphens, or underscores, starting with a letter or number.");
        if (name != renaming?.ConfigName && (name == ConfigName.Default || Configs.Any(info => info.Name == name.Value)))
        {
            throw new ConfigChangeException($"There's already a config named {name.Display}.");
        }
        return name;
    }

    private IDisposable Changing()
    {
        _changing = true;
        _changes++;
        return new Change(this);
    }

    private sealed class Change(ConfigsViewModel configs) : IDisposable
    {
        public void Dispose() => configs._changing = false;
    }

    private static ConfigChangeException Unavailable() => new("This Youpdated engine can't change configs.");

    public async Task<AppViewModel> CreateAsync(string typed, string? passphrase = null, bool remember = false)
    {
        var name = Check(typed);
        if (!IsOn || _named is not { } named)
        {
            throw Unavailable();
        }
        using var change = Changing();
        var model = Make(name, named.Sibling(name));
        model.CreatesConfig = true;
        await WakeAsync(model);
        model.CreatesConfig = false;
        if (model.Status?.ConfigExists != true)
        {
            var problem = model.EngineFailure;
            await LetGoAsync(model);
            throw new ConfigChangeException(problem ?? "Couldn't create a config.");
        }
        Models = InOrder(Models.Append(model));
        _tabs.Add(model);
        string? failure = null;
        if (passphrase is not null && await model.EncryptAsync(passphrase, remember) is { Result: not EncryptionResult.Done } outcome)
        {
            failure = $"{name.Display} was created, but not encrypted: {outcome.Message ?? "its history is in use."}";
        }
        await RefreshAsync(starting: false);
        return failure is null ? model : throw new ConfigChangeException(failure);
    }

    public async Task RenameAsync(AppViewModel model, string typed)
    {
        var name = Check(typed, model);
        var old = model.ConfigName;
        if (name == old || old == ConfigName.Default)
        {
            return;
        }
        using var change = Changing();
        var wasRunning = model.IsRunning;
        await model.StopAsync(locking: false);
        try
        {
            await UsingAsync(model, engine => engine.ConfigsRenameAsync(old, name));
        }
        catch
        {
            if (wasRunning)
            {
                Start(model);
            }
            throw;
        }
        AppViewModel.MoveKey(_services.Credentials, old, name);
        var state = _services.LocalState.Load();
        var options = state.For(old);
        _services.LocalState.Save(state.Without(old).With(name, _ => options));
        SaveOrder(order => order.Select(each => each == old.Value ? name.Value : each));
        model.Target.Files = _named?.Sibling(name);
        model.ConfigName = name;
        if (_defaultName == old)
        {
            _defaultName = name;
        }
        if (wasRunning)
        {
            Start(model);
        }
        await RefreshAsync(starting: false);
    }

    public async Task RemoveAsync(AppViewModel model)
    {
        var name = model.ConfigName;
        if (name == ConfigName.Default)
        {
            return;
        }
        using var change = Changing();
        var wasRunning = model.IsRunning;
        await model.StopAsync(locking: false);
        // Read by the engine that removed it: with no other running, nothing else could say what's left
        ConfigsReply? left = null;
        try
        {
            await UsingAsync(model, async engine =>
            {
                await engine.ConfigsRemoveAsync(name);
                try
                {
                    left = await engine.ConfigsListAsync();
                }
                catch (Exception exc) when (IsEngineFailure(exc))
                {
                }
            });
        }
        catch
        {
            if (wasRunning)
            {
                Start(model);
            }
            throw;
        }
        ForgetOptions(name);
        if (left is not null)
        {
            await ApplyAsync(left, starting: false);
        }
        // Never the removed one, as its engine would create it again
        if (Primary != model && !Primary.IsRunning && IsNeeded(Primary))
        {
            Start(Primary);
        }
    }

    private void ForgetOptions(ConfigName name)
    {
        _services.Credentials.Delete(name);
        _services.LocalState.Save(_services.LocalState.Load().Without(name));
        SaveOrder(order => order.Where(each => each != name.Value));
    }

    public MergeSource? SourceFor(AppViewModel model, string? passphrase = null) =>
        !IsEncrypted(model) ? new MergeSource(model.ConfigName)
        : !string.IsNullOrEmpty(passphrase) ? new MergeSource(model.ConfigName, Passphrase: passphrase)
        : model.UnlockedKey is { } key ? new MergeSource(model.ConfigName, Key: key)
        : null;

    public static bool CanMergeInto(AppViewModel target) => target.IsReady && target.Engine is not null;

    private static EngineClient MergeEngine(AppViewModel target) =>
        CanMergeInto(target) ? target.Engine! : throw new ConfigChangeException($"Open and unlock {target.ConfigName.Display} first.");

    public static async Task<IReadOnlyList<MergedConfig>> PreviewMergeAsync(IReadOnlyList<MergeSource> sources, AppViewModel target) =>
        (await MergeEngine(target).ConfigsMergeAsync(sources, test: true)).Merged;

    public async Task<IReadOnlyList<MergedConfig>> MergeAsync(
        IReadOnlyList<MergeSource> sources, AppViewModel target, bool delete, bool allowPlaintext)
    {
        var engine = MergeEngine(target);
        IReadOnlyList<MergedConfig> merged;
        using (Changing())
        {
            var merging = Models.Where(model => sources.Any(source => source.Name == model.ConfigName)).ToList();
            var wereRunning = merging.Where(model => model.IsRunning).ToList();
            foreach (var model in wereRunning)
            {
                await model.StopAsync(locking: false);
            }
            try
            {
                merged = (await engine.ConfigsMergeAsync(sources, delete, allowPlaintext: allowPlaintext)).Merged;
            }
            catch
            {
                wereRunning.ForEach(Start);
                throw;
            }
            foreach (var model in merging)
            {
                if (merged.Any(each => each.Deleted && each.Name == model.ConfigName.Value))
                {
                    ForgetOptions(model.ConfigName);
                }
                else if (wereRunning.Contains(model))
                {
                    Start(model);
                }
            }
            await target.ReloadAsync();
            await RefreshAsync(starting: false);
        }
        return merged;
    }

    private async Task UsingAsync(AppViewModel? except, Func<EngineClient, Task> body)
    {
        if (AnyEngine(except) is { } found)
        {
            if (!found.Lists)
            {
                throw Unavailable();
            }
            await body(found.Engine);
            return;
        }
        if (_named is not { } named)
        {
            throw Unavailable();
        }
        await using var host = _helper(named);
        await host.StartAsync();
        if (host.Hello?.Ops.Contains("configs.list") != true)
        {
            throw Unavailable();
        }
        await body(new EngineClient(host));
    }

    private void Watch()
    {
        if (_watchers.Count > 0 || _named is null || _disposed
            || Path.GetDirectoryName(_named.Config) is not { } configs || !Directory.Exists(configs))
        {
            return;
        }
        Add(configs, "*.yaml");
        Add(Path.GetDirectoryName(configs)!, "default-config");

        void Add(string folder, string filter)
        {
            var watcher = new FileSystemWatcher(folder, filter) { NotifyFilter = NotifyFilters.FileName | NotifyFilters.LastWrite };
            watcher.Created += OnFilesChanged;
            watcher.Deleted += OnFilesChanged;
            watcher.Renamed += OnFilesChanged;
            watcher.Changed += OnFilesChanged;
            watcher.EnableRaisingEvents = true;
            _watchers.Add(watcher);
        }
    }

    private void StopWatching()
    {
        _watchers.ForEach(watcher => watcher.Dispose());
        _watchers.Clear();
    }

    private void OnFilesChanged(object sender, FileSystemEventArgs args) => _services.Ui.Post(() =>
    {
        _settle?.Dispose();
        _settle = _disposed ? null : _services.Time.CreateTimer(
            _ => _services.Ui.Post(() => _ = RefreshAsync()), null, SettleDelay, Timeout.InfiniteTimeSpan);
    });
}
