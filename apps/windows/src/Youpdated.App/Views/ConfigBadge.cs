using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Youpdated.Core.Contract;
using Youpdated.Core.ViewModels;

namespace Youpdated.App.Views;

public sealed partial class ConfigBadge : Grid
{
    public ConfigBadge(ConfigName name, double size)
    {
        Width = Height = size;
        CornerRadius = new CornerRadius(size * 0.24);
        VerticalAlignment = VerticalAlignment.Center;
        Background = Brush(name);
        var white = new SolidColorBrush(Colors.White);
        Children.Add(name == ConfigName.Default
            ? new FontIcon { Glyph = "\uE77B", FontSize = size * 0.6, Foreground = white }
            : new TextBlock
            {
                Text = Monogram.InitialsOf(name.Display),
                FontSize = size * 0.55,
                FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
                Foreground = white,
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center,
            });
        AutomationProperties.SetAccessibilityView(this, AccessibilityView.Raw);
    }

    public static Brush Brush(ConfigName name)
    {
        if (name == ConfigName.Default)
        {
            return (Brush)Application.Current.Resources["AccentFillColorDefaultBrush"];
        }
        var (r, g, b) = Monogram.For(new TargetKey("config", name.Value), name.Display).Color;
        return new SolidColorBrush(Windows.UI.Color.FromArgb(255, r, g, b));
    }

    public static FrameworkElement Symbol(ConfigsViewModel configs, AppViewModel app, double size)
    {
        if (!configs.IsLocked(app))
        {
            return new ConfigBadge(app.ConfigName, size);
        }
        var icon = new FontIcon { Glyph = "\uE72E", FontSize = size * 0.8, Width = size, Height = size };
        Themed.Brush(icon, "TextFillColorSecondaryBrush", (glyph, brush) => glyph.Foreground = brush);
        return icon;
    }
}

public sealed partial class ConfigBadgeButton : Button
{
    private AppViewModel? _app;

    public ConfigBadgeButton()
    {
        Style = (Style)Application.Current.Resources["SubtleButtonStyle"];
        Padding = new Thickness(3);
        MinWidth = MinHeight = 0;
        VerticalAlignment = VerticalAlignment.Center;
        Click += (_, _) =>
        {
            if (_app is { } app)
            {
                AppController.Current?.Configs.Select(app);
            }
        };
    }

    public double Size { get; set; } = 16;

    public bool Titled { get; set; }

    public AppViewModel? App
    {
        get => _app;
        set
        {
            _app = value;
            Visibility = Bind.ShowIf(value);
            if (value is not { ConfigName: var name })
            {
                return;
            }
            var badge = new ConfigBadge(name, Size);
            Content = !Titled
                ? badge
                : new StackPanel
                {
                    Orientation = Orientation.Horizontal,
                    Spacing = 8,
                    Children =
                    {
                        badge,
                        new TextBlock { Text = name.Display, Style = (Style)Application.Current.Resources["BodyStrongTextBlockStyle"] },
                    },
                };
            var open = Text.Format("ConfigOpen", name.Display);
            ToolTipService.SetToolTip(this, open);
            AutomationProperties.SetName(this, open);
        }
    }
}
