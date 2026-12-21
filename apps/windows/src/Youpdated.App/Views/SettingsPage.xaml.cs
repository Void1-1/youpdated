using System.ComponentModel;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using Windows.System;
using CommunityToolkit.WinUI.Controls;
using Youpdated.App.Platform;
using Youpdated.Core.Contract;
using Youpdated.Core.ViewModels;

namespace Youpdated.App.Views;

public sealed partial class SettingsPage : Page
{
    private bool _filling;

    public SettingsPage()
    {
        InitializeComponent();
        SourceCard.HeaderIcon = UpdateDialogs.GitHubIcon(16);
    }

    private void FillMadeBy()
    {
        MadeByPanel.Children.Clear();
        MadeByPanel.Children.Add(UpdateDialogs.Contributors(heading: false));
        MadeByPanel.Children.Add(UpdateDialogs.StarCard());
    }

    public static string WhatsNewFor(InstalledVersion version) => Text.Format("SettingsWhatsNewVersion", version.Display);

    public SettingsViewModel Settings { get; private set; } = null!;

    private FeedViewModel? _feed;

    private AppViewModel? _app;

    public static string AppVersion(InstalledVersion version) => Text.Format("SettingsVersion", version.Display);

    public static string UpdateStatus(bool watching) =>
        Text.Get(watching ? "SettingsUpdatesWatching" : "SettingsUpdatesOff");

    public static string EncryptionNote(bool encrypted) =>
        Text.Get(encrypted ? "SettingsEncryptionOn" : "SettingsEncryptionOff");

