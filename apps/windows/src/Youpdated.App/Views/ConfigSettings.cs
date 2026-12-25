using CommunityToolkit.WinUI.Controls;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Windows.System;
using Youpdated.Core.Engine;
using Youpdated.Core.Contract;
using Youpdated.Core.ViewModels;

namespace Youpdated.App.Views;

internal sealed partial class ConfigSettings : StackPanel
{
    private readonly Dictionary<AppViewModel, Row> _rows = [];
    private readonly StackPanel _list = new() { Spacing = 4 };
    private readonly SettingsCard _note = new();
    private readonly InfoBar _error = new() { Severity = InfoBarSeverity.Error, IsClosable = false };
    private ConfigsViewModel? _configs;

    public ConfigSettings()
    {
        Spacing = 4;
        var add = new Button { Content = Text.Get("NewConfigMore") };
        add.Click += (_, _) => NewConfigRequested?.Invoke();
        _note.Content = add;
        _note.HeaderIcon = new FontIcon { Glyph = "\uE734" };
        Children.Add(new TextBlock
        {
            Text = Text.Get("ConfigsLabel"), Style = (Style)Application.Current.Resources["BodyStrongTextBlockStyle"], Margin = new Thickness(1, 8, 0, 4),
        });
        Children.Add(_note);
        Children.Add(_list);
        Children.Add(_error);
    }

    public event Action? NewConfigRequested;

    public event Action<AppViewModel>? SettingsRequested;

    public void Attach(ConfigsViewModel configs)
    {
        _configs = configs;
        Sync();
    }

    public void Sync()
    {
        if (_configs is not { } configs)
        {
            return;
        }
        ErrorBar.Show(_error, configs.DefaultError);
        _note.Header = Text.Format("ConfigsDefaultNote", configs.DefaultTitle).Replace("`", "", StringComparison.Ordinal);
        foreach (var gone in _rows.Keys.Where(app => !configs.Models.Contains(app)).ToList())
        {
            _rows.Remove(gone);
        }
        foreach (var app in configs.Models.Where(app => !_rows.ContainsKey(app)))
        {
            _rows[app] = new Row(this, configs, app);
        }
        var wanted = configs.Models.Select(app => _rows[app].Expander).ToList();
        if (!wanted.SequenceEqual(_list.Children.Cast<SettingsExpander>()))
        {
            _list.Children.Clear();
            wanted.ForEach(_list.Children.Add);
        }
        foreach (var row in _rows.Values)
        {
            row.Sync();
        }
    }

    private static bool IsExpected(Exception exc) =>
        exc is ConfigChangeException or EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException;

    private async Task TryAsync(Func<Task> change)
    {
        ErrorBar.Show(_error, null);
        try
        {
            await change();
        }
        catch (Exception exc) when (IsExpected(exc))
        {
            ErrorBar.Show(_error, exc.Message);
        }
    }

    private sealed class Row
    {
        private readonly ConfigsViewModel _configs;
        private readonly AppViewModel _app;
        private readonly TextBlock _summary = ConfigListFlyout.Caption("");
        private readonly SettingsCard _nameCard = new() { Header = Text.Get("ConfigNameLabel") };
        private readonly TextBox _name = new() { MinWidth = 180, IsSpellCheckEnabled = false };
        private readonly Button _rename = new() { Content = Text.Get("ConfigRename") };
        private readonly SettingsCard _file = new() { Header = Text.Get("ConfigFile") };
        private readonly ToggleSwitch _launch = new();
        private readonly ToggleSwitch _closed = new();
        private readonly SettingsCard _closedCard = new() { Header = Text.Get("ConfigCheckClosed") };
        private readonly Button _default = new() { Content = Text.Get("ConfigMakeDefault") };
        private readonly Button _merge = new() { Content = Text.Get("ConfigMerge") };
        private readonly Button _delete = new() { Content = Text.Get("ConfigDelete") };
        private readonly StackPanel _title = new() { Orientation = Orientation.Horizontal, Spacing = 8 };
        private (ConfigName Name, bool Default, bool Locked)? _filled;
        private bool _filling;
        private string? _nameError;

