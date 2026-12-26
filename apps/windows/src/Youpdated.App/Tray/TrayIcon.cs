using CommunityToolkit.Mvvm.Input;
using H.NotifyIcon;
using H.NotifyIcon.Core;
using Microsoft.UI.Xaml.Controls;
using Windows.UI.ViewManagement;
using Youpdated.Core.Contract;
using Youpdated.Core.Scheduling;
using Youpdated.Core.ViewModels;

namespace Youpdated.App.Tray;

/// <summary>Notification-area icon and menu</summary>
internal sealed class TrayIcon : IDisposable
{
    private const int RowsEach = 3;

    private readonly ConfigsViewModel _configs;
    private readonly Action<AppPage, AppViewModel?> _show;
    private readonly Action _quit;
    private readonly TaskbarIcon _icon;
    private readonly UISettings _ui = new();
    private System.Drawing.Icon? _drawn;
    private bool _refreshing;
    private bool _disposed;

    public TrayIcon(ConfigsViewModel configs, Action<AppPage, AppViewModel?> show, Action quit)
    {
        _configs = configs;
        _show = show;
        _quit = quit;
        _icon = new TaskbarIcon
        {
            ContextMenuMode = ContextMenuMode.PopupMenu,
            NoLeftClickDelay = true,
            LeftClickCommand = new RelayCommand(() => _show(AppPage.Updates, null)),
        };
        _configs.Changed += OnChanged;
        // Accent and theme changes redraw the icon
        _ui.ColorValuesChanged += (_, _) => _icon.DispatcherQueue.TryEnqueue(() =>
        {
            Platform.Native.FollowSystemThemeInMenus();
            Redraw();
        });
        Redraw();
        RebuildMenu();
        _icon.ForceCreate(enablesEfficiencyMode: false);
    }

    public void Dispose()
    {
        _disposed = true;
        _configs.Changed -= OnChanged;
        _icon.Dispose();
        _drawn?.Dispose();
    }

    private AppViewModel App => _configs.Primary;

    private void OnChanged()
    {
        if (_refreshing)
        {
            return;
        }
        _refreshing = _icon.DispatcherQueue.TryEnqueue(() =>
        {
            _refreshing = false;
            if (!_disposed)
            {
                Redraw();
                RebuildMenu();
            }
        });
    }

    private void Redraw()
    {
        var accent = _ui.GetColorValue(UIColorType.Accent);
        var (state, unread) = (_configs.TrayState, _configs.Unread);
        var icon = TrayIconRenderer.Render(state, unread, System.Drawing.Color.FromArgb(accent.A, accent.R, accent.G, accent.B));
        _icon.UpdateIcon(icon);
        _drawn?.Dispose();
        _drawn = icon;
        _icon.ToolTipText = state switch
        {
            TrayState.Checking => Text.Get("TrayChecking"),
            TrayState.Locked => Text.Get("TrayLocked"),
            TrayState.Paused => Text.Get("TrayPaused"),
            TrayState.Offline => Text.Get(_configs.Models.Any(app => app.Connection == Connection.Offline) ? "TrayOffline" : "TrayNoConnection"),
            TrayState.Problems when _configs.Models.Any(app => app.NeedsUserAgentConfirmation) => Text.Get("TrayUserAgent"),
            TrayState.Problems => Text.Get("TrayProblems"),
            _ when unread > 0 => Text.NewUpdates(unread),
            _ => "Youpdated",
        };
    }

