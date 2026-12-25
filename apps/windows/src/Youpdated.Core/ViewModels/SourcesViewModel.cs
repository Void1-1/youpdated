using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Youpdated.Core.Contract;
using Youpdated.Core.Engine;

namespace Youpdated.Core.ViewModels;

/// <summary>Sources: everything watched, with add, remove, import</summary>
public sealed partial class SourcesViewModel : ObservableObject
{
    private readonly EngineClient _engine;

    public SourcesViewModel(EngineClient engine, TimeProvider time, Platform.IUiDispatcher ui)
    {
        _engine = engine;
        Add = new AddSourceViewModel(engine, time, ui);
        Import = new ImportViewModel(engine);
        Add.Added += targets => Added?.Invoke(targets);
        Import.Added += targets => Added?.Invoke(targets);
        Add.Pended += items =>
        {
            PendingAdded?.Invoke();
            Pending = items;
        };
    }

    /// <summary>Followed without a connection; raised before <see cref="Pending"/> has it</summary>
    public event Action? PendingAdded;

    /// <summary>Targets added; the app checks them immeditately</summary>
    public event Action<IReadOnlyList<TargetRef>>? Added;

    /// <summary>Something was removed; the inbox may have lost items</summary>
    public event Action? Removed;

    /// <summary>A target's filters were saved; the app checks it</summary>
    public event Action<Target>? FiltersSaved;

    /// <summary>The engine has <c>filters.*</c></summary>
    public bool CanFilter { get; private set; }

    /// <summary>The engine has <c>installed.set</c></summary>
    public bool CanSetInstalled { get; private set; }

    public void SetEngine(HelloReply hello)
    {
        CanFilter = hello.Ops.Contains("filters.get");
        CanSetInstalled = hello.Ops.Contains("installed.set");
        Add.CanSetInstalled = CanSetInstalled;
        Add.CanAddPending = hello.Ops.Contains("pending.add");
    }

    /// <summary>The Filters dialog of <paramref name="target"/></summary>
    public FiltersViewModel FiltersFor(Target target)
    {
        var filters = new FiltersViewModel(_engine, target);
        filters.SavedRules += () => FiltersSaved?.Invoke(target);
        return filters;
    }

    public AddSourceViewModel Add { get; }

    public ImportViewModel Import { get; }

    /// <summary>Youpdated's entry, then by name</summary>
    [ObservableProperty]
    public partial IReadOnlyList<Target> Targets { get; private set; } = [];

    /// <summary>Additions made without a connection, oldest first</summary>
    [ObservableProperty]
    public partial IReadOnlyList<PendingItem> Pending { get; private set; } = [];

    /// <summary>The id of the one being looked up</summary>
    [ObservableProperty]
    public partial string? Resolving { get; private set; }

    public bool HasWaiting => Pending.Any(item => item.Error is null);

    /// <summary>Locked while a refresh was waiting on the engine</summary>
    public Func<bool> IsLockedNow { get; set; } = () => false;

    public void Forget()
    {
        Targets = [];
        Pending = [];
        Error = null;
        Add.Reset();
        Import.Reset();
        OnPropertyChanged(nameof(WatchingSelf));
    }

    /// <summary>If Youpdated's entry is watched</summary>
    public bool WatchingSelf => Targets.Any(target => target.Starred);

    [ObservableProperty]
    public partial string? Error { get; private set; }

    public async Task RefreshAsync(CancellationToken cancellationToken = default)
    {
        try
        {
            var reply = await _engine.TargetsListAsync(cancellationToken);
            if (IsLockedNow())
            {
                return;
            }
            Targets = Order(reply.Targets);
            Error = null;
            OnPropertyChanged(nameof(WatchingSelf));
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            Error = exc.Message;
        }
    }

    /// <summary>Stop watching; <paramref name="wipe"/> is "Also forget its history"</summary>
    public async Task<bool> RemoveAsync(Target target, bool wipe)
    {
        try
        {
            await _engine.TargetsRemoveAsync(target.AsKey(), wipe);
            Targets = [.. Targets.Where(t => t.AsKey() != target.AsKey())];
            OnPropertyChanged(nameof(WatchingSelf));
            Removed?.Invoke();
            return true;
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            Error = exc.Message;
            return false;
        }
    }

    public async Task SetPriorityAsync(Target target, Priority priority)
    {
        try
        {
            var reply = await _engine.PrioritySetAsync(target.AsKey(), priority);
            Targets = [.. Targets.Select(t => t.AsKey() == target.AsKey() ? t with { Priority = reply.Priority } : t)];
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            Error = exc.Message;
        }
    }

