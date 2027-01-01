using System.ComponentModel;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Animation;
using Windows.ApplicationModel.DataTransfer;
using Windows.Graphics;
using Windows.Storage;
using Windows.Storage.Pickers;
using Windows.System;
using Youpdated.App.Views;
using Youpdated.Core.Engine;
using Youpdated.Core.Platform;
using Youpdated.Core.ViewModels;

namespace Youpdated.App;

public sealed partial class MainWindow : Window, IMainWindow
{
    // Window default and min sizes, in DIPs
    private const int DefaultWidth = 560;
    private const int DefaultHeight = 720;
    private const int MinimumWidth = 500;
    private const int MinimumHeight = 480;

    private static readonly (string Label, string Value)[] Examples =
    [
        ("ExampleGitHub", "https://github.com/godotengine/godot"),
        ("ExampleSteam", "https://store.steampowered.com/app/440/"),
        ("ExampleNpm", "https://www.npmjs.com/package/react"),
        ("ExampleYouTube", "https://www.youtube.com/@NASA"),
    ];

    private readonly ConfigsViewModel _configs;
    private readonly ProblemsFlyout _problems;
    private AppViewModel _app = null!;
    private IReadOnlyList<AppViewModel> _shown = [];
    private bool _combined;
    private bool _following;
    private bool _carrying;
    private AppViewModel? _cliApp;
    private AppViewModel? _agentApp;
    private bool _settingsOpen;

    private AppViewModel? SettingsApp => (SettingsFrame.Content as SettingsPage)?.Shown;

    private bool _checkingShown;
    private double _titleWidth = 64;
    private double _tabsWidth;

    public MainWindow(ConfigsViewModel configs)
    {
        _configs = configs;
        Open = this;
        InitializeComponent();

        SystemBackdrop = new MicaBackdrop();
        CustomTitleBar.Extend(this, AppTitleBar);
        AppWindow.SetIcon(Path.Combine(AppContext.BaseDirectory, "Assets", "Youpdated.ico"));
        if (AppWindow.Presenter is OverlappedPresenter presenter)
        {
            presenter.PreferredMinimumWidth = MinimumWidth;
            presenter.PreferredMinimumHeight = MinimumHeight;
        }

        _problems = new ProblemsFlyout(() => _shown) { Placement = Microsoft.UI.Xaml.Controls.Primitives.FlyoutPlacementMode.BottomEdgeAlignedRight };
        ProblemsButton.Flyout = _problems;
        Tabs.Attach(configs);
        Tabs.NewConfigRequested += () => _ = NewConfigAsync();
        AllLockedTitle.Text = Text.Get("AllLockedTitle");
        AllLockedBody.Text = Text.Get("AllLockedBody");
        LockedNote.Text = Text.Get("LockedNote");
        LockedBarButton.Click += async (_, _) => await UnlockAsync(_configs.LockedConfigs);
        WelcomeAdd.UseLargeField();
        FlyoutAdd.Done += () =>
        {
            AddFlyout.Hide();
            if (FlyoutAdd.App is { } target && target != _app)
            {
                _configs.Select(target);
            }
        };
        FlyoutAdd.Handover += (target, draft) => _ = CarryAsync(target, draft);
        FlyoutAdd.ImportRequested += () =>
        {
            AddFlyout.Hide();
            _ = PickAndImportAsync();
        };
        WelcomeAdd.ImportRequested += () => _ = PickAndImportAsync();
        foreach (var (label, value) in Examples)
        {
            var chip = new Button { Content = Text.Get(label), CornerRadius = new CornerRadius(14) };
            chip.Click += (_, _) => WelcomeAdd.Fill(value);
            ExampleChips.Children.Add(chip);
        }
        AddKeyboardAccelerators();
        CheckIcon.SizeChanged += (_, _) => Motion.CenterPivot(CheckIcon);

        configs.Changed += FollowSoon;
        configs.Preferences.PropertyChanged += OnPreferencesChanged;
        configs.WindowOpened();
        Root.Loaded += (_, _) =>
        {
            var scale = Root.XamlRoot.RasterizationScale;
            PlaceWindow((int)(DefaultWidth * scale), (int)(DefaultHeight * scale));
            UpdateTitleBarRegions();
            CustomTitleBar.MatchTheme(this, Root.ActualTheme);
        };
        Root.ActualThemeChanged += (_, _) => CustomTitleBar.MatchTheme(this, Root.ActualTheme);
        // The tabs move when anything beside them changes size
        foreach (var part in new FrameworkElement[] { AppTitleBar, TitleStart, ViewSwitcher, TitleActions })
        {
            part.SizeChanged += (_, _) => UpdateTitleBarRegions();
        }
        Follow();

        Closed += (_, _) =>
        {
            if (Open == this)
            {
                Open = null;
            }
            _configs.Changed -= FollowSoon;
            _configs.Preferences.PropertyChanged -= OnPreferencesChanged;
            Listen([]);
            Feed.Detach();
            Following.Detach();
            FlyoutAdd.Attach(null);
            WelcomeAdd.Attach(null);
            Dismissed?.Invoke();
        };
    }

