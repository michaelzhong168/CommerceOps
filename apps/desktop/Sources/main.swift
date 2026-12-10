import AppKit
import UniformTypeIdentifiers
import WebKit

@MainActor
final class Desktop: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate,
    WKDownloadDelegate {
    private let service = WorkspaceService()
    private let window = NSWindow(
        contentRect: NSRect(x: 0, y: 0, width: 1320, height: 900),
        styleMask: [.titled, .closable, .miniaturizable, .resizable],
        backing: .buffered, defer: false
    )
    private var web: WKWebView?
    private var origin: URL?
    private var quitting = false

    private let dataDirectory = URL.applicationSupportDirectory
        .appendingPathComponent("CommerceOps", isDirectory: true)

    func applicationDidFinishLaunching(_ notification: Notification) {
        window.title = "CommerceOps"
        window.isReleasedWhenClosed = false
        window.minSize = NSSize(width: 920, height: 620)
        window.setFrameAutosaveName("CommerceOps Workspace")
        if !window.setFrameUsingName("CommerceOps Workspace") {
            if let screen = window.screen ?? NSScreen.main {
                let bounds = screen.visibleFrame
                window.setContentSize(NSSize(width: min(1320, bounds.width),
                                             height: min(900, bounds.height - 40)))
            }
            window.center()
        }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        service.ready = { [weak self] request in self?.open(request) }
        service.failed = { [weak self] in
            guard let self, !self.quitting else { return }
            self.showStartup(retry: true)
        }
        startWorkspace()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    func applicationWillTerminate(_ notification: Notification) {
        quitting = true
        service.stop()
    }

    @objc private func startWorkspace() {
        guard !service.running, let resources = Bundle.main.resourceURL else { return }
        showStartup(retry: false)
        do {
            try service.start(
                resources: resources, database: dataDirectory.appendingPathComponent("workspace.sqlite3")
            )
        } catch {
            showStartup(retry: true)
        }
    }

    @objc func revealWorkspace() {
        NSWorkspace.shared.open(FileManager.default.fileExists(atPath: dataDirectory.path)
            ? dataDirectory : dataDirectory.deletingLastPathComponent())
    }

    private func showStartup(retry: Bool) {
        web = nil
        origin = nil
        let heading = NSTextField(labelWithString: retry ? "无法打开经营工作区" : "正在打开经营工作区…")
        heading.font = .systemFont(ofSize: 20, weight: .semibold)
        let stack = NSStackView(views: [heading])
        stack.orientation = .vertical
        stack.alignment = .centerX
        stack.spacing = 14
        if retry {
            let detail = NSTextField(wrappingLabelWithString:
                "请确认本地磁盘可写，并关闭正在使用同一工作区的 CommerceOps 窗口。")
            detail.textColor = .secondaryLabelColor
            stack.addArrangedSubview(detail)
            stack.addArrangedSubview(NSButton(title: "重试", target: self,
                                               action: #selector(startWorkspace)))
            stack.addArrangedSubview(NSButton(title: "打开数据目录", target: self,
                                               action: #selector(revealWorkspace)))
        } else {
            let spinner = NSProgressIndicator()
            spinner.style = .spinning
            spinner.startAnimation(nil)
            stack.addArrangedSubview(spinner)
        }
        let view = NSView()
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: view.centerYAnchor),
            stack.widthAnchor.constraint(lessThanOrEqualTo: view.widthAnchor, constant: -48)
        ])
        window.contentView = view
    }

    private func open(_ request: URLRequest) {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        let browser = WKWebView(frame: .zero, configuration: configuration)
        browser.navigationDelegate = self
        browser.uiDelegate = self
        window.contentView = browser
        web = browser
        origin = request.url
        browser.load(request)
    }

    @objc func reloadWorkspace() { web?.reload() }

    private func isWorkspace(_ url: URL?) -> Bool {
        guard let url, let origin else { return false }
        return url.scheme == origin.scheme && url.host == origin.host && url.port == origin.port
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
        guard navigationAction.targetFrame?.isMainFrame == true,
              isWorkspace(navigationAction.request.url) else {
            decisionHandler(.cancel)
            return
        }
        decisionHandler(navigationAction.shouldPerformDownload ? .download : .allow)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                 decisionHandler: @escaping @MainActor (WKNavigationResponsePolicy) -> Void) {
        guard navigationResponse.isForMainFrame, isWorkspace(navigationResponse.response.url) else {
            decisionHandler(.cancel)
            return
        }
        let response = navigationResponse.response as? HTTPURLResponse
        let disposition = response?.value(forHTTPHeaderField: "Content-Disposition") ?? ""
        decisionHandler(disposition.lowercased().hasPrefix("attachment;") ? .download : .allow)
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping @MainActor ([URL]?) -> Void) {
        guard frame.isMainFrame, isWorkspace(frame.request.url) else {
            completionHandler(nil)
            return
        }
        let panel = NSOpenPanel()
        let page = webView.url?.fragment?.split(separator: "/").first
        if page == "knowledge" {
            panel.allowedContentTypes = ["txt", "md", "markdown"].compactMap {
                UTType(filenameExtension: $0)
            }
        } else {
            panel.allowedContentTypes = [.commaSeparatedText]
        }
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.beginSheetModal(for: window) { response in
            completionHandler(response == .OK ? panel.urls : nil)
        }
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse,
                 didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction,
                 didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping @MainActor (URL?) -> Void) {
        guard isWorkspace(response.url) else {
            completionHandler(nil)
            return
        }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = suggestedFilename
        panel.canCreateDirectories = true
        // WebKit requires a new file URL. Stage the download so replacement stays atomic.
        panel.beginSheetModal(for: window) { result in
            guard result == .OK, let destination = panel.url else {
                completionHandler(nil)
                return
            }
            do {
                let directory = try FileManager.default.url(for: .itemReplacementDirectory,
                    in: .userDomainMask, appropriateFor: destination, create: true)
                let staged = directory.appendingPathComponent("download")
                self.downloads[ObjectIdentifier(download)] = (staged, destination)
                completionHandler(staged)
            } catch {
                completionHandler(nil)
                self.exportError(error)
            }
        }
    }

    private var downloads: [ObjectIdentifier: (staged: URL, destination: URL)] = [:]

    func downloadDidFinish(_ download: WKDownload) {
        guard let file = downloads.removeValue(forKey: ObjectIdentifier(download)) else { return }
        defer { try? FileManager.default.removeItem(at: file.staged.deletingLastPathComponent()) }
        do {
            let manager = FileManager.default
            if manager.fileExists(atPath: file.destination.path) {
                _ = try manager.replaceItemAt(file.destination, withItemAt: file.staged)
            } else {
                try manager.moveItem(at: file.staged, to: file.destination)
            }
        } catch {
            exportError(error)
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        guard let file = downloads.removeValue(forKey: ObjectIdentifier(download)) else { return }
        try? FileManager.default.removeItem(at: file.staged.deletingLastPathComponent())
        exportError(error)
    }

    private func exportError(_ error: Error) {
        let alert = NSAlert()
        alert.messageText = "无法保存文件"
        alert.informativeText = error.localizedDescription
        alert.beginSheetModal(for: window)
    }

    func configureMenus() {
        let menu = NSMenu()
        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "关于 CommerceOps",
                        action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "退出 CommerceOps", action: #selector(NSApplication.terminate(_:)),
                        keyEquivalent: "q")
        appItem.submenu = appMenu
        menu.addItem(appItem)

        let fileItem = NSMenuItem()
        let fileMenu = NSMenu(title: "文件")
        fileMenu.addItem(withTitle: "打开数据目录", action: #selector(revealWorkspace),
                         keyEquivalent: "").target = self
        fileMenu.addItem(withTitle: "重新加载工作区", action: #selector(reloadWorkspace),
                         keyEquivalent: "r").target = self
        fileMenu.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)),
                         keyEquivalent: "w")
        fileItem.submenu = fileMenu
        menu.addItem(fileItem)

        let editItem = NSMenuItem()
        let editMenu = NSMenu(title: "编辑")
        for (title, action, key) in [("剪切", "cut:", "x"), ("复制", "copy:", "c"),
                                      ("粘贴", "paste:", "v"), ("全选", "selectAll:", "a")] {
            editMenu.addItem(withTitle: title, action: Selector(action), keyEquivalent: key)
        }
        editItem.submenu = editMenu
        menu.addItem(editItem)
        NSApp.mainMenu = menu
    }
}

let app = NSApplication.shared
let desktop = Desktop()
app.setActivationPolicy(.regular)
app.delegate = desktop
desktop.configureMenus()
app.run()
