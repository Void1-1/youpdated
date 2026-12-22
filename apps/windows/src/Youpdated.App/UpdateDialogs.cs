using System.Runtime.InteropServices.WindowsRuntime;
using Microsoft.UI.Text;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Youpdated.App.Platform;
using Youpdated.App.Views;
using Youpdated.Core.Contract;
using Youpdated.Core.ViewModels;

namespace Youpdated.App;

/// <summary>Software Update, What's New, a failed update, and the first launch's welcome</summary>
internal static class UpdateDialogs
{
    private static bool _open;

    /// <summary>Why this copy can't replace itself</summary>
    public static InstallBlocker? Blocker =>
#if DEBUG
        AppInstall.Blocker(AppContext.BaseDirectory, development: true);
#else
        AppInstall.Blocker(AppContext.BaseDirectory, development: false);
#endif

    /// <summary>The release's notes, then Install and Restart (or Download, when it can't replace itself)</summary>
    public static async Task ShowUpdateAsync(XamlRoot root, AppViewModel app, AppUpdate update, Func<Task> quit)
    {
        if (_open)
        {
            return;
        }
        var blocker = Blocker;
        var notes = new RichTextBlock { IsTextSelectionEnabled = true, TextWrapping = TextWrapping.Wrap };
        Render(notes, update.Notes);
        var explain = Caption(blocker is null ? Text.Get("UpdateInPlace") : Text.Get("UpdateBlocked" + blocker));
        var progress = new ProgressBar { Visibility = Visibility.Collapsed, IsIndeterminate = true };
        var progressText = Caption("");
        progressText.Visibility = Visibility.Collapsed;
        var problem = new InfoBar { Severity = InfoBarSeverity.Error, IsClosable = false };
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = Text.UpdateAvailable(update),
            Content = new StackPanel
            {
                Spacing = 12,
                Width = 460,
                Children =
                {
                    Caption(Installed(app, update.Published)),
                    new ScrollViewer { Content = notes, MaxHeight = 320, Padding = new Thickness(0, 0, 12, 0) },
                    explain,
                    progress,
                    progressText,
                    problem,
                },
            },
            PrimaryButtonText = Text.Get(blocker is null ? "UpdateInstall" : "UpdateDownloadZip"),
            SecondaryButtonText = Text.Get("UpdateReleasePage"),
            CloseButtonText = Text.Get("UpdateLater"),
            DefaultButton = ContentDialogButton.Primary,
        };

        // The full notes and the checksums
        var release = (AppRelease?)null;
        var lookup = LookUpAsync();

        async Task LookUpAsync()
        {
            release = await app.LookUpReleaseAsync(update.Tag);
            if (release?.Notes is { Length: > 0 } full)
            {
                Render(notes, full);
            }
        }