    /// <summary>The open window</summary>
    public static MainWindow? Open { get; private set; }

    public event Action? Dismissed;

    event Action? IMainWindow.Closed
    {
        add => Dismissed += value;
        remove => Dismissed -= value;
    }

    private void OnPreferencesChanged(object? sender, PropertyChangedEventArgs args)
    {
        if (args.PropertyName == nameof(AppPreferences.HideSelfWatchSuggestions))
        {
            if (_configs.Preferences.HideSelfWatchSuggestions)
            {
                // closed without declining
                SelfWatchBar.IsOpen = false;
            }
            Following.RefreshSoon();
        }
        else if (args.PropertyName == nameof(AppPreferences.GroupsCombinedByConfig))
        {
            Feed.RefreshSoon();
        }
    }

    private void FollowSoon()
    {
        if (!_following)
        {
            _following = DispatcherQueue.TryEnqueue(() =>
            {
                _following = false;
                Follow();
            });
        }
    }

    private void Listen(IReadOnlyList<AppViewModel> shown)
    {
        foreach (var app in _shown)
        {
            app.PropertyChanged -= OnAppChanged;
            app.Problems.PropertyChanged -= OnAppChanged;
        }
        _shown = shown;
        foreach (var app in _shown)
        {
            app.PropertyChanged += OnAppChanged;
            app.Problems.PropertyChanged += OnAppChanged;
        }
    }

    public void Follow()
    {
        var (front, shown, combined) = (_configs.Front, _configs.Shown, _configs.IsCombined);
        if (_combined != combined || _app != front || !_shown.SequenceEqual(shown))
        {
            if (_app != front)
            {
                PassphraseBox.Password = "";
                UnlockError.IsOpen = false;
                RememberBox.IsChecked = front.Unlock.Remember;
                WelcomeAdd.Attach(front);
            }
            _app = front;
            _combined = combined;
            Listen(shown);
            Feed.Show(shown, _configs);
            Following.Show(shown, _configs);
        }
        else
        {
            Following.RefreshSoon();
        }
        Tabs.Sync();
        UpdateAll();
    }

    public async Task NewConfigAsync()
    {
        if (Content.XamlRoot is { } root && await ConfigDialogs.NewConfigAsync(root, _configs) is { } made)
        {
            CloseSettings();
            _configs.Select(made);
        }
    }

    private async Task UnlockAsync(IReadOnlyList<AppViewModel> apps)
    {
        if (Content.XamlRoot is { } root)
        {
            await ConfigDialogs.UnlockAsync(root, _configs, apps);
        }
    }

    private async Task CarryAsync(AppViewModel? target, AddDraft draft)
    {
        if (Content.XamlRoot is not { } root || FlyoutAdd.App is not { } from)
        {
            return;
        }
        _carrying = true;
        AddFlyout.Hide();
        try
        {
            if (target is null)
            {
                if (await ConfigDialogs.NewConfigAsync(root, _configs, new ConfigDraft.Add(draft)) is { } made)
                {
                    from.Sources.Add.Reset();
                    _configs.Select(made);
                    Follow();
                    await made.Sources.Add.RestoreAsync(draft);
                    await made.Sources.Add.AddAsync();
                    return;
                }
                FlyoutAdd.Attach(from, _configs, forNew: true);
            }
            else if (await ConfigDialogs.UnlockAsync(root, _configs, target))
            {
                from.Sources.Add.Reset();
                FlyoutAdd.Attach(target, _configs);
                _ = target.Sources.Add.RestoreAsync(draft);
            }
            else
            {
                FlyoutAdd.Attach(from, _configs);
            }
            AddFlyout.ShowAt(AddButton);
        }
        finally
        {
            _carrying = false;
        }
    }

