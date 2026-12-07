using Youpdated.Core.Platform;

namespace Youpdated.Core.Scheduling;

/// <summary>When to check and send the digest</summary>
public sealed class CheckScheduler : IDisposable
{
    /// <summary>After wake, pause for a moment</summary>
    public static readonly TimeSpan SettleAfterWake = TimeSpan.FromSeconds(20);

    /// <summary>After a digest that couldn't be sent</summary>
    public static readonly TimeSpan RetryAfterFailure = TimeSpan.FromMinutes(5);

    public static readonly TimeSpan DefaultInterval = TimeSpan.FromHours(6);

    private readonly TimeProvider _time;
    private readonly IUiDispatcher _ui;
    private readonly ILocalStateStore _store;
    private readonly Func<Task<bool>> _check;
    private readonly Func<Task<bool>> _digest;
    private readonly Func<Task<bool>> _pending;
    private readonly object _gate = new();
    private ITimer? _checkTimer;
    private ITimer? _digestTimer;
    private ITimer? _pendingTimer;
    private DateTimeOffset? _retryAt;
    // Checks in a row that didn't finish
    private int _failures;
    private bool _owesCheck;
    private bool _unreachable;
    private DateTimeOffset? _pendingRetryAt;
    private int _pendingFailures;
    private bool _hasPending;
    private bool _addingPending;
    private DateTimeOffset? _digestRetryAt;
    // The digest that's due couldn't reach its webhooks
    private bool _digestWaits;
    private bool _configured;
    private int _digestFailures;
    private bool _sendingDigest;
    private DateTimeOffset? _settleUntil;
    // Each reschedule's number
    private long _generation;
    private bool _enabled;
    private bool _checking;
    private bool _disposed;

    /// <param name="check">Runs a check</param>
    /// <param name="digest">Sends the digest</param>
    /// <param name="pending">Looks up the pending additions; true when some still wait for a connection</param>
    public CheckScheduler(
        TimeProvider time, IUiDispatcher ui, ILocalStateStore store, Func<Task<bool>> check, Func<Task<bool>> digest,
        Func<Task<bool>>? pending = null)
    {
        _time = time;
        _ui = ui;
        _store = store;
        _check = check;
        _digest = digest;
        _pending = pending ?? (() => Task.FromResult(false));
    }

    /// <summary>Something about the schedule or pause changed</summary>
    public event Action? Changed;

    /// <summary>A check or a network change says how the <see cref="Connection"/> is</summary>
    public event Action? ConnectionKnown;

    public bool DigestLastTry { get; private set; }

    public TimeSpan Interval { get; private set; } = DefaultInterval;

    public TimeOnly? DigestTime { get; private set; }

    /// <summary>The last check by anyone (CLI included)</summary>
    public DateTimeOffset? LastCheck { get; private set; }

    public DateTimeOffset? NextCheck { get; private set; }

    public DateTimeOffset? NextDigest { get; private set; }

    public DateTimeOffset? PausedUntil => _store.Load().PausedUntil is { } until && until > _time.GetUtcNow() ? until : null;

    public bool IsPaused => PausedUntil is not null;

    public bool IsPausedUntilResumed => PausedUntil == DateTimeOffset.MaxValue;

    public bool IsDue => LastCheck is not { } last || _time.GetUtcNow() >= last + Interval;

    public bool HasNetwork { get; private set; } = true;

    public Connection Connection =>
        !HasNetwork ? Connection.Offline : _unreachable ? Connection.Unreachable : Connection.Online;

    /// <summary>Additions only wait for a connection</summary>
    public bool HasPending
    {
        get => _hasPending;
        set
        {
            if (_hasPending != value)
            {
                _hasPending = value;
                Reschedule();
            }
        }
    }

    /// <summary>Start scheduling</summary>
    public void Start()
    {
        lock (_gate)
        {
            _enabled = true;
        }
        Reschedule();
    }

    /// <summary>Stop scheduling</summary>
    public void Stop()
    {
        lock (_gate)
        {
            _enabled = false;
        }
        Reschedule();
    }

    public void Configure(TimeSpan interval, TimeOnly? digest)
    {
        var store = _store.Load();
        if (digest is not null && ((_configured && digest != DigestTime) || store.LastDigestAt is null))
        {
            // A digest time set now starts from now, not from one already past today
            _store.Save(store with { LastDigestAt = _time.GetUtcNow() });
            _digestWaits = false;
            DigestLastTry = false;
            _digestRetryAt = null;
            _digestFailures = 0;
        }
        _configured = true;
        Interval = interval;
        DigestTime = digest;
        Reschedule();
    }

    /// <summary>A check finished</summary>
    public void Checked(DateTimeOffset at)
    {
        LastCheck = at;
        _owesCheck = false;
        Connected();
    }

