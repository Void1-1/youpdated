import SwiftUI

/// The Add to Youpdated icon, docs/assets/icons/youpdated/add.svg
struct AddToYoupdatedIcon: View {
    var body: some View {
        ZStack {
            NotchedBell().fill(.primary)
            Badge().fill(Color(red: 0xF7 / 255, green: 0x5F / 255, blue: 0x4C / 255))
            Plus().fill(.white)
        }
        .aspectRatio(1, contentMode: .fit)
        .accessibilityHidden(true)
    }

    fileprivate static let badge = CGPoint(x: 424, y: 140)

    private struct NotchedBell: Shape {
        func path(in rect: CGRect) -> Path {
            let scale = min(rect.width, rect.height) / 590
            func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
                CGPoint(x: rect.minX + x * scale, y: rect.minY + y * scale)
            }
            var path = Path()
            path.move(to: p(254, 82))
            path.addCurve(to: p(92, 266), control1: p(142, 82), control2: p(92, 164))
            path.addLine(to: p(92, 370))
            path.addCurve(to: p(46, 452), control1: p(92, 412), control2: p(72, 434))
            path.addCurve(to: p(60, 490), control1: p(26, 466), control2: p(34, 490))
            path.addLine(to: p(448, 490))
            path.addCurve(to: p(462, 452), control1: p(474, 490), control2: p(482, 466))
            path.addCurve(to: p(416, 370), control1: p(436, 434), control2: p(416, 412))
            path.addLine(to: p(416, 305.81))
            path.addCurve(to: p(285.54, 231.57), control1: p(363.17, 303.26), control2: p(314.72, 275.69))
            path.addCurve(to: p(268.29, 82.46), control1: p(256.36, 187.45), control2: p(249.96, 132.07))
            path.addCurve(to: p(254, 82), control1: p(263.64, 82.16), control2: p(258.88, 82))
            path.closeSubpath()
            path.move(to: p(278.93, 59.31))
            path.addCurve(to: p(240.14, 49.39), control1: p(270.42, 46.6), control2: p(253.71, 42.33))
            path.addCurve(to: p(226.04, 86.86), control1: p(226.57, 56.46), control2: p(220.5, 72.6))
            path.addCurve(to: p(261.73, 104.99), control1: p(231.57, 101.12), control2: p(246.95, 108.93))
            path.addCurve(to: p(278.93, 59.31), control1: p(265.18, 89), control2: p(270.98, 73.61))
            path.closeSubpath()
            path.move(to: p(196, 514))
            path.addLine(to: p(312, 514))
            path.addCurve(to: p(254, 574), control1: p(312, 548), control2: p(286, 574))
            path.addCurve(to: p(196, 514), control1: p(222, 574), control2: p(196, 548))
            path.closeSubpath()
            return path
        }
    }

    private struct Badge: Shape {
        func path(in rect: CGRect) -> Path {
            let scale = min(rect.width, rect.height) / 590
            let center = CGPoint(x: rect.minX + AddToYoupdatedIcon.badge.x * scale, y: rect.minY + AddToYoupdatedIcon.badge.y * scale)
            return Path(ellipseIn: CGRect(x: center.x - 132 * scale, y: center.y - 132 * scale, width: 264 * scale, height: 264 * scale))
        }
    }

    private struct Plus: Shape {
        func path(in rect: CGRect) -> Path {
            let scale = min(rect.width, rect.height) / 590
            let center = CGPoint(x: rect.minX + AddToYoupdatedIcon.badge.x * scale, y: rect.minY + AddToYoupdatedIcon.badge.y * scale)
            let long = 174 * scale, wide = 42 * scale
            var path = Path()
            path.addRoundedRect(in: CGRect(x: center.x - wide / 2, y: center.y - long / 2, width: wide, height: long), cornerSize: CGSize(width: wide / 2, height: wide / 2))
            path.addRoundedRect(in: CGRect(x: center.x - long / 2, y: center.y - wide / 2, width: long, height: wide), cornerSize: CGSize(width: wide / 2, height: wide / 2))
            return path
        }
    }
}