    public void ShowPage(AppPage page)
    {
        Follow();
        switch (page)
        {
            case AppPage.Settings:
                OpenSettings();
                break;
            case AppPage.Problems:
                CloseSettings();
                if (_shown.Any(app => app.Problems.Any))
                {
                    _problems.ShowAt(ProblemsButton);
                }
                break;
            default:
                CloseSettings();
                ViewSwitcher.SelectedItem = page == AppPage.Following ? FollowingItem : UpdatesItem;
                UpdateContent();
                break;
        }
        AppWindow.Show();
        Activate();
    }

    private void PlaceWindow(int width, int height)
    {
        var area = DisplayArea.GetFromWindowId(AppWindow.Id, DisplayAreaFallback.Nearest).WorkArea;
        var bounds = new WindowBounds(AppWindow.Position.X, AppWindow.Position.Y, width, height)
            .Within(new WindowBounds(area.X, area.Y, area.Width, area.Height));
        AppWindow.MoveAndResize(new RectInt32(bounds.X, bounds.Y, bounds.Width, bounds.Height));
    }

    /// <summary><paramref name="locked"/> asks for its passphrase</summary>
    /// <param name="wasOpen">It was unlocked until now. Not when a dialog starts a closed config to unlock it</param>
    public void ShowUnlock(AppViewModel locked, bool wasOpen = false)
    {
        var wasShown = _shown.Contains(locked) || (_settingsOpen && locked == SettingsApp) || (AddFlyout.IsOpen && FlyoutAdd.App == locked);
        Follow();
        if (!wasShown && locked != _app)
        {
            return;
        }
        // On when a remembered key went stale, so it's offered again
        RememberBox.IsChecked = _app.Unlock.Remember;
        RememberBox.Visibility = _app.Settings.CanRemember ? Visibility.Visible : Visibility.Collapsed;
        if (wasOpen && locked.IsLocked)
        {
            // Locking leaves nothing from the config or history on screen: Settings, the Add flyout, and dialogs close
            _settingsOpen = false;
            if (Content.XamlRoot is { } root)
            {
                foreach (var popup in VisualTreeHelper.GetOpenPopupsForXamlRoot(root))
                {
                    if (popup.Child is ContentDialog dialog)
                    {
                        dialog.Hide();
                    }
                    else
                    {
                        popup.IsOpen = false;
                    }
                }
            }
        }
        UpdateContent();
        if (_app.IsLocked)
        {
            PassphraseBox.Focus(FocusState.Programmatic);
        }
    }

    public async Task<XamlRoot?> DialogRootAsync()
    {
        if (Content.XamlRoot is { } root)
        {
            return root;
        }
        var loaded = new TaskCompletionSource();
        void OnLoaded(object sender, RoutedEventArgs e) => loaded.TrySetResult();
        Root.Loaded += OnLoaded;
        try
        {
            await Task.WhenAny(loaded.Task, Task.Delay(TimeSpan.FromSeconds(5)));
        }
        finally
        {
            Root.Loaded -= OnLoaded;
        }
        return Content.XamlRoot;
    }

    public void ShowNotice(Notice notice) =>
        (notice == Notice.SelfWatch ? SelfWatchBar : StartMenuBar).IsOpen = true;

    /// <summary>+, Ctrl+N, paste, dropped link, or youpdated://add</summary>
    public void OpenAdd(AppViewModel? into = null)
    {
        Follow();
        var target = into ?? _app;
        if (target.IsLocked || !target.IsReady)
        {
            return;
        }
        CloseSettings();
        if (!_combined && _app.WindowState == WindowState.Welcome)
        {
            WelcomeAdd.FocusField();
            return;
        }
        ViewSwitcher.SelectedItem = UpdatesItem;
        UpdateContent();
        if (!AddFlyout.IsOpen)
        {
            FlyoutAdd.Attach(target, _configs);
            _carrying = true;
            AddFlyout.ShowAt(AddButton);
            _carrying = false;
        }
    }

    void IMainWindow.Close() => Close();

    /// <summary>Preview an import, confirm, apply</summary>
    internal async Task ImportAsync(string path)
    {
        var target = _app;
        while (Content.XamlRoot is { } root && target.IsReady)
        {
            var import = target.Sources.Import;
            await import.PreviewFileAsync(path);
            FollowInBox? into = null;
            AppViewModel? other = null;
            var moves = false;
            if (_configs.IsOn)
            {
                into = new FollowInBox();
                into.Fill(_configs, target);
                into.Chosen += chosen => (other, moves) = (chosen, true);
            }
            var agreed = await Dialogs.ImportAsync(root, import, into);
            if (agreed && !moves)
            {
                await import.ApplyAsync();
                if (target != _app)
                {
                    _configs.Select(target);
                }
            }
            import.Reset();
            if (!moves)
            {
                return;
            }
            if (other is not null)
            {
                target = other == target || await ConfigDialogs.UnlockAsync(root, _configs, other) ? other : target;
            }
            else if (await ConfigDialogs.NewConfigAsync(root, _configs, new ConfigDraft.ImportFile(path)) is { } made)
            {
                _configs.Select(made);
                await made.Sources.Import.PreviewFileAsync(path);
                await made.Sources.Import.ApplyAsync();
                made.Sources.Import.Reset();
                return;
            }
        }
    }

