import SwiftUI

@main
struct Aperture: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var app

    var body: some Scene {
        Window("Aperture", id: "reader") {
            Reader(listener: app.listener)
        }
        .windowResizability(.contentSize)
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    let listener = Listener()

    func applicationDidFinishLaunching(_ notification: Notification) {
        let args = CommandLine.arguments
        if let index = args.firstIndex(of: "--listen"), index + 1 < args.count {
            listener.link = args[index + 1]
            listener.start()
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationWillTerminate(_ notification: Notification) { listener.stop() }
}

@MainActor
final class Listener: ObservableObject {
    @Published var link = UserDefaults.standard.string(forKey: "lastThread") ?? ""
    @Published var status = "Paste a local T3 thread link to begin."
    @Published private(set) var worker: Process?
    private let home = FileManager.default.homeDirectoryForCurrentUser
    private var runtime: URL { home.appendingPathComponent("Library/Application Support/Aperture") }

    func start() {
        let input = link.trimmingCharacters(in: .whitespacesAndNewlines)
        guard worker == nil, !input.isEmpty else { return }
        let thread = URL(string: input)?.lastPathComponent ?? ""
        guard UUID(uuidString: thread) != nil else {
            status = "Check the link. Copy it from the T3 thread menu."
            return
        }
        let process = Process()
        process.executableURL = runtime.appendingPathComponent("venv/bin/python")
        let cli = Bundle.main.resourceURL!.appendingPathComponent("cli.py")
        process.arguments = ["-E", "-s", "-B", "-X", "utf8", cli.path, "watch", thread]
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = "\(home.path)/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
        env["APERTURE_HOME"] = runtime.path
        process.environment = env
        let output = Pipe()
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        // The watch command flushes its first line only after T3 responds.
        output.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            handle.readabilityHandler = nil
            guard !data.isEmpty else { return }
            DispatchQueue.main.async { [weak self] in
                guard let self, self.worker === process else { return }
                UserDefaults.standard.set(thread, forKey: "lastThread")
                self.link = thread
                let muted = FileManager.default.fileExists(atPath: self.runtime.appendingPathComponent("muted").path)
                self.status = muted ? "Connected. Automatic speech is muted." : "Listening for new replies."
            }
        }
        process.terminationHandler = { [weak self] process in
            DispatchQueue.main.async { [weak self] in
                guard let self, self.worker === process else { return }
                self.worker = nil
                self.status = "Couldn’t reach the thread. Check T3 Code and the link."
            }
        }
        worker = process
        status = "Connecting to T3 Code…"
        do {
            try process.run()
        } catch {
            worker = nil
            status = "Speech runtime missing. Run the Aperture installer."
        }
    }

    func stop() {
        guard let process = worker else { return }
        worker = nil
        if process.isRunning { process.interrupt() }
        status = "Stopped. Press Listen to resume."
    }
}

struct Reader: View {
    @ObservedObject var listener: Listener

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 12) {
                Image(systemName: "waveform.circle.fill")
                    .font(.system(size: 36)).foregroundStyle(Color.accentColor)
                VStack(alignment: .leading, spacing: 3) {
                    Text("Aperture").font(.title2.bold())
                    Text("GLaDOS  ·  English  ·  On this Mac").foregroundStyle(.secondary)
                }
            }
            TextField("T3 thread link or ID", text: $listener.link)
                .textFieldStyle(.roundedBorder)
                .disabled(listener.worker != nil)
                .onSubmit { listener.start() }
            HStack {
                Text(listener.status).font(.callout).fixedSize(horizontal: false, vertical: true)
                Spacer()
                if listener.worker == nil {
                    Button("Listen") { listener.start() }
                        .keyboardShortcut(.defaultAction)
                        .disabled(listener.link.isEmpty)
                } else {
                    Button("Stop") { listener.stop() }
                        .keyboardShortcut(.cancelAction)
                }
            }
        }.padding(22).frame(width: 440)
    }
}
