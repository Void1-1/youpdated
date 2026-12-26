using Microsoft.UI.Xaml;
using Microsoft.Windows.AppLifecycle;

namespace Youpdated.App;

public partial class App : Application
{
    private readonly AppController _controller = new(configs => new MainWindow(configs));

    public App()
    {
        InitializeComponent();
        AppLog.Load();
        UnhandledException += (_, args) => AppLog.Write($"Unhandled: {args.Message}{Environment.NewLine}{args.Exception}");
        AppDomain.CurrentDomain.UnhandledException += (_, args) => AppLog.Write($"Unhandled: {args.ExceptionObject}");
    }

    protected override async void OnLaunched(LaunchActivatedEventArgs args)
    {
        try
        {
            await _controller.LaunchAsync(AppInstance.GetCurrent().GetActivatedEventArgs());
        }
        catch (Exception exc)
        {
            AppLog.Write($"Launch failed: {exc}");
            throw;
        }
    }
}