    private void OnAppChanged(object? sender, PropertyChangedEventArgs args) =>
        DispatcherQueue.TryEnqueue(() =>
        {
            switch (args.PropertyName)
            {
                case nameof(AppViewModel.WindowState):
                case nameof(AppViewModel.EngineFailure):
                    UpdateContent();
                    break;
                case nameof(AppViewModel.IsChecking):
                case nameof(AppViewModel.ProgressDone):
                case nameof(AppViewModel.ProgressOf):
                    UpdateChecking();
                    break;
                case nameof(AppViewModel.ShowCliNotice):
                case nameof(AppViewModel.NeedsUserAgentConfirmation):
                    UpdateBars();
                    break;
                case nameof(ProblemsViewModel.Problems):
                    UpdateProblems();
                    break;
            }
        });

    private void UpdateAll()
    {
        UpdateContent();
        UpdateChecking();
        UpdateBars();
        UpdateProblems();
    }

    private WindowState? State =>
        !_combined ? _app.WindowState
        : _shown.Count > 0 ? WindowState.Feed
        : _configs.Models.Any(app => app.IsRunning && app.WindowState == WindowState.Starting) ? WindowState.Starting
        : null;

    private void UpdateContent()
    {
        var state = State;
        AllLockedPanel.Visibility = Bind.Show(state is null && !_settingsOpen);
        LockedTitle.Text = _configs.IsOn ? Text.Format("LockedNamed", _app.ConfigName.Display) : Text.Get("LockedTitle/Text");
        LockedNote.Visibility = Bind.Show(_configs.HasSeveral);
        Tabs.Visibility = Bind.Show(_configs.IsOn && !_settingsOpen);
        var following = ViewSwitcher.SelectedItem == FollowingItem;
        StartingRing.IsActive = state == WindowState.Starting;
        StartingRing.Visibility = Bind.Show(state == WindowState.Starting && !_settingsOpen);
        LockedPanel.Visibility = Bind.Show(state == WindowState.Locked && !_settingsOpen);
        NoticeBars.Visibility = Bind.Hide(state == WindowState.Locked);
        EngineFailedPanel.Visibility = Bind.Show(state == WindowState.EngineFailed && !_settingsOpen);
        EngineFailedMessage.Text = _app.EngineFailure ?? "";
        WelcomePanel.Visibility = Bind.Show(state == WindowState.Welcome && !following && !_settingsOpen);
        Feed.Visibility = Bind.Show(state == WindowState.Feed && !following && !_settingsOpen);
        Following.Visibility = Bind.Show(state is WindowState.Feed or WindowState.Welcome && following && !_settingsOpen);
        SettingsFrame.Visibility = Bind.Show(_settingsOpen);

        // Until unlocked there's nothing to switch between
        var usable = state is WindowState.Feed or WindowState.Welcome;
        ViewSwitcher.Visibility = Bind.Show(usable && !_settingsOpen);
        TitleActions.Visibility = Bind.Show(usable && !_settingsOpen);
        BackButton.Visibility = Bind.Show(_settingsOpen);
        TitleText.Text = _settingsOpen ? Text.Get("SettingsTitleBar") : "Youpdated";
        UpdateTitleBarRegions();
    }

    private void OnRetryEngine(object sender, RoutedEventArgs e) => _app.RetryEngineCommand.Execute(null);

    private void UpdateChecking()
    {
        var checking = _shown.Where(app => app.IsChecking).ToList();
        var (done, of) = (checking.Sum(app => app.ProgressDone), checking.Sum(app => app.ProgressOf));
        CheckProgress.Visibility = Bind.Show(checking.Count > 0);
        CheckProgress.IsIndeterminate = of == 0;
        CheckProgress.Value = Bind.Progress(done, of);
        if (_checkingShown != checking.Count > 0)
        {
            _checkingShown = checking.Count > 0;
            Motion.Spin(CheckIcon, _checkingShown);
        }
    }

