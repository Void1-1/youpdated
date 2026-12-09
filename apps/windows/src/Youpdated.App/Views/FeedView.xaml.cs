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
    private AppViewModel? _app;

    public FeedView()
    {
        InitializeComponent();
        Repeater.ItemsSource = _rows;
    }

    public void Attach(AppViewModel app)
    {
        _app = app;
        app.Feed.Text = FeedWords();
        app.Feed.PropertyChanged += OnFeedChanged;
        Refresh();
    }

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
                DispatcherQueue.TryEnqueue(Refresh);
                break;
        }
    }

    private void Refresh()
    {
        if (_app?.Feed is not { } feed)
        {
            return;
        }
        HeadingTitle.Text = feed.HeadingTitle;
        FillLine(feed.HeadingLine);

        var filter = feed.TargetFilter?.Display ?? feed.SourceFilter;
        FilterChip.Visibility = Bind.ShowText(filter);
        FilterText.Text = filter is null ? "" : Text.Format("FeedShowing", filter);

        UpdateCard.Visibility = Bind.ShowIf(feed.SelfUpdate);
        UpdateText.Text = feed.SelfUpdate is { } update ? Text.UpdateAvailable(update) : "";

        FillUpcoming(feed);
        Rows.Sync(_rows, Rows.Flatten(feed.Sections, _headers));
    }

    /// <summary>One line each. Opens its page</summary>
    private void FillUpcoming(FeedViewModel feed)
    {
        UpcomingPanel.Visibility = Bind.Show(feed.Upcoming.Count > 0);
        UpcomingTitle.Text = Text.Get("SectionUpcoming").ToUpper(System.Globalization.CultureInfo.CurrentCulture);
        UpcomingList.Children.Clear();
        foreach (var item in feed.Upcoming)
        {
            UpcomingList.Children.Add(UpcomingRow(item, feed.DueText(item)));
        }
    }

    private Button UpcomingRow(UpcomingItem item, string due)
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
        var icon = new IconView { Size = 24, Target = item.TargetKey, Display = item.Display };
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
        row.Click += (_, _) => _app?.Inbox.OpenUpcoming(item);
        return row;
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
                resume.Click += (_, _) => _app?.Resume();
                HeadingLine.Children.Add(resume);
            }
            else if (part.Kind == HeadingPartKind.Pending)
            {
                var show = new HyperlinkButton { Content = part.Text, Padding = new Thickness(0) };
                ToolTipService.SetToolTip(show, Text.Get("AddShowInFollowing"));
                show.Click += (_, _) => _app?.ShowPending();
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
        if (_app?.Connection != Core.Scheduling.Connection.Unreachable)
        {
            return Text.Get("OfflineTip");
        }
        return _app.Scheduler.NextCheck is { } next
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
        if (_app?.Feed is not { } feed || _rows.ElementAtOrDefault(args.Index) is not FeedCard card)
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
        if (_app?.Feed is { } feed)
        {
            feed.TargetFilter = null;
            feed.SourceFilter = null;
        }
    }

    private async void OnDownload(object sender, RoutedEventArgs e)
    {
        if (_app is not { } app || app.Feed.SelfUpdate is not { } update)
        {
            return;
        }
        DownloadButton.IsEnabled = false;
        try
        {
            await app.DownloadUpdateAsync(update);
        }
        catch (HttpRequestException)
        {
            // The release page has the file
            new Platform.Shell().OpenUrl(update.ReleaseUrl);
        }
        finally
        {
            DownloadButton.IsEnabled = true;
        }
    }
}
