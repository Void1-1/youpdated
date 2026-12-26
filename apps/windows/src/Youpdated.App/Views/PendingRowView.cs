using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Youpdated.Core.Contract;
using Youpdated.Core.Scheduling;
using Youpdated.Core.ViewModels;

namespace Youpdated.App.Views;

/// <summary>A pending addition: name, what it waits for or why it wasn't added, Retry, Cancel</summary>
public sealed class PendingRowView : UserControl
{
    public PendingRowView(AppViewModel app, PendingItem item)
    {
        var resolving = app.Following.Resolving == item.Id;
        var failed = item.Error is not null && !resolving;
        var icon = new IconView
        {
            Size = 24,
            App = app,
            Target = new TargetKey(item.Source ?? "", item.Value),
            Display = item.Display,
            Opacity = 0.6,
            VerticalAlignment = VerticalAlignment.Center,
        };
        var name = new TextBlock { Text = item.Display, TextTrimming = TextTrimming.CharacterEllipsis };
        var detail = new TextBlock
        {
            Text = Detail(app, item, resolving),
            TextTrimming = TextTrimming.CharacterEllipsis,
            Style = (Style)Application.Current.Resources["CaptionTextBlockStyle"],
        };
        Themed.Brush(detail, failed ? "SystemFillColorCautionBrush" : "TextFillColorSecondaryBrush", (text, brush) => text.Foreground = brush);
        ToolTipService.SetToolTip(detail, detail.Text);

        var row = new Grid
        {
            Padding = new Thickness(12, 6, 12, 6),
            ColumnSpacing = 10,
            ColumnDefinitions =
            {
                new ColumnDefinition { Width = GridLength.Auto },
                new ColumnDefinition(),
                new ColumnDefinition { Width = GridLength.Auto },
            },
        };
        var words = new StackPanel { VerticalAlignment = VerticalAlignment.Center, Children = { name, detail } };
        var actions = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 4, VerticalAlignment = VerticalAlignment.Center };
        Grid.SetColumn(words, 1);
        Grid.SetColumn(actions, 2);
        row.Children.Add(icon);
        row.Children.Add(words);
        row.Children.Add(actions);

        if (resolving)
        {
            actions.Children.Add(new ProgressRing { Width = 16, Height = 16, IsActive = true });
        }
        else
        {
            if (failed)
            {
                var retry = new Button { Content = Text.Get("ProblemsRetry"), IsEnabled = app.Following.Resolving is null };
                retry.Click += async (_, _) => await app.RetryPendingAsync(item);
                actions.Children.Add(retry);
            }
            var cancel = new Button
            {
                Content = new FontIcon { Glyph = "", FontSize = 12 },
                Style = (Style)Application.Current.Resources["SubtleButtonStyle"],
                Padding = new Thickness(8),
            };
            ToolTipService.SetToolTip(cancel, Text.Get("PendingCancel"));
            AutomationProperties.SetName(cancel, Text.Format("PendingCancelNamed", item.Display));
            cancel.Click += async (_, _) => await app.Following.CancelPendingAsync(item);
            actions.Children.Add(cancel);
        }
        AutomationProperties.SetName(this, $"{item.Display}, {detail.Text}");
        Content = row;
    }

    private static string Detail(AppViewModel app, PendingItem item, bool resolving)
    {
        if (resolving)
        {
            return Text.Get("PendingAdding");
        }
        if (item.Error is { } error)
        {
            return error;
        }
        var waiting = Text.Get(app.Connection == Connection.Online ? "PendingWaitingToConnect" : "PendingWaiting");
        return item.Source is { } source ? $"{Text.Label(source, item.Value)} · {waiting}" : waiting;
    }
}
