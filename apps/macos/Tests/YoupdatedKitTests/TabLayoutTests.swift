import Foundation
import Testing
@testable import YoupdatedKit

@Suite struct TabLayoutTests {
    private let a = UUID(), b = UUID(), c = UUID()
    private var order: [UUID] { [a, b, c] }

    private func one(selected: UUID) -> TabLayout {
        var layout = TabLayout()
        layout.place(order)
        layout.select(selected)
        return layout
    }

    @Test func tabsShareAWindow() {
        let layout = one(selected: b)
        #expect(layout.windows.count == 1)
        #expect(layout.windows[0].tabs == [a, b, c])
        #expect(layout.windows[0].selected == b)
    }

    @Test func closingTheSelectedTabSelectsTheNextOrTheLast() {
        var layout = one(selected: b)
        layout.close(b, order: order)
        #expect(layout.windows[0].selected == c)
        layout.close(c, order: order)
        #expect(layout.windows[0].selected == a)
        layout.close(a, order: order)
        #expect(layout.windows.isEmpty)
    }

    @Test func closingAnotherTabKeepsTheSelection() {
        var layout = one(selected: c)
        layout.close(a, order: order)
        #expect(layout.windows[0].selected == c)
    }

    @Test func aTabMovesToItsOwnWindowOnce() {
        var layout = one(selected: b)
        let new = layout.separate(b, order: order)
        #expect(new != nil && layout.window(of: b)?.id == new)
        #expect(layout.window(of: a)?.selected == c)
        #expect(layout.separate(b, order: order) == nil)
        #expect(layout.windows.count == 2)
    }

    @Test func newTabsGoToTheWindowUsedLast() {
        var layout = TabLayout()
        layout.place([a, b])
        let first = layout.windows[0].id
        _ = layout.separate(b, order: order)
        layout.bringToFront(first)
        layout.select(c)
        #expect(layout.window(of: c)?.id == first)
        layout.select(b)
        #expect(layout.front?.tabs == [b])
    }

    @Test func steppingGoesAroundTheEnds() {
        let layout = one(selected: c)
        let id = layout.windows[0].id
        #expect(layout.neighbor(in: id, steps: 1, order: order) == a)
        #expect(layout.neighbor(in: id, steps: -1, order: order) == b)
        var alone = TabLayout()
        alone.select(a)
        #expect(alone.neighbor(in: alone.windows[0].id, steps: 1, order: order) == nil)
    }

    @Test func theCombinedViewKeepsTheTabBehindIt() {
        var layout = one(selected: b)
        let id = layout.windows[0].id
        layout.setCombined(true, in: id)
        #expect(layout.windows[0].combined && layout.windows[0].selected == b)
        #expect(layout.neighbor(in: id, steps: 1, order: order) == a)
        #expect(layout.neighbor(in: id, steps: -1, order: order) == c)
        layout.close(b, order: order)
        #expect(layout.windows[0].combined)
        layout.select(a)
        #expect(!layout.windows[0].combined)
    }
}
