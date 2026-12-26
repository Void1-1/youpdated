using System.Collections.Concurrent;
using Youpdated.Core.Platform;

namespace Youpdated.Core.Tests;

public sealed class SingleThread : SynchronizationContext, IUiDispatcher
{
    private readonly BlockingCollection<(SendOrPostCallback, object?)> _work = [];

    public static Task Run(Func<SingleThread, Task> test) => Task.Run(() =>
    {
        var context = new SingleThread();
        SetSynchronizationContext(context);
        try
        {
            var running = test(context);
            running.ContinueWith(_ => context._work.CompleteAdding(), TaskScheduler.Default);
            using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(20));
            try
            {
                foreach (var (callback, state) in context._work.GetConsumingEnumerable(limit.Token))
                {
                    callback(state);
                }
            }
            catch (OperationCanceledException) when (limit.IsCancellationRequested)
            {
                throw new TimeoutException("the test didn't finish");
            }
            running.GetAwaiter().GetResult();
        }
        finally
        {
            SetSynchronizationContext(null);
        }
    });

    public override void Post(SendOrPostCallback callback, object? state)
    {
        try
        {
            _work.Add((callback, state));
        }
        catch (InvalidOperationException)
        {
        }
    }

    public void Post(Action action)
    {
        if (Current == this)
        {
            action();
        }
        else
        {
            Post(_ => action(), null);
        }
    }
}
