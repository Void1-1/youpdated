using System.Net;
using System.Net.NetworkInformation;
using Windows.Networking.Connectivity;

namespace Youpdated.App.Platform;

/// <summary>What Windows knows about the network</summary>
internal sealed class NetworkEvents : IDisposable
{
    private readonly Action<bool> _changed;
    private readonly object _gate = new();
    private string? _last;

    /// <param name="changed">Called with the first state, then for each change, from any thread</param>
    public NetworkEvents(Action<bool> changed)
    {
        _changed = changed;
        NetworkInformation.NetworkStatusChanged += OnStatusChanged;
        NetworkChange.NetworkAddressChanged += OnAddressChanged;
        Read();
    }

    public void Dispose()
    {
        NetworkInformation.NetworkStatusChanged -= OnStatusChanged;
        NetworkChange.NetworkAddressChanged -= OnAddressChanged;
    }

    private void OnStatusChanged(object sender) => Read();

    private void OnAddressChanged(object? sender, EventArgs args) => Read();

    private void Read()
    {
        lock (_gate)
        {
            var (available, networks) = Now();
            if (networks == _last)
            {
                return;
            }
            _last = networks;
            _changed(available);
        }
    }

    /// <summary>Nothing can be sent past this PC and its link without one</summary>
    private static bool HasAddress() =>
        NetworkInterface.GetAllNetworkInterfaces()
            .Where(network => network.OperationalStatus == OperationalStatus.Up
                && network.NetworkInterfaceType != NetworkInterfaceType.Loopback)
            .SelectMany(network => network.GetIPProperties().UnicastAddresses)
            .Any(found => !IPAddress.IsLoopback(found.Address) && !IsLinkLocal(found.Address));

    private static bool IsLinkLocal(IPAddress address) =>
        address.IsIPv6LinkLocal || address.GetAddressBytes() is [169, 254, _, _];

    /// <summary>If any network is connected</summary>
    private static (bool Available, string Networks) Now()
    {
        try
        {
            if (!HasAddress())
            {
                return (false, "");
            }
            // Local access counts: Windows says so behind some VPNs, and when its own internet test is turned off
            var connected = NetworkInformation.GetConnectionProfiles()
                .Select(profile => (profile.ProfileName, Level: profile.GetNetworkConnectivityLevel()))
                .Where(profile => profile.Level != NetworkConnectivityLevel.None)
                .Select(profile => $"{profile.ProfileName}:{profile.Level}")
                .Order(StringComparer.Ordinal)
                .ToList();
            return (connected.Count > 0, string.Join('\n', connected));
        }
        catch (Exception)
        {
            return (true, "?");
        }
    }
}
