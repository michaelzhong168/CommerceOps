import Foundation

@MainActor
final class WorkspaceService {
    var ready: ((URLRequest) -> Void)?
    var failed: (() -> Void)?
    var running: Bool { process != nil }

    private var process: Process?
    private var control: FileHandle?
    private var output: FileHandle?
    private var timeout: Task<Void, Never>?
    private var announcement = Data()

    func start(resources: URL, database: URL) throws {
        guard process == nil else { return }
        let inputPipe = Pipe()
        let outputPipe = Pipe()
        let child = Process()
        let token = (UUID().uuidString + UUID().uuidString)
            .replacingOccurrences(of: "-", with: "").lowercased()
        child.executableURL = resources.appendingPathComponent("runtime/bin/python3.13")
        child.arguments = [
            "-I", "-B", "-m", "app.desktop",
            resources.appendingPathComponent("web").path,
            database.path
        ]
        child.currentDirectoryURL = resources
        child.standardInput = inputPipe
        child.standardOutput = outputPipe
        child.standardError = FileHandle.standardError
        child.terminationHandler = { [weak self] _ in
            Task { @MainActor in self?.didExit() }
        }

        try child.run()
        process = child
        control = inputPipe.fileHandleForWriting
        output = outputPipe.fileHandleForReading
        announcement.removeAll()

        output?.readabilityHandler = { [weak self] handle in
            let bytes = handle.availableData
            if bytes.isEmpty { handle.readabilityHandler = nil }
            Task { @MainActor in self?.receive(bytes, token: token) }
        }
        timeout = Task { [weak self] in
            try? await Task.sleep(for: .seconds(20))
            guard !Task.isCancelled, let self, let process = self.process else { return }
            self.stop()
            if process.isRunning { process.terminate() }
        }
        do {
            try control?.write(contentsOf: Data((token + "\n").utf8))
        } catch {
            stop()
            throw error
        }
    }

    func stop() {
        timeout?.cancel()
        try? control?.close()
        control = nil
    }

    private func receive(_ bytes: Data, token: String) {
        guard timeout != nil, control != nil, !bytes.isEmpty else { return }
        announcement.append(bytes)
        guard let end = announcement.firstIndex(of: 10) else { return }
        guard let port = UInt16(String(decoding: announcement[..<end], as: UTF8.self)), port > 0,
              let url = URL(string: "http://127.0.0.1:\(port)/") else {
            stop()
            return
        }
        timeout?.cancel()
        timeout = nil
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData)
        request.setValue(token, forHTTPHeaderField: "X-CommerceOps-Session")
        ready?(request)
    }

    private func didExit() {
        stop()
        timeout = nil
        output?.readabilityHandler = nil
        try? output?.close()
        output = nil
        process = nil
        failed?()
    }
}
