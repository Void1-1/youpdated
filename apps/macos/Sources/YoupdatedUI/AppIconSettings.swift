import AppKit
import SwiftUI
import YoupdatedKit

/// The seasonal icons' pictures
@MainActor
public enum AppIconArt {
    public static let original: NSImage = NSWorkspace.shared.icon(forFile: Bundle.main.bundlePath)

    public static func image(_ icon: SeasonalIcon?, southern: Bool) -> NSImage {
        icon.flatMap { NSImage(named: $0.assetName(southern: southern)) } ?? original
    }

    public static var region: String? { Locale.current.region?.identifier }
}

/// Settings → View → App Icons: holiday and season icons, each off until turned on, and the default
struct AppIconSections: View {
    @Environment(AppModel.self) private var model
    @State private var open = false
    @State private var expanded: Set<SeasonalIcon.Category> = []
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var region: String? { AppIconArt.region }
    private var today: CalendarDay { CalendarDay(model.currentDate) }

    var body: some View {
        @Bindable var model = model
        let southern = model.appIcon.isSouthern(region: region)
        let current = model.appIcon.icon(on: today, region: region)
        Group {
            Section {
                disclosure(current, southern: southern)
                if open {
                    HStack(spacing: 14) {
                        Image(nsImage: AppIconArt.image(current, southern: southern))
                            .resizable()
                            .frame(width: 64, height: 64)
                            .accessibilityHidden(true)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(String(localized: "Today"))
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            Text(current?.title ?? String(localized: "Youpdated"))
                            if let base = model.appIcon.base {
                                Text(String(localized: "Default: \(base.title)"))
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }
                        .accessibilityElement(children: .combine)
                        Spacer()
                        if model.appIcon.base != nil {
                            Button(String(localized: "Use Original Icon")) { model.appIcon.base = nil }
                        }
                    }
                    Picker(String(localized: "Hemisphere"), selection: $model.appIcon.hemisphere) {
                        ForEach(AppIconOptions.Hemisphere.allCases, id: \.self) { hemisphere in
                            if hemisphere == .automatic {
                                let automatic = AppIconOptions(hemisphere: .automatic).isSouthern(region: region)
                                Text(String(localized: "Automatic (\(automatic ? AppIconOptions.Hemisphere.southern.title : AppIconOptions.Hemisphere.northern.title))"))
                                    .tag(hemisphere)
                            } else {
                                Text(hemisphere.title).tag(hemisphere)
                            }
                        }
                    }
                    .help(String(localized: "Picks the seasons' dates and Christmas in summer or winter"))
                }
            } footer: {
                if open {
                    Text(String(localized: "Seasonal icons shown in Dock and Youpdated's windows"))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }

            ForEach(open ? SeasonalIcon.Category.allCases : []) { category in
                Section {
                    categoryToggle(category)
                    if expanded.contains(category) {
                        ForEach(category.icons) { icon in
                            row(icon, southern: southern)
                        }
                    }
                }
            }
        }
    }

    private func disclosure(_ current: SeasonalIcon?, southern: Bool) -> some View {
        Button {
            withAnimation(Motion.expand(reduceMotion)) { open.toggle() }
        } label: {
            HStack(spacing: 6) {
                Image(systemName: "chevron.right")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                    .rotationEffect(.degrees(open ? 90 : 0))
                    .frame(width: 12, height: 16)
                Text(String(localized: "App Icons"))
                Spacer()
                if !open {
                    Image(nsImage: AppIconArt.image(current, southern: southern))
                        .resizable()
                        .frame(width: 20, height: 20)
                    Text(current?.title ?? String(localized: "Youpdated"))
                        .foregroundStyle(.secondary)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel(String(localized: "App Icons"))
        .accessibilityValue(current?.title ?? String(localized: "Youpdated"))
        .accessibilityHint(open ? String(localized: "Hides the app icon settings") : String(localized: "Shows the app icon settings"))
    }

    private func isOn(_ icon: SeasonalIcon) -> Binding<Bool> {
        Binding(
            get: { model.appIcon.enabled.contains(icon) },
            set: { on in
                if on { model.appIcon.enabled.insert(icon) } else { model.appIcon.enabled.remove(icon) }
            })
    }

    private func categoryToggle(_ category: SeasonalIcon.Category) -> some View {
        let open = expanded.contains(category)
        return Toggle(sources: category.icons.map(isOn), isOn: \.self) {
            HStack(spacing: 6) {
                Button {
                    withAnimation(Motion.expand(reduceMotion)) {
                        if open { expanded.remove(category) } else { expanded.insert(category) }
                    }
                } label: {
                    Image(systemName: "chevron.right")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(.secondary)
                        .rotationEffect(.degrees(open ? 90 : 0))
                        .frame(width: 12, height: 16)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel(open ? String(localized: "Hide \(category.title)") : String(localized: "Show \(category.title)"))
                Text(category.title)
                let count = category.icons.filter(model.appIcon.enabled.contains).count
                Text(String(localized: "\(count) of \(category.icons.count)"))
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
            }
        }
        .toggleStyle(.pointingCheckbox)
    }

    private func row(_ icon: SeasonalIcon, southern: Bool) -> some View {
        let isDefault = model.appIcon.base == icon
        return Toggle(isOn: isOn(icon)) {
            HStack(spacing: 10) {
                Image(nsImage: AppIconArt.image(icon, southern: southern))
                    .resizable()
                    .frame(width: 32, height: 32)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 1) {
                    HStack(spacing: 6) {
                        Text(icon.title)
                        if isDefault {
                            Text(String(localized: "Default"))
                                .font(.caption2.weight(.semibold))
                                .foregroundStyle(.secondary)
                                .padding(.horizontal, 5)
                                .padding(.vertical, 1)
                                .background(Capsule().strokeBorder(.secondary.opacity(0.5), lineWidth: 0.5))
                        }
                    }
                    Text(when(icon, southern: southern))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
        }
        .padding(.leading, 18)
        .contentShape(Rectangle())
        .contextMenu { defaultMenu(icon, isDefault: isDefault) }
        .accessibilityAction(named: isDefault ? String(localized: "Use Original Icon") : String(localized: "Use as Default Icon")) {
            model.appIcon.base = isDefault ? nil : icon
        }
    }

    @ViewBuilder
    private func defaultMenu(_ icon: SeasonalIcon, isDefault: Bool) -> some View {
        if isDefault {
            Button(String(localized: "Use Original Icon")) { model.appIcon.base = nil }
        } else {
            Button(String(localized: "Use as Default Icon")) { model.appIcon.base = icon }
        }
    }

    private func when(_ icon: SeasonalIcon, southern: Bool) -> String {
        guard let next = SeasonalCalendar.next(icon, from: today, southern: southern, region: region) else {
            return String(localized: "No date known yet")
        }
        let calendar = Calendar.current
        let start = next.start.start(in: calendar)
        let end = next.end.start(in: calendar)
        if next.contains(today) {
            return next.days == 1 || next.end == today
                ? String(localized: "Today")
                : String(localized: "Now, until \(end.formatted(.dateTime.month(.abbreviated).day()))")
        }
        let sameYear = next.start.year == today.year && next.end.year == today.year
        let style = sameYear ? Date.FormatStyle().month(.abbreviated).day() : Date.FormatStyle().month(.abbreviated).day().year()
        if next.days == 1 { return start.formatted(style) }
        let interval = Date.IntervalFormatStyle().month(.abbreviated).day()
        return (start..<end).formatted(sameYear ? interval : interval.year())
    }
}
