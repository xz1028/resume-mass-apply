// Menu bar companion for the bundled loopback server. No external runtime required.
import AppKit
import Foundation

final class Launcher: NSObject, NSApplicationDelegate {
    let child = Process()
    let files = FileManager.default
    let verify = CommandLine.arguments.contains("--verify")
    let scratch = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    private var item: NSStatusItem?
    private var timer: Timer?
    private var address: URL?
    private var stopping = false
    private var quitSignal: DispatchSourceSignal?
    private let deadline = Date().addingTimeInterval(90)

    func applicationDidFinishLaunching(_ notification: Notification) {
        let status = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        status.button?.image = NSImage(systemSymbolName: "doc.text.magnifyingglass",
                                       accessibilityDescription: "简历智能投递")
        status.button?.toolTip = "简历智能投递"
        let menu = NSMenu()
        let open = menu.addItem(withTitle: "正在启动…", action: #selector(show), keyEquivalent: "o")
        open.target = self
        menu.addItem(.separator())
        menu.addItem(withTitle: "退出简历智能投递", action: #selector(NSApplication.terminate(_:)),
                     keyEquivalent: "q")
        status.menu = menu
        item = status
        launch()
    }

    func launch() {
        do {
            try files.createDirectory(at: scratch, withIntermediateDirectories: false,
                                      attributes: [.posixPermissions: 0o700])
            let bin = Bundle.main.executableURL!.deletingLastPathComponent()
            child.executableURL = bin.appendingPathComponent("resume-mass-apply-server")
            var env = ProcessInfo.processInfo.environment
            env["RMA_LAUNCH_DIR"] = scratch.path
            if verify {
                guard let testHome = env["RMA_VERIFY_HOME"], testHome.hasPrefix("/") else { exit(2) }
                env["HOME"] = testHome
            }
            child.environment = env
            child.arguments = ["--port=0"]
            child.standardOutput = FileHandle.nullDevice
            child.terminationHandler = { task in
                DispatchQueue.main.async {
                    if !self.stopping {
                        self.fail(task.terminationStatus == 73
                            ? "另一个实例正在使用简历库，请从菜单栏打开工作台。"
                            : "本地服务未能运行，请检查用户目录的可写权限和应用完整性。")
                    }
                }
            }
            signal(SIGTERM, SIG_IGN)
            quitSignal = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
            quitSignal?.setEventHandler { self.stop(); exit(0) }
            quitSignal?.resume()
            try child.run()
            timer = Timer.scheduledTimer(withTimeInterval: 0.2, repeats: true) { _ in self.check() }
        } catch {
            fail("无法启动简历智能投递。\n\(error.localizedDescription)")
        }
    }

    func check() {
        if Date() >= deadline { fail("启动超时，请重新打开应用。"); return }
        let file = scratch.appendingPathComponent("port")
        guard let raw = try? String(contentsOf: file, encoding: .ascii),
              let port = UInt16(raw), port > 0 else { return }
        address = URL(string: "http://127.0.0.1:\(port)/")
        timer?.invalidate()
        item?.menu?.items.first?.title = "打开选岗工作台"
        if verify {
            // The installer test follows exactly the same ready signal, without opening a browser.
            let home = URL(fileURLWithPath: ProcessInfo.processInfo.environment["RMA_VERIFY_HOME"]!)
            do { try raw.write(to: home.appendingPathComponent("ready"), atomically: true, encoding: .ascii) }
            catch { fail(error.localizedDescription) }
        } else {
            show()
        }
    }

    @objc func show() {
        if let url = address, !NSWorkspace.shared.open(url) {
            let alert = NSAlert()
            alert.messageText = "请用浏览器打开 \(url.absoluteString)"
            alert.runModal()
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        show()
        return true
    }

    func stop() {
        if stopping { return }
        stopping = true
        timer?.invalidate()
        if child.isRunning {
            child.terminate()
            child.waitUntilExit()
        }
        try? files.removeItem(at: scratch)
    }

    func applicationWillTerminate(_ notification: Notification) { stop() }

    func fail(_ message: String) {
        stop()
        if verify {
            FileHandle.standardError.write(Data(message.utf8))
        } else {
            let alert = NSAlert()
            alert.messageText = message
            alert.runModal()
        }
        exit(1)
    }
}

let launcher = Launcher()
if launcher.verify && !CommandLine.arguments.contains("--with-menu") {
    launcher.launch()
    RunLoop.main.run()
} else {
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)
    app.delegate = launcher
    app.run()
}