        public Row(ConfigSettings owner, ConfigsViewModel configs, AppViewModel app)
        {
            (_configs, _app) = (configs, app);
            _rename.Click += async (_, _) => await RenameAsync();
            _name.TextChanged += (_, _) =>
            {
                if (_nameError is not null)
                {
                    _nameError = null;
                    Sync();
                }
                _rename.Visibility = Bind.Show(IsEdited);
            };
            _name.KeyDown += async (_, args) =>
            {
                if (args.Key == VirtualKey.Enter)
                {
                    args.Handled = true;
                    await RenameAsync();
                }
            };
            AutomationProperties.SetName(_name, Text.Get("ConfigNameLabel"));
            _nameCard.Content = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8, Children = { _rename, _name } };
            _launch.Toggled += (_, _) =>
            {
                if (!_filling)
                {
                    configs.SetOpensAtLaunch(app, _launch.IsOn);
                }
            };
            _closed.Toggled += async (_, _) =>
            {
                if (!_filling)
                {
                    await configs.SetChecksWhenClosedAsync(app, _closed.IsOn);
                }
            };
            _closedCard.Content = _closed;
            _default.Click += async (_, _) => await owner.TryAsync(() => configs.MakeDefaultAsync(app.ConfigName));
            _merge.Click += async (_, _) =>
            {
                if (Expander!.XamlRoot is { } root)
                {
                    await ConfigDialogs.MergeAsync(root, configs, app);
                }
            };
            _delete.Click += async (_, _) =>
            {
                if (Expander!.XamlRoot is { } root && await ConfigDialogs.DeleteAsync(root, app))
                {
                    await owner.TryAsync(() => configs.RemoveAsync(app));
                }
            };
            var settings = new Button { Content = Text.Get("ConfigShowSettings") };
            settings.Click += (_, _) => owner.SettingsRequested?.Invoke(app);
            var menu = new MenuFlyout();
            menu.Opening += (_, _) =>
            {
                menu.Items.Clear();
                ConfigListFlyout.AddMoves(menu, app, configs);
            };
            Expander = new SettingsExpander
            {
                Header = _title,
                Description = _summary,
                ContextFlyout = menu,
                Items =
                {
                    _nameCard,
                    _file,
                    new SettingsCard { Header = Text.Get("ConfigOpenAtLaunch"), Content = _launch },
                    _closedCard,
                    new SettingsCard
                    {
                        ContentAlignment = ContentAlignment.Left,
                        Content = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8, Children = { _default, settings, _merge, _delete } },
                    },
                },
            };
        }

        public SettingsExpander Expander { get; }

        private bool IsEdited => _name.Text.Trim().Length > 0 && ConfigName.Parse(_name.Text) != _app.ConfigName;

        private async Task RenameAsync()
        {
            if (!IsEdited || !_rename.IsEnabled)
            {
                return;
            }
            _rename.IsEnabled = _name.IsEnabled = false;
            _nameError = null;
            try
            {
                await _configs.RenameAsync(_app, _name.Text);
            }
            catch (Exception exc) when (IsExpected(exc))
            {
                _nameError = exc.Message;
            }
            _rename.IsEnabled = _name.IsEnabled = true;
            Sync();
            if (_nameError is not null)
            {
                _name.Focus(FocusState.Programmatic);
            }
            _rename.Visibility = Bind.Show(IsEdited);
        }

        public void Sync()
        {
            var name = _app.ConfigName;
            var (isDefault, isPrimary) = (name == ConfigName.Default, _app == _configs.Primary && _configs.DefaultError is null);
            var (encrypted, closed) = (_configs.IsEncrypted(_app), _configs.ChecksWhenClosed(_app));
            _filling = true;
            _launch.IsOn = _configs.OpensAtLaunch(_app);
            _closed.IsOn = closed;
            _filling = false;
            var shown = (name, isPrimary, _configs.IsLocked(_app));
            if (_filled != shown)
            {
                if (_filled?.Name != name)
                {
                    _name.Text = name.Display;
                }
                _filled = shown;
                _title.Children.Clear();
                _title.Children.Add(new TextBlock { Text = name.Display, VerticalAlignment = VerticalAlignment.Center });
                if (isPrimary)
                {
                    var star = new FontIcon { Glyph = "\uE735", FontSize = 12 };
                    Themed.Brush(star, "SystemFillColorCautionBrush", (icon, brush) => icon.Foreground = brush);
                    AutomationProperties.SetName(star, Text.Get("ConfigDefault"));
                    ToolTipService.SetToolTip(star, Text.Get("ConfigDefault"));
                    _title.Children.Add(star);
                }
                if (shown.Item3)
                {
                    var locked = new FontIcon { Glyph = "\uE72E", FontSize = 12 };
                    Themed.Brush(locked, "TextFillColorSecondaryBrush", (icon, brush) => icon.Foreground = brush);
                    _title.Children.Add(locked);
                }
                _title.Children.Insert(0, new ConfigBadge(name, 24));
                AutomationProperties.SetName(Expander, name.Display);
            }
            _nameCard.Description = _nameError is not null ? _nameError : isDefault
                ? isPrimary ? Text.Get("ConfigNameFixed") : Text.Format("ConfigNameFixedOther", _configs.DefaultTitle)
                : Text.Format("ConfigNameNote", name.Display, name.Value).Replace("`", "", StringComparison.Ordinal);
            _name.IsReadOnly = isDefault;
            _rename.Visibility = Bind.Show(IsEdited && !isDefault);
            _file.Description = $"configs\\{name}.yaml";
            _closedCard.Description = Text.Get(encrypted
                ? closed ? "ConfigCheckEncryptedOn" : "ConfigCheckEncryptedOff"
                : closed ? "ConfigCheckPlainOn" : "ConfigCheckPlainOff");
            _default.IsEnabled = !isPrimary;
            _merge.IsEnabled = _configs.HasSeveral;
            _delete.IsEnabled = !isDefault;

            var parts = new List<string>();
            if (encrypted)
            {
                parts.Add(Text.Get("ConfigEncrypted"));
            }
            if (_launch.IsOn)
            {
                parts.Add(Text.Get("ConfigOpensAtLaunch"));
            }
            parts.Add(Text.Get(closed ? "ConfigChecksClosed" : encrypted ? "ConfigChecksUnlocked" : "ConfigChecksOpen"));
            if (_configs.Shortcut(_app) is { } digit)
            {
                parts.Add($"Alt+{digit}");
            }
            _summary.Text = _configs.Info(_app)?.Error ?? string.Join(" · ", parts);
        }
    }
}
