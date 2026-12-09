namespace Youpdated.Core.Scheduling;

/// <summary>If anything can be reached, from Windows and the last check's status. Nothing is sent to find out</summary>
public enum Connection
{
    Online,
    /// <summary>Windows has no network</summary>
    Offline,
    /// <summary>There's a network, but the last check couldn't connect to anything (a VPN, a Wi-Fi sign-in page)</summary>
    Unreachable,
}

/// <summary>When to try again after a check that didn't finish</summary>
public static class Backoff
{
    /// <summary>After a network comes back, for its address and DNS</summary>
    public static readonly TimeSpan Settle = TimeSpan.FromSeconds(5);

    private static readonly int[] Minutes = [2, 5, 15, 30, 60];

    /// <param name="failures">In a row, 1 for the first</param>
    /// <param name="interval">Between checks; the wait is never longer</param>
    public static TimeSpan Delay(int failures, TimeSpan interval)
    {
        var delay = TimeSpan.FromMinutes(Minutes[Math.Clamp(failures, 1, Minutes.Length) - 1]);
        return delay < interval ? delay : interval;
    }
}