    private void UpdateBars()
    {
        _cliApp = _shown.FirstOrDefault(app => app.ShowCliNotice);
        _agentApp = _shown.FirstOrDefault(app => app.NeedsUserAgentConfirmation);
        CliBar.IsOpen = _cliApp is not null;
        UserAgentBar.IsOpen = _agentApp is not null;
        CliBar.Title = Named(_cliApp, Text.Get("CliNoticeBar/Title"));
        UserAgentBar.Title = Named(_agentApp, Text.Get("UserAgentBar/Title"));
        if (!_configs.OffersSelfWatch)
        {
            SelfWatchBar.IsOpen = false;
        }
        SelfWatchButton.Content = Text.WatchSelf(_configs, Text.Get("SelfWatchAdd/Content"));

        var locked = _configs.LockedConfigs;
        LockedBar.IsOpen = _combined && _shown.Count > 0 && locked.Count > 0;
        LockedBar.Visibility = Bind.Show(LockedBar.IsOpen);
        if (LockedBar.IsOpen)
        {
            LockedBar.Message = Text.Format(locked.Count == 1 ? "LockedBarOne" : "LockedBarMany", Text.List(locked));
            LockedBarButton.Content = Text.Get("UnlockMore");
        }

        string Named(AppViewModel? app, string title) => _combined && app is not null ? $"{app.ConfigName.Display}: {title}" : title;
    }

    private void UpdateProblems()
    {
        var count = _shown.Sum(app => app.Problems.Problems.Count);
        _problems.Refresh();
        ProblemsButton.Visibility = Bind.Show(count > 0);
        ProblemsBadge.Value = count;
        UpdateTitleBarRegions();
    }

    private void UpdateTitleBarRegions()
    {
        CaptionInset.Width = new GridLength(CustomTitleBar.RightInset(this, Root.XamlRoot?.RasterizationScale ?? 1));
        FitTitle();
        CustomTitleBar.SetInteractive(this, [BackButton, ViewSwitcher, ProblemsButton, CheckButton, AddButton, MoreButton]);
    }

    private void FitTitle()
    {
        const double Edge = 20;
        const double Icon = 30;
        const double Gap = 10;

        var tabs = ViewSwitcher.Visibility == Visibility.Visible;
        if (tabs && TitleText.Visibility == Visibility.Visible && TitleText.ActualWidth > 0)
        {
            _titleWidth = TitleText.ActualWidth;
        }
        // The widest seen: a column that's too narrow squeezes them
        _tabsWidth = Math.Max(_tabsWidth, ViewSwitcher.ActualWidth);

        var room = AppTitleBar.ActualWidth - CaptionInset.Width.Value - TitleActions.ActualWidth - _tabsWidth - Edge;
        TitleIcon.Visibility = Bind.Show(!_settingsOpen && (!tabs || room >= Icon));
        TitleText.Visibility = Bind.Show(!tabs || room >= Icon + Gap + _titleWidth);
    }

    // Views, Settings

    private void OnViewChanged(SelectorBar sender, SelectorBarSelectionChangedEventArgs args) => UpdateContent();

    private void OpenSettings()
    {
        if (!_settingsOpen)
        {
            _settingsOpen = true;
            NavigationTransitionInfo transition = Motion.Enabled ? new DrillInNavigationTransitionInfo() : new SuppressNavigationTransitionInfo();
            SettingsFrame.Navigate(typeof(SettingsPage), _configs, transition);
        }
        UpdateContent();
    }

    private void CloseSettings()
    {
        if (_settingsOpen)
        {
            _settingsOpen = false;
            UpdateContent();
        }
    }

    private void OnBack(object sender, RoutedEventArgs e) => CloseSettings();

    private void OnCheck(object sender, RoutedEventArgs e) => CheckNow();

    private void CheckNow()
    {
        foreach (var app in _shown)
        {
            app.CheckNowCommand.Execute(null);
        }
    }

    private void OnAddOpening(object? sender, object e)
    {
        if (_carrying)
        {
            return;
        }
        // A finished or failed add restarts
        if (_app.Sources.Add.Stage is AddStage.Added or AddStage.Failed)
        {
            _app.Sources.Add.Reset();
        }
        FlyoutAdd.Attach(_app, _configs);
    }

    private void OnAddOpened(object? sender, object e) => FlyoutAdd.FocusField();