    /// <summary>Something answered</summary>
    public void Connected()
    {
        _unreachable = false;
        _failures = 0;
        _retryAt = null;
        _pendingFailures = 0;
        _pendingRetryAt = null;
        if (_digestWaits)
        {
            DigestLastTry = true;
            _digestRetryAt = _time.GetUtcNow();
        }
        ConnectionKnown?.Invoke();
        Reschedule();
    }

    /// <summary>The digest reached none of its webhooks: it's still due</summary>
    public void DigestCouldNotConnect() => _digestWaits = true;

    /// <summary>A check reached nothing: it's still due</summary>
    public void CouldNotConnect()
    {
        _owesCheck = true;
        if (HasNetwork)
        {
            _unreachable = true;
            HoldOff();
        }
        ConnectionKnown?.Invoke();
        Reschedule();
    }

    public void ProxyCouldNotConnect()
    {
        if (HasNetwork)
        {
            HoldOff();
        }
        else
        {
            _owesCheck = true;
        }
        Reschedule();
    }

    public void NetworkChanged(bool available)
    {
        var returned = available && !HasNetwork;
        HasNetwork = available;
        if (returned || (available && _unreachable))
        {
            var settled = _time.GetUtcNow() + Backoff.Settle;
            _failures = 0;
            _retryAt = settled;
            _pendingFailures = 0;
            _pendingRetryAt = settled;
        }
        if (available && _digestWaits)
        {
            _digestFailures = 0;
            _digestRetryAt = _time.GetUtcNow() + Backoff.Settle;
        }
        ConnectionKnown?.Invoke();
        Reschedule();
    }

    public void PendingAdded()
    {
        HoldPending();
        Reschedule();
    }

    /// <summary>Looks up pending additions, one run at a time</summary>
    /// <param name="work">True when some still wait for a connection</param>
    public async Task RunPendingAsync(Func<Task<bool>> work)
    {
        lock (_gate)
        {
            if (_addingPending || _disposed)
            {
                return;
            }
            _addingPending = true;
        }
        var waiting = true;
        try
        {
            waiting = await work().ConfigureAwait(true);
        }
        finally
        {
            if (waiting)
            {
                HoldPending();
            }
            lock (_gate)
            {
                _addingPending = false;
            }
            Reschedule();
        }
    }

    /// <summary>What the engine last reported</summary>
    public void LastRunWas(DateTimeOffset? at)
    {
        if (at is { } when && (LastCheck is null || when > LastCheck))
        {
            LastCheck = when;
            Reschedule();
        }
    }

    public void PauseFor(TimeSpan duration) => Pause(_time.GetUtcNow() + duration);

    /// <summary>Until tomorrow, local time</summary>
    public void PauseUntilTomorrow()
    {
        var zone = _time.LocalTimeZone;
        var local = TimeZoneInfo.ConvertTime(_time.GetUtcNow(), zone);
        var midnight = local.Date.AddDays(1);
        Pause(new DateTimeOffset(midnight, zone.GetUtcOffset(midnight)));
    }

    public void PauseUntilResumed() => Pause(DateTimeOffset.MaxValue);

    public void Resume() => Pause(null);

    /// <summary>check if a digest was missed during sleep, send a missed digest</summary>
    public void SystemResumed()
    {
        _settleUntil = _time.GetUtcNow() + SettleAfterWake;
        Reschedule();
    }

    public void Dispose()
    {
        lock (_gate)
        {
            _disposed = true;
            _checkTimer?.Dispose();
            _digestTimer?.Dispose();
            _pendingTimer?.Dispose();
        }
    }

    /// <summary>The first <paramref name="time"/> in <paramref name="zone"/> after <paramref name="after"/></summary>
    public static DateTimeOffset NextOccurrence(TimeOnly time, DateTimeOffset after, TimeZoneInfo zone)
    {
        var local = TimeZoneInfo.ConvertTime(after, zone);
        var candidate = local.Date + time.ToTimeSpan();
        if (candidate <= local.DateTime)
        {
            candidate = candidate.AddDays(1);
        }
        // A time skipped by daylight saving comes an hour later that day
        if (zone.IsInvalidTime(candidate))
        {
            candidate = candidate.AddHours(1);
        }
        return new DateTimeOffset(candidate, zone.GetUtcOffset(candidate));
    }

    private void Pause(DateTimeOffset? until)
    {
        _store.Save(_store.Load() with { PausedUntil = until });
        Reschedule();
    }

    private void HoldOff() => _retryAt = _time.GetUtcNow() + Backoff.Delay(++_failures, Interval);

    private void HoldPending()
    {
        var now = _time.GetUtcNow();
        if (_pendingRetryAt is not { } retry || retry <= now)
        {
            _pendingRetryAt = now + Backoff.Delay(++_pendingFailures, Interval);
        }
    }

