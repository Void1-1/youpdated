using System.ComponentModel;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using Windows.System;
using CommunityToolkit.WinUI.Controls;
using Youpdated.App.Platform;
using Youpdated.Core.Contract;
using Youpdated.Core.Engine;
using Youpdated.Core.Platform;
using Youpdated.Core.ViewModels;

namespace Youpdated.App.Views;

public sealed partial class SettingsPage : Page
{
    private bool _filling;

    public SettingsPage()
    {
        InitializeComponent();
        SourceCard.HeaderIcon = UpdateDialogs.GitHubIcon(16);
        _oneHeading.Children.Add(Heading("OnlyFor"));
        _oneHeading.Children.Add(_configPicker);
        _allHeading.Margin = new Thickness(1, 24, 0, 0);
        _closedCard.Content = _openButton;
        _openButton.Click += (_, _) =>
        {
            if (_app is { } app)
            {
                AppController.Current?.Show(AppPage.Updates, app);
            }
        };
        _configPicker.SelectionChanged += (_, _) =>
        {
            if (!_filling && _configPicker.SelectedItem is ComboBoxItem { Tag: AppViewModel app })
            {
                Attach(app);
            }
        };
        _configList.NewConfigRequested += async () =>
        {
            if (XamlRoot is { } root && await ConfigDialogs.NewConfigAsync(root, _configs) is { } made)
            {
                Attach(made);
            }
        };
        _configList.SettingsRequested += app =>
        {
            Attach(app);
            _oneHeading.StartBringIntoView(new BringIntoViewOptions { VerticalAlignmentRatio = 0 });
        };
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

    private ConfigsViewModel _configs = null!;

    private readonly ConfigSettings _configList = new();
    private readonly ComboBox _configPicker = new() { MinWidth = 160 };
    private readonly StackPanel _oneHeading = new() { Orientation = Orientation.Horizontal, Spacing = 10, Margin = new Thickness(1, 24, 0, 0) };
    private readonly TextBlock _allHeading = Heading("ForAllConfigs");
    private readonly SettingsCard _closedCard = new();
    private readonly Button _openButton = new();
    private IconCache? _icons;
    private bool? _arranged;
    private List<(AppViewModel, ConfigName)> _picks = [];
    private bool _refreshing;
    private bool _turning;

    public AppViewModel? Shown => _app;

    private static TextBlock Heading(string key) => new()
    {
        Text = Text.Get(key),
        Style = (Style)Application.Current.Resources["SubtitleTextBlockStyle"],
        VerticalAlignment = VerticalAlignment.Center,
    };

    public static Visibility ShowsAutoLock(bool offered) =>
        Bind.Show(AppController.Current?.Configs is { IsOn: true } configs ? configs.OffersLock : offered);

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
        _configs = (ConfigsViewModel)e.Parameter;
        _configs.Changed += RefreshSoon;
        _configList.Attach(_configs);
        Attach(_configs.Front);
        _ = _configs.RefreshAsync();
    }

    private void Detach()
    {
        if (_app is not { } app)
        {
            return;
        }
        Settings.PropertyChanged -= OnSettingsChanged;
        Settings.AskToConfirmUserAgent = null;
        _icons!.Changed -= FillMadeBy;
        _app = null;
    }

    private void Attach(AppViewModel app)
    {
        Detach();
        Settings = app.Settings;
        Settings.PropertyChanged += OnSettingsChanged;
        Settings.AskToConfirmUserAgent = () =>
            XamlRoot is { } root ? Dialogs.ConfirmUserAgentAsync(root) : Task.FromResult(false);
        _app = app;
        _feed = app.Feed;
        _icons = _configs.Primary.Icons;
        _icons.Changed += FillMadeBy;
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
        SyncConfigs();
        if (app.IsReady)
        {
            LoadNotify();
        }
    }

    private void RefreshSoon()
    {
        if (!_refreshing)
        {
            _refreshing = DispatcherQueue.TryEnqueue(() =>
            {
                _refreshing = false;
                if (_app is not { } app)
                {
                    return;
                }
                if (!_configs.Models.Contains(app))
                {
                    Attach(_configs.Front);
                }
                else
                {
                    SyncConfigs();
                }
            });
        }
    }

