using System.Text.Json.Serialization;

namespace Youpdated.Core.ViewModels;

/// <summary>Settings → Privacy: when an encrypted setup locks by itself. In state.json</summary>
/// <param name="OnScreenLock">When the session locks</param>
/// <param name="IdleMinutes">After this many minutes with no input to Windows, time asleep included; 0 for never</param>
public sealed record AutoLock(bool OnScreenLock = false, int IdleMinutes = AutoLock.DefaultIdleMinutes)
{
    public const int DefaultIdleMinutes = 0;

    public static readonly AutoLock Defaults = new();

    public static IReadOnlyList<int> IdleChoices { get; } = [0, 15, 60, 8 * 60, 24 * 60, 3 * 24 * 60, 7 * 24 * 60];

    [JsonIgnore]
    public TimeSpan? IdleLimit => IdleMinutes > 0 ? TimeSpan.FromMinutes(IdleMinutes) : null;
}

public sealed class IdleWatch
{
    /// <summary>The latest input seen</summary>
    private DateTimeOffset? _lastInput;

    private DateTimeOffset? _asleepSince;

    /// <param name="idle">Windows' time since the last input</param>
    /// <returns>True once unused for <paramref name="limit"/></returns>
    public bool Look(DateTimeOffset now, TimeSpan idle, TimeSpan limit)
    {
        var input = now - idle;
        if (_asleepSince is { } asleepSince)
        {
            if (input <= asleepSince)
            {
                return false;
            }
            if (Woke(now, limit))
            {
                return true;
            }
        }
        var latest = _lastInput is { } last && last > input ? last : input;
        if (now - latest < limit)
        {
            _lastInput = latest;
            return false;
        }
        _lastInput = null;
        return true;
    }

    /// <summary>Before the PC sleeps</summary>
    public void Sleeping(DateTimeOffset now, TimeSpan idle)
    {
        var input = now - idle;
        _lastInput = _lastInput is { } last && last > input ? last : input;
        _asleepSince = now;
    }

    /// <summary>After the PC wakes</summary>
    /// <returns>True if it went unused for <paramref name="limit"/></returns>
    public bool Woke(DateTimeOffset now, TimeSpan limit)
    {
        if (_asleepSince is null)
        {
            return false;
        }
        _asleepSince = null;
        if (_lastInput is not { } last || now - last < limit)
        {
            return false;
        }
        _lastInput = null;
        return true;
    }
}