    /// <summary>Sets the entry's <c>installed:</c> version, or takes it out for null or blank</summary>
    public async Task<string?> SetInstalledAsync(Target target, string? version)
    {
        var text = version?.Trim();
        try
        {
            var reply = await _engine.InstalledSetAsync(target.AsKey(), string.IsNullOrEmpty(text) ? null : text);
            Targets = [.. Targets.Select(t => t.AsKey() == target.AsKey()
                ? t with { Installed = reply.Installed, UpdateAvailable = reply.UpdateAvailable }
                : t)];
            return null;
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            return exc.Message;
        }
    }

    public async Task RefreshPendingAsync()
    {
        if (!Add.CanAddPending)
        {
            return;
        }
        try
        {
            var pending = (await _engine.PendingListAsync()).Items;
            if (!IsLockedNow())
            {
                Pending = pending;
            }
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            // Still in the history for the next launch
        }
    }

    /// <summary>Cancels one, or all</summary>
    public async Task CancelPendingAsync(PendingItem? item)
    {
        try
        {
            Pending = (await _engine.PendingRemoveAsync(item is null ? null : [item.Id])).Items;
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            Error = exc.Message;
        }
    }

    /// <param name="Added">What's now followed</param>
    /// <param name="Connected">Something answered</param>
    internal sealed record Resolved(IReadOnlyList<TargetKey> Added, bool Connected);

    // When each was last looked up, so one that can't be reached doesn't keep the others waiting
    private readonly Dictionary<string, int> _tried = [];
    private int _tries;

    /// <summary>Looks up the waiting additions, or just <paramref name="only"/></summary>
    internal async Task<Resolved> ResolvePendingAsync(PendingItem? only = null)
    {
        var added = new List<TargetKey>();
        var connected = false;
        var missed = 0;
        IReadOnlyList<string> queue = only is not null
            ? [only.Id]
            : [.. Pending.Where(item => item.Error is null).Select(item => item.Id).OrderBy(id => _tried.GetValueOrDefault(id))];
        try
        {
            foreach (var id in queue)
            {
                if (!connected && missed >= 2)
                {
                    break;
                }
                if (Pending.All(item => item.Id != id))
                {
                    continue;
                }
                Resolving = id;
                _tried[id] = ++_tries;
                try
                {
                    var reply = await _engine.PendingResolveAsync(id);
                    Pending = reply.Items;
                    if (reply.Unreachable)
                    {
                        missed++;
                    }
                    else
                    {
                        connected = true;
                        added.AddRange(reply.Targets.Select(target => target.AsKey()));
                    }
                }
                catch (EngineException exc) when (exc.Is(ErrorCodes.NotFound))
                {
                    await RefreshPendingAsync();
                }
            }
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            Error = exc.Message;
        }
        finally
        {
            Resolving = null;
        }
        if (connected)
        {
            await RefreshAsync();
        }
        return new Resolved(added, connected);
    }

    [RelayCommand]
    private Task Refresh() => RefreshAsync();

    internal static IReadOnlyList<Target> Order(IEnumerable<Target> targets) =>
        [.. targets.OrderByDescending(t => t.Starred).ThenBy(t => t.Display, StringComparer.CurrentCultureIgnoreCase)];
}

/// <summary>What's being added, on its way to another config</summary>
/// <param name="Name">What it's called, once it's been looked up</param>
public sealed record AddDraft(string Value, string? Source, string? Name, Priority Priority, string Installed);

public enum AddStage
{
    /// <summary>Waiting for a link or name</summary>
    Idle,
    Previewing,
    /// <summary>More than one source could apply; <see cref="AddSourceViewModel.Choices"/> lists them</summary>
    Choosing,
    /// <summary>The preview is shown</summary>
    Ready,
    Unplaced,
    Adding,
    Added,
    Failed,
}

public sealed partial class AddSourceViewModel(EngineClient engine, TimeProvider time, Platform.IUiDispatcher ui) : ObservableObject
{
    /// <summary>How long typing has to pause before the preview runs</summary>
    public static readonly TimeSpan PreviewDelay = TimeSpan.FromMilliseconds(350);

    private ITimer? _debounce;
    // Each preview's number; an older one is dropped
    private int _generation;
    private bool _starting;

    public event Action<IReadOnlyList<TargetRef>>? Added;

