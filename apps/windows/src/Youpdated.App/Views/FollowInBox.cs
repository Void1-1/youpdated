using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Youpdated.Core.ViewModels;

namespace Youpdated.App.Views;

internal sealed partial class FollowInBox : Grid
{
    private readonly ComboBox _box = new() { MinWidth = 160 };
    private bool _filling;

    public FollowInBox()
    {
        ColumnSpacing = 8;
        ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        ColumnDefinitions.Add(new ColumnDefinition());
        var label = new TextBlock { Text = Text.Get("FollowIn"), VerticalAlignment = VerticalAlignment.Center };
        Grid.SetColumn(_box, 1);
        Children.Add(label);
        Children.Add(_box);
        AutomationProperties.SetName(_box, label.Text);
        _box.SelectionChanged += (_, _) =>
        {
            if (!_filling && _box.SelectedItem is ComboBoxItem item)
            {
                Chosen?.Invoke(item.Tag as AppViewModel);
            }
        };
    }

    public event Action<AppViewModel?>? Chosen;

    public void Fill(ConfigsViewModel configs, AppViewModel? selected)
    {
        _filling = true;
        _box.Items.Clear();
        foreach (var app in configs.Models)
        {
            var name = app.ConfigName.Display;
            var item = new ComboBoxItem
            {
                Tag = app,
                Content = new StackPanel
                {
                    Orientation = Orientation.Horizontal,
                    Spacing = 8,
                    Children = { ConfigBadge.Symbol(configs, app, 16), new TextBlock { Text = name } },
                },
            };
            AutomationProperties.SetName(item, configs.IsLocked(app) ? Text.Format("TabLocked", name) : name);
            _box.Items.Add(item);
        }
        _box.Items.Add(new ComboBoxItem { Content = Text.Get("NewConfig") });
        _box.SelectedIndex = selected is null ? _box.Items.Count - 1 : configs.Models.ToList().IndexOf(selected);
        _filling = false;
    }
}
