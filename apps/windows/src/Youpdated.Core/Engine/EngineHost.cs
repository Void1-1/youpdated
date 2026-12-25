using System.Text.Json.Nodes;
using System.Text.Json.Serialization.Metadata;
using Youpdated.Core.Contract;

namespace Youpdated.Core.Engine;

public enum EngineState
{
    Stopped,
    Starting,
    Running,
    /// <summary>Crashed or failed to start</summary>
    Restarting,
    /// <summary>Uses another major contract</summary>
    Incompatible,
}

/// <summary>Owns the engine process</summary>
public sealed class EngineHost : IEngineChannel, IAsyncDisposable
{
    private static readonly TimeSpan[] Backoff =
    [
        TimeSpan.FromSeconds(1), TimeSpan.FromSeconds(2), TimeSpan.FromSeconds(5),
        TimeSpan.FromSeconds(15), TimeSpan.FromSeconds(30), TimeSpan.FromMinutes(1), TimeSpan.FromMinutes(5),
    ];

    // A process that lived this long counts as healthy
    private static readonly TimeSpan Healthy = TimeSpan.FromMinutes(2);

    private static readonly TimeSpan HelloTimeout = TimeSpan.FromSeconds(30);

    private readonly Func<IEngineTransport> _launch;
    private readonly ClientInfo _client;
    private readonly TimeProvider _time;
    private readonly Action<string>? _log;
    private readonly object _gate = new();
    private EngineConnection? _connection;
    private CancellationTokenSource? _restart;
    private int _failures;
    private int _stops;
    private EngineConnection? _starting;
    private Task _stopped = Task.CompletedTask;

    public EngineHost(Func<IEngineTransport> launch, ClientInfo client, TimeProvider time, Action<string>? log = null)
    {
        _launch = launch;
        _client = client;
        _time = time;
        _log = log;
    }

    public event Action<ProgressEvent>? Progress;

    public event Action<TargetKey>? IconArrived;

    /// <summary>A process answered <c>hello</c>; the app re-syncs (status, unlock)</summary>
    public event Action<HelloReply>? Started;

    /// <summary>The engine crashed or couldn't start</summary>
    public event Action<Problem>? Crashed;

    public event Action<EngineState>? StateChanged;

    public EngineState State { get; private set; }

    public HelloReply? Hello { get; private set; }

    /// <summary>When the next restart is due, while <see cref="State"/> is Restarting</summary>
    public DateTimeOffset? RestartAt { get; private set; }

    public async Task StartAsync(CancellationToken cancellationToken = default)
    {
        int before;
        Task stopped;
        lock (_gate)
        {
            if (State is EngineState.Starting or EngineState.Running)
            {
                return;
            }
            State = EngineState.Starting;
            before = _stops;
            stopped = _stopped;
        }
        StateChanged?.Invoke(EngineState.Starting);
        await stopped.ConfigureAwait(false);

        EngineConnection? connection = null;
        try
        {
            lock (_gate)
            {
                if (_stops != before)
                {
                    return;
                }
                connection = _starting = new EngineConnection(_launch(), _log);
            }
            connection.Progress += OnProgress;
            connection.IconArrived += OnIconArrived;
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            timeout.CancelAfter(HelloTimeout);
            var client = new EngineClient(connection);
            var hello = await client.HelloAsync(_client, timeout.Token).ConfigureAwait(false);
            if (hello.Contract != EngineConnection.ContractVersion)
            {
                throw new EngineIncompatibleException(hello.Contract);
            }

            var startedAt = _time.GetUtcNow();
            lock (_gate)
            {
                if (_stops != before)
                {
                    return;
                }
                _connection = connection;
                _starting = null;
                Hello = hello;
                State = EngineState.Running;
            }
            _ = WatchAsync(connection, startedAt, before);
            StateChanged?.Invoke(EngineState.Running);
            Started?.Invoke(hello);
        }
        catch (EngineIncompatibleException exc)
        {
            if (connection is not null && TakeStarting(connection))
            {
                await ShutdownQuietlyAsync(connection).ConfigureAwait(false);
            }
            if (!SetState(EngineState.Incompatible, before))
            {
                return;
            }
            Crashed?.Invoke(new Problem(Problem.EngineKind, "engine", "-", exc.Message, null));
        }
        catch (Exception exc) when (exc is not OperationCanceledException || !cancellationToken.IsCancellationRequested)
        {
            if (connection is not null && TakeStarting(connection))
            {
                connection.Transport.Kill();
                await connection.DisposeAsync().ConfigureAwait(false);
            }
            Failed(exc is OperationCanceledException ? "The Youpdated engine didn't answer." : exc.Message, null, before);
        }
    }

    private bool TakeStarting(EngineConnection connection)
    {
        lock (_gate)
        {
            if (_starting != connection)
            {
                return false;
            }
            _starting = null;
            return true;
        }
    }

    /// <summary>"Try again": starts now instead of waiting out the backoff</summary>
    public Task RetryNowAsync()
    {
        lock (_gate)
        {
            if (State != EngineState.Restarting)
            {
                return Task.CompletedTask;
            }
            _restart?.Cancel();
            RestartAt = null;
            State = EngineState.Stopped;
        }
        return StartAsync(CancellationToken.None);
    }