    /// <summary>Quick View options (Group by, Filter by source, Density), Mark all read, Import a file…, Settings</summary>
    private void OnMoreOpening(object? sender, object e)
    {
        var feed = _app.Feed;
        var preferences = _configs.Preferences;
        var byConfig = _combined && preferences.GroupsCombinedByConfig;
        MoreMenu.Items.Clear();

        var groupBy = Choices("MoreGroupBy", "\uE8CB", byConfig ? null : feed.View.GroupBy,
            [(GroupBy.Day, "GroupByDay"), (GroupBy.Priority, "GroupByPriority"), (GroupBy.Source, "GroupBySource"), (GroupBy.None, "GroupByNone")],
            choice =>
            {
                if (_combined)
                {
                    preferences.GroupsCombinedByConfig = false;
                }
                feed.View = feed.View with { GroupBy = choice };
            });
        if (_combined)
        {
            var config = new RadioMenuFlyoutItem { Text = Text.Get("GroupByConfig"), GroupName = "MoreGroupBy", IsChecked = byConfig };
            config.Click += (_, _) => preferences.GroupsCombinedByConfig = true;
            groupBy.Items.Insert(0, config);
        }
        MoreMenu.Items.Add(groupBy);

        void FilterBy(string? label)
        {
            foreach (var app in _shown)
            {
                app.Feed.SourceFilter = label;
            }
        }

        var filter = new MenuFlyoutSubItem { Text = Text.Get("MoreFilter"), Icon = new FontIcon { Glyph = "\uE71C" } };
        var all = new RadioMenuFlyoutItem { Text = Text.Get("AllSources"), GroupName = "Filter", IsChecked = feed.SourceFilter is null };
        all.Click += (_, _) => FilterBy(null);
        filter.Items.Add(all);
        foreach (var label in _shown.SelectMany(app => app.Feed.Labels).Distinct().Order(StringComparer.CurrentCultureIgnoreCase))
        {
            var item = new RadioMenuFlyoutItem { Text = label, GroupName = "Filter", IsChecked = feed.SourceFilter == label };
            item.Click += (_, _) => FilterBy(label);
            filter.Items.Add(item);
        }
        MoreMenu.Items.Add(filter);

        MoreMenu.Items.Add(Choices("MoreDensity", "\uE8FD", feed.View.Density,
            [(Density.Comfortable, "DensityComfortable"), (Density.Compact, "DensityCompact")],
            choice => feed.View = feed.View with { Density = choice }));
        MoreMenu.Items.Add(new MenuFlyoutSeparator());

        var markAll = new MenuFlyoutItem { Text = Text.Get("MoreMarkAllRead"), Icon = new FontIcon { Glyph = "\uE8FB" } };
        markAll.KeyboardAcceleratorTextOverride = "Ctrl+Alt+U";
        markAll.Click += async (_, _) => await MarkAllReadAsync();
        MoreMenu.Items.Add(markAll);
        var import = new MenuFlyoutItem { Text = Text.Get("MoreImport"), Icon = new FontIcon { Glyph = "\uE8B5" } };
        import.Click += async (_, _) => await PickAndImportAsync();
        MoreMenu.Items.Add(import);
        if (_configs.IsOn)
        {
            var make = new MenuFlyoutItem { Text = Text.Get("NewConfigMore"), Icon = new FontIcon { Glyph = "\uE81E" } };
            make.Click += async (_, _) => await NewConfigAsync();
            MoreMenu.Items.Add(make);
        }
        MoreMenu.Items.Add(new MenuFlyoutSeparator());
        var settings = new MenuFlyoutItem { Text = Text.Get("MoreSettings"), Icon = new FontIcon { Glyph = "\uE713" } };
        settings.Click += (_, _) => OpenSettings();
        MoreMenu.Items.Add(settings);
        if (_configs.OffersLock)
        {
            var lockItem = new MenuFlyoutItem
            {
                Text = Text.Get(_configs.IsOn ? "TabLockAll" : "MoreLock"),
                Icon = new FontIcon { Glyph = "\uE72E" },
                KeyboardAcceleratorTextOverride = "Ctrl+Shift+L",
                IsEnabled = _configs.CanLock,
            };
            lockItem.Click += async (_, _) => await _configs.LockAllAsync();
            MoreMenu.Items.Add(lockItem);
        }
    }

    private Task MarkAllReadAsync() => Task.WhenAll(_shown.Select(app => app.Feed.MarkAllReadAsync()));

