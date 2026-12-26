using System.Collections.ObjectModel;
using System.ComponentModel;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Youpdated.Core.Contract;
using Youpdated.Core.ViewModels;

namespace Youpdated.App.Views;

/// <summary>Updates: "Since …", the self-update card, then card sections</summary>
public sealed partial class FeedView : UserControl
{
    private const double TopSlack = 48;

    private readonly ObservableCollection<object> _rows = [];
    private readonly Dictionary<string, FeedHeader> _headers = [];
    private IReadOnlyList<AppViewModel> _apps = [];
    private ConfigsViewModel? _configs;
    private CombinedFeed? _feed;
    private bool _refreshing;

    public FeedView()
    {
        InitializeComponent();
        Repeater.ItemsSource = _rows;
    }

    public void Show(IReadOnlyList<AppViewModel> apps, ConfigsViewModel configs)
    {
        Detach();
        _apps = apps;
        _configs = configs;
        foreach (var app in apps)
        {
            app.Feed.PropertyChanged += OnFeedChanged;
        }
        _rows.Clear();
        Scroller.ChangeView(null, 0, null, disableAnimation: true);
        Refresh();
    }

    public void Detach()
    {
        foreach (var app in _apps)
        {
            app.Feed.PropertyChanged -= OnFeedChanged;
        }
        _apps = [];
    }

    private bool IsCombined => _configs?.IsCombined == true;

    /// <summary>The translated words the heading uses</summary>
    public static FeedText FeedWords() => new()
    {
        Culture = System.Globalization.CultureInfo.CurrentCulture,
        NewUpdatesOne = Text.Get("NewUpdatesOne"),
        NewUpdatesMany = Text.Get("NewUpdatesMany"),
        UpToDate = Text.Get("UpToDate"),
        SinceThisMorning = Text.Get("SinceThisMorning"),
        SinceThisAfternoon = Text.Get("SinceThisAfternoon"),
        SinceThisEvening = Text.Get("SinceThisEvening"),
        SinceYesterday = Text.Get("SinceYesterday"),
        SinceDay = Text.Get("SinceDay"),
        Checked = Text.Get("CheckedAt"),
        NotChecked = Text.Get("NotChecked"),
        CheckingStarted = Text.Get("CheckingStarted"),
        CheckingProgress = Text.Get("CheckingProgress"),
        PausedUntil = Text.Get("PausedUntil"),
        Paused = Text.Get("PausedIndefinitely"),
        Offline = Text.Get("Offline"),
        NoConnection = Text.Get("NoConnection"),
        Pending = Text.Get("PendingCount"),
        Separator = " · ",
        DueUnknown = Text.Get("DueUnknown"),
        DueNow = Text.Get("DueNow"),
        DueLaterToday = Text.Get("DueLaterToday"),
        DueTomorrow = Text.Get("DueTomorrow"),
        DueDay = Text.Get("DueDay"),
    };

    /// <summary>Behind the cards, for hover shadows</summary>
    public UIElement ShadowSurface => ShadowReceiver;

    public void FocusFirstCard()
    {
        for (var i = 0; i < _rows.Count; i++)
        {
            if (_rows[i] is FeedCard && Repeater.TryGetElement(i) is Control card)
            {
                card.Focus(FocusState.Keyboard);
                return;
            }
        }
    }

    private void OnFeedChanged(object? sender, PropertyChangedEventArgs args)
    {
        switch (args.PropertyName)
        {
            case nameof(FeedViewModel.Sections):
            case nameof(FeedViewModel.SelfUpdate):
            case nameof(FeedViewModel.Upcoming):
            case nameof(FeedViewModel.HeadingTitle):
            case nameof(FeedViewModel.HeadingLine):
            case nameof(FeedViewModel.View):
            case nameof(FeedViewModel.TargetFilter):
            case nameof(FeedViewModel.SourceFilter):
                RefreshSoon();
                break;
        }
    }

    public void RefreshSoon()
    {
        if (_refreshing)
        {
            return;
        }
        _refreshing = DispatcherQueue.TryEnqueue(() =>
        {
            _refreshing = false;
            Refresh();
        });
    }

    private void Refresh()
    {
        if (_apps.Count == 0 || _configs is not { } configs)
        {
            _rows.Clear();
            return;
        }
        var feed = _feed = CombinedFeed.Of(_apps, IsCombined && configs.Preferences.GroupsCombinedByConfig);
        var text = _apps[0].Feed.Text;
        HeadingTitle.Text = feed.Heading?.Title(text) ?? "";
        FillLine(feed.Heading?.Line(text) ?? []);

        var filter = feed.Filtered?.Feed.TargetFilter?.Display ?? _apps[0].Feed.SourceFilter;
        FilterChip.Visibility = Bind.ShowText(filter);
        FilterText.Text = filter is null ? "" : Text.Format("FeedShowing", filter);

        UpdateCard.Visibility = Bind.Show(feed.SelfUpdate is not null);
        UpdateText.Text = feed.SelfUpdate is { } update ? Text.UpdateAvailable(update.Update) : "";

        FillUpcoming(feed.Upcoming);
        foreach (var section in feed.Sections)
        {
            foreach (var card in section)
            {
                card.ShowsConfig = IsCombined && section.App is null;
            }
        }
        Rows.Sync(_rows, Rows.Flatten(feed.Sections, _headers));
    }

    /// <summary>One line each. Opens its page</summary>
    private void FillUpcoming(IReadOnlyList<CombinedUpcoming> upcoming)
    {
        UpcomingPanel.Visibility = Bind.Show(upcoming.Count > 0);
        UpcomingTitle.Text = Text.Get("SectionUpcoming").ToUpper(System.Globalization.CultureInfo.CurrentCulture);
        UpcomingList.Children.Clear();
        foreach (var (app, item) in upcoming)
        {
            UpcomingList.Children.Add(UpcomingRow(app, item, app.Feed.DueText(item)));
        }
    }