    /// <summary>Send <c>shutdown</c>, then stop, until the next <see cref="StartAsync"/></summary>
    public Task StopAsync()
    {
        Task stopped;
        lock (_gate)
        {
            _stops++;
            _restart?.Cancel();
            RestartAt = null;
            var (connection, starting) = (_connection, _starting);
            _connection = null;
            _starting = null;
            Hello = null;
            State = EngineState.Stopped;
            stopped = _stopped = EndAsync(_stopped, connection, starting);
        }
        StateChanged?.Invoke(EngineState.Stopped);
        return stopped;
    }

    private static async Task EndAsync(Task before, EngineConnection? connection, EngineConnection? starting)
    {
        await Task.Yield();
        if (starting is not null)
        {
            starting.Transport.Kill();
            await starting.DisposeAsync().ConfigureAwait(false);
        }
        if (connection is not null)
        {
            await ShutdownQuietlyAsync(connection).ConfigureAwait(false);
        }
        await before.ConfigureAwait(false);
    }

    public Task<T> SendAsync<T>(
        string op, JsonObject? parameters, JsonTypeInfo<T> reply, CancellationToken cancellationToken = default)
    {
        EngineConnection? connection;
        lock (_gate)
        {
            connection = _connection;
        }
        if (connection is null)
        {
            return Task.FromException<T>(new EngineUnavailableException(State switch
            {
                EngineState.Incompatible => "This Youpdated engine can't be used with this app.",
                EngineState.Restarting => "The Youpdated engine is restarting.",
                _ => "The Youpdated engine isn't running.",
            }));
        }
        return connection.SendAsync(op, parameters, reply, cancellationToken);
    }

    public async ValueTask DisposeAsync() => await StopAsync().ConfigureAwait(false);

    private void OnProgress(ProgressEvent progress) => Progress?.Invoke(progress);

    private void OnIconArrived(TargetKey target) => IconArrived?.Invoke(target);

    private async Task WatchAsync(EngineConnection connection, DateTimeOffset startedAt, int before)
    {
        var exit = await connection.Closed.ConfigureAwait(false);
        connection.Progress -= OnProgress;
        connection.IconArrived -= OnIconArrived;
        lock (_gate)
        {
            if (_connection != connection)
            {
                return;
            }
            _connection = null;
            if (_time.GetUtcNow() - startedAt >= Healthy)
            {
                _failures = 0;
            }
        }
        await connection.DisposeAsync().ConfigureAwait(false);
        var message = exit.ExitCode is { } code
            ? $"The Youpdated engine stopped unexpectedly (exit code {code})."
            : "The Youpdated engine stopped unexpectedly.";
        Failed(message, exit.StderrTail, before);
    }

    private void Failed(string message, string? stderr, int before)
    {
        TimeSpan delay;
        CancellationTokenSource restart;
        lock (_gate)
        {
            if (_stops != before)
            {
                return;
            }
            delay = Backoff[Math.Min(_failures, Backoff.Length - 1)];
            _failures++;
            _restart?.Dispose();
            restart = _restart = new CancellationTokenSource();
            RestartAt = _time.GetUtcNow() + delay;
        }
        var detail = string.IsNullOrWhiteSpace(stderr) ? message : $"{message}\n{LastLines(stderr, 5)}";
        _log?.Invoke($"{message} Restarting in {delay.TotalSeconds:0}s.");
        if (!SetState(EngineState.Restarting, before))
        {
            return;
        }
        Crashed?.Invoke(new Problem(Problem.EngineKind, "engine", "-", detail, null));
        _ = RestartAfterAsync(delay, before, restart.Token);
    }

    private async Task RestartAfterAsync(TimeSpan delay, int before, CancellationToken cancellationToken)
    {
        try
        {
            await Task.Delay(delay, _time, cancellationToken).ConfigureAwait(false);
        }
        catch (OperationCanceledException)
        {
            return;
        }
        lock (_gate)
        {
            if (_stops != before)
            {
                return;
            }
            RestartAt = null;
            State = EngineState.Stopped;
        }
        await StartAsync(CancellationToken.None).ConfigureAwait(false);
    }

    private static async Task ShutdownQuietlyAsync(EngineConnection connection)
    {
        try
        {
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(3));
            await new EngineClient(connection).ShutdownAsync(timeout.Token).ConfigureAwait(false);
        }
        catch (Exception)
        {
            // Gone already, or not answering: disposing closes stdin, then kills
        }
        await connection.DisposeAsync().ConfigureAwait(false);
    }

    private bool SetState(EngineState state, int before)
    {
        lock (_gate)
        {
            if (_stops != before)
            {
                return false;
            }
            State = state;
        }
        StateChanged?.Invoke(state);
        return true;
    }

    private static string LastLines(string text, int count)
    {
        var lines = text.Split('\n', StringSplitOptions.RemoveEmptyEntries);
        return string.Join('\n', lines.TakeLast(count));
    }
}