    /// <summary>The menu: what's new, Open, Check now, Pause, update info, Settings, Quit</summary>
    private void RebuildMenu()
    {
        var menu = new MenuFlyout();
        if (_configs.IsOn)
        {
            foreach (var app in _configs.Models)
            {
                AddConfig(menu, app);
            }
        }
        else
        {
            AddOnly(menu);
            menu.Items.Add(new MenuFlyoutSeparator());
        }

        menu.Items.Add(Item(Text.Get("TrayOpen"), () => _show(AppPage.Updates, null)));
        if (_configs.IsOn ? _configs.CanLock : App.OffersLock && !App.IsLocked)
        {
            var lockItem = Item(Text.Get(_configs.IsOn ? "TrayLockAll" : "TrayLock"), async () => await _configs.LockAllAsync());
            lockItem.Icon = new FontIcon { Glyph = "\uE72E" };
            lockItem.KeyboardAcceleratorTextOverride = "Ctrl+Shift+L";
            menu.Items.Add(lockItem);
        }
        var unlocked = _configs.Models.Where(app => app.IsRunning && !app.IsLocked).ToList();
        var check = Item(Text.Get(_configs.IsOn ? "TrayCheckAll" : "TrayCheckNow"), async () => await _configs.CheckAllAsync());
        check.IsEnabled = unlocked.Any(app => !app.IsChecking);
        menu.Items.Add(check);
        if (_configs.Models.Any(app => app.IsRunning && app.Scheduler.IsPaused))
        {
            menu.Items.Add(Item(Text.Get("TrayResume"), () => _configs.Pause(scheduler => scheduler.Resume())));
        }
        else
        {
            var pause = new MenuFlyoutSubItem { Text = Text.Get("TrayPause"), IsEnabled = unlocked.Count > 0 };
            pause.Items.Add(Item(Text.Get("TrayPauseHour"), () => _configs.Pause(scheduler => scheduler.PauseFor(TimeSpan.FromHours(1)))));
            pause.Items.Add(Item(Text.Get("TrayPauseTomorrow"), () => _configs.Pause(scheduler => scheduler.PauseUntilTomorrow())));
            pause.Items.Add(Item(Text.Get("TrayPauseResumed"), () => _configs.Pause(scheduler => scheduler.PauseUntilResumed())));
            menu.Items.Add(pause);
        }
        menu.Items.Add(new MenuFlyoutSeparator());

        if (_configs.AvailableUpdate is { } found)
        {
            menu.Items.Add(Item(Text.UpdateAvailable(found.Update) + "…", () => found.Model.RequestUpdate(found.Update)));
        }
        menu.Items.Add(Item(Text.Get("TraySettings"), () => _show(AppPage.Settings, null)));
        menu.Items.Add(Item(Text.Get("TrayQuit"), _quit));
        _icon.ContextFlyout = menu;
    }

    private void AddOnly(MenuFlyout menu)
    {
        if (!App.IsLocked && App.Feed.Text.ConnectionText(App.Connection) is { } connection)
        {
            menu.Items.Add(new MenuFlyoutItem { Text = connection, IsEnabled = false });
        }
        if (App.IsLocked)
        {
            menu.Items.Add(new MenuFlyoutItem { Text = Text.Get("TrayLocked"), IsEnabled = false });
            menu.Items.Add(Item(Text.Get("TrayUnlock"), () => _show(AppPage.Updates, null)));
        }
        else if (App.Unread > 0)
        {
            menu.Items.Add(new MenuFlyoutItem { Text = Text.NewUpdates(App.Unread), IsEnabled = false });
            AddItems(menu, App, App.RecentUnread);
        }
        else
        {
            menu.Items.Add(new MenuFlyoutItem { Text = Text.Get("TrayNothingNew"), IsEnabled = false });
        }
    }

    private void AddConfig(MenuFlyout menu, AppViewModel app)
    {
        var name = app.ConfigName.Display;
        if (_configs.IsLocked(app))
        {
            menu.Items.Add(new MenuFlyoutItem { Text = $"{name} · {Text.Get("TrayStateLocked")}", IsEnabled = false });
            menu.Items.Add(Item(Text.Format("TrayUnlockNamed", name), () => _show(AppPage.Updates, app)));
        }
        else if (!app.IsRunning)
        {
            menu.Items.Add(Item(Text.Format("ConfigOpenMore", name), () => _show(AppPage.Updates, app)));
        }
        else
        {
            var state = app.TrayState switch
            {
                TrayState.Checking => Text.Get("TrayStateChecking"),
                TrayState.Paused => Text.Get("TrayStatePaused"),
                TrayState.Offline => Text.Get(app.Connection == Connection.Offline ? "TrayStateOffline" : "TrayStateNoConnection"),
                TrayState.Problems => Text.Get("TrayStateProblems"),
                _ when app.Unread > 0 => Text.NewUpdates(app.Unread),
                _ => Text.Get("TrayStateNothing"),
            };
            menu.Items.Add(new MenuFlyoutItem { Text = $"{name} · {state}", IsEnabled = false });
            AddItems(menu, app, app.RecentUnread.Take(RowsEach));
            if (app.Problems.Any)
            {
                menu.Items.Add(Item(Text.Get("TrayShowProblems"), () => _show(AppPage.Problems, app)));
            }
            if (!_configs.HasTab(app))
            {
                menu.Items.Add(Item(Text.Format("ConfigOpenMore", name), () => _show(AppPage.Updates, app)));
            }
        }
        menu.Items.Add(new MenuFlyoutSeparator());
    }

    private static void AddItems(MenuFlyout menu, AppViewModel app, IEnumerable<InboxItem> items)
    {
        foreach (var item in items)
        {
            menu.Items.Add(Item($"{item.Display}\t{item.Title}", async () => await app.Inbox.OpenItemAsync(item)));
        }
    }

    private static MenuFlyoutItem Item(string text, Action click) => new() { Text = text, Command = new RelayCommand(click) };
}