    private static MenuFlyoutSubItem Choices<T>(string title, string glyph, T? current, (T Value, string Key)[] choices, Action<T> pick)
        where T : struct, Enum
    {
        var menu = new MenuFlyoutSubItem { Text = Text.Get(title), Icon = new FontIcon { Glyph = glyph } };
        foreach (var (value, key) in choices)
        {
            var item = new RadioMenuFlyoutItem { Text = Text.Get(key), GroupName = title, IsChecked = current is { } on && EqualityComparer<T>.Default.Equals(on, value) };
            item.Click += (_, _) => pick(value);
            menu.Items.Add(item);
        }
        return menu;
    }

    /// <summary>package.json, requirements.txt, pyproject.toml, or Brewfile</summary>
    private async Task PickAndImportAsync()
    {
        var picker = new FileOpenPicker { SuggestedStartLocation = PickerLocationId.DocumentsLibrary };
        picker.FileTypeFilter.Add("*");
        // An unpackaged app's picker needs the window it belongs to
        WinRT.Interop.InitializeWithWindow.Initialize(picker, WinRT.Interop.WindowNative.GetWindowHandle(this));
        if (await picker.PickSingleFileAsync() is { } file)
        {
            await ImportAsync(file.Path);
        }
    }

    // Unlocking

    private async void OnUnlock(object sender, RoutedEventArgs e)
    {
        var app = _app;
        UnlockButton.IsEnabled = false;
        app.Unlock.Passphrase = PassphraseBox.Password;
        app.Unlock.Remember = RememberBox.IsChecked == true;
        var unlocked = await app.Unlock.UnlockAsync();
        UnlockButton.IsEnabled = true;
        if (app != _app)
        {
            return;
        }
        UnlockError.Message = app.Unlock.Error ?? "";
        UnlockError.IsOpen = !unlocked && app.Unlock.Error is not null;
        PassphraseBox.Password = "";
        if (unlocked)
        {
            RememberBox.IsChecked = false;
        }
        else
        {
            PassphraseBox.Focus(FocusState.Programmatic);
        }
    }

