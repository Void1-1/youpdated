using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Windows.ApplicationModel.DataTransfer;
using Youpdated.Core.Platform;
using Youpdated.Core.ViewModels;

namespace Youpdated.App.Views;

public sealed partial class ConfigTabs : UserControl
{
    private const double RoomyTab = 150;

    private readonly TabView _view;
    private readonly Microsoft.UI.Xaml.Controls.Primitives.ToggleButton _combined;
    private readonly ConfigListFlyout _list;
    private ConfigsViewModel? _configs;
    private bool _syncing;
    private bool _dragging;

    public ConfigTabs()
    {
        _combined = new Microsoft.UI.Xaml.Controls.Primitives.ToggleButton
        {
            Content = new StackPanel
            {
                Orientation = Orientation.Horizontal,
                Spacing = 6,
                Children = { new FontIcon { Glyph = "\uE81E", FontSize = 14 }, new TextBlock { Text = Text.Get("Combined") } },
            },
            Margin = new Thickness(8, 7, 6, 0),
            Padding = new Thickness(10, 4, 10, 4),
            VerticalAlignment = VerticalAlignment.Center,
        };
        ToolTipService.SetToolTip(_combined, Text.Get("CombinedTip"));
        AutomationProperties.SetName(_combined, Text.Get("Combined"));
        _combined.Click += (_, _) =>
        {
            _configs?.Combine();
            Sync();
        };

        _list = new ConfigListFlyout();
        var all = new Button
        {
            Content = new FontIcon { Glyph = "\uE70D", FontSize = 12 },
            Style = (Style)Application.Current.Resources["SubtleButtonStyle"],
            Width = 32,
            Height = 24,
            Padding = new Thickness(0),
            Margin = new Thickness(0, 8, 8, 0),
            VerticalAlignment = VerticalAlignment.Center,
            Flyout = _list,
        };
        ToolTipService.SetToolTip(all, Text.Get("AllConfigs"));
        AutomationProperties.SetName(all, Text.Get("AllConfigs"));

        _view = new TabView
        {
            TabWidthMode = TabViewWidthMode.Equal,
            CloseButtonOverlayMode = TabViewCloseButtonOverlayMode.OnPointerOver,
            CanDragTabs = true,
            CanReorderTabs = true,
            AllowDropTabs = true,
            IsAddTabButtonVisible = true,
            TabStripHeader = _combined,
            TabStripFooter = all,
        };
        AutomationProperties.SetName(_view, Text.Get("ConfigsLabel"));
        _view.SelectionChanged += (_, _) =>
        {
            if (!_syncing && !_dragging && _view.SelectedItem is TabViewItem { Tag: AppViewModel app })
            {
                _configs?.Select(app);
            }
        };
        _view.TabCloseRequested += async (_, args) =>
        {
            if (args.Tab.Tag is AppViewModel app && _configs is { } configs)
            {
                await configs.CloseTabAsync(app);
            }
        };
        _view.AddTabButtonClick += (_, _) => NewConfigRequested?.Invoke();
        _view.TabDragStarting += (_, args) =>
        {
            _dragging = true;
            args.Data.RequestedOperation = DataPackageOperation.Move;
        };
        _view.TabDragCompleted += (_, args) => Dropped(args.Tab);
        SizeChanged += (_, _) => Sync();
        Content = _view;
    }

    public event Action? NewConfigRequested;

    public void Attach(ConfigsViewModel configs)
    {
        _configs = configs;
        _list.Attach(configs);
        Sync();
    }

    public void Sync()
    {
        if (_configs is not { IsOn: true } configs || _dragging)
        {
            return;
        }
        _syncing = true;
        var tabs = configs.Tabs;
        foreach (var gone in _view.TabItems.Cast<TabViewItem>().Where(item => !tabs.Contains(item.Tag)).ToList())
        {
            _view.TabItems.Remove(gone);
        }
        for (var i = 0; i < tabs.Count; i++)
        {
            var item = _view.TabItems.Cast<TabViewItem>().FirstOrDefault(each => each.Tag == tabs[i]);
            if (item is null)
            {
                item = Create(tabs[i]);
                _view.TabItems.Insert(i, item);
            }
            else if (_view.TabItems.IndexOf(item) != i)
            {
                _view.TabItems.Remove(item);
                _view.TabItems.Insert(i, item);
            }
            Fill(item, tabs[i], configs, tabs.Count);
        }
        _combined.Visibility = Bind.Show(configs.CanCombine);
        _combined.IsChecked = configs.IsCombined;
        _view.SelectedItem = configs.IsCombined ? null : _view.TabItems.Cast<TabViewItem>().FirstOrDefault(item => item.Tag == configs.Selected);
        _syncing = false;
        _list.Refresh();
    }

