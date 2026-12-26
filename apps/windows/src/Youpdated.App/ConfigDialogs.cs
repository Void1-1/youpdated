using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Youpdated.App.Views;
using Youpdated.Core.Contract;
using Youpdated.Core.Engine;
using Youpdated.Core.ViewModels;

namespace Youpdated.App;

/// <summary>What a new config is made for</summary>
internal abstract record ConfigDraft
{
    public sealed record Add(AddDraft What) : ConfigDraft;

    public sealed record ImportFile(string Path) : ConfigDraft;
}

/// <summary>What to do with the other configs when multiple configs are turned off</summary>
internal enum TurnOffChoice { Cancel, Close, Merge, Choose }

/// <summary>Dialogs for several configs</summary>
internal static class ConfigDialogs
{
    private const double BodyWidth = 420;

    private static TextBlock Paragraph(string text, bool secondary = false)
    {
        var block = new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap };
        if (secondary)
        {
            Themed.Brush(block, "TextFillColorSecondaryBrush", (paragraph, brush) => paragraph.Foreground = brush);
        }
        return block;
    }

    private static InfoBar Problem() => new() { Severity = InfoBarSeverity.Error, IsClosable = false };

    private static void Say(InfoBar bar, string? message)
    {
        bar.Message = message ?? "";
        bar.IsOpen = message is not null;
    }

    private static bool IsExpected(Exception exc) =>
        exc is ConfigChangeException or EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException;

    private static async Task KeepOpenAsync(ContentDialog dialog, ContentDialogButtonClickEventArgs args, InfoBar problem, Func<Task<bool>> body)
    {
        var deferral = args.GetDeferral();
        dialog.IsPrimaryButtonEnabled = false;
        Say(problem, null);
        try
        {
            args.Cancel = !await body();
        }
        catch (Exception exc) when (IsExpected(exc))
        {
            args.Cancel = true;
            Say(problem, exc.Message);
        }
        finally
        {
            dialog.IsPrimaryButtonEnabled = true;
            deferral.Complete();
        }
    }

    public static async Task<bool> UnlockAsync(XamlRoot root, ConfigsViewModel configs, AppViewModel app)
    {
        await ConfigsViewModel.WakeAsync(app);
        if (app.IsLocked)
        {
            var passphrase = new PasswordBox { Header = Text.Get("EncryptPassphrase") };
            var remember = new CheckBox { Content = Text.Get("EncryptRemember"), IsChecked = app.Unlock.Remember, Visibility = Bind.Show(app.Settings.CanRemember) };
            var problem = Problem();
            var dialog = new ContentDialog
            {
                XamlRoot = root,
                Title = Text.Format("UnlockTitle", app.ConfigName.Display),
                Content = new StackPanel { Spacing = 12, Width = 340, Children = { Paragraph(Text.Get("UnlockBody"), secondary: true), passphrase, remember, problem } },
                PrimaryButtonText = Text.Get("UnlockButtonInline/Content"),
                CloseButtonText = Text.Get("Cancel"),
                DefaultButton = ContentDialogButton.Primary,
            };
            dialog.Opened += (_, _) => passphrase.Focus(FocusState.Programmatic);
            dialog.PrimaryButtonClick += async (_, args) => await KeepOpenAsync(dialog, args, problem, async () =>
            {
                if (passphrase.Password.Length == 0)
                {
                    Say(problem, Text.Get("UnlockEmpty"));
                    return false;
                }
                app.Unlock.Passphrase = passphrase.Password;
                app.Unlock.Remember = remember.IsChecked == true;
                if (await app.Unlock.UnlockAsync())
                {
                    return true;
                }
                Say(problem, app.Unlock.Error ?? Text.Get("UnlockFailed"));
                passphrase.Password = "";
                passphrase.Focus(FocusState.Programmatic);
                return false;
            });
            await dialog.ShowAsync();
        }
        if (!app.IsReady)
        {
            await configs.RestAsync(app);
            return false;
        }
        configs.OpenBehind(app);
        return true;
    }

    /// <summary>One after another, until one is canceled</summary>
    public static async Task UnlockAsync(XamlRoot root, ConfigsViewModel configs, IReadOnlyList<AppViewModel> apps)
    {
        foreach (var app in apps)
        {
            if (configs.IsLocked(app) && !await UnlockAsync(root, configs, app))
            {
                return;
            }
        }
    }

    /// <summary>A name for a file's config, from its folder</summary>
    private static string NameFor(string file)
    {
        var folder = Path.GetFileName(Path.GetDirectoryName(file) ?? "").ToLowerInvariant();
        var words = new string([.. folder.Select(c => char.IsAsciiLetterOrDigit(c) || c == '_' ? c : ' ')])
            .Split(' ', StringSplitOptions.RemoveEmptyEntries);
        return ConfigName.Parse(string.Join('-', words))?.Display ?? "";
    }

    /// <summary>The new config, in a tab</summary>
    public static async Task<AppViewModel?> NewConfigAsync(XamlRoot root, ConfigsViewModel configs, ConfigDraft? draft = null)
    {
        var name = new TextBox
        {
            Header = Text.Get("ConfigNameLabel"),
            PlaceholderText = Text.Get("ConfigNameExample"),
            Text = draft is ConfigDraft.ImportFile file ? NameFor(file.Path) : "",
            IsSpellCheckEnabled = false,
        };
        var saved = ConfigListFlyout.Caption("");
        saved.TextWrapping = TextWrapping.Wrap;
        var encrypts = new ToggleSwitch { Header = Text.Get("NewConfigEncrypt") };
        var encryptNote = ConfigListFlyout.Caption(Text.Get("NewConfigEncryptNote"));
        encryptNote.TextWrapping = TextWrapping.Wrap;
        var passphrase = new PasswordBox { Header = Text.Get("EncryptPassphrase") };
        var confirm = new PasswordBox { Header = Text.Get("EncryptConfirm") };
        var remember = new CheckBox { Content = Text.Get("EncryptRemember") };
        var secrets = new StackPanel { Spacing = 12, Visibility = Visibility.Collapsed, Children = { passphrase, confirm, remember } };
        var problem = Problem();
        var body = new StackPanel { Spacing = 12, Width = BodyWidth };
        if (draft switch
            {
                ConfigDraft.Add add => Text.Format("NewConfigFollows", add.What.Name ?? add.What.Value),
                ConfigDraft.ImportFile import => Text.Format("NewConfigImports", Path.GetFileName(import.Path)),
                _ => null,
            } is { } purpose)
        {
            body.Children.Add(Paragraph(purpose, secondary: true));
        }
        body.Children.Add(name);
        body.Children.Add(saved);
        if (configs.Primary.Settings.CanEncrypt)
        {
            body.Children.Add(encrypts);
            body.Children.Add(encryptNote);
            body.Children.Add(secrets);
        }
        body.Children.Add(problem);
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = Text.Get("NewConfig"),
            Content = new ScrollViewer { Content = body, MaxHeight = 480 },
            PrimaryButtonText = Text.Get(draft switch
            {
                ConfigDraft.Add => "NewConfigFollow",
                ConfigDraft.ImportFile => "NewConfigImport",
                _ => "NewConfigCreate",
            }),
            CloseButtonText = Text.Get("Cancel"),
            DefaultButton = ContentDialogButton.Primary,
        };

        AppViewModel? created = null;
        void Validate()
        {
            var shown = ConfigName.Parse(name.Text)?.Value ?? "work";
            saved.Text = Text.Format("NewConfigNote", $"configs\\{shown}.yaml", shown);
            var mismatched = encrypts.IsOn && confirm.Password.Length > 0 && confirm.Password != passphrase.Password;
            Say(problem, mismatched ? Text.Get("EncryptMismatch") : null);
            dialog.IsPrimaryButtonEnabled = name.Text.Trim().Length > 0
                && (!encrypts.IsOn || (passphrase.Password.Length > 0 && passphrase.Password == confirm.Password));
        }
        name.TextChanged += (_, _) => Validate();
        passphrase.PasswordChanged += (_, _) => Validate();
        confirm.PasswordChanged += (_, _) => Validate();
        encrypts.Toggled += (_, _) =>
        {
            secrets.Visibility = Bind.Show(encrypts.IsOn);
            encryptNote.Text = encrypts.IsOn
                ? $"{Text.Get("NewConfigEncryptNote")} {Text.Get("NewConfigNoRecovery")}"
                : Text.Get("NewConfigEncryptNote");
            Validate();
        };
        dialog.Opened += (_, _) => name.Focus(FocusState.Programmatic);
        dialog.PrimaryButtonClick += async (_, args) => await KeepOpenAsync(dialog, args, problem, async () =>
        {
            created = await configs.CreateAsync(name.Text, encrypts.IsOn ? passphrase.Password : null, remember.IsChecked == true);
            return true;
        });
        Validate();
        await dialog.ShowAsync();
        return created;
    }

    /// <summary>Ask before deleting a config and its history</summary>
    public static async Task<bool> DeleteAsync(XamlRoot root, AppViewModel app)
    {
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = Text.Format("ConfigDeleteTitle", app.ConfigName.Display),
            Content = Paragraph(Text.Get("ConfigDeleteBody")),
            PrimaryButtonText = Text.Get("Delete"),
            CloseButtonText = Text.Get("Cancel"),
            DefaultButton = ContentDialogButton.Close,
        };
        return await dialog.ShowAsync() == ContentDialogResult.Primary;
    }

    /// <summary>Turn off multiple configs, asking what happens to the ones that are open</summary>
    public static async Task<bool> TurnOffAsync(XamlRoot root, ConfigsViewModel configs)
    {
        var choice = configs.OtherTabs.Count == 0 ? TurnOffChoice.Close : await AskTurnOffAsync(root, configs);
        var agreed = choice switch
        {
            TurnOffChoice.Close => true,
            TurnOffChoice.Merge => await MergeAsync(root, configs),
            TurnOffChoice.Choose => await ChooseDefaultAsync(root, configs),
            _ => false,
        };
        if (agreed)
        {
            await configs.TurnOffAsync();
        }
        return agreed;
    }

    private static async Task<TurnOffChoice> AskTurnOffAsync(XamlRoot root, ConfigsViewModel configs)
    {
        var others = configs.OtherTabs;
        var one = others.Count == 1;
        var choice = TurnOffChoice.Cancel;
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = Text.Get("TurnOffTitle"),
            CloseButtonText = Text.Get("Cancel"),
        };
        var body = new StackPanel { Spacing = 8, Width = BodyWidth };
        var about = Paragraph(Text.Format(one ? "TurnOffOne" : "TurnOffMany", Text.List(others)));
        about.Margin = new Thickness(0, 0, 0, 8);
        body.Children.Add(about);
        foreach (var (text, picks) in new[]
        {
            (Text.Get(one ? "TurnOffSaveOne" : "TurnOffSaveMany"), TurnOffChoice.Close),
            (Text.Format("TurnOffMerge", configs.DefaultTitle), TurnOffChoice.Merge),
            (Text.Get("TurnOffChoose"), TurnOffChoice.Choose),
        })
        {
            var button = new Button { Content = text, HorizontalAlignment = HorizontalAlignment.Stretch };
            if (picks == TurnOffChoice.Close)
            {
                button.Style = (Style)Application.Current.Resources["AccentButtonStyle"];
            }
            button.Click += (_, _) =>
            {
                choice = picks;
                dialog.Hide();
            };
            body.Children.Add(button);
        }
        dialog.Content = body;
        await dialog.ShowAsync();
        return choice;
    }

    private static async Task<bool> ChooseDefaultAsync(XamlRoot root, ConfigsViewModel configs)
    {
        var choices = new RadioButtons { SelectedIndex = 0 };
        var others = configs.Models.Where(app => app != configs.Primary).ToList();
        foreach (var app in others)
        {
            choices.Items.Add(app.ConfigName.Display);
        }
        var problem = Problem();
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = Text.Get("ChooseDefaultTitle"),
            Content = new StackPanel { Spacing = 12, Width = BodyWidth, Children = { Paragraph(Text.Get("ChooseDefaultBody")), choices, problem } },
            PrimaryButtonText = Text.Get("ChooseDefaultButton"),
            CloseButtonText = Text.Get("Cancel"),
            DefaultButton = ContentDialogButton.Primary,
        };
        dialog.PrimaryButtonClick += async (_, args) => await KeepOpenAsync(dialog, args, problem, async () =>
        {
            if (others.ElementAtOrDefault(choices.SelectedIndex) is not { } chosen)
            {
                return false;
            }
            await configs.MakeDefaultAsync(chosen.ConfigName);
            return true;
        });
        return await dialog.ShowAsync() == ContentDialogResult.Primary;
    }

    public static async Task<bool> MergeAsync(XamlRoot root, ConfigsViewModel configs, AppViewModel? source = null)
    {
        var targets = source is null ? [configs.Primary] : configs.Models.Where(app => app != source).ToList();
        var target = targets.Contains(configs.Primary) ? configs.Primary : targets[0];
        var others = source is null ? configs.Models.Where(app => app != target).ToList() : [source];
        var chosen = (source is null ? configs.OtherTabs : others).ToHashSet();
        var passphrases = new Dictionary<AppViewModel, PasswordBox>();

        var about = Paragraph("", secondary: true);
        var into = new ComboBox { Header = Text.Get("MergeInto"), HorizontalAlignment = HorizontalAlignment.Stretch, Visibility = Bind.Show(source is not null) };
        var rows = new StackPanel { Spacing = 8 };
        var targetPassphrase = new PasswordBox();
        var unlock = new Button { Content = Text.Get("UnlockButtonInline/Content"), VerticalAlignment = VerticalAlignment.Bottom };
        var targetRow = new Grid
        {
            ColumnSpacing = 8,
            ColumnDefinitions = { new ColumnDefinition(), new ColumnDefinition { Width = GridLength.Auto } },
            Children = { targetPassphrase, unlock },
        };
        Grid.SetColumn(unlock, 1);
        var exposed = new InfoBar { Severity = InfoBarSeverity.Warning, IsClosable = false };
        var warning = new InfoBar { Severity = InfoBarSeverity.Warning, IsClosable = false, Title = Text.Get("MergeAnywayTitle") };
        var summary = ConfigListFlyout.Caption("");
        var after = new ComboBox
        {
            Header = Text.Get("MergeAfter"),
            HorizontalAlignment = HorizontalAlignment.Stretch,
            Items = { Text.Get("MergeSave"), Text.Get("MergeDelete") },
            SelectedIndex = 0,
        };
        var problem = Problem();
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Content = new ScrollViewer
            {
                MaxHeight = 480,
                Content = new StackPanel
                {
                    Spacing = 12, Width = BodyWidth, Children = { about, into, rows, targetRow, exposed, summary, after, warning, problem },
                },
            },
            CloseButtonText = Text.Get("Cancel"),
            DefaultButton = ContentDialogButton.Primary,
        };
        var agreed = false;
        var merged = false;
        var looks = 0;

        bool IsKept(AppViewModel app) => app.ConfigName == ConfigName.Default || app == configs.Primary;
        List<MergeSource>? Sources()
        {
            var picked = others.Where(app => chosen.Contains(app) && app != target).ToList();
            var sources = picked.Select(app => configs.SourceFor(app, passphrases.GetValueOrDefault(app)?.Password)).OfType<MergeSource>().ToList();
            return sources.Count == 0 || sources.Count < picked.Count ? null : sources;
        }

        void Validate(bool look = true)
        {
            agreed = false;
            warning.IsOpen = false;
            Say(problem, null);
            var name = target.ConfigName.Display;
            dialog.Title = source is null ? Text.Format("MergeTitle", name) : Text.Format("MergeTitleFrom", source.ConfigName.Display);
            dialog.PrimaryButtonText = Text.Get("MergeButton");
            about.Text = Text.Format("MergeBody", name);
            foreach (var (app, box) in passphrases)
            {
                box.Visibility = Bind.Show(chosen.Contains(app) && configs.SourceFor(app) is null);
            }
            targetRow.Visibility = Bind.Show(configs.IsLocked(target));
            targetPassphrase.Header = Text.Format("MergeUnlockFirst", name);
            exposed.IsOpen = !configs.IsEncrypted(target) && others.Any(app => chosen.Contains(app) && configs.IsEncrypted(app));
            exposed.Message = Text.Format("MergeExposed", name);
            var keeps = others.Any(app => chosen.Contains(app) && IsKept(app));
            after.IsEnabled = !keeps;
            if (keeps)
            {
                after.SelectedIndex = 0;
            }
            dialog.IsPrimaryButtonEnabled = ConfigsViewModel.CanMergeInto(target) && Sources() is not null;
            if (look)
            {
                _ = LookAsync();
            }
        }

        async Task LookAsync()
        {
            var mine = ++looks;
            summary.Text = "";
            await Task.Delay(500);
            if (mine != looks || !ConfigsViewModel.CanMergeInto(target) || Sources() is not { } sources)
            {
                return;
            }
            try
            {
                var found = await ConfigsViewModel.PreviewMergeAsync(sources, target);
                if (mine == looks)
                {
                    var (added, already) = (found.Sum(each => each.Added.Count), found.Sum(each => each.Skipped.Count));
                    summary.Text = already == 0
                        ? Text.Format("MergeAdds", added, target.ConfigName.Display)
                        : Text.Format("MergeAddsSome", added, target.ConfigName.Display, already);
                }
            }
            catch (Exception exc) when (IsExpected(exc))
            {
                // A wrong passphrase so far
            }
        }

        async Task WakeTargetAsync()
        {
            var waking = target;
            if (!waking.IsRunning)
            {
                await ConfigsViewModel.WakeAsync(waking);
            }
            if (waking == target)
            {
                Validate();
            }
        }

        foreach (var app in targets)
        {
            into.Items.Add(new ComboBoxItem { Content = app.ConfigName.Display, Tag = app });
        }
        into.SelectedIndex = targets.IndexOf(target);
        into.SelectionChanged += async (_, _) =>
        {
            if (into.SelectedItem is ComboBoxItem { Tag: AppViewModel picked } && picked != target)
            {
                var before = target;
                target = picked;
                Validate();
                await configs.RestAsync(before);
                await WakeTargetAsync();
            }
        };
        foreach (var app in others)
        {
            if (source is null)
            {
                var check = new CheckBox
                {
                    IsChecked = chosen.Contains(app),
                    Content = new StackPanel
                    {
                        Orientation = Orientation.Horizontal,
                        Spacing = 8,
                        Children = { ConfigBadge.Symbol(configs, app, 18), new TextBlock { Text = app.ConfigName.Display } },
                    },
                };
                Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(check, app.ConfigName.Display);
                check.Click += (_, _) =>
                {
                    _ = check.IsChecked == true ? chosen.Add(app) : chosen.Remove(app);
                    Validate();
                };
                rows.Children.Add(check);
            }
            var box = passphrases[app] = new PasswordBox { Header = Text.Format("MergePassphrase", app.ConfigName.Display) };
            box.PasswordChanged += (_, _) => Validate();
            rows.Children.Add(box);
        }
        unlock.Click += async (_, _) =>
        {
            unlock.IsEnabled = false;
            await ConfigsViewModel.WakeAsync(target);
            target.Unlock.Passphrase = targetPassphrase.Password;
            target.Unlock.Remember = false;
            var unlocked = await target.Unlock.UnlockAsync();
            targetPassphrase.Password = "";
            unlock.IsEnabled = true;
            Validate();
            if (!unlocked)
            {
                Say(problem, target.Unlock.Error ?? Text.Get("UnlockFailed"));
            }
        };
        dialog.PrimaryButtonClick += async (_, args) => await KeepOpenAsync(dialog, args, problem, async () =>
        {
            if (Sources() is not { } sources)
            {
                return false;
            }
            if (!agreed)
            {
                var found = await ConfigsViewModel.PreviewMergeAsync(sources, target);
                var asks = Warnings(found, target.ConfigName.Display);
                if (asks.Count > 0)
                {
                    warning.Message = string.Join("\n", asks);
                    warning.IsOpen = true;
                    dialog.PrimaryButtonText = Text.Get("MergeAnyway");
                    agreed = true;
                    return false;
                }
            }
            looks++;
            var result = await configs.MergeAsync(sources, target, after.SelectedIndex == 1, allowPlaintext: agreed);
            merged = true;
            var kept = result.Select(each => each.DeleteError).OfType<string>().ToList();
            if (kept.Count > 0)
            {
                warning.Title = Text.Get("MergeKeptTitle");
                warning.Message = string.Join("\n", kept);
                warning.IsOpen = true;
                dialog.PrimaryButtonText = "";
                dialog.CloseButtonText = Text.Get("Close");
                return false;
            }
            return true;
        });
        Validate();
        dialog.Opened += async (_, _) => await WakeTargetAsync();
        await dialog.ShowAsync();
        await configs.RestAsync(target);
        return merged;
    }

    private static List<string> Warnings(IReadOnlyList<MergedConfig> merged, string into)
    {
        string? Names(Func<MergedConfig, bool> matches)
        {
            var names = merged.Where(matches).Select(each => ConfigName.Parse(each.Name)?.Display ?? each.Name).ToList();
            return names.Count == 0 ? null : Text.List(names);
        }
        var warnings = new List<string>();
        if (Names(each => each.Plaintext) is { } exposed)
        {
            warnings.Add(Text.Format("MergeWarnPlain", exposed, into));
        }
        if (Names(each => each.Proxy) is { } direct)
        {
            warnings.Add(Text.Format("MergeWarnProxy", direct, into));
        }
        return warnings;
    }
}
