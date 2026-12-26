using Youpdated.Core.ViewModels;

namespace Youpdated.Core.Platform;

internal sealed class ConfigScope(AppServices services, ConfigName name) : ILocalStateStore
{
    public ConfigName Name { get; set; } = name;

    public string? ReadKey() => services.Credentials.Read(Name);

    public void WriteKey(string key) => services.Credentials.Write(key, Name);

    public void DeleteKey() => services.Credentials.Delete(Name);

    public void Show(NotificationRequest request) => services.Notifications.Show(request with { Config = Name });

    public void Withdraw(IReadOnlyCollection<string> itemIds) => services.Notifications.Remove(itemIds, Name);

    public LocalState Load()
    {
        var state = services.LocalState.Load();
        return Name == ConfigName.Default ? state : state with { LastDigestAt = state.For(Name).LastDigestAt };
    }

    public void Save(LocalState state)
    {
        if (Name != ConfigName.Default)
        {
            state = state.With(Name, options => options with { LastDigestAt = state.LastDigestAt })
                with { LastDigestAt = services.LocalState.Load().LastDigestAt };
        }
        services.LocalState.Save(state);
    }

    public void Delete() => services.LocalState.Delete();
}