    /// <summary>It's in the pending additions, which are now these</summary>
    public event Action<IReadOnlyList<PendingItem>>? Pended;

    [ObservableProperty]
    public partial string Value { get; set; } = "";

    [ObservableProperty]
    public partial AddStage Stage { get; private set; }

    [ObservableProperty]
    public partial IReadOnlyList<string> Choices { get; private set; } = [];

    /// <summary>The source picked from <see cref="Choices"/></summary>
    [ObservableProperty]
    public partial string? Chosen { get; private set; }

    [ObservableProperty]
    public partial PreviewReply? Preview { get; private set; }

    [ObservableProperty]
    public partial string? Error { get; private set; }

    /// <summary>Set on the new target once it's followed</summary>
    [ObservableProperty]
    public partial Priority Priority { get; set; } = Priority.Normal;

    /// <summary>The version you have, optional</summary>
    [ObservableProperty]
    public partial string Installed { get; set; } = "";

    /// <summary>The engine has <c>installed.set</c></summary>
    public bool CanSetInstalled { get; set; }

    /// <summary>The engine keeps additions made without a connection</summary>
    public bool CanAddPending { get; set; }

    public bool ExpectsNoConnection { get; set; }

    /// <summary>Follow: a preview that isn't already watched, or what waits for a connection</summary>
    public bool CanAdd => Stage == AddStage.Unplaced || (Stage == AddStage.Ready && Preview is { AlreadyWatching: false });

    /// <summary>It couldn't be looked up for want of a connection: Follow puts it in the pending additions</summary>
    public bool WaitsForConnection =>
        Stage == AddStage.Unplaced
        || (CanAddPending && Stage is AddStage.Ready or AddStage.Adding && Preview is { Unreachable: true, AlreadyWatching: false });

    /// <summary>The engine takes the version you have with the add, and the newest release has a version to compare it with</summary>
    public bool TakesInstalled =>
        // Videos and news posts have no versions, fetched or not
        CanSetInstalled && CanAdd && Preview is { Versioned: true } preview
        && (preview.Newest is null || preview.Newest.Version is { Length: > 0 });

    /// <summary>Already watching: "Show in Following"</summary>
    public bool AlreadyWatching => Stage == AddStage.Ready && Preview is { AlreadyWatching: true };

    /// <summary>Look up the value now, without waiting for pauses</summary>
    [RelayCommand]
    public async Task PreviewAsync(string? source = null)
    {
        _debounce?.Dispose();
        var value = Value.Trim();
        if (value.Length == 0)
        {
            return;
        }
        var generation = ++_generation;
        Stage = AddStage.Previewing;
        Error = null;
        Preview = null;
        Chosen = source;
        try
        {
            var preview = await engine.TargetsPreviewAsync(value, source, retry: !(CanAddPending && ExpectsNoConnection));
            ExpectsNoConnection = preview.Unreachable;
            if (generation != _generation)
            {
                return;
            }
            Preview = preview;
            if (source is null)
            {
                Choices = [];
            }
            Stage = AddStage.Ready;
        }
        catch (EngineException exc) when (exc.Is(ErrorCodes.Ambiguous))
        {
            if (generation != _generation)
            {
                return;
            }
            Choices = exc.Choices;
            Stage = AddStage.Choosing;
        }
        catch (EngineException exc) when (CanAddPending && exc.Is(ErrorCodes.Unreachable))
        {
            ExpectsNoConnection = true;
            if (generation != _generation)
            {
                return;
            }
            Stage = AddStage.Unplaced;
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            if (generation != _generation)
            {
                return;
            }
            Error = exc.Message;
            Stage = AddStage.Failed;
        }
        Changed();
    }

    /// <summary>A segment of the ambiguous choice: preview again with that source</summary>
    [RelayCommand]
    public Task ChooseAsync(string source) => PreviewAsync(source);

    /// <summary>Follow: add, and set its priority when not Normal</summary>
    [RelayCommand]
    public async Task AddAsync()
    {
        if (!CanAdd)
        {
            return;
        }
        // before Adding
        var installed = TakesInstalled ? Installed.Trim() : "";
        var later = WaitsForConnection;
        Stage = AddStage.Adding;
        try
        {
            if (later || Preview is not { } preview)
            {
                var pending = await engine.PendingAddAsync(
                    Preview?.Entry ?? Value.Trim(), Preview?.Source, Priority, installed.Length > 0 ? installed : null);
                Stage = AddStage.Added;
                Pended?.Invoke(pending.Items);
                Changed();
                return;
            }
            var reply = await engine.TargetsAddAsync(preview.Source, [preview.Entry], installed.Length > 0 ? installed : null);
            if (Priority != Priority.Normal)
            {
                foreach (var target in reply.Targets)
                {
                    await engine.PrioritySetAsync(target.AsKey(), Priority);
                }
            }
            Stage = AddStage.Added;
            Added?.Invoke(reply.Targets);
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            Error = exc.Message;
            Stage = AddStage.Failed;
        }
        Changed();
    }