    private void Reschedule()
    {
        var now = _time.GetUtcNow();
        long generation;
        TimeSpan? checkWait = null;
        TimeSpan? digestWait = null;
        TimeSpan? pendingWait = null;
        lock (_gate)
        {
            if (_disposed)
            {
                return;
            }
            generation = ++_generation;
            _checkTimer?.Dispose();
            _checkTimer = null;
            _digestTimer?.Dispose();
            _digestTimer = null;
            _pendingTimer?.Dispose();
            _pendingTimer = null;
            NextCheck = null;
            NextDigest = null;

            if (_enabled)
            {
                var due = LastCheck is { } last && !_owesCheck ? last + Interval : now;
                if (_retryAt is { } retry && retry > due)
                {
                    due = retry;
                }
                if (_settleUntil is { } settle && settle > due)
                {
                    due = settle;
                }
                if (PausedUntil is { } paused && paused > due)
                {
                    due = paused;
                }
                if (due != DateTimeOffset.MaxValue && HasNetwork)
                {
                    NextCheck = due;
                    checkWait = Wait(due, now);
                }

                if (_hasPending && !_addingPending && HasNetwork)
                {
                    var next = _pendingRetryAt ?? now;
                    if (_settleUntil is { } settlePending && next < settlePending)
                    {
                        next = settlePending;
                    }
                    pendingWait = Wait(next, now);
                }

                if (DigestTime is { } digest && !_sendingDigest && (HasNetwork || !_digestWaits))
                {
                    var lastDigest = _store.Load().LastDigestAt ?? now;
                    var next = _digestRetryAt ?? NextOccurrence(digest, lastDigest, _time.LocalTimeZone);
                    if (_settleUntil is { } settleDigest && next < settleDigest)
                    {
                        next = settleDigest;
                    }
                    NextDigest = next;
                    digestWait = Wait(next, now);
                }
            }
        }
        Changed?.Invoke();
        if (checkWait is { } untilCheck)
        {
            Arm(generation, untilCheck, Job.Check);
        }
        if (digestWait is { } untilDigest)
        {
            Arm(generation, untilDigest, Job.Digest);
        }
        if (pendingWait is { } untilPending)
        {
            Arm(generation, untilPending, Job.Pending);
        }
    }

    private enum Job
    {
        Check,
        Digest,
        Pending,
    }

    private Task RunAsync(Job job) => job switch
    {
        Job.Digest => RunDigestAsync(),
        Job.Pending => RunScheduledPendingAsync(),
        _ => RunCheckAsync(),
    };

    private void Arm(long generation, TimeSpan wait, Job job)
    {
        var timer = _time.CreateTimer(
            _ => _ui.Post(() => _ = RunAsync(job)),
            null, Timeout.InfiniteTimeSpan, Timeout.InfiniteTimeSpan);
        lock (_gate)
        {
            if (generation != _generation || _disposed)
            {
                timer.Dispose();
                return;
            }
            switch (job)
            {
                case Job.Digest:
                    _digestTimer = timer;
                    break;
                case Job.Pending:
                    _pendingTimer = timer;
                    break;
                default:
                    _checkTimer = timer;
                    break;
            }
        }
        timer.Change(wait, Timeout.InfiniteTimeSpan);
    }

    private static TimeSpan Wait(DateTimeOffset due, DateTimeOffset now) => due > now ? due - now : TimeSpan.Zero;

    private async Task RunCheckAsync()
    {
        lock (_gate)
        {
            if (!_enabled || _checking || _disposed || !HasNetwork)
            {
                return;
            }
            _checking = true;
        }
        _settleUntil = null;
        bool ran;
        try
        {
            ran = await _check().ConfigureAwait(true);
        }
        catch (Exception)
        {
            ran = false;
        }
        finally
        {
            lock (_gate)
            {
                _checking = false;
            }
        }
        if (!ran && !(_retryAt > _time.GetUtcNow()))
        {
            HoldOff();
        }
        Reschedule();
    }

    private async Task RunScheduledPendingAsync()
    {
        lock (_gate)
        {
            if (!_enabled || !HasNetwork)
            {
                return;
            }
        }
        await RunPendingAsync(_pending).ConfigureAwait(true);
    }

    private async Task RunDigestAsync()
    {
        lock (_gate)
        {
            if (!_enabled || _sendingDigest || _disposed)
            {
                return;
            }
            _sendingDigest = true;
        }
        _settleUntil = null;
        bool sent;
        try
        {
            sent = await _digest().ConfigureAwait(true);
        }
        catch (Exception)
        {
            sent = false;
        }
        finally
        {
            lock (_gate)
            {
                _sendingDigest = false;
            }
        }
        if (sent)
        {
            _digestWaits = false;
            DigestLastTry = false;
            _digestFailures = 0;
            _digestRetryAt = null;
            _store.Save(_store.Load() with { LastDigestAt = _time.GetUtcNow() });
        }
        else
        {
            // Again shortly, rather than at tomorrow's time
            _digestRetryAt = _time.GetUtcNow()
                + (_digestWaits ? Backoff.Delay(++_digestFailures, Interval) : RetryAfterFailure);
        }
        Reschedule();
    }
}