    private void Arrange(bool several)
    {
        if (_arranged == several)
        {
            return;
        }
        _arranged = several;
        Body.Children.Clear();
        foreach (var part in several
            ? new UIElement[] { PageTitle, _configList, _oneHeading, _closedCard, ConfigPart, _allHeading, ViewPart, AppPart }
            : [PageTitle, ViewPart, ConfigPart, AppPart])
        {
            Body.Children.Add(part);
        }
        ConfigCards.Children.Remove(WindowsNotificationsCard);
        AppPart.Children.Remove(WindowsNotificationsCard);
        PrivacyCards.Children.Remove(LockCards);
        AppPart.Children.Remove(LockCards);
        if (several)
        {
            AppPart.Children.Insert(0, WindowsNotificationsCard);
            AppPart.Children.Insert(1, LockCards);
        }
        else
        {
            ConfigCards.Children.Insert(ConfigCards.Children.IndexOf(NotificationsCard) + 1, WindowsNotificationsCard);
            PrivacyCards.Children.Insert(PrivacyCards.Children.IndexOf(RememberCard) + 1, LockCards);
        }
        IconsCard.Visibility = Bind.Show(several);
        IconsExpander.Visibility = Bind.Hide(several);
        CombinedCards.Visibility = Bind.Show(several);
        ConfigLine.Visibility = Bind.Show(several);
        ConfigCards.Margin = new Thickness(several ? 16 : 0, 0, 0, 0);
        if (!several)
        {
            ConfigPart.Visibility = Visibility.Visible;
        }
    }

    private void SyncConfigs()
    {
        if (_app is not { } app)
        {
            return;
        }
        var on = _configs.IsOn;
        Arrange(on);
        _filling = true;
        MultipleConfigsCard.Visibility = Bind.Show(_configs.IsAvailable);
        if (!_turning)
        {
            MultipleConfigsSwitch.IsOn = on;
        }
        var others = _configs.Configs.Where(info => info is { Exists: true, Default: false })
            .Select(info => ConfigName.Parse(info.Name)?.Display ?? info.Name).ToList();
        MultipleConfigsCard.Description = on ? Text.Get("MultipleConfigsOn")
            : others.Count == 0 ? Text.Get("MultipleConfigsNone")
            : Text.Format("MultipleConfigsOthers", Text.List(others));
        DefaultConfigCard.Visibility = Bind.Show(!on && _configs.DefaultError is not null);
        DefaultConfigCard.Description = _configs.DefaultError ?? "";
        var names = _configs.Configs.Where(info => info.Exists).Select(info => ConfigName.Parse(info.Name)).OfType<ConfigName>()
            .Append(ConfigName.Default).Distinct().Order().ToList();
        if (!names.SequenceEqual(DefaultConfigBox.Items.Select(item => (ConfigName)((ComboBoxItem)item).Tag)))
        {
            DefaultConfigBox.Items.Clear();
            foreach (var name in names)
            {
                DefaultConfigBox.Items.Add(new ComboBoxItem { Content = name.Display, Tag = name });
            }
        }

        var watching = _configs.Models.Any(model => model is { IsReady: true, Settings.WatchingSelf: true });
        UpdatesCard.Description = UpdateStatus(watching);
        WatchSelfButton.Visibility = Bind.Show(!watching && _configs.Primary is { IsReady: true, Settings.OffersWatchSelf: true });
        WatchSelfButton.Content = on
            ? Text.Format(_configs.Primary.ConfigName == ConfigName.Default ? "SelfWatchIn" : "SelfWatchInDefault", _configs.DefaultTitle)
            : Text.Get("SettingsWatchSelf/Content");
        LockCards.Visibility = ShowsAutoLock(Settings.OffersAutoLock);
        if (on)
        {
            _configList.Sync();
            var picks = _configs.Models.Select(model => (model, model.ConfigName)).ToList();
            if (!picks.SequenceEqual(_picks))
            {
                _configPicker.Items.Clear();
            }
            foreach (var model in _configPicker.Items.Count > 0 ? [] : _configs.Models)
            {
                _configPicker.Items.Add(new ComboBoxItem
                {
                    Tag = model,
                    Content = new StackPanel
                    {
                        Orientation = Orientation.Horizontal,
                        Spacing = 8,
                        Children = { new ConfigBadge(model.ConfigName, 18), new TextBlock { Text = model.ConfigName.Display } },
                    },
                });
            }
            _picks = picks;
            _configPicker.SelectedIndex = _configs.Models.ToList().IndexOf(app);
            var title = app.ConfigName.Display;
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(_configPicker, Text.Format("SettingsForNamed", title));
            ConfigLine.Background = ConfigBadge.Brush(app.ConfigName);
            var open = app.IsReady;
            ConfigPart.Visibility = Bind.Show(open);
            _closedCard.Visibility = Bind.Hide(open);
            _closedCard.Header = Text.Format(_configs.IsLocked(app) ? "ConfigLockedSettings" : "ConfigClosedSettings", title);
            _openButton.Content = Text.Format("ConfigOpenMore", title);
            Fill(TabDetailBox, _configs.Preferences.TabDetail,
                [(TabDetail.Updates, "TabDetailUpdates"), (TabDetail.Count, "TabDetailCount"),
                    (TabDetail.Shortcut, "TabDetailShortcut"), (TabDetail.None, "TabDetailNone")]);
            ShowCombinedSwitch.IsOn = _configs.Preferences.ShowsCombined;
            ContributorsAllSwitch.IsOn = _configs.FetchesContributorPictures;
            ContributorsAllCard.IsEnabled = _configs.Primary.IsReady;
        }
        _filling = false;
    }