    /// <summary>Start over with a value: paste, dropped link, <c>youpdated://add</c></summary>
    public Task StartAsync(string value)
    {
        _starting = true;
        Value = value;
        _starting = false;
        return PreviewAsync();
    }

    /// <summary>Continue one that was started in another config</summary>
    public async Task RestoreAsync(AddDraft draft)
    {
        Reset();
        if (draft.Value.Trim().Length == 0)
        {
            Value = draft.Value;
            return;
        }
        // An engine that just started may look this up for the first time
        ExpectsNoConnection = false;
        _starting = true;
        Value = draft.Value;
        _starting = false;
        Priority = draft.Priority;
        Installed = draft.Installed;
        await PreviewAsync(draft.Source);
    }

    /// <summary>What's typed and chosen, to continue in another config</summary>
    public AddDraft Draft => new(Value, Chosen, Preview?.Display, Priority, Installed);

    [RelayCommand]
    public void Reset()
    {
        _debounce?.Dispose();
        _generation++;
        _starting = true;
        Value = "";
        _starting = false;
        Stage = AddStage.Idle;
        Preview = null;
        Choices = [];
        Chosen = null;
        Error = null;
        Priority = Priority.Normal;
        Installed = "";
        Changed();
    }

    partial void OnValueChanged(string value)
    {
        _generation++;
        _debounce?.Dispose();
        if (Stage != AddStage.Idle)
        {
            Stage = AddStage.Idle;
            Preview = null;
            Choices = [];
            Chosen = null;
            Error = null;
            Changed();
        }
        if (!_starting && value.Trim().Length > 0)
        {
            // As you type or paste, once typing pauses
            _debounce = time.CreateTimer(_ => ui.Post(() => _ = PreviewAsync()), null, PreviewDelay, Timeout.InfiniteTimeSpan);
        }
    }

    private void Changed()
    {
        OnPropertyChanged(nameof(CanAdd));
        OnPropertyChanged(nameof(AlreadyWatching));
        OnPropertyChanged(nameof(TakesInstalled));
        OnPropertyChanged(nameof(WaitsForConnection));
    }
}

/// <summary>Import a package.json, requirements.txt, pyproject.toml, or Brewfile: preview what's added and skipped, then confirm</summary>
public sealed partial class ImportViewModel(EngineClient engine) : ObservableObject
{
    public event Action<IReadOnlyList<TargetRef>>? Added;

    [ObservableProperty]
    public partial ImportSource? Source { get; private set; }

    [ObservableProperty]
    public partial ImportPreviewReply? Preview { get; private set; }

    [ObservableProperty]
    public partial ImportApplyReply? Result { get; private set; }

    [ObservableProperty]
    public partial string? Error { get; private set; }

    [ObservableProperty]
    public partial bool IsBusy { get; private set; }

    public int ToAdd => Preview?.Add.Sum(group => group.Entries.Count) ?? 0;

    public Task PreviewFileAsync(string path) => PreviewAsync(new ImportSource.File(path));

    public Task PreviewContentAsync(string text, string format) => PreviewAsync(new ImportSource.Content(text, format));

    public async Task PreviewAsync(ImportSource source)
    {
        Source = source;
        Preview = null;
        Result = null;
        Error = null;
        IsBusy = true;
        try
        {
            Preview = await engine.ImportPreviewAsync(source);
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            Error = exc.Message;
        }
        finally
        {
            IsBusy = false;
            OnPropertyChanged(nameof(ToAdd));
        }
    }

    [RelayCommand]
    public async Task ApplyAsync()
    {
        if (Source is not { } source)
        {
            return;
        }
        IsBusy = true;
        try
        {
            Result = await engine.ImportApplyAsync(source);
            Added?.Invoke(Result.Targets);
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            Error = exc.Message;
        }
        finally
        {
            IsBusy = false;
        }
    }

    public void Reset()
    {
        Source = null;
        Preview = null;
        Result = null;
        Error = null;
        OnPropertyChanged(nameof(ToAdd));
    }
}
