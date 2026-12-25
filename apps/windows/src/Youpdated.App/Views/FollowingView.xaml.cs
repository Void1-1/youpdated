using System.Collections.ObjectModel;
using System.ComponentModel;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Youpdated.Core.ViewModels;

namespace Youpdated.App.Views;

/// <summary>Following: watched targets by source, with filters</summary>
public sealed partial class FollowingView : UserControl
{
    private readonly ObservableCollection<object> _rows = [];
    private readonly Dictionary<string, FollowingHeader> _headers = [];
    private IReadOnlyList<AppViewModel> _apps = [];
    private ConfigsViewModel? _configs;
    private bool _refreshing;
    private bool _syncing;

    public FollowingView()
    {
        InitializeComponent();
        Repeater.ItemsSource = _rows;
    }

    /// <summary>What one config follows, or several</summary>
    public void Show(IReadOnlyList<AppViewModel> apps, ConfigsViewModel configs)
    {
        Detach();
        _apps = apps;
        _configs = configs;
        foreach (var app in apps)
        {
            app.Following.PropertyChanged += OnFollowingChanged;
            app.PropertyChanged += OnAppChanged;
        }
        _rows.Clear();
        PendingTitle.Text = Text.Get("PendingTitle").ToUpper(System.Globalization.CultureInfo.CurrentCulture);
        Refresh();
    }

    public void Detach()
    {
        foreach (var app in _apps)
        {
            app.Following.PropertyChanged -= OnFollowingChanged;
            app.PropertyChanged -= OnAppChanged;
        }
        _apps = [];
    }

    private void OnAppChanged(object? sender, PropertyChangedEventArgs args)
    {
        if (args.PropertyName == nameof(AppViewModel.Connection))
        {
            DispatcherQueue.TryEnqueue(FillPending);
        }
    }

    /// <summary>Once for several changes in a row</summary>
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

    /// <summary>Ctrl+F</summary>
    public void FocusFilter()
    {
        FilterBox.Focus(FocusState.Keyboard);
        FilterBox.SelectAll();
    }

    private void OnFollowingChanged(object? sender, PropertyChangedEventArgs args)
    {
        if (args.PropertyName is nameof(FollowingViewModel.Filter) && sender is FollowingViewModel changed)
        {
            foreach (var app in _apps)
            {
                app.Following.Filter = changed.Filter;
            }
        }
        if (args.PropertyName is nameof(FollowingViewModel.Layout) or nameof(FollowingViewModel.Filter))
        {
            RefreshSoon();
        }
        else if (args.PropertyName is nameof(FollowingViewModel.Pending) or nameof(FollowingViewModel.Resolving))
        {
            DispatcherQueue.TryEnqueue(FillPending);
        }
    }

    private void FillPending()
    {
        PendingRows.Children.Clear();
        foreach (var app in _apps)
        {
            foreach (var item in app.Following.Pending)
            {
                PendingRows.Children.Add(new PendingRowView(app, item));
            }
        }
        PendingPanel.Visibility = Bind.Show(PendingRows.Children.Count > 0 && string.IsNullOrWhiteSpace(FilterBox.Text));
    }

    private async void OnCancelAll(object sender, RoutedEventArgs e)
    {
        foreach (var app in _apps)
        {
            await app.Following.CancelPendingAsync(null);
        }
    }

    private void Refresh()
    {
        if (_apps.Count == 0 || _configs is not { } configs)
        {
            _rows.Clear();
            return;
        }
        var filter = _apps[0].Following.Filter;
        if (FilterBox.Text != filter)
        {
            _syncing = true;
            FilterBox.Text = filter;
            _syncing = false;
        }
        FillPending();
        var layout = CombinedFollowing.Of(_apps);
        if (!layout.Starred.SequenceEqual(StarredRows.Children.Select(child => ((FollowingRowView)child).Row)))
        {
            StarredRows.Children.Clear();
            foreach (var starred in layout.Starred)
            {
                StarredRows.Children.Add(new FollowingRowView { Row = starred });
            }
        }
        // Only the default config is offered it, while none has it
        SelfMissingRow.Visibility = Bind.Show(
            configs.Primary is { IsReady: true, Following.Layout.SelfMissing: true } && configs.OffersSelfWatch
            && string.IsNullOrWhiteSpace(filter) && !configs.Preferences.HideSelfWatchSuggestions);
        WatchSelfButton.Content = Text.WatchSelf(configs, Text.Get("FollowingWatchSelf/Content"));

        var wanted = new List<object>();
        foreach (var group in layout.Groups)
        {
            var title = group.Label.ToUpper(System.Globalization.CultureInfo.CurrentCulture);
            if (!_headers.TryGetValue(title, out var header))
            {
                header = _headers[title] = new FollowingHeader(title);
            }
            wanted.Add(header);
            wanted.AddRange(group);
        }
        Rows.Sync(_rows, wanted);
        NothingText.Visibility = Bind.Show(wanted.Count == 0 && layout.Starred.Count == 0);
    }

    private void OnFilterChanged(object sender, TextChangedEventArgs e)
    {
        if (_syncing)
        {
            return;
        }
        foreach (var app in _apps)
        {
            app.Following.Filter = FilterBox.Text;
        }
    }

    private async void OnWatchSelf(object sender, RoutedEventArgs e)
    {
        if (_configs is { } configs)
        {
            await configs.Primary.AnswerSelfWatchOfferAsync(watch: true);
        }
    }
}
