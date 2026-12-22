import AppKit

// The logo is part of the button's hit area.
final class Glyph: NSImageView {
    // Aperture Science shutter, drawn as a monochrome menu-bar template.
    // Reference: https://commons.wikimedia.org/wiki/File:Aperture_Science.svg
    static let shutter: NSImage = {
        let image = NSImage(size: NSSize(width: 18, height: 18), flipped: true) { rect in
            guard let context = NSGraphicsContext.current?.cgContext else { return false }
            context.saveGState()
            defer { context.restoreGState() }
            context.translateBy(x: rect.midX, y: rect.midY)
            context.scaleBy(x: rect.width / 520, y: rect.height / 520)
            context.setFillColor(NSColor.black.cgColor)
            for _ in 0..<8 {
                context.move(to: CGPoint(x: -101, y: -234))
                context.addCurve(to: CGPoint(x: -232, y: -107),
                                 control1: CGPoint(x: -158, y: -210),
                                 control2: CGPoint(x: -206, y: -165))
                context.addLine(to: CGPoint(x: 16, y: -153))
                context.closePath()
                context.fillPath()
                context.rotate(by: .pi / 4)
            }
            return true
        }
        image.isTemplate = true
        return image
    }()

    override func hitTest(_ point: NSPoint) -> NSView? { nil }
}

@MainActor
final class PlaybackSwitch: NSObject {
    let item = NSStatusBar.system.statusItem(withLength: 56)
    let control = NSSwitch()
    let icon = Glyph()
    let home: URL
    var muted: URL { home.appendingPathComponent("muted") }
    var active: URL { home.appendingPathComponent("active") }
    private var changes: DispatchSourceFileSystemObject?

    init(home: URL) {
        self.home = home
        super.init()
        guard let button = item.button else { return }
        button.target = self
        button.action = #selector(toggle)
        button.setAccessibilityLabel("Aperture speech")
        icon.frame = NSRect(x: 2, y: 0, width: 18, height: button.bounds.height)
        icon.autoresizingMask = [.height]
        icon.imageScaling = .scaleProportionallyDown
        icon.image = Glyph.shutter
        button.addSubview(icon)
        control.controlSize = .small
        let size = control.intrinsicContentSize
        let height = min(18, size.height)
        let width = ceil(size.width * height / size.height)
        control.frame = NSRect(x: 23, y: floor((button.bounds.height - height) / 2), width: width, height: height)
        control.bounds.size = size
        control.autoresizingMask = [.minYMargin, .maxYMargin]
        item.length = control.frame.maxX + 3
        control.setAccessibilityLabel("Aperture automatic playback")
        control.target = self
        control.action = #selector(toggle)
        button.addSubview(control)
        let fd = open(home.path, O_EVTONLY)
        if fd >= 0 {
            let source = DispatchSource.makeFileSystemObjectSource(
                fileDescriptor: fd, eventMask: [.write, .rename, .delete], queue: .main)
            source.setEventHandler { [weak self] in self?.refresh() }
            source.setCancelHandler { close(fd) }
            changes = source
            source.resume()
        }
        refresh()
    }

    @objc func toggle() {
        do {
            if FileManager.default.fileExists(atPath: muted.path) {
                try FileManager.default.removeItem(at: muted)
            } else {
                try Data().write(to: muted, options: .atomic)
                // The worker checks this token during synthesis and playback.
                do { try FileManager.default.removeItem(at: active) }
                catch CocoaError.fileNoSuchFile { }
            }
        } catch {
            NSSound.beep()
        }
        refresh()
    }

    func refresh() {
        let on = !FileManager.default.fileExists(atPath: muted.path)
        control.state = on ? .on : .off
        icon.alphaValue = on ? 1 : 0.6
        let tip = on ? "Aperture is on. Click to silence replies." : "Aperture is off. Click to read replies aloud."
        item.button?.toolTip = tip
        control.toolTip = tip
        item.button?.setAccessibilityValue(on ? "On" : "Off")
    }
}

@main
struct ApertureMenu {
    @MainActor static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)
        let home = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        let reader = PlaybackSwitch(home: home)
        #if TEST
        precondition(reader.item.isVisible && reader.control.state == .on)
        precondition(reader.control.frame.width > 0 && reader.control.frame.height > 0)
        precondition(reader.icon.image != nil && reader.control.frame.minX > reader.icon.frame.maxX)
        try! Data().write(to: reader.active)
        reader.control.performClick(nil)
        precondition(reader.control.state == .off && !FileManager.default.fileExists(atPath: reader.active.path))
        precondition(FileManager.default.fileExists(atPath: reader.muted.path))
        reader.item.button!.performClick(nil)
        precondition(reader.control.state == .on && !FileManager.default.fileExists(atPath: reader.muted.path))
        precondition(reader.item.button!.bounds.contains(reader.control.frame))
        try! Data().write(to: reader.muted)
        RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.2))
        precondition(reader.control.state == .off)
        try! FileManager.default.removeItem(at: reader.muted)
        RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.2))
        precondition(reader.control.state == .on)
        print("Both controls work, turning off cancels speech, and external changes update the switch.")
        print("Switch bounds \(reader.control.frame), status item width \(reader.item.length)")
        #else
        let center = NSWorkspace.shared.notificationCenter
        center.addObserver(forName: NSWorkspace.didTerminateApplicationNotification,
                           object: nil, queue: .main) { notification in
            guard let process = notification.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication,
                  process.bundleIdentifier == "com.t3tools.t3code" else { return }
            NSApp.terminate(nil)
        }
        withExtendedLifetime(reader) { app.run() }
        #endif
    }
}
