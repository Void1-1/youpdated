using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Markup;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
// Not System.IO's
using Path = Microsoft.UI.Xaml.Shapes.Path;

namespace Youpdated.App.Views;

/// <summary>The Add to Youpdated icon, docs/assets/icons/youpdated/add.svg</summary>
public sealed class AddToYoupdatedIcon : Grid
{
    private const string NotchedBell =
        "F1 M 254 82 C 142 82 92 164 92 266 L 92 370 C 92 412 72 434 46 452 C 26 466 34 490 60 490 L 448 490 C 474 490 482 466 462 452 C 436 434 416 412 416 370 L 416 305.81 C 363.17 303.26 314.72 275.69 285.54 231.57 C 256.36 187.45 249.96 132.07 268.29 82.46 C 263.64 82.16 258.88 82 254 82 Z M 278.93 59.31 C 270.42 46.6 253.71 42.33 240.14 49.39 C 226.57 56.46 220.5 72.6 226.04 86.86 C 231.57 101.12 246.95 108.93 261.73 104.99 C 265.18 89 270.98 73.61 278.93 59.31 Z M 196 514 L 312 514 C 312 548 286 574 254 574 C 222 574 196 548 196 514 Z";

    public AddToYoupdatedIcon()
    {
        var bell = new Path { Data = (Geometry)XamlBindingHelper.ConvertValue(typeof(Geometry), NotchedBell) };
        Themed.Brush(bell, "TextFillColorPrimaryBrush", (path, brush) => path.Fill = brush);
        var canvas = new Canvas
        {
            Width = 590,
            Height = 590,
            Children =
            {
                bell,
                Placed(new Ellipse { Width = 264, Height = 264, Fill = new SolidColorBrush(ColorHelper.FromArgb(0xFF, 0xF7, 0x5F, 0x4C)) }, 292, 8),
                new Path
                {
                    Data = (Geometry)XamlBindingHelper.ConvertValue(typeof(Geometry), "M424 74v132M358 140h132"),
                    Stroke = new SolidColorBrush(Colors.White),
                    StrokeThickness = 42,
                    StrokeStartLineCap = PenLineCap.Round,
                    StrokeEndLineCap = PenLineCap.Round,
                },
            },
        };
        Children.Add(new Viewbox { Child = canvas });
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetAccessibilityView(this, Microsoft.UI.Xaml.Automation.Peers.AccessibilityView.Raw);
    }

    private static UIElement Placed(UIElement element, double left, double top)
    {
        Canvas.SetLeft(element, left);
        Canvas.SetTop(element, top);
        return element;
    }
}