    private Grid UpcomingRow(AppViewModel app, UpcomingItem item, string due)
    {
        var name = new TextBlock { Text = item.Display, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold, TextTrimming = TextTrimming.CharacterEllipsis };
        var title = Secondary(item.Title);
        title.TextTrimming = TextTrimming.CharacterEllipsis;
        var when = Secondary(due);
        when.Style = (Style)Application.Current.Resources["CaptionTextBlockStyle"];
        when.VerticalAlignment = VerticalAlignment.Center;
        var line = new Grid
        {
            ColumnSpacing = 10,
            ColumnDefinitions =
            {
                new ColumnDefinition { Width = GridLength.Auto },
                new ColumnDefinition { Width = GridLength.Auto },
                new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) },
                new ColumnDefinition { Width = GridLength.Auto },
            },
        };
        var icon = new IconView { Size = 24, App = app, Target = item.TargetKey, Display = item.Display };
        foreach (var (element, column) in new (FrameworkElement, int)[] { (icon, 0), (name, 1), (title, 2), (when, 3) })
        {
            element.VerticalAlignment = VerticalAlignment.Center;
            Grid.SetColumn(element, column);
            line.Children.Add(element);
        }
        var row = new Button
        {
            Content = line,
            Style = (Style)Application.Current.Resources["SubtleButtonStyle"],
            HorizontalAlignment = HorizontalAlignment.Stretch,
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
            Padding = new Thickness(12, 6, 12, 6),
        };
        ToolTipService.SetToolTip(row, item.Due is { } at
            ? TimeZoneInfo.ConvertTime(at, TimeZoneInfo.Local).ToString("f", System.Globalization.CultureInfo.CurrentCulture)
            : Text.Get("UpcomingOpenTip"));
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(row, $"{item.Display}, {item.Title}, {due}");
        row.Click += (_, _) => app.Inbox.OpenUpcoming(item);
        var whole = new Grid
        {
            ColumnDefinitions = { new ColumnDefinition(), new ColumnDefinition { Width = GridLength.Auto } },
            Children = { row },
        };
        if (IsCombined)
        {
            var badge = new ConfigBadgeButton { App = app };
            Grid.SetColumn(badge, 1);
            whole.Children.Add(badge);
        }
        return whole;
    }

    private void FillLine(IReadOnlyList<HeadingPart> parts)
    {
        HeadingLine.Children.Clear();
        for (var i = 0; i < parts.Count; i++)
        {
            if (i > 0)
            {
                // Margins, not spaces: a TextBlock leaves its trailing space out of its width
                var dot = Secondary("·");
                dot.Margin = new Thickness(5, 0, 5, 0);
                HeadingLine.Children.Add(dot);
            }
            var part = parts[i];
            if (part.Kind == HeadingPartKind.Paused)
            {
                var resume = new HyperlinkButton { Content = part.Text, Padding = new Thickness(0) };
                ToolTipService.SetToolTip(resume, Text.Get("PausedResumeTip"));
                resume.Click += (_, _) => _configs?.Pause(scheduler => scheduler.Resume());
                HeadingLine.Children.Add(resume);
            }
            else if (part.Kind == HeadingPartKind.Pending)
            {
                var show = new HyperlinkButton { Content = part.Text, Padding = new Thickness(0) };
                ToolTipService.SetToolTip(show, Text.Get("AddShowInFollowing"));
                show.Click += (_, _) => _apps.FirstOrDefault(app => app.Sources.Pending.Count > 0)?.ShowPending();
                HeadingLine.Children.Add(show);
            }
            else if (part.Kind == HeadingPartKind.Connection)
            {
                var connection = Secondary(part.Text);
                ToolTipService.SetToolTip(connection, ConnectionTip());
                HeadingLine.Children.Add(connection);
            }
            else
            {
                HeadingLine.Children.Add(Secondary(part.Text));
            }
        }
    }

    private string ConnectionTip()
    {
        if (_apps.FirstOrDefault(app => app.Connection == Core.Scheduling.Connection.Unreachable) is not { } unreachable)
        {
            return Text.Get("OfflineTip");
        }
        return unreachable.Scheduler.NextCheck is { } next
            ? Text.Format("NoConnectionRetryTip", next.ToLocalTime().ToString("t", System.Globalization.CultureInfo.CurrentCulture))
            : Text.Get("NoConnectionTip");
    }

    private static TextBlock Secondary(string text)
    {
        var block = new TextBlock { Text = text };
        Themed.Brush(block, "TextFillColorSecondaryBrush", (b, brush) => b.Foreground = brush);
        return block;
    }

    private void OnElementPrepared(ItemsRepeater sender, ItemsRepeaterElementPreparedEventArgs args)
    {
        if (_rows.ElementAtOrDefault(args.Index) is not FeedCard { App.Feed: { } feed } card)
        {
            return;
        }
        // Once per check, only when not scrolled down
        if (feed.NewCards.Contains(card.Key) && Scroller.VerticalOffset <= TopSlack)
        {
            Motion.SlideIn(args.Element);
        }
    }

    private void OnClearFilter(object sender, RoutedEventArgs e)
    {
        foreach (var app in _apps)
        {
            app.Feed.TargetFilter = null;
            app.Feed.SourceFilter = null;
        }
    }

    /// <summary>Software Update: the notes, then Install and Restart</summary>
    private void OnDownload(object sender, RoutedEventArgs e)
    {
        if (_feed?.SelfUpdate is { } update)
        {
            update.App.RequestUpdate(update.Update);
        }
    }
}
