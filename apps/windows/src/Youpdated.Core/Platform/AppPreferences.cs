using CommunityToolkit.Mvvm.ComponentModel;
using Youpdated.Core.ViewModels;

namespace Youpdated.Core.Platform;

public enum TabDetail
{
    Updates,
    Count,
    Shortcut,
    None,
}

public sealed partial class AppPreferences : ObservableObject
{
    private readonly ILocalStateStore _store;
    private readonly bool _loaded;

    public AppPreferences(ILocalStateStore store)
    {
        _store = store;
        var state = store.Load();
        View = state.View ?? ViewOptions.Defaults;
        AutoLock = state.AutoLock ?? AutoLock.Defaults;
        HideSelfWatchSuggestions = state.HideSelfWatchSuggestions;
        TabDetail = state.TabDetail;
        ShowsCombined = state.ShowsCombined;
        GroupsCombinedByConfig = state.GroupsCombinedByConfig;
        _loaded = true;
    }

    [ObservableProperty]
    public partial ViewOptions View { get; set; }

    [ObservableProperty]
    public partial AutoLock AutoLock { get; set; }

    [ObservableProperty]
    public partial bool HideSelfWatchSuggestions { get; set; }

    [ObservableProperty]
    public partial TabDetail TabDetail { get; set; }

    [ObservableProperty]
    public partial bool ShowsCombined { get; set; }

    [ObservableProperty]
    public partial bool GroupsCombinedByConfig { get; set; }

    partial void OnViewChanged(ViewOptions value) => Save(state => state with { View = value });

    partial void OnAutoLockChanged(AutoLock value) => Save(state => state with { AutoLock = value });

    partial void OnHideSelfWatchSuggestionsChanged(bool value) => Save(state => state with { HideSelfWatchSuggestions = value });

    partial void OnTabDetailChanged(TabDetail value) => Save(state => state with { TabDetail = value });

    partial void OnShowsCombinedChanged(bool value) => Save(state => state with { ShowsCombined = value });

    partial void OnGroupsCombinedByConfigChanged(bool value) => Save(state => state with { GroupsCombinedByConfig = value });

    private void Save(Func<LocalState, LocalState> change)
    {
        if (_loaded)
        {
            _store.Save(change(_store.Load()));
        }
    }
}