    private void OnPassphraseKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter)
        {
            e.Handled = true;
            OnUnlock(sender, e);
        }
    }

    private async void OnCliBarClosed(InfoBar sender, InfoBarClosedEventArgs args)
    {
        if (args.Reason == InfoBarCloseReason.CloseButton && _cliApp is { } app)
        {
            await app.DismissCliNoticeAsync();
        }
    }

    private async void OnSelfWatchAdd(object sender, RoutedEventArgs e)
    {
        SelfWatchBar.IsOpen = false;
        await _configs.Primary.AnswerSelfWatchOfferAsync(watch: true);
    }

    private async void OnConfirmUserAgent(object sender, RoutedEventArgs e)
    {
        if (_agentApp is not { } app || Content.XamlRoot is not { } root || !await Dialogs.ConfirmUserAgentAsync(root))
        {
            return;
        }
        if (await app.ConfirmUserAgentAsync() is { } problem)
        {
            UserAgentBar.Message = problem;
        }
    }

    /// <summary>Remember closing to not reshow</summary>
    private async void OnSelfWatchClosed(InfoBar sender, InfoBarClosedEventArgs args)
    {
        if (args.Reason == InfoBarCloseReason.CloseButton)
        {
            await _configs.Primary.AnswerSelfWatchOfferAsync(watch: false);
        }
    }

    private void OnStartMenuAdd(object sender, RoutedEventArgs e)
    {
        StartMenuBar.IsOpen = false;
        AppController.Current?.AddToStartMenu();
    }

    private void OnStartMenuClosed(InfoBar sender, InfoBarClosedEventArgs args)
    {
        if (args.Reason == InfoBarCloseReason.CloseButton)
        {
            _configs.Primary.StartMenuOffered();
        }
    }

    // Keyboard

    private void AddKeyboardAccelerators()
    {
        void Add(VirtualKey key, VirtualKeyModifiers modifiers, Action action)
        {
            var accelerator = new KeyboardAccelerator { Key = key, Modifiers = modifiers };
            accelerator.Invoked += (_, args) =>
            {
                args.Handled = true;
                action();
            };
            Root.KeyboardAccelerators.Add(accelerator);
        }

        // Or the whole window shows the first one, "Ctrl+R", as its tooltip
        Root.KeyboardAcceleratorPlacementMode = KeyboardAcceleratorPlacementMode.Hidden;

        Add(VirtualKey.R, VirtualKeyModifiers.Control, CheckNow);
        Add(VirtualKey.N, VirtualKeyModifiers.Control, () => OpenAdd());
        Add(VirtualKey.Number1, VirtualKeyModifiers.Control, () =>
        {
            ShowPage(AppPage.Updates);
            Feed.FocusFirstCard();
        });
        Add(VirtualKey.Number2, VirtualKeyModifiers.Control, () => ShowPage(AppPage.Following));
        Add(VirtualKey.F, VirtualKeyModifiers.Control, () =>
        {
            ShowPage(AppPage.Following);
            Following.FocusFilter();
        });
        Add(VirtualKey.U, VirtualKeyModifiers.Control | VirtualKeyModifiers.Menu, () => _ = MarkAllReadAsync());
        Add(VirtualKey.L, VirtualKeyModifiers.Control | VirtualKeyModifiers.Shift, () => _ = _configs.LockAllAsync());
        Add(VirtualKey.Escape, VirtualKeyModifiers.None, () =>
        {
            if (_settingsOpen)
            {
                CloseSettings();
            }
            else
            {
                foreach (var app in _shown)
                {
                    app.Feed.Collapse();
                }
            }
        });

        for (var digit = 1; digit <= ConfigsViewModel.Shortcuts; digit++)
        {
            var at = digit - 1;
            AddForConfigs(VirtualKey.Number0 + digit, VirtualKeyModifiers.Menu, () =>
            {
                if (_configs.Models.ElementAtOrDefault(at) is { } app)
                {
                    _configs.Select(app);
                }
            });
        }
        AddForConfigs(VirtualKey.Number0, VirtualKeyModifiers.Menu, _configs.Combine);
        AddForConfigs(VirtualKey.Tab, VirtualKeyModifiers.Control, () => _configs.Step(1));
        AddForConfigs(VirtualKey.Tab, VirtualKeyModifiers.Control | VirtualKeyModifiers.Shift, () => _configs.Step(-1));
        AddForConfigs(VirtualKey.W, VirtualKeyModifiers.Control, () => _ = _configs.CloseFrontAsync());

        void AddForConfigs(VirtualKey key, VirtualKeyModifiers modifiers, Action action) => Add(key, modifiers, () =>
        {
            if (_configs.IsOn && !_settingsOpen)
            {
                action();
            }
        });

        // Ctrl+V with a link opens Add with paste
        var paste = new KeyboardAccelerator { Key = VirtualKey.V, Modifiers = VirtualKeyModifiers.Control };
        paste.Invoked += async (_, args) =>
        {
            if (FocusManager.GetFocusedElement(Root.XamlRoot) is TextBox or PasswordBox or RichEditBox or AutoSuggestBox)
            {
                return;
            }
            args.Handled = true;
            var content = Clipboard.GetContent();
            string? text = null;
            if (content.Contains(StandardDataFormats.WebLink))
            {
                text = (await content.GetWebLinkAsync()).AbsoluteUri;
            }
            else if (content.Contains(StandardDataFormats.Text))
            {
                text = await content.GetTextAsync();
            }
            await _app.PasteAsync(text);
        };
        Root.KeyboardAccelerators.Add(paste);
    }

    // Drag to add: a link or text adds, file imports

    private void OnDragOver(object sender, DragEventArgs e)
    {
        if (e.DataView.Contains(StandardDataFormats.StorageItems))
        {
            e.AcceptedOperation = DataPackageOperation.Copy;
            e.DragUIOverride.Caption = Text.Get("DropImport");
        }
        else if (e.DataView.Contains(StandardDataFormats.WebLink) || e.DataView.Contains(StandardDataFormats.Text))
        {
            e.AcceptedOperation = DataPackageOperation.Link;
            e.DragUIOverride.Caption = Text.Get("DropAdd");
        }
    }

    private async void OnDrop(object sender, DragEventArgs e)
    {
        var deferral = e.GetDeferral();
        try
        {
            if (e.DataView.Contains(StandardDataFormats.StorageItems))
            {
                var items = await e.DataView.GetStorageItemsAsync();
                if (items.OfType<StorageFile>().FirstOrDefault() is { } file)
                {
                    await ImportAsync(file.Path);
                }
                return;
            }
            string? value = null;
            if (e.DataView.Contains(StandardDataFormats.WebLink))
            {
                value = (await e.DataView.GetWebLinkAsync()).AbsoluteUri;
            }
            else if (e.DataView.Contains(StandardDataFormats.Text))
            {
                value = await e.DataView.GetTextAsync();
            }
            if (!string.IsNullOrWhiteSpace(value))
            {
                await _app.AddAsync(value.Trim());
            }
        }
        finally
        {
            deferral.Complete();
        }
    }
}
