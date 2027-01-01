using Youpdated.Core.Platform;

namespace Youpdated.Core.Tests;

public class WindowBoundsTests
{
    private static readonly WindowBounds Small = new(0, 0, 1024, 720);

    [Fact]
    public void AWindowThatFitsStaysWhereItIs()
    {
        var window = new WindowBounds(100, 40, 560, 600);
        Assert.Equal(window, window.Within(Small));
    }

    [Fact]
    public void AWindowPastTheTaskbarMovesUp()
    {
        Assert.Equal(new WindowBounds(156, 0, 560, 720), new WindowBounds(156, 156, 560, 720).Within(Small));
        Assert.Equal(new WindowBounds(464, 120, 560, 600), new WindowBounds(900, 400, 560, 600).Within(Small));
    }

    [Fact]
    public void AWindowTallerThanTheAreaShrinks()
    {
        Assert.Equal(new WindowBounds(156, 0, 840, 696), new WindowBounds(156, 156, 840, 1080).Within(new(0, 0, 1366, 696)));
    }

    [Fact]
    public void AnAreaCanStartAnywhere()
    {
        var area = new WindowBounds(-1280, 48, 1280, 976);
        Assert.Equal(new WindowBounds(-1280, 48, 560, 720), new WindowBounds(-1400, 0, 560, 720).Within(area));
        Assert.Equal(new WindowBounds(-560, 304, 560, 720), new WindowBounds(-200, 900, 560, 720).Within(area));
    }
}
