#!/usr/bin/env python3
"""Patch Wow-CaiCai/Coda v0.1.7 sources for iOS 15 deployment.

Run from the Coda-ios15 repo root with the cloned upstream as argv[1]
(default: ./upstream). Idempotent-ish: intended for a fresh clone each CI run.

What this does (features cut / degraded on iOS 15, by design):
- Deployment target 16.0 -> 15.0 (Package.swift, Shared.xcconfig, project.yml).
- NavigationStack/navigationDestination/NavigationLink(value:) -> NavigationView
  based compat stack; value links push DestinationPageView directly, programmatic
  path pushes use hidden isActive links. Mixing both in one stack is the main
  runtime risk to test on device.
- Swift.Duration / ContinuousClock (iOS 16) -> shadow types in-module backed by
  DispatchTime / Task.sleep(nanoseconds:).
- ImageRenderer (iOS 16) -> UIHostingController snapshot renderer.
- ViewThatFits -> width-threshold two-candidate picker.
- LabeledContent / ShareLink -> compat equivalents (share via activity sheet).
- Charts trend chart -> plain bar row (no axis labels).
- No-op degradations: scrollContentBackground, scrollIndicators,
  scrollDismissesKeyboard, toolbarBackground/ColorScheme, menuIndicator,
  contentTransition (numeric/symbol), lineLimit reservesSpace.
- presentationDetents -> UIKit sheet detents (.medium/.large; fixed height
  becomes .medium), presentationDragIndicator via UIKit grabber.
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "upstream")
SRC = ROOT / "Sources" / "Coda"

def patch_file(path: pathlib.Path, fn) -> None:
    if not path.exists():
        print(f"WARN missing {path}")
        return
    s = path.read_text()
    s2 = fn(s)
    if s2 != s:
        path.write_text(s2)
        print(f"patched {path.relative_to(ROOT)}")

# ---------------------------------------------------------------- deployment
patch_file(ROOT / "Package.swift",
           lambda s: s.replace('.iOS("16.0")', '.iOS("15.0")'))
patch_file(ROOT / "Sources/iOS&iPadOS/Config/Shared.xcconfig",
           lambda s: s.replace("IPHONEOS_DEPLOYMENT_TARGET = 16.0",
                               "IPHONEOS_DEPLOYMENT_TARGET = 15.0"))
patch_file(ROOT / "ios/project.yml",
           lambda s: s.replace('iOS: "16.0"', 'iOS: "15.0"'))

# ---------------------------------------------------------------- compat file
COMPAT = r'''
// iOS 15 compatibility shims (added by patch_ios15.py; upstream targets iOS 16+)
import SwiftUI
#if os(iOS)
import UIKit
#endif

// MARK: - Duration / ContinuousClock (Swift stdlib versions are iOS 16+)

struct Duration: Hashable, Comparable, Sendable, Codable {
    var secondsValue: Double
    init(secondsValue: Double) { self.secondsValue = secondsValue }
    static let zero = Duration(secondsValue: 0)
    static func seconds(_ value: Double) -> Duration { Duration(secondsValue: value) }
    static func seconds(_ value: Int) -> Duration { Duration(secondsValue: Double(value)) }
    static func milliseconds(_ value: Double) -> Duration { Duration(secondsValue: value / 1_000) }
    static func milliseconds(_ value: Int) -> Duration { Duration(secondsValue: Double(value) / 1_000) }
    static func microseconds(_ value: Double) -> Duration { Duration(secondsValue: value / 1_000_000) }
    static func microseconds(_ value: Int) -> Duration { Duration(secondsValue: Double(value) / 1_000_000) }
    static func nanoseconds(_ value: Double) -> Duration { Duration(secondsValue: value / 1_000_000_000) }
    var components: (seconds: Int64, attoseconds: Int64) {
        let whole = Int64(secondsValue)
        let frac = secondsValue - Double(whole)
        return (whole, Int64(frac * 1e18))
    }
    static func + (a: Duration, b: Duration) -> Duration { Duration(secondsValue: a.secondsValue + b.secondsValue) }
    static func - (a: Duration, b: Duration) -> Duration { Duration(secondsValue: a.secondsValue - b.secondsValue) }
    static func += (a: inout Duration, b: Duration) { a.secondsValue += b.secondsValue }
    static func -= (a: inout Duration, b: Duration) { a.secondsValue -= b.secondsValue }
    static prefix func - (a: Duration) -> Duration { Duration(secondsValue: -a.secondsValue) }
    static func * (a: Duration, b: Double) -> Duration { Duration(secondsValue: a.secondsValue * b) }
    static func / (a: Duration, b: Double) -> Duration { Duration(secondsValue: a.secondsValue / b) }
    static func < (a: Duration, b: Duration) -> Bool { a.secondsValue < b.secondsValue }
}

struct ContinuousClock: Sendable {
    struct Instant: Hashable, Comparable, Sendable {
        var uptimeNanoseconds: UInt64
        static var now: Instant { Instant(uptimeNanoseconds: DispatchTime.now().uptimeNanoseconds) }
        func duration(to other: Instant) -> Duration {
            Duration(secondsValue: (Double(other.uptimeNanoseconds) - Double(uptimeNanoseconds)) / 1e9)
        }
        func advanced(by duration: Duration) -> Instant {
            let delta = Int64(duration.secondsValue * 1e9)
            return Instant(uptimeNanoseconds: UInt64(max(0, Int64(uptimeNanoseconds) + delta)))
        }
        static func + (a: Instant, b: Duration) -> Instant { a.advanced(by: b) }
        static func - (a: Instant, b: Duration) -> Instant { a.advanced(by: -b) }
        static func - (a: Instant, b: Instant) -> Duration { b.duration(to: a) }
        static func < (a: Instant, b: Instant) -> Bool { a.uptimeNanoseconds < b.uptimeNanoseconds }
    }
    var now: Instant { Instant.now }
    static var now: Instant { Instant.now }
    static var continuous: ContinuousClock { ContinuousClock() }
    init() {}
}

extension Task where Success == Never, Failure == Never {
    static func sleep(for duration: Duration) async throws {
        let ns = UInt64(max(0, duration.secondsValue) * 1e9)
        try await Task.sleep(nanoseconds: ns)
    }
    static func sleep(until instant: ContinuousClock.Instant, clock: ContinuousClock) async throws {
        let remaining = ContinuousClock.Instant.now.duration(to: instant)
        if remaining > .zero { try await sleep(for: remaining) }
    }
}

// MARK: - Navigation (NavigationStack is iOS 16+)

struct DestinationPageView: View {
    let destination: Destination
    var body: some View {
        Color.clear.modifier(DestinationsModifier(destination: destination))
    }
}

struct CompatDestinationLink<Label: View>: View {
    let destination: Destination
    private let label: Label
    init(destination: Destination, @ViewBuilder label: () -> Label) {
        self.destination = destination
        self.label = label()
    }
    var body: some View {
        NavigationLink(destination: DestinationPageView(destination: destination)) { label }
    }
}

struct CompatNavigationStack<Content: View>: View {
    private let content: Content
    private let path: Binding<[Destination]>?
    init(@ViewBuilder content: () -> Content) {
        self.content = content()
        self.path = nil
    }
    init(path: Binding<[Destination]>, @ViewBuilder content: () -> Content) {
        self.content = content()
        self.path = path
    }
    var body: some View {
        NavigationView {
            content.background(hiddenPathLinks)
        }
        .navigationViewStyle(.stack)
    }
    @ViewBuilder
    private var hiddenPathLinks: some View {
        if let path {
            ForEach(Array(path.wrappedValue.enumerated()), id: \.offset) { index, destination in
                NavigationLink(
                    destination: DestinationPageView(destination: destination),
                    isActive: Binding(
                        get: { index < path.wrappedValue.count },
                        set: { active in
                            if !active, index < path.wrappedValue.count {
                                path.wrappedValue.removeSubrange(index...)
                            }
                        }
                    )
                ) { EmptyView() }
                .hidden()
            }
        }
    }
}

// MARK: - ImageRenderer (iOS 16+)

@MainActor
private enum CompatRenderGuard { static var isRendering = false }

@MainActor
final class CompatImageRenderer<Content: View> {
    private let content: Content
    var scale: CGFloat = 1
    init(content: Content) { self.content = content }
    #if os(iOS)
    var uiImage: UIImage? {
        // Several call sites are statics first touched from a view body while
        // SwiftUI is mid-layout (e.g. FeaturedCardShadow inside a ScrollView).
        // drawHierarchy(afterScreenUpdates: true) forces a CATransaction
        // commit there, which re-enters layout of the main window and trips
        // Swift exclusivity in LayoutComputer (crash 2026-12-16). Render the
        // detached host's layer tree instead: no global commit, no re-entry.
        guard !CompatRenderGuard.isRendering else { return nil }
        CompatRenderGuard.isRendering = true
        defer { CompatRenderGuard.isRendering = false }
        let host = UIHostingController(rootView: content)
        host.view.backgroundColor = .clear
        let size = host.sizeThatFits(in: CGSize(width: 4096, height: 4096))
        guard size.width > 0, size.height > 0 else { return nil }
        host.view.frame = CGRect(origin: .zero, size: size)
        host.view.setNeedsLayout()
        host.view.layoutIfNeeded()
        let format = UIGraphicsImageRendererFormat()
        format.scale = scale
        format.opaque = false
        return UIGraphicsImageRenderer(size: size, format: format).image { renderer in
            host.view.layer.render(in: renderer.cgContext)
        }
    }
    var cgImage: CGImage? { uiImage?.cgImage }
    #else
    var nsImage: NSImage? { nil }
    var cgImage: CGImage? { nil }
    #endif
}

// MARK: - ViewThatFits (iOS 16+): width-threshold two-candidate picker

struct CompatViewThatFits<A: View, B: View>: View {
    private let first: A
    private let second: B
    @State private var width: CGFloat = 0
    init(in axes: Axis.Set, @ViewBuilder content: () -> TupleView<(A, B)>) {
        let tuple = content().value
        first = tuple.0
        second = tuple.1
    }
    var body: some View {
        Group {
            if width == 0 || width >= 430 { first } else { second }
        }
        .background(
            GeometryReader { proxy in
                Color.clear
                    .onAppear { width = proxy.size.width }
                    .onChange(of: proxy.size.width) { width = $0 }
            }
        )
    }
}

// MARK: - LabeledContent (iOS 16+)

struct CompatLabeledContent<Label: View, Content: View>: View {
    private let label: Label
    private let content: Content
    init(@ViewBuilder content: () -> Content, @ViewBuilder label: () -> Label) {
        self.content = content()
        self.label = label()
    }
    init(_ title: LocalizedStringKey, @ViewBuilder content: () -> Content) where Label == Text {
        self.label = Text(title)
        self.content = content()
    }
    init(_ title: LocalizedStringKey, value: String) where Label == Text, Content == Text {
        self.label = Text(title)
        self.content = Text(verbatim: value)
    }
    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            label
            Spacer(minLength: 12)
            content.foregroundColor(.secondary).multilineTextAlignment(.trailing)
        }
    }
}

// MARK: - ShareLink (iOS 16+)

#if os(iOS)
struct CompatActivityView: UIViewControllerRepresentable {
    let items: [Any]
    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: items, applicationActivities: nil)
    }
    func updateUIViewController(_ vc: UIActivityViewController, context: Context) {}
}
#endif

struct CompatShareLink<Label: View>: View {
    private let item: Any
    private let label: Label
    @State private var presented = false
    init(item: URL, @ViewBuilder label: () -> Label) {
        self.item = item
        self.label = label()
    }
    #if os(iOS)
    init(item: UIImage, @ViewBuilder label: () -> Label) {
        self.item = item
        self.label = label()
    }
    #endif
    var body: some View {
        Button { presented = true } label: { label }
            #if os(iOS)
            .sheet(isPresented: $presented) { CompatActivityView(items: [item]) }
            #endif
    }
}

// MARK: - Sheet detents via UIKit (SwiftUI presentationDetents is iOS 16+)

#if os(iOS)
private struct CompatSheetDetents: UIViewControllerRepresentable {
    let medium: Bool
    let large: Bool
    let grabber: Bool
    func makeUIViewController(context: Context) -> UIViewController { UIViewController() }
    func updateUIViewController(_ vc: UIViewController, context: Context) {
        DispatchQueue.main.async {
            guard let sheet = vc.sheetPresentationController else { return }
            var detents: [UISheetPresentationController.Detent] = []
            if medium { detents.append(.medium()) }
            if large { detents.append(.large()) }
            if !detents.isEmpty { sheet.detents = detents }
            if grabber { sheet.prefersGrabberVisible = true }
        }
    }
}
#endif

// OSAllocatedUnfairLock is iOS 16+; NSLock-backed shadow (same module wins).
final class OSAllocatedUnfairLock<State>: @unchecked Sendable {
    private let nsLock = NSLock()
    private var state: State
    init(initialState: State) { state = initialState }
    func withLock<R>(_ body: (inout State) throws -> R) rethrows -> R {
        nsLock.lock(); defer { nsLock.unlock() }
        return try body(&state)
    }
    func withLockUnchecked<R>(_ body: (inout State) throws -> R) rethrows -> R {
        try withLock(body)
    }
    func withLockIfAvailable<R>(_ body: (inout State) throws -> R) rethrows -> R? {
        guard nsLock.try() else { return nil }
        defer { nsLock.unlock() }
        return try body(&state)
    }
}
extension OSAllocatedUnfairLock where State == Void {
    convenience init() { self.init(initialState: ()) }
    func lock() { nsLock.lock() }
    func unlock() { nsLock.unlock() }
    func withLockUnchecked<R>(_ body: () throws -> R) rethrows -> R {
        nsLock.lock(); defer { nsLock.unlock() }
        return try body()
    }
}

// Swift Regex is iOS 16+; NSRegularExpression stand-in for lyric parsers.
struct CompatRegexMatch {
    let groups: [String]
    let range: Range<String.Index>
}
func compatRegexMatches(_ pattern: String, in text: String) -> [CompatRegexMatch] {
    guard let regex = try? NSRegularExpression(pattern: pattern) else { return [] }
    let ns = text as NSString
    return regex.matches(in: text, range: NSRange(location: 0, length: ns.length)).compactMap { match in
        guard let range = Range(match.range, in: text) else { return nil }
        let groups = (0..<match.numberOfRanges).map { i -> String in
            let r = match.range(at: i)
            return r.location == NSNotFound ? "" : ns.substring(with: r)
        }
        return CompatRegexMatch(groups: groups, range: range)
    }
}
func compatFirstMatch(_ pattern: String, in text: String) -> CompatRegexMatch? {
    compatRegexMatches(pattern, in: text).first
}

// String(localized:) is iOS 16+; call sites are renamed to this.
func compatLocalizedString(_ key: String) -> String {
    NSLocalizedString(key, comment: "")
}

// MARK: - Modifier degradations

extension View {
    func compatNoop() -> some View { self }
    func compatScrollContentBackground(_ visibility: CompatVisibility) -> some View { self }
    func compatScrollIndicators(_ visibility: CompatScrollIndicatorVisibility) -> some View { self }
    func compatScrollDismissesKeyboard(_ mode: CompatScrollDismissesKeyboardMode) -> some View { self }
    func compatToolbarBackground(_ visibility: CompatVisibility, for bars: CompatToolbarPlacement...) -> some View { self }
    func compatToolbarColorScheme(_ scheme: ColorScheme?, for bars: CompatToolbarPlacement...) -> some View { self }
    func compatMenuIndicator(_ visibility: CompatVisibility) -> some View { self }
    @ViewBuilder
    func compatPresentationDetents(_ detents: [CompatDetent]) -> some View {
        #if os(iOS)
        background(CompatSheetDetents(
            medium: detents.contains(.medium) || detents.contains(where: { if case .height = $0 { return true }; return false }),
            large: detents.contains(.large),
            grabber: false))
        #else
        self
        #endif
    }
    @ViewBuilder
    func compatPresentationDragIndicator(_ visibility: CompatVisibility) -> some View {
        #if os(iOS)
        background(CompatSheetDetents(medium: false, large: false, grabber: true))
        #else
        self
        #endif
    }
    func compatOnGeometryChange<T: Equatable>(
        for type: T.Type,
        of transform: @escaping (GeometryProxy) -> T,
        action: @escaping (T) -> Void
    ) -> some View {
        background(
            GeometryReader { proxy in
                Color.clear
                    .onAppear { action(transform(proxy)) }
                    .onChange(of: transform(proxy)) { action($0) }
            }
        )
    }
}

enum CompatToolbarPlacement { case navigationBar, tabBar, bottomBar, automatic }
enum CompatVisibility { case hidden, visible, automatic }
enum CompatScrollIndicatorVisibility { case never, automatic, visible, hidden }
enum CompatScrollDismissesKeyboardMode { case automatic, immediately, interactively, never }

enum CompatDetent: Equatable {
    case medium
    case large
    case height(CGFloat)
    case fraction(CGFloat)
}
'''
(SRC / "IOS15Compat.swift").write_text(COMPAT.lstrip("\n"))
print("wrote Sources/Coda/IOS15Compat.swift")

# ---------------------------------------------------------------- global renames
RENAMES = [
    (r"\bNavigationStack(?=\s*\{|\s*\(path:)", "CompatNavigationStack"),
    (r"NavigationLink\(value: (.+)\) \{", r"CompatDestinationLink(destination: \1) {"),
    (r"\bViewThatFits\(", "CompatViewThatFits("),
    (r"\bLabeledContent(?=\s*\{|\()", "CompatLabeledContent"),
    (r"\bImageRenderer\(content:", "CompatImageRenderer(content:"),
    (r"\.scrollContentBackground\(", ".compatScrollContentBackground("),
    (r"\.scrollIndicators\(", ".compatScrollIndicators("),
    (r"\.scrollDismissesKeyboard\(", ".compatScrollDismissesKeyboard("),
    (r"\.toolbarBackground\(", ".compatToolbarBackground("),
    (r"(?<![.a-zA-Z])toolbarBackground\(", "compatToolbarBackground("),
    (r"\.toolbarColorScheme\(", ".compatToolbarColorScheme("),
    (r"\.menuIndicator\(", ".compatMenuIndicator("),
    (r"\.presentationDetents\(", ".compatPresentationDetents("),
    (r"\.presentationDragIndicator\(", ".compatPresentationDragIndicator("),
    (r"\.onGeometryChange\(", ".compatOnGeometryChange("),
    # presentationDetents argument literals -> CompatDetent
    (r"compatPresentationDetents\(\[\.medium, \.large\]\)",
     "compatPresentationDetents([.medium, .large])"),
    # contentTransition degradations (unguarded sites only; guarded iOS 17
    # symbolEffect branch keeps the real API)
    (r"\.contentTransition\(\.numericText\(\)\)", ".compatNoop()"),
    (r"\.contentTransition\(\.opacity\)", ".compatNoop()"),
    (r"\.contentTransition\(reduceMotion \? \.identity : \.opacity\)", ".compatNoop()"),
    # lineLimit reservesSpace is iOS 16+
    (r"\.lineLimit\((\d+), reservesSpace: [^)]+\)", r".lineLimit(\1)"),
    # String(localized:) is iOS 16+
    (r"String\(localized: ", "compatLocalizedString("),
    # grouped form style is iOS 16+; iOS 15 default form is grouped-like
    (r"\.formStyle\(\.grouped\)", ".compatNoop()"),
    # lineLimit range form is iOS 16+
    (r"\.lineLimit\(\d+\.\.\.(\d+)\)", r".lineLimit(\1)"),
    # Locale.Language is iOS 16+
    (r"Locale\.current\.language\.languageCode\?\.identifier",
     "Locale.current.languageCode"),
]

swift_files = [p for p in SRC.rglob("*.swift") if p.name != "IOS15Compat.swift"]
for path in swift_files:
    def apply(s, path=path):
        for pattern, repl in RENAMES:
            s = re.sub(pattern, repl, s)
        return s
    patch_file(path, apply)

# ShareLink sites (URL form renames cleanly; image+preview form patched below)
for path in swift_files:
    patch_file(path, lambda s: re.sub(r"\bShareLink\(item: url\)", "CompatShareLink(item: url)", s))

patch_file(SRC / "Features/Pages/ListeningReportShareCard.swift", lambda s: s.replace(
    'ShareLink(item: picture, preview: SharePreview(String(localized: "我的听歌报告 · \\(label)"), image: picture)) {',
    'CompatShareLink(item: image) {',
))

# ---------------------------------------------------------------- navigation core
def patch_navigation(s: str) -> str:
    s = s.replace(
        """struct DestinationsModifier: ViewModifier {""",
        """struct DestinationsModifier: ViewModifier {
    var destination: Destination? = nil""",
    )
    old_body = """    func body(content: Content) -> some View {
        content.navigationDestination(for: Destination.self) { destination in
            ReplaceableDestination(destination: destination) { shown in
                sizedDestinationView(for: shown)
                    #if os(iOS)
                    .environment(\\.sceneScrollPage, .init(section: scrollPage?.section ?? .home,
                                                        path: [shown]))
                    #endif
            }
            .id(destination)
            .environment(\\.pushedDestination, destination)
            .playerContentInset()
            .appNavigationBarBackground()
        }
    }"""
    new_body = """    @ViewBuilder
    func body(content: Content) -> some View {
        if let destination {
            ReplaceableDestination(destination: destination) { shown in
                sizedDestinationView(for: shown)
                    #if os(iOS)
                    .environment(\\.sceneScrollPage, .init(section: scrollPage?.section ?? .home,
                                                        path: [shown]))
                    #endif
            }
            .id(destination)
            .environment(\\.pushedDestination, destination)
            .playerContentInset()
            .appNavigationBarBackground()
        } else {
            content
        }
    }"""
    assert old_body in s, "DestinationsModifier body not found"
    return s.replace(old_body, new_body)

patch_file(SRC / "Features/Navigation.swift", patch_navigation)

# LibraryView settings sheet: drop navigationDestination registration
# (value links now push DestinationPageView directly)
def patch_library(s: str) -> str:
    old = """                    .navigationDestination(for: Destination.self) { destination in
                        // Settings only links to its own pages; the rest goes through openDestination below.
                        if case .settings(let page) = destination { SettingsPageView(page: page) }
                    }
"""
    assert old in s, "LibraryView navigationDestination not found"
    return s.replace(old, "")

patch_file(SRC / "Features/Pages/LibraryView.swift", patch_library)

# ---------------------------------------------------------------- Charts -> bars
def patch_report(s: str) -> str:
    s = s.replace("import Charts\n", "")
    old = """                    Chart(report.buckets) { bucket in
                        BarMark(x: .value("时间", bucket.start, unit: unit),
                                y: .value("分钟", bucket.seconds / 60))
                            .foregroundStyle(bucket.id == peak?.id
                                             ? AnyShapeStyle(Theme.accentGradient)
                                             : AnyShapeStyle(Theme.accent.opacity(0.4)))
                            .cornerRadius(4)
                    }
                    .chartYAxis {
                        AxisMarks(position: .leading) { value in
                            AxisGridLine().foregroundStyle(.quaternary)
                            AxisValueLabel { if let minutes = value.as(Double.self) { Text("\\(Int(minutes))") } }
                        }
                    }
                    .chartXAxis {
                        AxisMarks(values: axisValues) { _ in
                            AxisValueLabel(format: format)
                        }
                    }
                    .frame(height: 180)"""
    new = """                    HStack(alignment: .bottom, spacing: 3) {
                        ForEach(report.buckets) { bucket in
                            RoundedRectangle(cornerRadius: 4)
                                .fill(bucket.id == peak?.id
                                      ? AnyShapeStyle(Theme.accentGradient)
                                      : AnyShapeStyle(Theme.accent.opacity(0.4)))
                                .frame(height: max(2, 180 * bucket.seconds / max(1, peak?.seconds ?? 1)))
                                .frame(maxWidth: .infinity)
                        }
                    }
                    .frame(height: 180, alignment: .bottom)"""
    assert old in s, "Chart block not found"
    s = s.replace(old, new)
    # Charts-only helpers go away with the chart.
    s = re.sub(r"\n    private var unit: Calendar\.Component \{.*?\n    \}\n", "\n", s, flags=re.S)
    s = re.sub(r"\n    private var axisValues: AxisMarkValues \{.*?\n    \}\n", "\n", s, flags=re.S)
    s = re.sub(r"\n    private var format: Date\.FormatStyle \{.*?\n    \}\n", "\n", s, flags=re.S)
    return s

patch_file(SRC / "Features/Pages/ListeningReportView.swift", patch_report)

# PageFormStyle: LabeledContentStyle is iOS 16+; CompatLabeledContent rows
# already carry their own layout, so drop the style and its modifier line.
def patch_page_form(s: str) -> str:
    s = s.replace("        .labeledContentStyle(PageFormLabeledContentStyle())\n", "")
    s = re.sub(r"\nprivate struct PageFormLabeledContentStyle: LabeledContentStyle \{.*?\n\}\n",
               "\n", s, flags=re.S)
    assert "LabeledContentStyle" not in s, "LabeledContentStyle remains"
    return s

patch_file(SRC / "Features/Shared/PageFormStyle.swift", patch_page_form)

# Swift Regex (iOS 16+) in lyric parsers -> NSRegularExpression helper.
def patch_alt_lyrics(s: str) -> str:
    s = s.replace(
        r'''guard let head = line.firstMatch(of: #/^\[(\d+),(\d+)\]/#), let start = Int(head.output.1) else { continue }''',
        r'''guard let head = compatFirstMatch(#"^\[(\d+),(\d+)\]"#, in: line), let start = Int(head.groups[1]) else { continue }''')
    s = s.replace(
        r'''let words = line.matches(of: #/<(\d+),(\d+),\d+>(.*?)(?=<\d+,\d+,\d+>|$)/#)''',
        r'''let words = compatRegexMatches(#"<(\d+),(\d+),\d+>(.*?)(?=<\d+,\d+,\d+>|$)"#, in: line)''')
    s = s.replace("words.map { String($0.output.3) }", "words.map { $0.groups[3] }")
    s = s.replace("guard let offset = Int(word.output.1)", "guard let offset = Int(word.groups[1])")
    s = s.replace(r'''return "(\(start + offset),\(word.output.2),0)\(word.output.3)"''',
                  r'''return "(\(start + offset),\(word.groups[2]),0)\(word.groups[3])"''')
    s = s.replace(r'''yrc.append("[\(start),\(head.output.2)]\(timed.joined())")''',
                  r'''yrc.append("[\(start),\(head.groups[2])]\(timed.joined())")''')
    assert ".output." not in s and "firstMatch(of:" not in s, "regex remains in AlternativeLyricsAPI"
    return s

patch_file(SRC / "Core/API/Shared/AlternativeLyricsAPI.swift", patch_alt_lyrics)

def patch_lyric_decryption(s: str) -> str:
    s = s.replace(
        r'''content.firstMatch(of: #/\[kuwo:([0-7]+)\]/#).flatMap { Int($0.output.1, radix: 8) } ?? 11''',
        r'''compatFirstMatch(#"\[kuwo:([0-7]+)\]"#, in: content).flatMap { Int($0.groups[1], radix: 8) } ?? 11''')
    s = s.replace(
        r'''guard let head = line.firstMatch(of: #/^\[(\d+):(\d+(?:\.\d+)?)\]/#),
                  let minutes = Int(head.output.1), let seconds = Double(head.output.2) else { continue }''',
        r'''guard let head = compatFirstMatch(#"^\[(\d+):(\d+(?:\.\d+)?)\]"#, in: line),
                  let minutes = Int(head.groups[1]), let seconds = Double(head.groups[2]) else { continue }''')
    s = s.replace(
        r'''let words = body.matches(of: #/<(-?\d+),(-?\d+)>([^<]*)/#)''',
        r'''let words = compatRegexMatches(#"<(-?\d+),(-?\d+)>([^<]*)"#, in: body)''')
    s = s.replace("words.map { String($0.output.3) }", "words.map { $0.groups[3] }")
    s = s.replace("guard let a = Int(word.output.1), let b = Int(word.output.2),",
                  "guard let a = Int(word.groups[1]), let b = Int(word.groups[2]),")
    s = s.replace(r'''timed.append("(\(start + timing.start),\(timing.duration),0)\(word.output.3)")''',
                  r'''timed.append("(\(start + timing.start),\(timing.duration),0)\(word.groups[3])")''')
    assert ".output." not in s and "firstMatch(of:" not in s, "regex remains in LyricDecryption"
    return s

patch_file(SRC / "Core/Decryption/LyricDecryption.swift", patch_lyric_decryption)

# TextField axis: is iOS 16+
patch_file(SRC / "Features/Player/SongCommentsColumn.swift",
           lambda s: s.replace('text: $model.draft, axis: .vertical', 'text: $model.draft'))

# ---------------------------------------------------------------- iOS 16 API batch (from CI annotations)
# ShareLink image form: rename pass already rewrote String(localized:) inside.
patch_file(SRC / "Features/Pages/ListeningReportShareCard.swift", lambda s: s.replace(
    'ShareLink(item: picture, preview: SharePreview(compatLocalizedString("我的听歌报告 · \\(label)"), image: picture)) {',
    'CompatShareLink(item: image) {'))
# ImageRenderer multiline init form
patch_file(SRC / "Features/Home/FlowingMixArtwork.swift",
           lambda s: s.replace("let renderer = ImageRenderer(", "let renderer = CompatImageRenderer("))
# LocalizationValue parameter -> String
patch_file(SRC / "Features/Sync/SyncSettingsSection.swift",
           lambda s: s.replace("done: String.LocalizationValue", "done: String"))
# SpatialTapGesture (iOS 16) -> DragGesture minimumDistance 0 location
patch_file(SRC / "Features/Player/NowPlayingView.swift", lambda s: s
    .replace(".simultaneousGesture(SpatialTapGesture(coordinateSpace: .named(NowPlayingQualityControl.rowSpace)).onEnded { value in",
             ".simultaneousGesture(DragGesture(minimumDistance: 0, coordinateSpace: .named(NowPlayingQualityControl.rowSpace)).onEnded { value in")
    .replace("qualityBadgeFrame.contains(value.location)", "qualityBadgeFrame.contains(value.startLocation)")
    .replace("        .menuOrder(.fixed)\n", ""))
# toolbarRole / toolbar(_:for:) / navigationSplitViewStyle / persistentSystemOverlays
patch_file(SRC / "Features/Shared/AppNavigationBarBackground.swift", lambda s: s
    .replace("            .toolbarRole(.navigationStack)\n", "")
    .replace("            .toolbar(phoneLayout.isEnabled && !phoneLandscapeChrome ? .visible : .hidden, for: .navigationBar)\n",
             "            .navigationBarHidden(!(phoneLayout.isEnabled && !phoneLandscapeChrome))\n"))
patch_file(SRC / "Features/IOSMainWindow.swift",
           lambda s: s.replace("content.navigationSplitViewStyle(.balanced)", "content"))
patch_file(SRC / "Features/Shared/PhoneCoverFlow.swift",
           lambda s: s.replace("                .persistentSystemOverlays(.hidden)\n", ""))
# displayModeButtonItem.isHidden is iOS 16
patch_file(SRC / "Features/Shared/MainColumnGeometry.swift",
           lambda s: s.replace("        split.displayModeButtonItem.isHidden = true\n", ""))
# Button.bold() is iOS 16
patch_file(SRC / "Features/Pages/Plugins/PluginInterface.swift",
           lambda s: s.replace("Button(finish) { session.complete() }.bold()",
                               "Button(finish) { session.complete() }.font(.body.bold())"))
# preferringMonochrome is iOS 16
patch_file(SRC / "Features/LiquidGlassTabBarMotion.swift", lambda s: s
    .replace("            .applying(UIImage.SymbolConfiguration.preferringMonochrome())\n", "")
    .replace("            .applying(.preferringMonochrome())\n", ""))
# AVAssetImageGenerator.image(at:) is iOS 16
patch_file(SRC / "Features/Player/NowPlayingMotionCover.swift", lambda s: s.replace(
    "guard let frame = try? await generator.image(at: .zero).image else { return nil }",
    "guard let frame = try? generator.copyCGImage(at: .zero, actualTime: nil) else { return nil }"))
# URL.appending(path:directoryHint:) is iOS 16
def patch_appending(s: str) -> str:
    s = re.sub(r"\.appending\(\s*path:\s*(\"[^\"]*\"),\s*directoryHint: \.(?:isDirectory|notDirectory)\s*\)",
               r".appendingPathComponent(\1)", s)
    assert "directoryHint" not in s, "appending(path:) remains"
    return s
patch_file(SRC / "Core/Player/AutoMix/AutoMixAudioAnalyzer.swift", patch_appending)

# ToolbarContentBuilder buildIf is iOS 16: move condition inside ToolbarItem.
def toolbar_if(path, old, new):
    def fn(s):
        assert old in s, f"toolbar-if pattern not found in {path}"
        return s.replace(old, new)
    patch_file(path, fn)

toolbar_if(SRC / "Features/Player/PlaybackSourcePicker.swift",
    """                if hasCustomSources {
                    ToolbarItem(placement: .primaryAction) {
                        Button { search.start() } label: { Label("查询其余", systemImage: "magnifyingglass") }
                            .disabled(search.isSearching || !search.hasUnasked)
                            .help("查询还没有结果的自定义音源，每个平台查到可用音质即停")
                    }
                }""",
    """                ToolbarItem(placement: .primaryAction) {
                    if hasCustomSources {
                        Button { search.start() } label: { Label("查询其余", systemImage: "magnifyingglass") }
                            .disabled(search.isSearching || !search.hasUnasked)
                            .help("查询还没有结果的自定义音源，每个平台查到可用音质即停")
                    }
                }""")
toolbar_if(SRC / "Features/Pages/LibraryView.swift",
    """            if isPhone {
                ToolbarItem(placement: .primaryAction) {
                    Button {
                        showSettings = true
                    } label: {
                        Image(systemName: "gearshape")
                    }
                    .accessibilityLabel("设置")
                }
            }""",
    """            ToolbarItem(placement: .primaryAction) {
                if isPhone {
                    Button {
                        showSettings = true
                    } label: {
                        Image(systemName: "gearshape")
                    }
                    .accessibilityLabel("设置")
                }
            }""")
toolbar_if(SRC / "Features/Pages/DownloadedMusicView.swift",
    """            if !trackLayout.usesPanel || isSelecting {
                ToolbarItem(placement: .primaryAction) {
                    Button(isSelecting ? compatLocalizedString("完成") : compatLocalizedString("选择")) {
                        selectedIDs = []
                        isSelecting.toggle()
                    }
                    .disabled(isRemoving || (!isSelecting && displayed.isEmpty))
                    .accessibilityIdentifier("select-downloads")
                }
            }""",
    """            ToolbarItem(placement: .primaryAction) {
                if !trackLayout.usesPanel || isSelecting {
                    Button(isSelecting ? compatLocalizedString("完成") : compatLocalizedString("选择")) {
                        selectedIDs = []
                        isSelecting.toggle()
                    }
                    .disabled(isRemoving || (!isSelecting && displayed.isEmpty))
                    .accessibilityIdentifier("select-downloads")
                }
            }""")
toolbar_if(SRC / "Features/Detail/AlbumDetailView.swift",
    """            if errorMessage != nil, downloads.network.connected, album != nil || savedCollectionID != nil {
                ToolbarItem(placement: .primaryAction) {
                    Button { Task { await load() } } label: { Image(systemName: "arrow.clockwise") }
                        .accessibilityLabel("重试")
                        .help("重试")
                }
            }""",
    """            ToolbarItem(placement: .primaryAction) {
                if errorMessage != nil, downloads.network.connected, album != nil || savedCollectionID != nil {
                    Button { Task { await load() } } label: { Image(systemName: "arrow.clockwise") }
                        .accessibilityLabel("重试")
                        .help("重试")
                }
            }""")
toolbar_if(SRC / "Features/Shared/AppNavigationBarBackground.swift",
    """            .toolbar {
                if drawsTitle {
                    ToolbarItem(placement: .principal) {
                        Text(title)
                            .font(.headline)
                            .opacity(mainTitleHidden ? 1 : 0)
                            .animation(.easeInOut(duration: 0.2), value: mainTitleHidden)
                            .accessibilityHidden(!mainTitleHidden)
                    }
                }
            }""",
    """            .toolbar {
                ToolbarItem(placement: .principal) {
                    if drawsTitle {
                        Text(title)
                            .font(.headline)
                            .opacity(mainTitleHidden ? 1 : 0)
                            .animation(.easeInOut(duration: 0.2), value: mainTitleHidden)
                            .accessibilityHidden(!mainTitleHidden)
                    }
                }
            }""")
toolbar_if(SRC / "Features/Shared/AppNavigationBarBackground.swift",
    """                if compactWindowLayout && !player.showNowPlaying {
                    ToolbarItem(placement: .principal) {
                        Text(title)
                            .font(.headline)
                            .accessibilityAddTraits(.isHeader)
                    }
                }""",
    """                ToolbarItem(placement: .principal) {
                    if compactWindowLayout && !player.showNowPlaying {
                        Text(title)
                            .font(.headline)
                            .accessibilityAddTraits(.isHeader)
                    }
                }""")

# Layout protocol (iOS 16): PlaylistActionLayout -> plain HStack view.
def patch_playlist_layout(s: str) -> str:
    start = s.index("struct PlaylistSearchActionKey")
    end = s.index("struct PlaylistDetailView")
    replacement = '''/// iOS 15 stand-in for the Layout-based action bar: equal-share HStack.
struct PlaylistActionLayout<Content: View>: View {
    var spacing: CGFloat
    private let content: Content
    init(spacing: CGFloat, @ViewBuilder content: () -> Content) {
        self.spacing = spacing
        self.content = content()
    }
    var body: some View {
        HStack(spacing: spacing) { content }
            .frame(height: 44)
    }
}

'''
    return s[:start] + replacement + s[end:]
patch_file(SRC / "Features/Detail/PlaylistDetailView.swift", patch_playlist_layout)

# Layout protocol (iOS 16): RubyTextLayout -> measured frame view.
def patch_ruby_layout(s: str) -> str:
    start = s.index("private struct RubyTextLayout")
    end = s.index("extension Font.Weight")
    replacement = '''private struct RubyTextLayout<Content: View>: View {
    private let box: AttributedBox
    private let content: Content
    @State private var width: CGFloat = 0
    init(attributed: NSAttributedString, @ViewBuilder content: () -> Content) {
        box = AttributedBox(attributed)
        self.content = content()
    }
    var body: some View {
        let fitted = RubyAttributedString.fittedSize(
            box.string, width: width > 0 ? width : .greatestFiniteMagnitude)
        content
            .frame(height: ceil(fitted.height))
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                GeometryReader { proxy in
                    Color.clear
                        .onAppear { width = proxy.size.width }
                        .onChange(of: proxy.size.width) { width = $0 }
                }
            )
    }
}

'''
    return s[:start] + replacement + s[end:]
patch_file(SRC / "DesignSystem/RubyText.swift", patch_ruby_layout)

# UIViewRepresentable sizeThatFits(ProposedViewSize) is iOS 16: drop it;
# KaraokeLineView gets intrinsic size via fixed frame at call sites is not
# available, so rely on the view's own sizing (degraded row height risk).
def drop_size_that_fits(s: str) -> str:
    s = re.sub(r"\n[ ]+func sizeThatFits\(_ proposal: ProposedViewSize, (?:nsView|uiView): [^)]+\)[^\{]*\{(?:[^{}]|\{[^{}]*\})*\}\n",
               "\n", s)
    return s
patch_file(SRC / "Features/Player/KaraokeLyricLine.swift", drop_size_that_fits)
patch_file(SRC / "Features/Player/IOSSystemVolumeSlider.swift", drop_size_that_fits)

# CGPath.subtracting is iOS 16: even-odd fill cuts the note out instead.
patch_file(SRC / "DesignSystem/LibraryStackIcon.swift", lambda s: s
    .replace("return Path(stack.subtracting(note))",
             "var combined = Path(stack)\n            combined.addPath(Path(note))\n            return combined")
    .replace("GlyphShape().fill(Color.black)",
             "GlyphShape().fill(Color.black, style: FillStyle(eoFill: true))"))

# ---------------------------------------------------------------- error surface
# CI logs need repo admin to read via API; emit the first compiler errors as
# workflow-command annotations instead, which are readable via check-runs API.
WRAPPER = r'''#!/bin/bash
err=$(mktemp)
"$(/usr/bin/xcrun -f swiftc)" "$@" 2>"$err"
rc=$?
cat "$err" >&2
if [ $rc -ne 0 ] && grep -q "error:" "$err"; then
  python3 - "$err" <<'PYEOF'
import fcntl, pathlib, sys
counter = pathlib.Path("/tmp/coda-ann-count")
lock = open("/tmp/coda-ann.lock", "w")
fcntl.flock(lock, fcntl.LOCK_EX)
n = int(counter.read_text()) if counter.exists() else 0
lines = [l for l in pathlib.Path(sys.argv[1]).read_text(errors="replace").splitlines() if "error:" in l]
for line in lines:
    if n >= 9:
        break
    print("::error::" + line.replace("%", "%25").replace("\r", "%0D")[:500])
    n += 1
counter.write_text(str(n))
PYEOF
fi
rm -f "$err"
exit $rc
'''
# NOTE: SWIFT_EXEC wrapper broke the app target ("invalid driver name:
# swiftc-wrap"); precheck annotations below are the error channel instead.


# ------------------------------------------------- plugin index add: paste
# Upstream uses .alert with a TextField; on iOS 15 the alert text field does
# not offer paste, and there is no other way to enter the address. Replace
# with a sheet: manual TextField + explicit paste-from-clipboard button, and
# prefill from the clipboard when it holds an http(s) link.
def _plugin_index_paste(s: str) -> str:
    s = s.replace(
        """                    Button {
                        address = ""
                        showsAdd = true
                    }""",
        """                    Button {
                        let clip = (Platform.pasteboardString ?? "")
                            .trimmingCharacters(in: .whitespacesAndNewlines)
                        address = clip.hasPrefix("http") ? clip : ""
                        showsAdd = true
                    }""")
    old_alert = """        .alert("添加插件源", isPresented: $showsAdd) {
            TextField("https://…/index.json", text: $address)
                #if os(iOS)
                .textInputAutocapitalization(.never)
                .keyboardType(.URL)
                #endif
                .autocorrectionDisabled()
            Button("取消", role: .cancel) {}
            Button("添加") {
                let value = address
                isAdding = true
                Task {
                    defer { isAdding = false }
                    do { try await manager.addIndex(value) } catch { self.error = error.localizedDescription }
                }
            }
        }"""
    new_sheet = """        .sheet(isPresented: $showsAdd) {
            NavigationView {
                Form {
                    Section {
                        TextField("https://…/index.json", text: $address)
                            #if os(iOS)
                            .textInputAutocapitalization(.never)
                            .keyboardType(.URL)
                            #endif
                            .autocorrectionDisabled()
                        Button("从剪切板粘贴") {
                            if let clip = Platform.pasteboardString {
                                address = clip.trimmingCharacters(in: .whitespacesAndNewlines)
                            }
                        }
                    }
                    Section {
                        Button("添加") {
                            let value = address.trimmingCharacters(in: .whitespacesAndNewlines)
                            showsAdd = false
                            isAdding = true
                            Task {
                                defer { isAdding = false }
                                do { try await manager.addIndex(value) } catch { self.error = error.localizedDescription }
                            }
                        }
                        .disabled(address.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                        Button("取消", role: .cancel) { showsAdd = false }
                    }
                }
                .navigationTitle("添加插件源")
                #if os(iOS)
                .navigationBarTitleDisplayMode(.inline)
                #endif
            }
        }"""
    assert old_alert in s, "plugin index alert block not found"
    return s.replace(old_alert, new_sheet)

patch_file(SRC / "Features/Pages/Plugins/PluginsView.swift", _plugin_index_paste)

# ------------------------------------------- web sign-in crash hardening
# Apple Music sign-in (music.apple.com in WKWebView) crashes on iOS 15.
# Two iOS-15-specific hazards in the upstream flow:
# 1. The sign-in page is a sheet, and the plugin web page is presented as a
#    second sheet from inside it (`.sheet(isPresented:)` in
#    PlatformLoginSheet). Sheet-on-sheet with an AnyView whose identity
#    flips is a known iOS 15 SwiftUI crash area. Show the verification page
#    inline in the sign-in sheet instead of presenting another sheet.
# 2. PluginWebSession has no webViewWebContentProcessDidTerminate handler
#    and no JS alert/confirm/prompt panels; music.apple.com is heavy and
#    its Apple ID flow uses JS panels. Add reload-once recovery and panels.
def _login_inline_verification(s: str) -> str:
    old = """    var body: some View {
        VStack(spacing: Theme.Spacing.section) {"""
    new = """    var body: some View {
        if let verification = login.verification {
            verification
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else {
        VStack(spacing: Theme.Spacing.section) {"""
    assert old in s, "PlatformLoginSheet body not found"
    s = s.replace(old, new)
    old_sheet = """        .onAppear { session.start(addsAccount: addsAccount) }
        .qrLoginLifecycle(isPending: login.method == .qr && login.watchesForeground) { session.start(addsAccount: addsAccount) }
        .sheet(isPresented: Binding(get: { login.verification != nil }, set: { if !$0 { login.cancelVerification() } })) {
            login.verification
        }
    }"""
    new_tail = """        .onAppear { session.start(addsAccount: addsAccount) }
        .qrLoginLifecycle(isPending: login.method == .qr && login.watchesForeground) { session.start(addsAccount: addsAccount) }
        }
    }"""
    assert old_sheet in s, "PlatformLoginSheet verification sheet not found"
    return s.replace(old_sheet, new_tail)

patch_file(SRC / "Features/Pages/PlatformLoginSheet.swift", _login_inline_verification)

def _web_session_hardening(s: str) -> str:
    s = s.replace(
        "    private var cookieWatch: Task<Void, Never>?",
        "    private var cookieWatch: Task<Void, Never>?\n    private var webContentReloads = 0")
    anchor = "    // MARK: Cookies\n"
    assert anchor in s, "PluginWebSession cookies mark not found"
    addition = '''    /// The web content process died (heavy sign-in pages on older devices):
    /// reload a couple of times, then fail the sign-in instead of leaving a
    /// dead page that takes the app down with it.
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        guard !finished else { return }
        if webContentReloads < 2 {
            webContentReloads += 1
            webView.reload()
        } else {
            finish(.failure(PluginError.pageLost))
        }
    }

    // JS panels: the Apple ID sign-in flow uses alert/confirm/prompt; with
    // no WKUIDelegate implementation the page hangs on iOS 15.
    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        #if os(iOS)
        let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "好", style: .default) { _ in completionHandler() })
        presentPanel(alert) { completionHandler() }
        #else
        completionHandler()
        #endif
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        #if os(iOS)
        let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "取消", style: .cancel) { _ in completionHandler(false) })
        alert.addAction(UIAlertAction(title: "好", style: .default) { _ in completionHandler(true) })
        presentPanel(alert) { completionHandler(false) }
        #else
        completionHandler(false)
        #endif
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String,
                 defaultText: String?, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (String?) -> Void) {
        #if os(iOS)
        let alert = UIAlertController(title: nil, message: prompt, preferredStyle: .alert)
        alert.addTextField { $0.text = defaultText }
        alert.addAction(UIAlertAction(title: "取消", style: .cancel) { _ in completionHandler(nil) })
        alert.addAction(UIAlertAction(title: "好", style: .default) { _ in
            completionHandler(alert.textFields?.first?.text)
        })
        presentPanel(alert) { completionHandler(nil) }
        #else
        completionHandler(nil)
        #endif
    }

    #if os(iOS)
    /// Presents a JS panel; `fallback` runs only when nothing can present.
    private func presentPanel(_ alert: UIAlertController, fallback: @escaping () -> Void) {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let scene = scenes.first { $0.activationState == .foregroundActive } ?? scenes.first
        let window = scene?.windows.first(where: \\.isKeyWindow) ?? scene?.windows.first
        var top = window?.rootViewController
        while let presented = top?.presentedViewController, !presented.isBeingDismissed {
            top = presented
        }
        guard let top else { return fallback() }
        top.present(alert, animated: true)
    }
    #endif

'''
    return s.replace(anchor, addition + anchor)

patch_file(SRC / "Features/Pages/Plugins/PluginInterface.swift", _web_session_hardening)

# ------------------------------------------- sync folder bookmark scope
# Sync has no iCloud container entitlement (sideloaded/TrollStore builds
# cannot carry one for someone else's container): the user picks an
# iCloud Drive folder and the app keeps a bookmark. Upstream bookmarks the
# sync subfolder it creates inside the picked folder; on iOS the security
# scope belongs to the picked folder, so after relaunch resolving the
# subfolder bookmark does not restore access and auto-sync never connects
# ("重新连接" every launch). Bookmark the picked folder instead and
# re-derive the sync subfolder on restore. Old subfolder bookmarks still
# resolve: they contain repository.json, so they are used as-is.
def _sync_bookmark_scope(s: str) -> str:
    old = """            return try connectAuthorizedDirectory(root, connectionID: connectionID)
        } catch {
            disconnect()
            throw error
        }
    }

    func restore(bookmark: Data, connectionID: UUID) throws -> Data {"""
    new = """            return try connectAuthorizedDirectory(root, bookmarkURL: selectedURL, connectionID: connectionID)
        } catch {
            disconnect()
            throw error
        }
    }

    func restore(bookmark: Data, connectionID: UUID) throws -> Data {"""
    assert old in s, "SyncRepository connect tail not found"
    s = s.replace(old, new)
    old = """        if url.startAccessingSecurityScopedResource() { scopedURL = url }
        do {
            try checkDirectory(url)
            return try connectAuthorizedDirectory(url, connectionID: connectionID)"""
    new = """        if url.startAccessingSecurityScopedResource() { scopedURL = url }
        do {
            let containsRepository = FileManager.default.fileExists(
                atPath: url.appendingPathComponent("repository.json").path
            )
            let root = containsRepository || url.lastPathComponent == CodaIdentity.syncDirectoryName
                ? url : url.appendingPathComponent(CodaIdentity.syncDirectoryName, isDirectory: true)
            try checkDirectory(root)
            return try connectAuthorizedDirectory(root, bookmarkURL: url, connectionID: connectionID)"""
    assert old in s, "SyncRepository restore body not found"
    s = s.replace(old, new)
    old = """    private func connectAuthorizedDirectory(_ root: URL, connectionID: UUID) throws -> Data {
        try validateRepository(at: root)
        let bookmark: Data
        do {
            #if os(macOS)
            bookmark = try root.bookmarkData(options: .withSecurityScope)
            #else
            bookmark = try root.bookmarkData(options: .minimalBookmark)
            #endif"""
    new = """    private func connectAuthorizedDirectory(_ root: URL, bookmarkURL: URL, connectionID: UUID) throws -> Data {
        try validateRepository(at: root)
        let bookmark: Data
        do {
            #if os(macOS)
            bookmark = try bookmarkURL.bookmarkData(options: .withSecurityScope)
            #else
            bookmark = try bookmarkURL.bookmarkData(options: .minimalBookmark)
            #endif"""
    assert old in s, "SyncRepository connectAuthorizedDirectory not found"
    return s.replace(old, new)

patch_file(SRC / "Core/Sync/SyncRepository.swift", _sync_bookmark_scope)

# ------------------------------------------- featured card shadow crash
# Crash 2026-12-16 17:34 (iOS 15.4.1): FeaturedCard.body, evaluated during
# ScrollView layout, first touches the FeaturedCardShadow static, which
# synchronously rasterized a SwiftUI view via CompatImageRenderer.
# drawHierarchy(afterScreenUpdates: true) committed a CATransaction and
# re-entered main-window layout -> Swift exclusivity fatal in
# LayoutComputer.EngineDelegate.sizeThatFits. The shadow geometry is fixed,
# so draw it with CoreGraphics only; no SwiftUI hosting, no re-entry.
# (CompatImageRenderer itself is also hardened to layer.render above.)
def _featured_card_shadow(s: str) -> str:
    if "import UIKit" not in s:
        s = s.replace("import SwiftUI\n",
                      "import SwiftUI\n#if os(iOS)\nimport UIKit\n#endif\n", 1)
    old = """    static let image: Image? = {
        let shape = RoundedRectangle(cornerRadius: Theme.Radius.cover, style: .continuous)
        let renderer = CompatImageRenderer(content:
            ZStack {
                shape.fill(.black)
                    .padding(1)
                    .frame(width: FeaturedCard.width, height: FeaturedCard.height)
                    .shadow(color: .black.opacity(0.14), radius: 10, y: 5)
                shape.fill(.black)
                    .padding(1)
                    .frame(width: FeaturedCard.width, height: FeaturedCard.height)
                    .blendMode(.destinationOut)
            }
            .compositingGroup()
            .padding(margin)
        )
        renderer.scale = 1
        return renderer.cgImage.map { Image(decorative: $0, scale: 1) }
    }()"""
    new = """    static let image: Image? = {
        #if os(iOS)
        let size = CGSize(width: FeaturedCard.width + margin * 2,
                          height: FeaturedCard.height + margin * 2)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = false
        let rendered = UIGraphicsImageRenderer(size: size, format: format).image { renderer in
            let context = renderer.cgContext
            let rect = CGRect(x: margin, y: margin,
                              width: FeaturedCard.width, height: FeaturedCard.height)
            let path = UIBezierPath(roundedRect: rect, cornerRadius: Theme.Radius.cover)
            context.setShadow(offset: CGSize(width: 0, height: 5), blur: 10,
                              color: UIColor.black.withAlphaComponent(0.14).cgColor)
            UIColor.black.setFill()
            path.fill()
            context.setShadow(offset: .zero, blur: 0, color: nil)
            context.setBlendMode(.destinationOut)
            path.fill()
        }
        return rendered.cgImage.map { Image(decorative: $0, scale: 1) }
        #else
        return nil
        #endif
    }()"""
    assert old in s, "FeaturedCardShadow image block not found"
    return s.replace(old, new)

patch_file(SRC / "Features/Home/FeaturedCard.swift", _featured_card_shadow)

# ------------------------------------------- search platform scope picker
# Screenshot 2026-12-16 (run 11 lost to runner capacity, retriggered):
# with ~9 plugin platforms installed, the segmented
# scope picker squeezes every platform name to ".../A.../S.../Y..." and its
# intrinsic width stretches the whole results column past the screen edge
# (song rows clipped on the right). A segmented control cannot scroll, so
# replace it with a horizontally scrolling chip row: full platform names,
# page width stays the screen width. Plain ScrollView, not
# ScenePreservingScrollView: the latter's iOS<17 fingerTouchClearance would
# overlay the keyword chips above and swallow their taps.
def _search_scope_chips(s: str) -> str:
    old = """    private var scopePicker: some View {
        Picker("", selection: $session.scope) {
            Text("综合").tag(SearchSession.Scope.all)
            ForEach(mode.searchProviders) { provider in
                Text(provider.shortName).tag(SearchSession.Scope.platform(provider))
            }
        }
        .pickerStyle(.segmented)
        .labelsHidden()
        .padding(.horizontal, Theme.Layout.contentInset)
        .accessibilityIdentifier("searchScopePicker")
    }"""
    new = """    private var scopePicker: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                scopeChip(title: "综合", scope: .all)
                ForEach(mode.searchProviders) { provider in
                    scopeChip(title: provider.shortName, scope: .platform(provider))
                }
            }
            .padding(.horizontal, Theme.Layout.contentInset)
        }
        .accessibilityIdentifier("searchScopePicker")
    }

    private func scopeChip(title: String, scope: SearchSession.Scope) -> some View {
        let selected = session.scope == scope
        return Button {
            session.scope = scope
        } label: {
            Text(title)
                .font(.subheadline.weight(selected ? .semibold : .regular))
                .lineLimit(1)
                .fixedSize(horizontal: true, vertical: false)
                .padding(.horizontal, 14)
                .padding(.vertical, 7)
                .foregroundColor(selected ? .white : .primary)
                .background(Capsule().fill(selected ? Theme.accent : Color.primary.opacity(0.08)))
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
    }"""
    assert old in s, "SearchView scopePicker not found"
    return s.replace(old, new)

patch_file(SRC / "Features/Pages/SearchView.swift", _search_scope_chips)

# ------------------------------------------- URL import prompts: sheet
# Same iOS 15 alert-TextField problem as the plugin index add above, in the
# two remaining URL entry points: custom-source online import (reported
# 2026-12-16, no input appears) and install-plugin-from-URL. Replace both
# alerts with sheets: manual TextField, paste-from-clipboard button, and
# clipboard http(s) prefill when the prompt opens.
def _custom_source_link_sheet(s: str) -> str:
    s = s.replace(
        """            Button {
                presentation.link = ""
                presentation.showsLinkPrompt = true
            }""",
        """            Button {
                let clip = (Platform.pasteboardString ?? "")
                    .trimmingCharacters(in: .whitespacesAndNewlines)
                presentation.link = clip.hasPrefix("http") ? clip : ""
                presentation.showsLinkPrompt = true
            }""")
    old_alert = """            .alert("在线导入", isPresented: $presentation.showsLinkPrompt) {
                TextField("https://", text: $presentation.link)
                    #if os(iOS)
                    .keyboardType(.URL)
                    .textInputAutocapitalization(.never)
                    #endif
                    .autocorrectionDisabled()
                Button("导入") { presentation.importLink(presentation.link) }
                Button("取消", role: .cancel) {}
            }"""
    new_sheet = """            .sheet(isPresented: $presentation.showsLinkPrompt) {
                NavigationView {
                    Form {
                        Section {
                            TextField("https://", text: $presentation.link)
                                #if os(iOS)
                                .keyboardType(.URL)
                                .textInputAutocapitalization(.never)
                                #endif
                                .autocorrectionDisabled()
                            Button("从剪切板粘贴") {
                                if let clip = Platform.pasteboardString {
                                    presentation.link = clip.trimmingCharacters(in: .whitespacesAndNewlines)
                                }
                            }
                        }
                        Section {
                            Button("导入") {
                                let value = presentation.link.trimmingCharacters(in: .whitespacesAndNewlines)
                                presentation.showsLinkPrompt = false
                                presentation.importLink(value)
                            }
                            .disabled(presentation.link.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                            Button("取消", role: .cancel) { presentation.showsLinkPrompt = false }
                        }
                    }
                    .navigationTitle("在线导入")
                    #if os(iOS)
                    .navigationBarTitleDisplayMode(.inline)
                    #endif
                }
            }"""
    assert old_alert in s, "custom source link alert not found"
    return s.replace(old_alert, new_sheet)

patch_file(SRC / "Features/Pages/CustomSourcesSection.swift", _custom_source_link_sheet)

def _plugin_link_sheet(s: str) -> str:
    s = s.replace(
        """                    Button {
                        flow.link = ""
                        flow.showsLinkPrompt = true
                    }""",
        """                    Button {
                        let clip = (Platform.pasteboardString ?? "")
                            .trimmingCharacters(in: .whitespacesAndNewlines)
                        flow.link = clip.hasPrefix("http") ? clip : ""
                        flow.showsLinkPrompt = true
                    }""")
    old_alert = """            .alert("从网址安装插件", isPresented: $flow.showsLinkPrompt) {
                TextField("https://…/plugin.codaplugin", text: $flow.link)
                    #if os(iOS)
                    .textInputAutocapitalization(.never)
                    .keyboardType(.URL)
                    #endif
                    .autocorrectionDisabled()
                Button("取消", role: .cancel) {}
                Button("读取") { flow.importLink() }
            } message: {
                Text("输入 .codaplugin 文件的 https 地址")
            }"""
    new_sheet = """            .sheet(isPresented: $flow.showsLinkPrompt) {
                NavigationView {
                    Form {
                        Section {
                            TextField("https://…/plugin.codaplugin", text: $flow.link)
                                #if os(iOS)
                                .textInputAutocapitalization(.never)
                                .keyboardType(.URL)
                                #endif
                                .autocorrectionDisabled()
                            Button("从剪切板粘贴") {
                                if let clip = Platform.pasteboardString {
                                    flow.link = clip.trimmingCharacters(in: .whitespacesAndNewlines)
                                }
                            }
                        } footer: {
                            Text("输入 .codaplugin 文件的 https 地址")
                        }
                        Section {
                            Button("读取") {
                                flow.link = flow.link.trimmingCharacters(in: .whitespacesAndNewlines)
                                flow.showsLinkPrompt = false
                                flow.importLink()
                            }
                            .disabled(flow.link.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                            Button("取消", role: .cancel) { flow.showsLinkPrompt = false }
                        }
                    }
                    .navigationTitle("从网址安装插件")
                    #if os(iOS)
                    .navigationBarTitleDisplayMode(.inline)
                    #endif
                }
            }"""
    assert old_alert in s, "plugin link alert not found"
    return s.replace(old_alert, new_sheet)

patch_file(SRC / "Features/Pages/Plugins/PluginsView.swift", _plugin_link_sheet)

print("patch_ios15: done")

# CI-only precheck: run the same xcodebuild here so compiler errors can be
# emitted as ::error:: annotations (readable via check-runs API; raw logs
# need repo admin). The workflow's own build step then repeats the build,
# reusing derived data is not possible across steps' temp dirs, so this
# roughly doubles CI time while iterating. Remove once green.
import os
import subprocess
if os.environ.get("GITHUB_ACTIONS") == "true" and not os.environ.get("CODA_SKIP_PRECHECK"):
    env = dict(os.environ)
    env.setdefault("DEVELOPER_DIR", "/Applications/Xcode_26.3.app/Contents/Developer")
    if not pathlib.Path(env["DEVELOPER_DIR"]).exists():
        env.pop("DEVELOPER_DIR", None)
    proc = subprocess.run(
        ["xcodebuild", "-workspace", "ios/CodaIOS.xcworkspace", "-scheme", "CodaIOS",
         "-configuration", "Release", "-destination", "generic/platform=iOS",
         "-derivedDataPath", "/tmp/coda-precheck-dd",
         "CODE_SIGNING_ALLOWED=NO", "CODE_SIGNING_REQUIRED=NO",
         "MARKETING_VERSION=0.1.7", "CURRENT_PROJECT_VERSION=19", "build"],
        cwd=ROOT, env=env, capture_output=True, text=True)
    errors = []
    for line in (proc.stdout + proc.stderr).splitlines():
        if "error:" in line and line not in errors:
            errors.append(line)
    print(f"precheck exit={proc.returncode} unique_errors={len(errors)}")
    # Shorten paths and pack many errors per annotation (10/step cap).
    short = [line.split("/upstream/")[-1] for line in errors]
    for i in range(0, min(len(short), 90), 10):
        chunk = "%0A".join(short[i:i + 10])
        print("::error::" + chunk.replace("%", "%25").replace("%250A", "%0A")[:4000])