    public static string UserAgent(string? fixedAgent) => fixedAgent switch
    {
        null => Text.Get("UserAgentRotate"),
        "youpdated" => Text.Get("UserAgentYoupdated"),
        _ => fixedAgent,
    };

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        var app = (AppViewModel)e.Parameter;
        Settings = app.Settings;
        Settings.PropertyChanged += OnSettingsChanged;
        Settings.AskToConfirmUserAgent = () =>
            XamlRoot is { } root ? Dialogs.ConfirmUserAgentAsync(root) : Task.FromResult(false);
        _app = app;
        _feed = app.Feed;
        app.Icons.Changed += FillMadeBy;
        FillMadeBy();
        Bindings.Update();
        _filling = true;
        IntervalBox.Items.Clear();
        foreach (var hours in SettingsViewModel.IntervalChoices)
        {
            IntervalBox.Items.Add(new ComboBoxItem { Content = Text.Interval(hours), Tag = hours });
        }
        IntervalBox.SelectedIndex = SettingsViewModel.IntervalChoices.ToList().IndexOf(Settings.CheckIntervalHours);
        FillLockIdle();
        DigestPicker.SelectedTime = Settings.DigestTime.ToTimeSpan();
        FillView(app.Feed.View);
        DiagnosticLogSwitch.IsOn = AppLog.Enabled;
        ShowLogCard.Description = AppLog.File;
        ShowLogCard.IsEnabled = AppLog.Exists;
        ProxyBox.Items.Clear();
        foreach (var (choice, key) in new[]
        {
            (ProxyChoice.None, "ProxyNone"), (ProxyChoice.Tor, "ProxyTor"),
            (ProxyChoice.TorBrowser, "ProxyTorBrowser"), (ProxyChoice.Custom, "ProxyCustom"),
        })
        {
            ProxyBox.Items.Add(new ComboBoxItem { Content = Text.Get(key), Tag = choice });
        }
        _filling = false;
        SyncPrivacy();
        SyncNotify();
        ErrorBar.Show(NotifyErrorBar, Settings.NotifyError);
        SyncEncryptionExtra();
        LoadNotify();
    }

    private async void LoadNotify() => await Settings.LoadNotifyAsync();

    protected override void OnNavigatedFrom(NavigationEventArgs e)
    {
        Settings.PropertyChanged -= OnSettingsChanged;
        Settings.AskToConfirmUserAgent = null;
        if (_app is { } app)
        {
            app.Icons.Changed -= FillMadeBy;
        }
        base.OnNavigatedFrom(e);
    }

    private void OnSettingsChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName is nameof(SettingsViewModel.ProxyChoice) or nameof(SettingsViewModel.FastMode) or nameof(SettingsViewModel.Privacy))
        {
            SyncPrivacy();
        }
        if (e.PropertyName is nameof(SettingsViewModel.Notify))
        {
            SyncNotify();
        }
        if (e.PropertyName is nameof(SettingsViewModel.NotifyError))
        {
            ErrorBar.Show(NotifyErrorBar, Settings.NotifyError);
        }
        if (e.PropertyName is nameof(SettingsViewModel.NeedsEncryptionExtra))
        {
            SyncEncryptionExtra();
        }
        if (e.PropertyName is nameof(SettingsViewModel.HideSelfWatchSuggestions))
        {
            FillMadeBy();
        }
    }

    private void SyncEncryptionExtra() =>
        ErrorBar.Show(EncryptionExtraBar, Settings.NeedsEncryptionExtra ? Text.Get("SettingsEncryptionExtra") : null);

    private void SyncNotify()
    {
        var notify = Settings.Notify;
        WebhooksExpander.Items.Clear();
        foreach (var (hook, index) in (notify?.Webhooks ?? []).Select((hook, index) => (hook, index)))
        {
            var edit = new Button { Content = Text.Get("SettingsEdit") };
            edit.Click += async (_, _) =>
            {
                if (XamlRoot is { } root)
                {
                    await NotifyEditors.EditWebhookAsync(root, Settings, index, hook);
                }
            };
            var remove = new Button { Content = Text.Get("SettingsRemoveWebhook") };
            remove.Click += async (_, _) => await Settings.RemoveWebhookAsync(index);
            WebhooksExpander.Items.Add(new SettingsCard
            {
                Header = NotifyText.Host(hook.Url),
                Description = NotifyText.Summary(hook),
                Content = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8, Children = { edit, remove } },
            });
        }
        var any = WebhooksExpander.Items.Count > 0;
        WebhooksCard.Visibility = any ? Visibility.Collapsed : Visibility.Visible;
        WebhooksExpander.Visibility = any ? Visibility.Visible : Visibility.Collapsed;
        var command = notify?.Command;
        CommandCard.Description = command is null
            ? Text.Get("SettingsCommandNone")
            : $"{command.Run}\n{NotifyText.Rules(command.Priority, command.Digest)}";
        CommandEditButton.Content = Text.Get(command is null ? "SettingsSetCommand" : "SettingsEdit");
        CommandRemoveButton.Visibility = command is null ? Visibility.Collapsed : Visibility.Visible;
    }

    private async void OnAddWebhook(object sender, RoutedEventArgs e)
    {
        if (XamlRoot is { } root)
        {
            var before = Settings.Notify?.Webhooks.Count ?? 0;
            await NotifyEditors.EditWebhookAsync(root, Settings, null, Webhook.New());
            // Collapsed by default, but show the one just added
            if ((Settings.Notify?.Webhooks.Count ?? 0) > before)
            {
                WebhooksExpander.IsExpanded = true;
            }
        }
    }

    private async void OnEditCommand(object sender, RoutedEventArgs e)
    {
        if (XamlRoot is { } root)
        {
            await NotifyEditors.EditCommandAsync(root, Settings, Settings.Notify?.Command);
        }
    }

    private async void OnRemoveCommand(object sender, RoutedEventArgs e) => await Settings.RemoveCommandAsync();

    /// <summary>Proxy and fast mode follow the config</summary>
    private void SyncPrivacy()
    {
        _filling = true;
        var index = ProxyBox.Items.Cast<ComboBoxItem>().ToList()
            .FindIndex(item => item.Tag is ProxyChoice choice && choice == Settings.ProxyChoice);
        if (ProxyBox.SelectedIndex != index)
        {
            ProxyBox.SelectedIndex = index;
        }
        if (FastModeSwitch.IsOn != Settings.FastMode)
        {
            FastModeSwitch.IsOn = Settings.FastMode;
        }
        _filling = false;
    }

    private async void OnProxyChoice(object sender, SelectionChangedEventArgs e)
    {
        if (_filling || ProxyBox.SelectedItem is not ComboBoxItem { Tag: ProxyChoice choice } || choice == Settings.ProxyChoice)
        {
            return;
        }
        await Settings.ChooseProxyAsync(choice);
        if (choice == ProxyChoice.Custom)
        {
            ProxyAddressBox.Focus(FocusState.Programmatic);
        }
    }

    private async void OnUseProxy(object sender, RoutedEventArgs e) => await Settings.UseProxyAddressAsync();

    private async void OnProxyAddressKey(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter)
        {
            e.Handled = true;
            await Settings.UseProxyAddressAsync();
        }
    }

    private async void OnFastModeToggled(object sender, RoutedEventArgs e)
    {
        if (_filling)
        {
            return;
        }
        var on = FastModeSwitch.IsOn;
        if (on && (XamlRoot is not { } root || !await Dialogs.ConfirmFastModeAsync(root)))
        {
            SyncPrivacy();
            return;
        }
        await Settings.SetFastModeAsync(on);
        SyncPrivacy();
    }

    private async void OnEncrypt(object sender, RoutedEventArgs e)
    {
        if (XamlRoot is { } root && _app is { } app)
        {
            await Dialogs.EncryptionAsync(root, EncryptionMode.Enable, Settings.CanRemember,
                (_, fresh, remember) => app.EncryptAsync(fresh, remember));
        }
    }

    private async void OnChangePassphrase(object sender, RoutedEventArgs e)
    {
        if (XamlRoot is { } root && _app is { } app)
        {
            await Dialogs.EncryptionAsync(root, EncryptionMode.Change, canRemember: false,
                (current, fresh, _) => app.ChangePassphraseAsync(current, fresh));
        }
    }

    private async void OnDecrypt(object sender, RoutedEventArgs e)
    {
        if (XamlRoot is { } root && _app is { } app)
        {
            await Dialogs.EncryptionAsync(root, EncryptionMode.Disable, canRemember: false,
                (current, _, _) => app.DecryptAsync(current));
        }
    }

    private void OnShowConfig(object sender, RoutedEventArgs e)
    {
        if (_app?.Status?.ConfigPath is { } path)
        {
            new Shell().Reveal(path);
        }
    }

    private void FillView(ViewOptions view)
    {
        Fill(DensityBox, view.Density, [(Density.Comfortable, "DensityComfortable"), (Density.Compact, "DensityCompact")]);
        Fill(GroupByBox, view.GroupBy,
            [(GroupBy.Day, "GroupByDay"), (GroupBy.Priority, "GroupByPriority"), (GroupBy.Source, "GroupBySource"), (GroupBy.None, "GroupByNone")]);
        Fill(LowPriorityBox, view.ShowLowPriority, [(true, "LowPriorityShow"), (false, "LowPriorityHide")]);
        Fill(ReadUpdatesBox, view.ReadUpdates,
            [(ReadUpdates.Last7Days, "ReadLast7Days"), (ReadUpdates.Last30Days, "ReadLast30Days"), (ReadUpdates.All, "ReadAll"), (ReadUpdates.None, "ReadNone")]);
        Fill(TimesBox, view.Times, [(TimeStyle.Relative, "TimesRelative"), (TimeStyle.Absolute, "TimesAbsolute")]);
        PreviewsSwitch.IsOn = view.Previews;
        GroupReadSwitch.IsOn = view.GroupReadUpdates;
        GroupReadCard.IsEnabled = view.GroupBy != GroupBy.Day;
    }

    private static void Fill<T>(ComboBox box, T current, (T Value, string Key)[] choices)
    {
        box.Items.Clear();
        foreach (var (value, key) in choices)
        {
            box.Items.Add(new ComboBoxItem { Content = Text.Get(key), Tag = value });
        }
        box.SelectedIndex = Array.FindIndex(choices, choice => EqualityComparer<T>.Default.Equals(choice.Value, current));
    }

    private void OnViewChoice(object sender, SelectionChangedEventArgs e)
    {
        if (_filling || _feed is not { } feed || sender is not ComboBox { SelectedItem: ComboBoxItem { Tag: { } value } })
        {
            return;
        }
        feed.View = value switch
        {
            Density density => feed.View with { Density = density },
            GroupBy group => feed.View with { GroupBy = group },
            bool show => feed.View with { ShowLowPriority = show },
            ReadUpdates read => feed.View with { ReadUpdates = read },
            TimeStyle times => feed.View with { Times = times },
            _ => feed.View,
        };
        GroupReadCard.IsEnabled = feed.View.GroupBy != GroupBy.Day;
    }

    private void OnGroupReadToggled(object sender, RoutedEventArgs e)
    {
        if (!_filling && _feed is { } feed)
        {
            feed.View = feed.View with { GroupReadUpdates = GroupReadSwitch.IsOn };
        }
    }

    private void OnPreviewsToggled(object sender, RoutedEventArgs e)
    {
        if (!_filling && _feed is { } feed)
        {
            feed.View = feed.View with { Previews = PreviewsSwitch.IsOn };
        }
    }

    private void OnIntervalChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_filling && IntervalBox.SelectedItem is ComboBoxItem { Tag: int hours })
        {
            Settings.CheckIntervalHours = hours;
        }
    }

    private void FillLockIdle()
    {
        LockIdleBox.Items.Clear();
        var choices = AutoLock.IdleChoices.Contains(Settings.LockIdleMinutes)
            ? AutoLock.IdleChoices
            : [.. AutoLock.IdleChoices.Append(Settings.LockIdleMinutes).Order()];
        foreach (var minutes in choices)
        {
            LockIdleBox.Items.Add(new ComboBoxItem { Content = Text.IdleLimit(minutes), Tag = minutes });
        }
        LockIdleBox.SelectedIndex = choices.ToList().IndexOf(Settings.LockIdleMinutes);
    }

    private void OnLockIdleChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_filling && LockIdleBox.SelectedItem is ComboBoxItem { Tag: int minutes })
        {
            Settings.LockIdleMinutes = minutes;
        }
    }

    private void OnDigestTimeChanged(TimePicker sender, TimePickerSelectedValueChangedEventArgs args)
    {
        if (!_filling && args.NewTime is { } time)
        {
            Settings.DigestTime = TimeOnly.FromTimeSpan(time);
        }
    }

    private void OnDiagnosticLogToggled(object sender, RoutedEventArgs e)
    {
        if (_filling)
        {
            return;
        }
        AppLog.SetEnabled(DiagnosticLogSwitch.IsOn);
        if (DiagnosticLogSwitch.IsOn)
        {
            AppLog.Write($"Diagnostic log on, Youpdated {Settings.AppVersion.Display}, {Settings.EngineVersion}, Windows {Environment.OSVersion.Version}");
        }
        ShowLogCard.IsEnabled = AppLog.Exists;
    }

    private void OnShowLog(object sender, RoutedEventArgs e) => new Shell().Reveal(AppLog.File);

    private void OnWindowsNotifications(object sender, RoutedEventArgs e) => Shell.OpenSettings("ms-settings:notifications");

    private void OnStartupApps(object sender, RoutedEventArgs e) => Shell.OpenSettings("ms-settings:startupapps");

    private async void OnWhatsNew(object sender, RoutedEventArgs e)
    {
        if (XamlRoot is { } root && AppController.Current is { } controller)
        {
            await UpdateDialogs.ShowWhatsNewAsync(root, controller.App);
        }
    }

    private async void OnWelcome(object sender, RoutedEventArgs e)
    {
        if (XamlRoot is { } root && AppController.Current is { } controller && await UpdateDialogs.ShowWelcomeAsync(root, controller.App))
        {
            controller.StartFollowing();
        }
    }

    private void OnDocs(object sender, RoutedEventArgs e) => new Shell().OpenUrl(Links.Docs);

    private void OnSourceCode(object sender, RoutedEventArgs e) =>
        new Shell().OpenUrl("https://github.com/" + AppUpdate.Repository);

    private async void OnWatchSelf(object sender, RoutedEventArgs e) => await Settings.WatchSelfAsync();

    /// <summary>Clears the Run key, youpdated://, notifications, and the passphrase; optionally data too</summary>
    private async void OnRemoveFromPc(object sender, RoutedEventArgs e)
    {
        if (XamlRoot is not { } root || AppController.Current is not { } controller
            || await Dialogs.RemoveFromThisPcAsync(root) is not { } alsoData)
        {
            return;
        }
        var removed = await controller.RemoveFromThisPcAsync(alsoData);
        await Dialogs.RemovedAsync(root, AppContext.BaseDirectory, alsoData && removed);
        await controller.QuitAsync();
    }
}
