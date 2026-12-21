using System.Runtime.InteropServices;
using Youpdated.Core.Platform;

namespace Youpdated.App.Platform;

/// <summary>Windows' idle time, from the last input</summary>
internal sealed class IdleClock : IIdleClock
{
    [StructLayout(LayoutKind.Sequential)]
    private struct LastInputInfo
    {
        public uint Size;
        public uint Time;
    }

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetLastInputInfo(ref LastInputInfo info);

    public TimeSpan IdleTime
    {
        get
        {
            var info = new LastInputInfo { Size = (uint)Marshal.SizeOf<LastInputInfo>() };
            if (!GetLastInputInfo(ref info))
            {
                return TimeSpan.Zero;
            }
            return TimeSpan.FromMilliseconds(unchecked((uint)Environment.TickCount - info.Time));
        }
    }
}

/// <summary>Calls back when this session locks: Win+L, the screen saver's lock, switching users</summary>
internal sealed class SessionEvents : IDisposable
{
    private const string ClassName = "YoupdatedSessionEvents";
    private const uint WmWtsSessionChange = 0x02B1;
    private const int WtsSessionLock = 0x7;
    private const uint NotifyForThisSession = 0;
    private static readonly IntPtr MessageOnly = new(-3);

    private delegate IntPtr WindowProc(IntPtr window, uint message, IntPtr wParam, IntPtr lParam);

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct WindowClass
    {
        public uint Size;
        public uint Style;
        public IntPtr Proc;
        public int ClassExtra;
        public int WindowExtra;
        public IntPtr Instance;
        public IntPtr Icon;
        public IntPtr Cursor;
        public IntPtr Background;
        public string? MenuName;
        public string ClassName;
        public IntPtr SmallIcon;
    }

    [DllImport("user32.dll", EntryPoint = "RegisterClassExW", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern ushort RegisterClassEx(ref WindowClass windowClass);

    [DllImport("user32.dll", EntryPoint = "CreateWindowExW", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr CreateWindowEx(
        uint exStyle, string className, string name, uint style, int x, int y, int width, int height,
        IntPtr parent, IntPtr menu, IntPtr instance, IntPtr param);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool DestroyWindow(IntPtr window);

    [DllImport("user32.dll", EntryPoint = "DefWindowProcW")]
    private static extern IntPtr DefWindowProc(IntPtr window, uint message, IntPtr wParam, IntPtr lParam);

    [DllImport("kernel32.dll", EntryPoint = "GetModuleHandleW", CharSet = CharSet.Unicode)]
    private static extern IntPtr GetModuleHandle(string? name);

    [DllImport("wtsapi32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool WTSRegisterSessionNotification(IntPtr window, uint flags);

    [DllImport("wtsapi32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool WTSUnRegisterSessionNotification(IntPtr window);

    private readonly Action _locked;
    private readonly WindowProc _proc;
    private readonly IntPtr _window;
    private readonly bool _registered;

    /// <param name="locked">Called on the UI thread</param>
    /// <param name="log">Why it couldn't listen</param>
    public SessionEvents(Action locked, Action<string> log)
    {
        _locked = locked;
        _proc = OnMessage;
        var instance = GetModuleHandle(null);
        var windowClass = new WindowClass
        {
            Size = (uint)Marshal.SizeOf<WindowClass>(),
            Proc = Marshal.GetFunctionPointerForDelegate(_proc),
            Instance = instance,
            ClassName = ClassName,
        };
        if (RegisterClassEx(ref windowClass) == 0)
        {
            log($"Lock when Windows locks: RegisterClassEx failed ({Marshal.GetLastWin32Error()})");
            return;
        }
        _window = CreateWindowEx(0, ClassName, "", 0, 0, 0, 0, 0, MessageOnly, IntPtr.Zero, instance, IntPtr.Zero);
        if (_window == IntPtr.Zero)
        {
            log($"Lock when Windows locks: CreateWindowEx failed ({Marshal.GetLastWin32Error()})");
            return;
        }
        _registered = WTSRegisterSessionNotification(_window, NotifyForThisSession);
        if (!_registered)
        {
            log($"Lock when Windows locks: WTSRegisterSessionNotification failed ({Marshal.GetLastWin32Error()})");
        }
    }

    public void Dispose()
    {
        if (_registered)
        {
            WTSUnRegisterSessionNotification(_window);
        }
        if (_window != IntPtr.Zero)
        {
            DestroyWindow(_window);
        }
    }

    private IntPtr OnMessage(IntPtr window, uint message, IntPtr wParam, IntPtr lParam)
    {
        if (message == WmWtsSessionChange && wParam == WtsSessionLock)
        {
            _locked();
        }
        return DefWindowProc(window, message, wParam, lParam);
    }
}