        CancellationTokenSource? working = null;
        dialog.SecondaryButtonClick += (_, args) =>
        {
            args.Cancel = true;
            new Shell().OpenUrl(release?.Url ?? update.ReleaseUrl);
        };
        dialog.PrimaryButtonClick += async (_, args) =>
        {
            args.Cancel = true;
            if (working is not null)
            {
                return;
            }
            working = new CancellationTokenSource();
            problem.IsOpen = false;
            dialog.IsPrimaryButtonEnabled = false;
            dialog.CloseButtonText = Text.Get("Cancel");
            progress.Visibility = Visibility.Visible;
            progressText.Visibility = Visibility.Visible;
            progressText.Text = Text.Get("UpdateDownloading");
            var report = new Progress<double>(fraction =>
            {
                progress.IsIndeterminate = false;
                progress.Value = fraction * 100;
                progressText.Text = Text.Format("UpdateDownloadingPercent", fraction);
            });
            try
            {
                await lookup;
                if (await app.InstallUpdateAsync(update, release, AppContext.BaseDirectory, blocker, report, working.Token) == UpdateInstall.Restarting)
                {
                    progress.IsIndeterminate = true;
                    progressText.Text = Text.Get("UpdateRestarting");
                    dialog.Hide();
                    await quit();
                    return;
                }
                dialog.Hide();
            }
            catch (OperationCanceledException)
            {
                Reset();
            }
            catch (Exception exc) when (exc is HttpRequestException or IOException or InvalidDataException
                or UnauthorizedAccessException or ProxyUnusableException or System.ComponentModel.Win32Exception)
            {
                Reset();
                problem.Title = Text.Get("UpdateProblem");
                problem.Message = exc is HttpRequestException ? Text.Get("UpdateUnreachable") : exc.Message;
                problem.IsOpen = true;
            }

            void Reset()
            {
                working = null;
                dialog.IsPrimaryButtonEnabled = true;
                dialog.CloseButtonText = Text.Get("UpdateLater");
                progress.Visibility = Visibility.Collapsed;
                progressText.Visibility = Visibility.Collapsed;
            }
        };
        dialog.Closing += (_, args) =>
        {
            if (working is { } running && args.Result == ContentDialogResult.None)
            {
                args.Cancel = true;
                running.Cancel();
            }
        };
        await ShowAsync(dialog);
    }

    /// <summary>After an update: this version's notes</summary>
    public static async Task ShowWhatsNewAsync(XamlRoot root, AppViewModel app)
    {
        if (_open)
        {
            return;
        }
        var version = app.AppVersion;
        var tag = AppUpdate.TagFor(version.Number);
        var item = AppUpdate.ItemFor(version, app.Inbox.Items);
        var notes = new RichTextBlock { IsTextSelectionEnabled = true, TextWrapping = TextWrapping.Wrap };
        Render(notes, item?.Body);
        var page = item?.Url ?? AppUpdate.ReleasePage(version.Number);
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = Text.Format("WhatsNewTitle", version.Display),
            Content = new StackPanel
            {
                Spacing = 12,
                Width = 460,
                Children =
                {
                    Caption(Text.Format("WhatsNewUpdated", version.Display)),
                    new ScrollViewer { Content = notes, MaxHeight = 360, Padding = new Thickness(0, 0, 12, 0) },
                },
            },
            SecondaryButtonText = Text.Get("UpdateReleasePage"),
            CloseButtonText = Text.Get("WhatsNewClose"),
            DefaultButton = ContentDialogButton.Close,
        };
        dialog.SecondaryButtonClick += (_, args) =>
        {
            args.Cancel = true;
            new Shell().OpenUrl(page);
        };
        dialog.Opened += async (_, _) =>
        {
            if (await app.LookUpReleaseAsync(tag) is { } release)
            {
                page = release.Url ?? page;
                if (release.Notes is { Length: > 0 } full)
                {
                    Render(notes, full);
                }
            }
        };
        await ShowAsync(dialog);
    }

    public static async Task ShowUpdateFailedAsync(XamlRoot root, AppViewModel app, string version)
    {
        if (_open)
        {
            return;
        }
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = Text.Format("UpdateFailedTitle", version),
            Content = new TextBlock { Text = Text.Format("UpdateFailedMessage", app.AppVersion.Display), TextWrapping = TextWrapping.Wrap, Width = 420 },
            PrimaryButtonText = Text.Get("UpdateFailedOpen"),
            CloseButtonText = Text.Get("WhatsNewClose"),
            DefaultButton = ContentDialogButton.Primary,
        };
        if (await ShowAsync(dialog) == ContentDialogResult.Primary && Version.TryParse(version, out var parsed))
        {
            new Shell().OpenUrl(AppUpdate.ReleasePage(parsed));
        }
    }

    /// <summary>The first launch: what Youpdated does, how to use it, a few choices, and where to learn more</summary>
    public static async Task<bool> ShowWelcomeAsync(XamlRoot root, AppViewModel app)
    {
        if (_open)
        {
            return false;
        }
        var pages = new Func<UIElement>[] { () => WelcomePage(), () => BasicsPage(), () => SetupPage(app), () => MorePage() };
        var current = 0;
        var body = new ContentControl { HorizontalContentAlignment = HorizontalAlignment.Stretch, MinHeight = 360 };
        var pips = new PipsPager { NumberOfPages = pages.Length, HorizontalAlignment = HorizontalAlignment.Center, IsTabStop = false };
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Content = new StackPanel { Width = 460, Spacing = 16, Children = { body, pips } },
            CloseButtonText = Text.Get("WelcomeSkip"),
            DefaultButton = ContentDialogButton.Primary,
        };

        void Go(int page)
        {
            current = Math.Clamp(page, 0, pages.Length - 1);
            body.Content = pages[current]();
            pips.SelectedPageIndex = current;
            dialog.PrimaryButtonText = Text.Get(current == pages.Length - 1 ? "WelcomeStart" : "WelcomeContinue");
            dialog.SecondaryButtonText = current == 0 ? "" : Text.Get("WelcomeBack");
        }

        dialog.PrimaryButtonClick += (_, args) =>
        {
            if (current < pages.Length - 1)
            {
                args.Cancel = true;
                Go(current + 1);
            }
        };
        dialog.SecondaryButtonClick += (_, args) =>
        {
            args.Cancel = true;
            Go(current - 1);
        };
        pips.SelectedIndexChanged += (_, _) =>
        {
            if (pips.SelectedPageIndex != current)
            {
                Go(pips.SelectedPageIndex);
            }
        };
        dialog.KeyDown += (_, args) =>
        {
            var step = args.Key switch
            {
                Windows.System.VirtualKey.Left => -1,
                Windows.System.VirtualKey.Right => 1,
                _ => 0,
            };
            if (step != 0 && current + step >= 0 && current + step < pages.Length)
            {
                args.Handled = true;
                Go(current + step);
            }
        };
        Go(0);
        return await ShowAsync(dialog) == ContentDialogResult.Primary;
    }

    private static UIElement WelcomePage()
    {
        var page = Page(Text.Get("WelcomeHeading"), Text.Get("WelcomeSubtitle"), icon: true);
        page.Children.Add(Point("\uE71B", "WelcomeFollow"));
        page.Children.Add(Point("\uEA8F", "WelcomeComes"));
        page.Children.Add(Point("\uE72E", "WelcomePrivate"));
        return page;
    }

    private static UIElement BasicsPage()
    {
        var page = Page(Text.Get("WelcomeBasicsTitle"), null);
        page.Children.Add(Point("\uE710", "WelcomeAdd"));
        page.Children.Add(Point("\uE8A1", "WelcomeRead"));
        page.Children.Add(Point("\uE71C", "WelcomeChoose"));
        page.Children.Add(Point("\uE7E7", "WelcomeTray"));
        return page;
    }

    private static UIElement SetupPage(AppViewModel app)
    {
        var page = Page(Text.Get("WelcomeSetupTitle"), Text.Get("WelcomeSetupSubtitle"));
        var login = new ToggleSwitch { IsOn = app.Settings.StartAtLogin, OnContent = "", OffContent = "" };
        login.Toggled += (_, _) => app.Settings.StartAtLogin = login.IsOn;
        page.Children.Add(Choice("WelcomeLogin", login));

        var notifications = new HyperlinkButton { Content = Text.Get("WelcomeNotificationsOpen") };
        notifications.Click += (_, _) => Shell.OpenSettings("ms-settings:notifications");
        page.Children.Add(Choice("WelcomeNotifications", notifications));

        FrameworkElement watch;
        if (app.Settings.WatchingSelf)
        {
            watch = Caption(Text.Get("WelcomeWatching"));
        }
        else
        {
            var button = new Button { Content = Text.Get("WelcomeWatch") };
            button.Click += async (_, _) =>
            {
                button.IsEnabled = false;
                await app.Settings.WatchSelfAsync();
                button.Content = app.Settings.WatchingSelf ? Text.Get("WelcomeWatching") : Text.Get("WelcomeWatch");
                button.IsEnabled = !app.Settings.WatchingSelf;
            };
            watch = button;
        }
        page.Children.Add(Choice("WelcomeSelf", watch));

        var icons = new ToggleSwitch { IsOn = app.Settings.ShowIcons, OnContent = "", OffContent = "" };
        icons.Toggled += (_, _) => app.Settings.ShowIcons = icons.IsOn;
        page.Children.Add(Choice("WelcomeIcons", icons));
        return page;
    }

    private static UIElement MorePage()
    {
        var page = Page(Text.Get("WelcomeMoreTitle"), Text.Get("WelcomeMoreSubtitle"));
        var links = new StackPanel { Spacing = 0 };
        links.Children.Add(Heading(Text.Get("WelcomeLearn")));
        foreach (var (key, url) in new[]
        {
            ("WelcomeDocs", Links.Docs), ("WelcomeWindowsApp", Links.WindowsApp), ("WelcomeConfiguration", Links.Configuration), ("WelcomePrivacy", Links.Privacy),
        })
        {
            links.Children.Add(new HyperlinkButton { Content = Text.Get(key), NavigateUri = new Uri(url), Padding = new Thickness(0, 2, 0, 2) });
        }
        page.Children.Add(links);
        page.Children.Add(Contributors(heading: true));
        var star = StarCard();
        Grid.SetRow((FrameworkElement)star, 1);
        return new Grid
        {
            MinHeight = 360,
            RowSpacing = 16,
            RowDefinitions = { new RowDefinition(), new RowDefinition { Height = GridLength.Auto } },
            Children = { page, star },
        };
    }

    /// <summary>GitHub's logo, from Octicons' mark-github-16: MIT License, Copyright (c) 2026 GitHub Inc.</summary>
    private const string GitHubMarkData = "F1 M6.766 11.328c-2.063-.25-3.516-1.734-3.516-3.656 0-.781.281-1.625.75-2.188-.203-.515-.172-1.609.063-2.062.625-.078 1.468.25 1.968.703.594-.187 1.219-.281 1.985-.281.765 0 1.39.094 1.953.265.484-.437 1.344-.765 1.969-.687.218.422.25 1.515.046 2.047.5.593.766 1.39.766 2.203 0 1.922-1.453 3.375-3.547 3.64.531.344.89 1.094.89 1.954v1.625c0 .468.391.734.86.547C13.781 14.359 16 11.53 16 8.03 16 3.61 12.406 0 7.984 0 3.563 0 0 3.61 0 8.031a7.88 7.88 0 0 0 5.172 7.422c.422.156.828-.125.828-.547v-1.25c-.219.094-.5.156-.75.156-1.031 0-1.64-.562-2.078-1.609-.172-.422-.36-.672-.719-.719-.187-.015-.25-.093-.25-.187 0-.188.313-.328.625-.328.453 0 .844.281 1.25.86.313.452.64.655 1.031.655s.641-.14 1-.5c.266-.265.47-.5.657-.656";

    /// <summary>GitHub's logo, at text size before a link to GitHub by default</summary>
    public static IconElement GitHubIcon(double size = 14)
    {
        var width = size.ToString(System.Globalization.CultureInfo.InvariantCulture);
        var icon = (PathIcon)Microsoft.UI.Xaml.Markup.XamlReader.Load(
            $"<PathIcon xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' Width='{width}' Height='{width}' Data='{GitHubMarkData}' />");
        icon.Data.Transform = new ScaleTransform { ScaleX = size / 16, ScaleY = size / 16 };
        return icon;
    }

    /// <summary>A link to GitHub with its mark before the text</summary>
    private static HyperlinkButton GitHubLink(string text, string url)
    {
        var content = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6 };
        var icon = GitHubIcon();
        icon.VerticalAlignment = VerticalAlignment.Center;
        content.Children.Add(icon);
        content.Children.Add(new TextBlock { Text = text, VerticalAlignment = VerticalAlignment.Center });
        var link = new HyperlinkButton { Content = content, NavigateUri = new Uri(url), Padding = new Thickness(0) };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(link, text);
        return link;
    }

    /// <summary>"Made by": the people in apps/shared/contributors.json</summary>
    /// <param name="heading">Its own "Made by": not in Settings, whose card has that header</param>
    public static UIElement Contributors(bool heading)
    {
        var list = new StackPanel { Spacing = 6 };
        if (heading)
        {
            list.Children.Add(Heading(Text.Get("WelcomeMadeBy")));
        }
        foreach (var person in Core.ViewModels.Contributors.All)
        {
            var initials = new TextBlock
            {
                Text = Initials(person.Name),
                FontWeight = FontWeights.SemiBold,
                FontSize = 12,
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center,
            };
            var circle = new Border { Width = 28, Height = 28, CornerRadius = new CornerRadius(14), Child = initials };
            Themed.Brush(circle, "AccentFillColorDefaultBrush", (border, brush) => border.Background = brush);
            Themed.Brush(initials, "TextOnAccentFillColorPrimaryBrush", (text, brush) => text.Foreground = brush);
            _ = ShowPictureAsync(circle, person.Github);
            var name = new HyperlinkButton { Content = person.Name, NavigateUri = new Uri(person.Profile), Padding = new Thickness(0) };
            var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 10 };
            row.Children.Add(circle);
            row.Children.Add(new StackPanel { VerticalAlignment = VerticalAlignment.Center, Children = { name, Caption(person.Role) } });
            list.Children.Add(row);
        }
        return list;
    }

    private static async Task ShowPictureAsync(Border circle, string github)
    {
        if (AppController.Current?.App.Icons is not { ShowsAvatars: true } icons || await icons.AvatarAsync(github) is not { } bytes)
        {
            return;
        }
        try
        {
            using var stream = new Windows.Storage.Streams.InMemoryRandomAccessStream();
            await stream.WriteAsync(bytes.AsBuffer());
            stream.Seek(0);
            var bitmap = new Microsoft.UI.Xaml.Media.Imaging.BitmapImage();
            await bitmap.SetSourceAsync(stream);
            circle.Child = new Microsoft.UI.Xaml.Shapes.Ellipse { Fill = new ImageBrush { ImageSource = bitmap, Stretch = Stretch.UniformToFill } };
        }
        catch (Exception)
        {
            // Not an image this platform decodes
        }
    }

    /// <summary>A suggestion to star the repository</summary>
    public static UIElement StarCard()
    {
        if (AppController.Current?.App.Settings.HideSelfWatchSuggestions == true)
        {
            return new StackPanel();
        }
        var star = GitHubLink(Text.Get("WelcomeStarButton"), Links.Repository);
        star.VerticalAlignment = VerticalAlignment.Center;
        var text = new StackPanel { VerticalAlignment = VerticalAlignment.Center, Children = { Wrapped(Text.Get("WelcomeStarTitle")), Caption(Text.Get("WelcomeStarDetail")) } };
        var row = new Grid
        {
            ColumnSpacing = 12,
            ColumnDefinitions = { new ColumnDefinition { Width = GridLength.Auto }, new ColumnDefinition(), new ColumnDefinition { Width = GridLength.Auto } },
        };
        var icon = new FontIcon { Glyph = "\uE735", FontSize = 16, VerticalAlignment = VerticalAlignment.Center };
        Themed.Brush(icon, "SystemFillColorCautionBrush", (element, brush) => element.Foreground = brush);
        row.Children.Add(icon);
        Grid.SetColumn(text, 1);
        row.Children.Add(text);
        Grid.SetColumn(star, 2);
        row.Children.Add(star);
        var card = new Border { Padding = new Thickness(12), CornerRadius = new CornerRadius(8), BorderThickness = new Thickness(1), Child = row };
        Themed.Brush(card, "CardBackgroundFillColorDefaultBrush", (border, brush) => border.Background = brush);
        Themed.Brush(card, "CardStrokeColorDefaultBrush", (border, brush) => border.BorderBrush = brush);
        return card;
    }

    private static string Initials(string name) =>
        string.Concat(name.Split(' ', StringSplitOptions.RemoveEmptyEntries).Take(2).Select(word => char.ToUpperInvariant(word[0])));

    private static StackPanel Page(string title, string? subtitle, bool icon = false)
    {
        var page = new StackPanel { Spacing = 14 };
        if (icon)
        {
            page.Children.Add(new Image
            {
                Source = new Microsoft.UI.Xaml.Media.Imaging.BitmapImage(new Uri("ms-appx:///Assets/Youpdated.png")),
                Width = 48,
                Height = 48,
                HorizontalAlignment = HorizontalAlignment.Left,
            });
        }
        var heading = new StackPanel { Spacing = 2 };
        heading.Children.Add(new TextBlock { Text = title, Style = (Style)Application.Current.Resources["SubtitleTextBlockStyle"] });
        if (subtitle is not null)
        {
            heading.Children.Add(Caption(subtitle));
        }
        page.Children.Add(heading);
        return page;
    }

    /// <summary>An icon, a title, and what it means, from <c>{key}</c> and <c>{key}Detail</c></summary>
    private static UIElement Point(string glyph, string key)
    {
        var icon = new FontIcon { Glyph = glyph, FontSize = 20, VerticalAlignment = VerticalAlignment.Top, Margin = new Thickness(0, 2, 0, 0) };
        Themed.Brush(icon, "AccentTextFillColorPrimaryBrush", (element, brush) => element.Foreground = brush);
        var text = new StackPanel { Children = { Heading(Text.Get(key)), Wrapped(Text.Get(key + "Detail")) } };
        var row = new Grid { ColumnSpacing = 12, ColumnDefinitions = { new ColumnDefinition { Width = new GridLength(28) }, new ColumnDefinition() } };
        row.Children.Add(icon);
        Grid.SetColumn(text, 1);
        row.Children.Add(text);
        return row;
    }

    private static UIElement Choice(string key, FrameworkElement control)
    {
        var text = new StackPanel { VerticalAlignment = VerticalAlignment.Center, Children = { new TextBlock { Text = Text.Get(key) }, Caption(Text.Get(key + "Detail")) } };
        var row = new Grid { ColumnSpacing = 12, ColumnDefinitions = { new ColumnDefinition(), new ColumnDefinition { Width = GridLength.Auto } } };
        row.Children.Add(text);
        control.VerticalAlignment = VerticalAlignment.Center;
        Grid.SetColumn(control, 1);
        row.Children.Add(control);
        return row;
    }

    private static TextBlock Heading(string text) => new() { Text = text, Style = (Style)Application.Current.Resources["BodyStrongTextBlockStyle"] };

    private static TextBlock Wrapped(string text) => new() { Text = text, TextWrapping = TextWrapping.Wrap };

    private static TextBlock Caption(string text)
    {
        var block = new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap, Style = (Style)Application.Current.Resources["CaptionTextBlockStyle"] };
        Themed.Brush(block, "TextFillColorSecondaryBrush", (element, brush) => element.Foreground = brush);
        return block;
    }

    private static string Installed(AppViewModel app, DateTimeOffset? published) =>
        published is { } date
            ? Text.Format("UpdateYouHaveReleased", app.AppVersion.Display, date.ToLocalTime().ToString("D", System.Globalization.CultureInfo.CurrentCulture))
            : Text.Format("UpdateYouHave", app.AppVersion.Display);

    private static void Render(RichTextBlock target, string? markdown)
    {
        var blocks = Notes.ReleaseNotes(markdown);
        if (blocks.Count == 0)
        {
            blocks = Notes.Parse(Text.Get("UpdateNoNotes"));
        }
        NotesRenderer.Render(target, new NotesPreview(blocks, false));
    }

    private static async Task<ContentDialogResult> ShowAsync(ContentDialog dialog)
    {
        _open = true;
        try
        {
            return await dialog.ShowAsync();
        }
        finally
        {
            _open = false;
        }
    }
}
