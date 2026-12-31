namespace Youpdated.Core.Platform;

/// <summary>A window's place, or a display's area without the taskbar, in pixels</summary>
public readonly record struct WindowBounds(int X, int Y, int Width, int Height)
{
    public WindowBounds Within(WindowBounds area)
    {
        var width = Math.Min(Width, area.Width);
        var height = Math.Min(Height, area.Height);
        return new WindowBounds(
            Math.Clamp(X, area.X, area.X + area.Width - width),
            Math.Clamp(Y, area.Y, area.Y + area.Height - height),
            width,
            height);
    }
}
