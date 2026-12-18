import SwiftUI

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
            .foregroundStyle(enabled ? Color(nsColor: .linkColor) : Color.secondary)
            .opacity(configuration.isPressed ? 0.55 : hovering ? 0.8 : 1)
            .underline(hovering && enabled, color: Color(nsColor: .linkColor).opacity(hovering ? 0.7 : 0))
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
