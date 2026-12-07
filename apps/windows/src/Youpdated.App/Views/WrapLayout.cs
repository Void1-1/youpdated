using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.Foundation;

namespace Youpdated.App.Views;

/// <summary>Items left to right, starting a new row when one is full</summary>
/// <remarks>Every item is shown, but as a NonVirtualizingLayout, removed items could stay on screen</remarks>
public sealed partial class WrapLayout : VirtualizingLayout
{
    public WrapLayout()
    {
        // So the arrow keys go through the items in order, across rows
        SetIndexBasedLayoutOrientation(IndexBasedLayoutOrientation.LeftToRight);
    }

    protected override Size MeasureOverride(VirtualizingLayoutContext context, Size availableSize)
    {
        foreach (var child in Children(context))
        {
            child.Measure(new Size(availableSize.Width, double.PositiveInfinity));
        }
        var size = new Size(0, 0);
        foreach (var (_, place) in Places(Children(context), availableSize.Width))
        {
            size.Width = Math.Max(size.Width, place.Right);
            size.Height = Math.Max(size.Height, place.Bottom);
        }
        return size;
    }

    protected override Size ArrangeOverride(VirtualizingLayoutContext context, Size finalSize)
    {
        foreach (var (child, place) in Places(Children(context), finalSize.Width))
        {
            child.Arrange(place);
        }
        return finalSize;
    }

    private static IEnumerable<UIElement> Children(VirtualizingLayoutContext context)
    {
        for (var index = 0; index < context.ItemCount; index++)
        {
            yield return context.GetOrCreateElementAt(index);
        }
    }

    private static IEnumerable<(UIElement Child, Rect Place)> Places(IEnumerable<UIElement> children, double width)
    {
        double x = 0, y = 0, rowHeight = 0;
        foreach (var child in children)
        {
            var size = child.DesiredSize;
            if (x > 0 && x + size.Width > width + 0.5)
            {
                x = 0;
                y += rowHeight;
                rowHeight = 0;
            }
            yield return (child, new Rect(x, y, size.Width, size.Height));
            x += size.Width;
            rowHeight = Math.Max(rowHeight, size.Height);
        }
    }
}
