import AppKit
import SwiftUI

private enum HoverLink {
    static let color = Color(nsColor: .linkColor)
    static let underline = 0.7

    static func opacity(hovering: Bool, pressed: Bool) -> Double {
        pressed ? 0.55 : hovering ? 0.8 : 1
    }
}

/// A link, with actual clarity to it's function
struct HoverLinkStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        HoverLinkLabel(configuration: configuration)
    }
}

private struct HoverLinkLabel: View {
    let configuration: ButtonStyleConfiguration
    @Environment(\.isEnabled) private var enabled
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var hovering = false

    var body: some View {
        configuration.label
            .foregroundStyle(enabled ? HoverLink.color : Color.secondary)
            .opacity(HoverLink.opacity(hovering: hovering, pressed: configuration.isPressed))
            .underline(hovering && enabled, color: HoverLink.color.opacity(hovering ? HoverLink.underline : 0))
            .contentShape(Rectangle())
            .pointerStyle(enabled ? .link : nil)
            .onHover { inside in
                withAnimation(reduceMotion ? nil : .easeOut(duration: 0.15)) { hovering = inside }
            }
    }
}

extension ButtonStyle where Self == HoverLinkStyle {
    static var hoverLink: HoverLinkStyle { HoverLinkStyle() }
}

struct LinkedText: View {
    let text: AttributedString
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var hovered: Int?
    @State private var pressed: Int?

    var body: some View {
        styled.overlayPreferenceValue(Text.LayoutKey.self) { layouts in
            GeometryReader { geometry in
                ForEach(Self.areas(layouts, in: geometry), id: \.self) { area in
                    LinkArea(url: area.url) { inside in
                        withAnimation(reduceMotion ? nil : .easeOut(duration: 0.15)) {
                            if inside { hovered = area.link } else if hovered == area.link { hovered = nil }
                        }
                    } press: { down in
                        pressed = down ? area.link : nil
                    }
                    .frame(width: area.frame.width, height: area.frame.height)
                    .offset(x: area.frame.minX, y: area.frame.minY)
                }
            }
        }
    }

    private var styled: Text {
        var result = Text(verbatim: "")
        var index = 0
        for (link, range) in text.runs[\.link] {
            var part = AttributedString(text[range])
            guard let link else {
                result = result + Text(part)
                continue
            }
            let color = HoverLink.color.opacity(
                HoverLink.opacity(hovering: hovered == index, pressed: pressed == index))
            part.foregroundColor = color
            if hovered == index {
                part.underlineStyle = Text.LineStyle(color: color.opacity(HoverLink.underline))
            }
            result = result + Text(part).customAttribute(LinkRun(index: index, url: link))
            index += 1
        }
        return result
    }

    private static func areas(_ layouts: Text.LayoutKey.Value, in geometry: GeometryProxy) -> [Area] {
        layouts.flatMap { anchored in
            let origin = geometry[anchored.origin]
            return anchored.layout.joined().compactMap { run in
                run[LinkRun.self].map {
                    Area(link: $0.index, url: $0.url,
                         frame: run.typographicBounds.rect.offsetBy(dx: origin.x, dy: origin.y))
                }
            }
        }
    }

    private struct Area: Hashable {
        let link: Int
        let url: URL
        let frame: CGRect
    }
}

private struct LinkRun: TextAttribute {
    let index: Int
    let url: URL
}

private struct LinkArea: View {
    let url: URL
    let hover: (Bool) -> Void
    let press: (Bool) -> Void
    @Environment(\.openURL) private var openURL

    var body: some View {
        Button { openURL(url) } label: { Color.clear.contentShape(Rectangle()) }
            .buttonStyle(LinkAreaStyle(press: press))
            .pointerStyle(.link)
            .onHover(perform: hover)
            .onContinuousHover { _ in
                let editor = NSApp.keyWindow?.firstResponder as? NSTextView
                editor?.linkTextAttributes = [.cursor: NSCursor.pointingHand]
            }
            .accessibilityHidden(true)
            .focusable(false)
    }
}

private struct LinkAreaStyle: ButtonStyle {
    let press: (Bool) -> Void

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .onChange(of: configuration.isPressed) { _, down in press(down) }
    }
}

struct PointingButtonStyle: PrimitiveButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        PointingButton(configuration: configuration)
    }
}

private struct PointingButton: View {
    let configuration: PrimitiveButtonStyleConfiguration
    @Environment(\.isEnabled) private var enabled

    var body: some View {
        Button(configuration).pointerStyle(enabled ? .link : nil)
    }
}

struct PointingSwitchStyle: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View {
        PointingSwitch(configuration: configuration)
    }
}

private struct PointingSwitch: View {
    static let width: CGFloat = 32

    let configuration: ToggleStyleConfiguration
    @Environment(\.isEnabled) private var enabled
    @State private var rowWidth: CGFloat = 0
    @State private var overSwitch = false

    var body: some View {
        Toggle(configuration)
            .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { rowWidth = $0 }
            .onContinuousHover { phase in
                switch phase {
                case .active(let point): overSwitch = point.x >= rowWidth - Self.width
                case .ended: overSwitch = false
                }
            }
            .pointerStyle(enabled && overSwitch ? .link : nil)
    }
}

struct PointingCheckboxStyle: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View {
        Toggle(configuration).toggleStyle(.checkbox).clickable()
    }
}

extension ToggleStyle where Self == PointingSwitchStyle {
    static var pointingSwitch: PointingSwitchStyle { PointingSwitchStyle() }
}

extension ToggleStyle where Self == PointingCheckboxStyle {
    static var pointingCheckbox: PointingCheckboxStyle { PointingCheckboxStyle() }
}

private struct Clickable: ViewModifier {
    @Environment(\.isEnabled) private var enabled

    func body(content: Content) -> some View {
        content.pointerStyle(enabled ? .link : nil)
    }
}

extension View {
    func clickable() -> some View {
        modifier(Clickable())
    }

    func pointingButtons() -> some View {
        buttonStyle(PointingButtonStyle())
    }
}

struct PointingToolbar: NSViewRepresentable {
    func makeNSView(context: Context) -> NSView { Bridge() }
    func updateNSView(_ view: NSView, context: Context) {}

    private final class Bridge: NSView {
        private var observer: NSObjectProtocol?
        private let areas = NSMapTable<NSView, NSTrackingArea>.weakToStrongObjects()

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if let observer { NotificationCenter.default.removeObserver(observer) }
            observer = nil
            guard let window else { return }
            observer = NotificationCenter.default.addObserver(
                forName: NSWindow.didUpdateNotification, object: window, queue: .main
            ) { [weak self] _ in
                MainActor.assumeIsolated { self?.track() }
            }
        }

        private func track() {
            guard let window, let frame = window.contentView?.superview else { return }
            let labels = Set((window.toolbar?.items ?? []).map(\.label).filter { !$0.isEmpty })
            for bar in frame.subviews where bar !== window.contentView { track(bar, labels) }
        }

        private func track(_ view: NSView, _ labels: Set<String>) {
            if let label = view.accessibilityLabel(), labels.contains(label) {
                let old = areas.object(forKey: view)
                guard old?.rect != view.bounds else { return }
                if let old { view.removeTrackingArea(old) }
                let area = NSTrackingArea(rect: view.bounds, options: [.cursorUpdate, .activeInKeyWindow], owner: self)
                view.addTrackingArea(area)
                areas.setObject(area, forKey: view)
                return
            }
            for view in view.subviews { track(view, labels) }
        }

        override func cursorUpdate(with event: NSEvent) { NSCursor.pointingHand.set() }
    }
}
