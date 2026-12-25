using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Youpdated.Core.Contract;
using Youpdated.App.Views;
using Youpdated.Core.ViewModels;

namespace Youpdated.App;

internal static class Dialogs
{
    /// <summary>Remove, with "Also forget its history" (<c>rm --wipe</c>)</summary>
    public static async Task<bool?> RemoveTargetAsync(XamlRoot root, Target target)
    {
        var wipe = new CheckBox { Content = Text.Get("RemoveWipe") };
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = Text.Format("RemoveTitle", target.Display),
            Content = new StackPanel
            {
                Spacing = 12,
                Children =
                {
                    wipe,
                },
            },
            PrimaryButtonText = Text.Get("RemoveButton"),
            CloseButtonText = Text.Get("Cancel"),
            DefaultButton = ContentDialogButton.Close,
        };
        return await dialog.ShowAsync() == ContentDialogResult.Primary ? wipe.IsChecked == true : null;
    }

    /// <summary>
    /// The version you have: <c>installed.set</c>. Only later releases are reported, and Following will show when a new
    /// version is out. <paramref name="save"/> gives why a version was refused, which keeps the dialog open
    /// </summary>
    public static async Task InstalledAsync(XamlRoot root, Target target, Func<string?, Task<string?>> save)
    {
        var about = new TextBlock { Text = Text.Get("InstalledAbout"), TextWrapping = TextWrapping.Wrap };
        Themed.Brush(about, "TextFillColorSecondaryBrush", (text, brush) => text.Foreground = brush);
        var version = new TextBox
        {
            Header = Text.Get("InstalledVersion"),
            Text = target.Installed ?? "",
            PlaceholderText = target.Latest?.Version is { Length: > 0 } latest ? FeedText.DisplayVersion(latest) : "1.4.2",
            IsSpellCheckEnabled = false,
        };
        var problem = new InfoBar { Severity = InfoBarSeverity.Error, IsClosable = false };
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = Text.Format("InstalledTitle", target.Display),
            Content = new StackPanel { Spacing = 12, Width = 360, Children = { about, version, problem } },
            PrimaryButtonText = Text.Get("FiltersSave"),
            SecondaryButtonText = target.Installed is null ? "" : Text.Get("InstalledClear"),
            CloseButtonText = Text.Get("Cancel"),
            DefaultButton = ContentDialogButton.Primary,
        };

        void Sync() => dialog.IsPrimaryButtonEnabled = version.Text.Trim() is { Length: > 0 } text && text != target.Installed;

        async Task SaveAsync(ContentDialogButtonClickEventArgs args, string? value)
        {
            var deferral = args.GetDeferral();
            try
            {
                if (await save(value) is { } why)
                {
                    problem.Message = why;
                    problem.IsOpen = true;
                    args.Cancel = true;
                }
            }
            finally
            {
                deferral.Complete();
            }
        }

        version.TextChanged += (_, _) =>
        {
            problem.IsOpen = false;
            Sync();
        };
        dialog.PrimaryButtonClick += async (_, args) => await SaveAsync(args, version.Text);
        dialog.SecondaryButtonClick += async (_, args) => await SaveAsync(args, null);
        Sync();
        await dialog.ShowAsync();
    }

    /// <summary>What an import adds and skips, and why</summary>
    /// <param name="into">Which config it's for</param>
    public static async Task<bool> ImportAsync(XamlRoot root, ImportViewModel import, FollowInBox? into = null)
    {
        var preview = import.Preview;
        var body = new StackPanel { Spacing = 8 };
        if (import.Error is { } failed)
        {
            body.Children.Add(new InfoBar { Severity = InfoBarSeverity.Error, Message = failed, IsOpen = true, IsClosable = false });
        }
        if (preview is not null)
        {
            Section(body, Text.Format("ImportAdd", import.ToAdd), preview.Add.SelectMany(g => g.Entries.Select(e => $"{e}  ·  {Text.Source(g.Source)}")));
            Section(body, Text.Get("ImportAlready"), preview.Already.SelectMany(g => g.Entries));
            Section(body, Text.Get("ImportSkipped"), preview.Skipped.Select(s => $"{s.What}: {s.Why}"));
            foreach (var warning in preview.Warnings)
            {
                body.Children.Add(new InfoBar { Severity = InfoBarSeverity.Warning, Message = warning, IsOpen = true, IsClosable = false });
            }
        }
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = Text.Get("ImportTitle"),
            Content = new ScrollViewer { Content = body, MaxHeight = 420 },
            PrimaryButtonText = import.ToAdd > 0 ? Text.Get("ImportButton") : "",
            CloseButtonText = Text.Get("Cancel"),
            DefaultButton = import.ToAdd > 0 ? ContentDialogButton.Primary : ContentDialogButton.Close,
        };
        if (into is not null)
        {
            into.Margin = new Thickness(0, 0, 0, 8);
            body.Children.Insert(0, into);
            into.Chosen += _ => dialog.Hide();
        }
        return await dialog.ShowAsync() == ContentDialogResult.Primary;
    }

    /// <summary>Settings → Fast mode</summary>
    public static async Task<bool> ConfirmFastModeAsync(XamlRoot root)
    {
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = Text.Get("FastModeTitle"),
            Content = new TextBlock { Text = Text.Get("FastModeBody"), TextWrapping = TextWrapping.Wrap, MaxWidth = 420 },
            PrimaryButtonText = Text.Get("FastModeButton"),
            CloseButtonText = Text.Get("Cancel"),
            DefaultButton = ContentDialogButton.Close,
        };
        return await dialog.ShowAsync() == ContentDialogResult.Primary;
    }

    /// <summary>Asks before Youpdated identifies itself in requests on an encrypted, proxied setup</summary>
    public static async Task<bool> ConfirmUserAgentAsync(XamlRoot root)
    {
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = Text.Get("UserAgentConfirmTitle"),
            Content = new TextBlock { Text = Text.Get("UserAgentConfirmBody"), TextWrapping = TextWrapping.Wrap, MaxWidth = 420 },
            PrimaryButtonText = Text.Get("UserAgentConfirmButton"),
            CloseButtonText = Text.Get("Cancel"),
            DefaultButton = ContentDialogButton.Close,
        };
        return await dialog.ShowAsync() == ContentDialogResult.Primary;
    }

    /// <summary>Settings → Remove Youpdated from this PC</summary>
    public static async Task<bool?> RemoveFromThisPcAsync(XamlRoot root, bool several = false)
    {
        var data = new CheckBox { Content = Text.Get(several ? "RemovePcDataAll" : "RemovePcData") };
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = Text.Get("RemovePcTitle"),
            Content = new StackPanel
            {
                Spacing = 12,
                MaxWidth = 420,
                Children =
                {
                    new TextBlock { Text = Text.Get("RemovePcBody"), TextWrapping = TextWrapping.Wrap },
                    data,
                },
            },
            PrimaryButtonText = Text.Get("RemovePcButton"),
            CloseButtonText = Text.Get("Cancel"),
            DefaultButton = ContentDialogButton.Close,
        };
        return await dialog.ShowAsync() == ContentDialogResult.Primary ? data.IsChecked == true : null;
    }

    /// <summary>
    /// Asks for the passphrases to turn encryption on, change, or turn it off.
    /// <paramref name="apply"/> gets the current passphrase, the new one, and if it should remember the key
    /// </summary>
    public static async Task EncryptionAsync(XamlRoot root, EncryptionMode mode, bool canRemember,
        Func<string, string, bool, Task<EncryptionOutcome>> apply)
    {
        var name = mode switch
        {
            EncryptionMode.Enable => "EncryptOn",
            EncryptionMode.Change => "EncryptChange",
            _ => "EncryptOff",
        };
        var asksCurrent = mode != EncryptionMode.Enable;
        var asksNew = mode != EncryptionMode.Disable;
        var current = new PasswordBox { Header = Text.Get(mode == EncryptionMode.Change ? "EncryptCurrent" : "EncryptPassphrase") };
        var fresh = new PasswordBox { Header = Text.Get("EncryptNew") };
        var confirm = new PasswordBox { Header = Text.Get("EncryptConfirm") };
        var remember = new CheckBox { Content = Text.Get("EncryptRemember"), IsChecked = true };
        var error = new InfoBar { Severity = InfoBarSeverity.Error, IsClosable = false };
        var body = new StackPanel { Spacing = 12, MaxWidth = 420 };
        body.Children.Add(new TextBlock { Text = Text.Get(name + "Body"), TextWrapping = TextWrapping.Wrap });
        if (asksCurrent)
        {
            body.Children.Add(current);
        }
        if (asksNew)
        {
            body.Children.Add(fresh);
            body.Children.Add(confirm);
        }
        if (mode == EncryptionMode.Enable && canRemember)
        {
            body.Children.Add(remember);
        }
        body.Children.Add(error);
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = Text.Get(name + "Title"),
            Content = body,
            PrimaryButtonText = Text.Get(name + "Button"),
            CloseButtonText = Text.Get("Cancel"),
            DefaultButton = ContentDialogButton.Primary,
        };

        string? failure = null;
        var mismatchShown = false;
        var mismatchTimer = DispatcherQueue.GetForCurrentThread().CreateTimer();
        mismatchTimer.Interval = TimeSpan.FromSeconds(1);
        mismatchTimer.IsRepeating = false;

        bool Mismatched() => asksNew && confirm.Password.Length > 0 && fresh.Password != confirm.Password;
        void Show()
        {
            var message = mismatchShown ? Text.Get("EncryptMismatch") : failure;
            error.Message = message ?? "";
            error.IsOpen = message is not null;
        }
        void Validate()
        {
            dialog.IsPrimaryButtonEnabled = (!asksCurrent || current.Password.Length > 0)
                && (!asksNew || (fresh.Password.Length > 0 && fresh.Password == confirm.Password));
        }
        void Edited()
        {
            failure = null;
            mismatchShown = false;
            mismatchTimer.Stop();
            if (Mismatched())
            {
                mismatchTimer.Start();
            }
            Show();
            Validate();
        }
        mismatchTimer.Tick += (_, _) =>
        {
            mismatchShown = Mismatched();
            Show();
        };
        foreach (var box in new[] { current, fresh, confirm })
        {
            box.PasswordChanged += (_, _) => Edited();
        }
        confirm.LostFocus += (_, _) =>
        {
            mismatchTimer.Stop();
            mismatchShown = Mismatched();
            Show();
        };
        dialog.Closed += (_, _) => mismatchTimer.Stop();
        Validate();

        dialog.PrimaryButtonClick += async (_, args) =>
        {
            var deferral = args.GetDeferral();
            dialog.IsPrimaryButtonEnabled = false;
            var outcome = await apply(current.Password, fresh.Password, remember.IsChecked == true);
            if (outcome.Result != EncryptionResult.Done)
            {
                args.Cancel = true;
                failure = outcome.Result switch
                {
                    EncryptionResult.WrongPassphrase => Text.Get("EncryptWrong"),
                    EncryptionResult.Busy => Text.Get("EncryptBusy"),
                    _ => outcome.Message,
                };
                if (outcome.Result == EncryptionResult.WrongPassphrase)
                {
                    current.SelectAll();
                    current.Focus(FocusState.Programmatic);
                }
                Show();
                Validate();
            }
            deferral.Complete();
        };
        await dialog.ShowAsync();
    }

    /// <summary>The folder is left after removal</summary>
    public static async Task RemovedAsync(XamlRoot root, string folder, bool dataRemoved)
    {
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = Text.Get("RemovedTitle"),
            Content = new TextBlock
            {
                Text = Text.Format(dataRemoved ? "RemovedBody" : "RemovedBodyDataKept", folder),
                TextWrapping = TextWrapping.Wrap,
                IsTextSelectionEnabled = true,
            },
            CloseButtonText = Text.Get("RemovedClose"),
        };
        await dialog.ShowAsync();
    }

    private static void Section(StackPanel body, string header, IEnumerable<string> lines)
    {
        var list = lines.ToList();
        if (list.Count == 0)
        {
            return;
        }
        body.Children.Add(new TextBlock { Text = header, Style = (Style)Application.Current.Resources["BodyStrongTextBlockStyle"] });
        foreach (var line in list)
        {
            var text = new TextBlock { Text = line, TextWrapping = TextWrapping.Wrap };
            Themed.Brush(text, "TextFillColorSecondaryBrush", (block, brush) => block.Foreground = brush);
            body.Children.Add(text);
        }
    }
}

public enum EncryptionMode { Enable, Change, Disable }