    private void Dropped(TabViewItem tab)
    {
        _dragging = false;
        if (_configs is { } configs && tab.Tag is AppViewModel app)
        {
            var to = _view.TabItems.IndexOf(tab);
            var tabs = configs.Tabs;
            if (to >= 0 && to < tabs.Count && tabs[to] != app)
            {
                configs.Move(app, configs.Models.ToList().IndexOf(tabs[to]));
            }
            if (ReferenceEquals(_view.SelectedItem, tab) && configs.Selected != app)
            {
                configs.Select(app);
            }
        }
        Sync();
    }

    private TabViewItem Create(AppViewModel app)
    {
        var menu = new MenuFlyout();
        menu.Opening += (_, _) => FillMenu(menu, app);
        return new TabViewItem { Tag = app, ContextFlyout = menu, HorizontalContentAlignment = HorizontalAlignment.Stretch };
    }

    private readonly Dictionary<TabViewItem, (ConfigName Name, bool Locked, string? Detail)> _filled = [];

    private void Fill(TabViewItem item, AppViewModel app, ConfigsViewModel configs, int count)
    {
        var name = app.ConfigName.Display;
        var locked = configs.IsLocked(app);
        var width = (ActualWidth - (configs.CanCombine ? 240 : 110)) / Math.Max(count, 1);
        var detail = configs.Preferences.TabDetail switch
        {
            TabDetail.Updates when app.Unread > 0 && !locked => width >= RoomyTab ? Text.Format("TabNew", app.Unread) : app.Unread.ToString(System.Globalization.CultureInfo.CurrentCulture),
            TabDetail.Count when app.Unread > 0 && !locked => app.Unread.ToString(System.Globalization.CultureInfo.CurrentCulture),
            TabDetail.Shortcut when configs.Shortcut(app) is { } digit => $"Alt+{digit}",
            _ => null,
        };
        if (_filled.TryGetValue(item, out var before) && before == (app.ConfigName, locked, detail))
        {
            return;
        }
        _filled[item] = (app.ConfigName, locked, detail);
        foreach (var gone in _filled.Keys.Where(each => !_view.TabItems.Contains(each)).ToList())
        {
            _filled.Remove(gone);
        }
        var title = new TextBlock { Text = name, TextTrimming = TextTrimming.CharacterEllipsis, VerticalAlignment = VerticalAlignment.Center };
        var header = new Grid
        {
            ColumnSpacing = 8,
            ColumnDefinitions =
            {
                new ColumnDefinition { Width = GridLength.Auto },
                new ColumnDefinition(),
                new ColumnDefinition { Width = GridLength.Auto },
            },
            Children = { ConfigBadge.Symbol(configs, app, 16), title },
        };
        Grid.SetColumn(title, 1);
        if (detail is not null)
        {
            var said = ConfigListFlyout.Caption(detail);
            Grid.SetColumn(said, 2);
            header.Children.Add(said);
        }
        item.Header = header;
        ToolTipService.SetToolTip(item, name);
        AutomationProperties.SetName(item, locked ? Text.Format("TabLocked", name) : detail is null ? name : $"{name}, {detail}");
    }

    private void FillMenu(MenuFlyout menu, AppViewModel app)
    {
        menu.Items.Clear();
        if (_configs is not { } configs)
        {
            return;
        }
        if (app.OffersLock)
        {
            var lockItem = new MenuFlyoutItem
            {
                Text = Text.Format("TabLock", app.ConfigName.Display), Icon = new FontIcon { Glyph = "\uE72E" }, IsEnabled = app.CanLock,
            };
            lockItem.Click += async (_, _) => await app.LockAsync();
            menu.Items.Add(lockItem);
            menu.Items.Add(new MenuFlyoutSeparator());
        }
        var close = new MenuFlyoutItem { Text = Text.Get("TabClose"), KeyboardAcceleratorTextOverride = "Ctrl+W" };
        close.Click += async (_, _) => await configs.CloseTabAsync(app);
        menu.Items.Add(close);
        var others = new MenuFlyoutItem { Text = Text.Get("TabCloseOthers"), IsEnabled = configs.Tabs.Count > 1 };
        others.Click += async (_, _) => await configs.CloseOthersAsync(app);
        menu.Items.Add(others);
    }
}

internal sealed partial class ConfigListFlyout : Flyout
{
    private readonly ListView _rows = new()
    {
        SelectionMode = ListViewSelectionMode.None,
        IsItemClickEnabled = true,
        CanDragItems = true,
        CanReorderItems = true,
        AllowDrop = true,
        MaxHeight = 380,
    };
    private ConfigsViewModel? _configs;
    private bool _dragging;

