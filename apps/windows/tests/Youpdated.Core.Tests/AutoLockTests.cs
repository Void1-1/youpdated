using Youpdated.Core.Platform;
using Youpdated.Core.ViewModels;

namespace Youpdated.Core.Tests;

public class AutoLockTests
{
    private static readonly DateTimeOffset Start = new(2026, 10, 29, 12, 0, 0, TimeSpan.Zero);
    private static readonly TimeSpan Hour = TimeSpan.FromHours(1);

    private static TimeSpan Minutes(double minutes) => TimeSpan.FromMinutes(minutes);

    [Fact]
    public void LocksOnceUnusedForTheLimit()
    {
        var watch = new IdleWatch();
        Assert.False(watch.Look(Start, TimeSpan.Zero, Hour));
        Assert.False(watch.Look(Start + Hour - TimeSpan.FromSeconds(1), Hour - TimeSpan.FromSeconds(1), Hour));
        Assert.True(watch.Look(Start + Hour, Hour, Hour));
    }

    [Fact]
    public void InputStartsTheCountOver()
    {
        var watch = new IdleWatch();
        Assert.False(watch.Look(Start, TimeSpan.Zero, Hour));
        Assert.False(watch.Look(Start + Minutes(50), TimeSpan.Zero, Hour));
        Assert.False(watch.Look(Start + Minutes(100), Minutes(50), Hour));
        Assert.True(watch.Look(Start + Minutes(110), Minutes(60), Hour));
    }

    [Fact]
    public void AMissedWakeIsSeenFromInputAfterIt()
    {
        var watch = new IdleWatch();
        watch.Sleeping(Start, Minutes(30));
        Assert.False(watch.Look(Start + Minutes(10), Minutes(40), Hour));
        Assert.True(watch.Look(Start + Minutes(90), TimeSpan.FromSeconds(5), Hour));
        Assert.False(watch.Look(Start + Minutes(91), Minutes(1), Hour));
    }

    [Fact]
    public void WakeComparesAgainstTheLastInputBeforeSleep()
    {
        var watch = new IdleWatch();
        watch.Sleeping(Start, TimeSpan.Zero);
        Assert.False(watch.Woke(Start + Hour - TimeSpan.FromSeconds(1), Hour));
        watch.Sleeping(Start + Hour, TimeSpan.Zero);
        Assert.True(watch.Woke(Start + 2 * Hour, Hour));
        Assert.False(watch.Woke(Start + 3 * Hour, Hour));
    }

    [Fact]
    public void StoredSettingsFillInDefaults()
    {
        var path = Path.Combine(Path.GetTempPath(), $"youpdated-state-{Guid.NewGuid()}.json");
        try
        {
            File.WriteAllText(path, """{"auto_lock": {"on_screen_lock": true}}""");
            var autoLock = new LocalStateFile(path).Load().AutoLock;
            Assert.Equal(new AutoLock(OnScreenLock: true, IdleMinutes: AutoLock.DefaultIdleMinutes), autoLock);

            File.WriteAllText(path, "{}");
            Assert.Null(new LocalStateFile(path).Load().AutoLock);
        }
        finally
        {
            File.Delete(path);
        }
    }
}