    private void OnTabDetailChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_filling && TabDetailBox.SelectedItem is ComboBoxItem { Tag: TabDetail detail })
        {
            _configs.Preferences.TabDetail = detail;
        }
    }

    private void OnShowCombinedToggled(object sender, RoutedEventArgs e)
    {
        if (!_filling)
        {
            _configs.Preferences.ShowsCombined = ShowCombinedSwitch.IsOn;
        }
    }

    private async void OnContributorsAllToggled(object sender, RoutedEventArgs e)
    {
        if (!_filling)
        {
            await _configs.SetFetchesContributorPicturesAsync(ContributorsAllSwitch.IsOn);
        }
    }

    private async void OnMultipleConfigsToggled(object sender, RoutedEventArgs e)
    {
        if (_filling || _turning || MultipleConfigsSwitch.IsOn == _configs.IsOn)
        {
            return;
        }
        _turning = true;
        MultipleConfigsSwitch.IsEnabled = false;
        try
        {
            if (MultipleConfigsSwitch.IsOn)
            {
                await _configs.TurnOnAsync();
            }
            else if (XamlRoot is { } root)
            {
                await ConfigDialogs.TurnOffAsync(root, _configs);
            }
        }
        finally
        {
            _turning = false;
            MultipleConfigsSwitch.IsEnabled = true;
        }
        SyncConfigs();
    }

    private async void OnDefaultChosen(object sender, SelectionChangedEventArgs e)
    {
        if (_filling || DefaultConfigBox.SelectedItem is not ComboBoxItem { Tag: ConfigName name })
        {
            return;
        }
        try
        {
            await _configs.MakeDefaultAsync(name);
        }
        catch (Exception exc) when (exc is ConfigChangeException or EngineException or EngineUnavailableException or EngineExitedException)
        {
            DefaultConfigCard.Description = exc.Message;
        }
    }

    private async void LoadNotify() => await Settings.LoadNotifyAsync();

    protected override void OnNavigatedFrom(NavigationEventArgs e)
    {
        _configs.Changed -= RefreshSoon;
        Detach();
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
        if (e.PropertyName is nameof(SettingsViewModel.WatchingSelf) or nameof(SettingsViewModel.OffersWatchSelf) or nameof(SettingsViewModel.OffersAutoLock))
        {
            RefreshSoon();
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

    private async void OnWatchSelf(object sender, RoutedEventArgs e) => await _configs.Primary.Settings.WatchSelfAsync();

    /// <summary>Clears the Run key, youpdated://, notifications, and the passphrase; optionally data too</summary>
    private async void OnRemoveFromPc(object sender, RoutedEventArgs e)
    {
        if (XamlRoot is not { } root || AppController.Current is not { } controller
            || await Dialogs.RemoveFromThisPcAsync(root, _configs.HasSeveral) is not { } alsoData)
        {
            return;
        }
        var removed = await controller.RemoveFromThisPcAsync(alsoData);
        await Dialogs.RemovedAsync(root, AppContext.BaseDirectory, alsoData && removed);
        await controller.QuitAsync();
    }
}