    public ConfigListFlyout()
    {
        Placement = Microsoft.UI.Xaml.Controls.Primitives.FlyoutPlacementMode.BottomEdgeAlignedRight;
        var note = Caption(Text.Get("ConfigsReorder"));
        note.Margin = new Thickness(12, 0, 12, 0);
        Content = new StackPanel { Width = 290, Spacing = 8, Children = { _rows, note } };
        AutomationProperties.SetName(_rows, Text.Get("AllConfigs"));
        Opening += (_, _) => Fill();
        _rows.ItemClick += (_, args) =>
        {
            if (args.ClickedItem is FrameworkElement { Tag: AppViewModel app })
            {
                Hide();
                _configs?.Select(app);
            }
        };
        _rows.DragItemsStarting += (_, _) => _dragging = true;
        _rows.DragItemsCompleted += (_, args) =>
        {
            _dragging = false;
            if (args.Items.FirstOrDefault() is FrameworkElement { Tag: AppViewModel app } row)
            {
                _configs?.Move(app, _rows.Items.IndexOf(row));
            }
            Refresh();
        };
    }

    public void Attach(ConfigsViewModel configs) => _configs = configs;

    public void Refresh()
    {
        if (IsOpen && !_dragging)
        {
            Fill();
        }
    }

    public static TextBlock Caption(string text)
    {
        var block = new TextBlock
        {
            Text = text,
            VerticalAlignment = VerticalAlignment.Center,
            Style = (Style)Application.Current.Resources["CaptionTextBlockStyle"],
        };
        Themed.Brush(block, "TextFillColorSecondaryBrush", (caption, brush) => caption.Foreground = brush);
        return block;
    }

    private void Fill()
    {
        _rows.Items.Clear();
        if (_configs is not { } configs)
        {
            return;
        }
        foreach (var app in configs.Models)
        {
            _rows.Items.Add(Row(app, configs));
        }
    }

    private Grid Row(AppViewModel app, ConfigsViewModel configs)
    {
        var open = configs.HasTab(app);
        var name = app.ConfigName.Display;
        var dot = new Microsoft.UI.Xaml.Shapes.Ellipse { Width = 6, Height = 6, Opacity = open ? 1 : 0, VerticalAlignment = VerticalAlignment.Center };
        Themed.Brush(dot, "AccentFillColorDefaultBrush", (ellipse, brush) => ellipse.Fill = brush);
        var title = new TextBlock
        {
            Text = name,
            TextTrimming = TextTrimming.CharacterEllipsis,
            VerticalAlignment = VerticalAlignment.Center,
            FontWeight = app == configs.Selected && !configs.IsCombined ? Microsoft.UI.Text.FontWeights.SemiBold : Microsoft.UI.Text.FontWeights.Normal,
        };
        var row = new Grid { Tag = app, ColumnSpacing = 8, MinHeight = 36, HorizontalAlignment = HorizontalAlignment.Stretch };
        void Add(FrameworkElement element, GridLength width)
        {
            Grid.SetColumn(element, row.ColumnDefinitions.Count);
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = width });
            row.Children.Add(element);
        }
        Add(dot, GridLength.Auto);
        Add(ConfigBadge.Symbol(configs, app, 18), GridLength.Auto);
        Add(title, new GridLength(1, GridUnitType.Star));
        if (app.Unread > 0 && !configs.IsLocked(app))
        {
            Add(Caption(Text.Format("TabNew", app.Unread)), GridLength.Auto);
        }
        if (configs.Shortcut(app) is { } digit)
        {
            Add(Caption($"Alt+{digit}"), GridLength.Auto);
        }
        var close = new Button
        {
            Content = new FontIcon { Glyph = "\uE711", FontSize = 10 },
            Style = (Style)Application.Current.Resources["SubtleButtonStyle"],
            Padding = new Thickness(6),
            Opacity = open ? 1 : 0,
            IsHitTestVisible = open,
            IsTabStop = open,
        };
        ToolTipService.SetToolTip(close, Text.Format("TabCloseNamed", name));
        AutomationProperties.SetName(close, Text.Format("TabCloseNamed", name));
        if (!open)
        {
            AutomationProperties.SetAccessibilityView(close, Microsoft.UI.Xaml.Automation.Peers.AccessibilityView.Raw);
        }
        close.Click += async (_, _) => await configs.CloseTabAsync(app);
        Add(close, GridLength.Auto);
        AutomationProperties.SetName(row,
            $"{(configs.IsLocked(app) ? Text.Format("TabLocked", name) : name)}, {Text.Get(open ? "ConfigIsOpen" : "ConfigIsClosed")}");
        var menu = new MenuFlyout();
        menu.Opening += (_, _) =>
        {
            menu.Items.Clear();
            AddMoves(menu, app, configs);
        };
        row.ContextFlyout = menu;
        return row;
    }

    public static void AddMoves(MenuFlyout menu, AppViewModel app, ConfigsViewModel configs)
    {
        var at = configs.Models.ToList().IndexOf(app);
        foreach (var (key, to) in new[] { ("MoveUp", at - 1), ("MoveDown", at + 1) })
        {
            var item = new MenuFlyoutItem { Text = Text.Get(key), IsEnabled = to >= 0 && to < configs.Models.Count };
            item.Click += (_, _) => configs.Move(app, to);
            menu.Items.Add(item);
        }
    }
}
