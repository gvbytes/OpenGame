import AppKit
import CoreGraphics
import Foundation
import SwiftUI

struct Bottle: Codable, Identifiable, Hashable {
    var id: String { name }
    let name: String
    var windows_version: String
    var arch: String
    var graphics_backend: String
    var sync_mode: String
    var metal_hud: Bool
    var retina_mode: Bool
    var advertise_avx: Bool
    var enable_dlss: Bool
    var debug_logging: Bool
    var virtual_desktop: Bool = false
    var prevent_app_nap: Bool = true
    var playstation_controller_fix: Bool = false
    var runtime_name: String?
    var description: String
    var path: String?
    var running: Bool = false

    enum CodingKeys: String, CodingKey {
        case name, windows_version, arch, graphics_backend, sync_mode
        case metal_hud, retina_mode, advertise_avx, enable_dlss
        case debug_logging, virtual_desktop, prevent_app_nap, playstation_controller_fix
        case runtime_name, description, path, running
    }
}

extension Bottle {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = try c.decode(String.self, forKey: .name)
        windows_version = try c.decode(String.self, forKey: .windows_version)
        arch = try c.decode(String.self, forKey: .arch)
        graphics_backend = try c.decode(String.self, forKey: .graphics_backend)
        sync_mode = try c.decode(String.self, forKey: .sync_mode)
        metal_hud = try c.decode(Bool.self, forKey: .metal_hud)
        retina_mode = try c.decode(Bool.self, forKey: .retina_mode)
        advertise_avx = try c.decode(Bool.self, forKey: .advertise_avx)
        enable_dlss = try c.decode(Bool.self, forKey: .enable_dlss)
        debug_logging = try c.decode(Bool.self, forKey: .debug_logging)
        virtual_desktop = try c.decodeIfPresent(Bool.self, forKey: .virtual_desktop) ?? false
        prevent_app_nap = try c.decodeIfPresent(Bool.self, forKey: .prevent_app_nap) ?? true
        playstation_controller_fix = try c.decodeIfPresent(Bool.self, forKey: .playstation_controller_fix) ?? false
        runtime_name = try c.decodeIfPresent(String.self, forKey: .runtime_name)
        description = try c.decode(String.self, forKey: .description)
        path = try c.decodeIfPresent(String.self, forKey: .path)
        running = try c.decodeIfPresent(Bool.self, forKey: .running) ?? false
    }
}

struct RuntimeItem: Codable, Identifiable, Hashable {
    var id: String { "\(name)-\(root)" }
    let name: String
    let version: String
    let root: String
    let wine_bin: String
    let supports_dxmt: Bool
    var dxmt_version: String? = nil
    let supports_d3dmetal: Bool
    let d3dmetal_version: String?
    let supports_dxvk: Bool
    let supports_msync: Bool
    let source: String

    enum CodingKeys: String, CodingKey {
        case name, version, root, wine_bin
        case supports_dxmt, dxmt_version
        case supports_d3dmetal, d3dmetal_version
        case supports_dxvk, supports_msync, source
    }
}

extension RuntimeItem {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = try c.decode(String.self, forKey: .name)
        version = try c.decode(String.self, forKey: .version)
        root = try c.decode(String.self, forKey: .root)
        wine_bin = try c.decode(String.self, forKey: .wine_bin)
        supports_dxmt = try c.decode(Bool.self, forKey: .supports_dxmt)
        dxmt_version = try c.decodeIfPresent(String.self, forKey: .dxmt_version)
        supports_d3dmetal = try c.decode(Bool.self, forKey: .supports_d3dmetal)
        d3dmetal_version = try c.decodeIfPresent(String.self, forKey: .d3dmetal_version)
        supports_dxvk = try c.decode(Bool.self, forKey: .supports_dxvk)
        supports_msync = try c.decode(Bool.self, forKey: .supports_msync)
        source = try c.decode(String.self, forKey: .source)
    }
}

struct EngineUpdateReport: Codable {
    let online: Bool
    let updates_available: Bool
    let dxmt_update_available: Bool
    var dxmt_rollback_available: Bool = false
    let engine_update_available: Bool
    let installed_dxmt: String?
    let latest_dxmt: String
    let latest_wine11: String
    let latest_template: String

    enum CodingKeys: String, CodingKey {
        case online, updates_available, dxmt_update_available, dxmt_rollback_available
        case engine_update_available, installed_dxmt, latest_dxmt, latest_wine11, latest_template
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        online = try c.decode(Bool.self, forKey: .online)
        updates_available = try c.decode(Bool.self, forKey: .updates_available)
        dxmt_update_available = try c.decode(Bool.self, forKey: .dxmt_update_available)
        dxmt_rollback_available = try c.decodeIfPresent(Bool.self, forKey: .dxmt_rollback_available) ?? false
        engine_update_available = try c.decode(Bool.self, forKey: .engine_update_available)
        installed_dxmt = try c.decodeIfPresent(String.self, forKey: .installed_dxmt)
        latest_dxmt = try c.decode(String.self, forKey: .latest_dxmt)
        latest_wine11 = try c.decode(String.self, forKey: .latest_wine11)
        latest_template = try c.decode(String.self, forKey: .latest_template)
    }
}

struct UnifiedGame: Codable, Identifiable, Hashable {
    let id: String
    let name: String
    let bottle: String
    let source: String  // "steam" | "epic" | "bottle"
    let exe_path: String
    let args: [String]
    let working_dir: String?
    let icon_png: String?
    let profile_badge: String
    let anticheat_status: String
    let anticheat_badge: String
    let anticheat_summary: String
    let epic_app_name: String?
    let supports_cloud_saves: Bool
    let log_path: String
}

struct CloudProfilesSyncInfo: Codable {
    let online: Bool
    let updated: Bool
    let profiles_count: Int
}

struct AntiCheatSyncInfo: Codable {
    let online: Bool
    let updated: Bool
    let entries_count: Int
}

struct CompatSyncReport: Codable {
    let synced_at: Int
    let cloud_profiles: CloudProfilesSyncInfo
    let anticheat_db: AntiCheatSyncInfo
}

struct RedistItem: Codable, Identifiable, Hashable {
    let id: String
    let name: String
    let subtitle: String
    let description: String
    let category: String
    let download_mb: Int
    let installed: Bool
    let installed_at: Int?
}

struct DiagnosticsHardware: Codable {
    let chip: String
    let gpu_cores: Int
    let ram_gb: Int
    let tier: String
}

struct DiagnosticsRuntimeCheck: Codable, Identifiable {
    var id: String { name }
    let name: String
    let version: String
    let d3dmetal_version: String?
    let signatures_valid: Bool
}

struct DiagnosticsShaderCache: Codable {
    let path: String?
    let exists: Bool
    let entries: Int
    let size_bytes: Int64
}

struct DiagnosticsReport: Codable {
    let hardware: DiagnosticsHardware
    let rosetta_installed: Bool
    let app_nap_guard_available: Bool
    let runtimes: [DiagnosticsRuntimeCheck]
    let resigned_binaries: [String]
    let d3dmetal_shader_cache: DiagnosticsShaderCache
    let recent_app_nap_throttle_events: Int?
    let recent_gpu_memory_eviction_events: Int?
}

struct StoreItem: Codable, Identifiable, Hashable {
    let id: String
    let name: String
    let subtitle: String
    let description: String
    let category: String
    let rating: String
    let notes: String
    let installer_url: String
    let installer_filename: String
    let default_bottle: String
    let graphics_backend: String
    let sync_mode: String
    let is_msi: Bool
    let executable_hints: [String]
}

struct InstalledApp: Codable, Identifiable, Hashable {
    let id: String
    let name: String
    let exe_path: String
    let args: [String]
    let working_dir: String?
    let icon_png: String?
    let kind: String
    var profile_badge: String = ""
    var anticheat_status: String = "clear"
    var anticheat_badge: String = ""
    var anticheat_summary: String = ""

    enum CodingKeys: String, CodingKey {
        case id, name, exe_path, args, working_dir, icon_png, kind, profile_badge
        case anticheat_status, anticheat_badge, anticheat_summary
    }
}

extension InstalledApp {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = try c.decode(String.self, forKey: .name)
        exe_path = try c.decode(String.self, forKey: .exe_path)
        args = try c.decode([String].self, forKey: .args)
        working_dir = try c.decodeIfPresent(String.self, forKey: .working_dir)
        icon_png = try c.decodeIfPresent(String.self, forKey: .icon_png)
        kind = try c.decode(String.self, forKey: .kind)
        profile_badge = try c.decodeIfPresent(String.self, forKey: .profile_badge) ?? ""
        anticheat_status = try c.decodeIfPresent(String.self, forKey: .anticheat_status) ?? "clear"
        anticheat_badge = try c.decodeIfPresent(String.self, forKey: .anticheat_badge) ?? ""
        anticheat_summary = try c.decodeIfPresent(String.self, forKey: .anticheat_summary) ?? ""
    }
}

struct GameSettingsSelection: Identifiable, Hashable {
    var id: String { "\(bottle)::\(app.id)" }
    let bottle: String
    let app: InstalledApp
}

struct UserGameOverridePayload: Codable {
    let graphics_backend: String?
    let extra_args: [String]?
    let advertise_avx: Bool?
    let metal_hud: Bool?
    let enable_dlss: Bool?
    let dll_overrides: [String: String]?
    let env: [String: String]?
}

struct GameProfileInfo: Codable {
    let exe_key: String
    let exe_name: String
    let is_store_or_system: Bool
    let source: String
    let matched_title: String?
    let engine: String
    let arch: String
    let auto_backend: String
    let auto_reason: String
    let effective_backend: String
    let badge: String
    let extra_args: [String]
    let advertise_avx: Bool?
    let metal_hud: Bool?
    let enable_dlss: Bool?
    let dll_overrides: [String: String]
    let env: [String: String]
    let user_override: UserGameOverridePayload?
    var anticheat_status: String = "clear"
    var anticheat_badge: String = ""
    var anticheat_engines: [String] = []
    var anticheat_summary: String = ""
    var gameplay_status: String = "untested"
    var mac_rating: String = "Untested"
    var cloud_alternative: String? = nil

    enum CodingKeys: String, CodingKey {
        case exe_key, exe_name, is_store_or_system, source, matched_title
        case engine, arch, auto_backend, auto_reason, effective_backend, badge
        case extra_args, advertise_avx, metal_hud, enable_dlss
        case dll_overrides, env, user_override
        case anticheat_status, anticheat_badge, anticheat_engines, anticheat_summary
        case gameplay_status, mac_rating, cloud_alternative
    }
}

extension GameProfileInfo {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        exe_key = try c.decode(String.self, forKey: .exe_key)
        exe_name = try c.decode(String.self, forKey: .exe_name)
        is_store_or_system = try c.decode(Bool.self, forKey: .is_store_or_system)
        source = try c.decode(String.self, forKey: .source)
        matched_title = try c.decodeIfPresent(String.self, forKey: .matched_title)
        engine = try c.decode(String.self, forKey: .engine)
        arch = try c.decode(String.self, forKey: .arch)
        auto_backend = try c.decode(String.self, forKey: .auto_backend)
        auto_reason = try c.decode(String.self, forKey: .auto_reason)
        effective_backend = try c.decode(String.self, forKey: .effective_backend)
        badge = try c.decode(String.self, forKey: .badge)
        extra_args = try c.decode([String].self, forKey: .extra_args)
        advertise_avx = try c.decodeIfPresent(Bool.self, forKey: .advertise_avx)
        metal_hud = try c.decodeIfPresent(Bool.self, forKey: .metal_hud)
        enable_dlss = try c.decodeIfPresent(Bool.self, forKey: .enable_dlss)
        dll_overrides = try c.decode([String: String].self, forKey: .dll_overrides)
        env = try c.decode([String: String].self, forKey: .env)
        user_override = try c.decodeIfPresent(UserGameOverridePayload.self, forKey: .user_override)
        anticheat_status = try c.decodeIfPresent(String.self, forKey: .anticheat_status) ?? "clear"
        anticheat_badge = try c.decodeIfPresent(String.self, forKey: .anticheat_badge) ?? ""
        anticheat_engines = try c.decodeIfPresent([String].self, forKey: .anticheat_engines) ?? []
        anticheat_summary = try c.decodeIfPresent(String.self, forKey: .anticheat_summary) ?? ""
        gameplay_status = try c.decodeIfPresent(String.self, forKey: .gameplay_status) ?? "untested"
        mac_rating = try c.decodeIfPresent(String.self, forKey: .mac_rating) ?? "Untested"
        cloud_alternative = try c.decodeIfPresent(String.self, forKey: .cloud_alternative)
    }
}

enum PlatformArtwork {
    private static var cache: [String: NSImage] = [:]

    static func image(for storeID: String) -> NSImage? {
        let key = storeID.lowercased()
        if let cached = cache[key] {
            return cached
        }
        if let resURL = Bundle.main.resourceURL {
            let iconURL = resURL
                .appendingPathComponent("PlatformIcons")
                .appendingPathComponent("\(key).png")
            if let img = NSImage(contentsOf: iconURL) {
                cache[key] = img
                return img
            }
        }
        return nil
    }

    static func storeID(forBottleName name: String) -> String? {
        let low = name.lowercased()
        if low.contains("steam") { return "steam" }
        if low.contains("epic") { return "epic" }
        if low.contains("gog") { return "gog" }
        if low.contains("battle") || low.contains("blizzard") { return "battlenet" }
        if low == "ea" || low.contains("eaapp") || low.contains("origin") { return "ea" }
        if low.contains("ubisoft") || low.contains("uplay") { return "ubisoft" }
        if low.contains("rockstar") { return "rockstar" }
        return nil
    }

    static func accentColor(for storeID: String) -> Color {
        switch storeID.lowercased() {
        case "steam":     return Color(red: 0.28, green: 0.72, blue: 0.96)
        case "epic":      return Color(red: 0.88, green: 0.88, blue: 0.90)
        case "gog":       return Color(red: 0.76, green: 0.42, blue: 0.98)
        case "battlenet": return Color(red: 0.00, green: 0.68, blue: 1.00)
        case "ea":        return Color(red: 1.00, green: 0.32, blue: 0.32)
        case "ubisoft":   return Color(red: 0.25, green: 0.56, blue: 1.00)
        case "rockstar":  return Color(red: 0.99, green: 0.69, blue: 0.09)
        case "vcrun2022": return Color(red: 0.62, green: 0.45, blue: 0.98)
        default:          return Color.accentColor
        }
    }
}

private struct StreamEvent: Decodable {
    let opengame_event: String?
    let percent: Double?
    let message: String?
}

enum SidebarSelection: Hashable {
    case install
    case games
    case bottle(String)
}

@MainActor
final class OpenGameState: ObservableObject {
    @Published var selection: SidebarSelection? = .install
    @Published var bottles: [Bottle] = []
    @Published var runtimes: [RuntimeItem] = []
    @Published var stores: [StoreItem] = []
    @Published var scannedApps: [String: [InstalledApp]] = [:]
    @Published var allGames: [UnifiedGame] = []

    @Published var isBusy: Bool = false
    @Published var progressPercent: Double? = nil
    @Published var statusText: String = "Ready"
    @Published var logOutput: String = ""
    @Published var errorBanner: String? = nil
    @Published var needsRosetta: Bool = false

    // Shared sheets, inspector, and launch-guard state
    @Published var showInspector: Bool = true
    @Published var showingNewBottleSheet: Bool = false
    @Published var showingRunCommandSheet: Bool = false
    @Published var showingUnlistedInstallSheet: Bool = false
    @Published var showingEngineSheet: Bool = false
    @Published var runCommandBottleName: String = ""
    @Published var runCommandTarget: String = ""
    @Published var unlistedPreselectedBottle: String? = nil
    @Published var unlistedPrefilledInstallerPath: String = ""
    @Published var renameTargetBottle: String? = nil
    @Published var cloneTargetBottle: String? = nil
    @Published var gameSettingsTarget: GameSettingsSelection? = nil
    @Published var redistSheetBottle: String? = nil
    private var launchingKeys: Set<String> = []

    private static func realWineWindowPIDs() -> [Int32] {
        guard let list = CGWindowListCopyWindowInfo(.optionAll, kCGNullWindowID) as? [[String: Any]] else {
            return []
        }
        var pids: [Int32] = []
        var seen: Set<Int32> = []
        for w in list {
            let owner = (w[kCGWindowOwnerName as String] as? String ?? "").lowercased()
            guard owner.contains("wine") else { continue }
            let layer = w[kCGWindowLayer as String] as? Int ?? 0
            guard layer == 0 else { continue }
            let bounds = w[kCGWindowBounds as String] as? [String: Any] ?? [:]
            let width = (bounds["Width"] as? Double) ?? 0
            let height = (bounds["Height"] as? Double) ?? 0
            let x = (bounds["X"] as? Double) ?? 0
            let y = (bounds["Y"] as? Double) ?? 0
            // Ignore Wine's hidden 500x500 placeholder window, menu bar strips, and 1x1 IME/offscreen windows.
            // Keep >= 50x50 so macOS Stage Manager thumbnails (e.g. 102x102) are detected and can be brought forward.
            if width < 50 || height < 50 { continue }
            if width == 500 && height == 500 && x == 0 { continue }
            if height <= 45 && y == 0 { continue }
            if let pid = w[kCGWindowOwnerPID as String] as? Int, pid > 0 {
                let p32 = Int32(pid)
                if !seen.contains(p32) {
                    seen.insert(p32)
                    pids.append(p32)
                }
            }
        }
        return pids
    }

    @discardableResult
    func focusRunningWineWindow(preferredPIDs: [Int32]? = nil) -> Bool {
        let candidates = preferredPIDs ?? Self.realWineWindowPIDs()
        for pid in candidates {
            if let app = NSRunningApplication(processIdentifier: pid) {
                app.unhide()
                if #available(macOS 14.0, *) {
                    NSApp.yieldActivation(to: app)
                }
                if app.activate(options: [.activateAllWindows]) {
                    return true
                }
            }
        }
        return false
    }

    func watchAndActivateWineWindow(previousPIDs: Set<Int32>, timeoutSeconds: Double = 45.0) {
        Task { [weak self] in
            let deadline = Date().addingTimeInterval(timeoutSeconds)
            var activatedPIDs = previousPIDs
            var fallbackActivated = false
            while Date() < deadline {
                try? await Task.sleep(nanoseconds: 500_000_000)
                let nowPIDs = Self.realWineWindowPIDs()
                let fresh = nowPIDs.filter { !activatedPIDs.contains($0) }
                if !fresh.isEmpty {
                    let ok = self?.focusRunningWineWindow(preferredPIDs: fresh) ?? false
                    if ok {
                        activatedPIDs.formUnion(fresh)
                        await self?.refreshBottleStatuses()
                        // Keep watching for follow-up child windows (e.g. steamwebhelper.exe
                        // spawning after Steam's bootstrapper update window closes).
                    }
                } else if !fallbackActivated && !nowPIDs.isEmpty && deadline.timeIntervalSinceNow < timeoutSeconds - 2.0 {
                    fallbackActivated = self?.focusRunningWineWindow(preferredPIDs: nowPIDs) ?? false
                }
            }
            await self?.refreshBottleStatuses()
        }
    }

    func refreshBottleStatuses() async {
        do {
            let bJSON = try await runCLI(["list"])
            bottles = try JSONDecoder().decode([Bottle].self, from: Data(bJSON.utf8))
        } catch {
            // Non-fatal background status poll
        }
    }

    private static func splitShellArgs(_ input: String) -> [String] {
        var result: [String] = []
        var current = ""
        var quote: Character? = nil
        for ch in input {
            if let q = quote {
                if ch == q {
                    quote = nil
                } else {
                    current.append(ch)
                }
            } else if ch == "\"" || ch == "'" {
                quote = ch
            } else if ch.isWhitespace {
                if !current.isEmpty {
                    result.append(current)
                    current = ""
                }
            } else {
                current.append(ch)
            }
        }
        if !current.isEmpty {
            result.append(current)
        }
        return result
    }

    private var pythonExecutable: String {
        var candidates: [String] = []
        if let resPath = Bundle.main.resourcePath {
            candidates.append((resPath as NSString).appendingPathComponent("python/bin/python3"))
        }
        candidates.append(contentsOf: [
            "/opt/homebrew/bin/python3",
            "/Library/Frameworks/Python.framework/Versions/Current/bin/python3",
            "/usr/local/bin/python3",
            "/usr/bin/python3",
        ])
        for candidate in candidates {
            if FileManager.default.isExecutableFile(atPath: candidate) {
                return candidate
            }
        }
        return "/usr/bin/python3"
    }

    func checkRosettaStatus() {
        #if arch(arm64)
        let rosettaMarker = "/Library/Apple/usr/share/rosetta/rosetta"
        needsRosetta = !FileManager.default.fileExists(atPath: rosettaMarker)
        #else
        needsRosetta = false
        #endif
    }

    func installRosetta() async {
        isBusy = true
        statusText = "Installing Apple Rosetta 2…"
        errorBanner = nil
        defer { isBusy = false }
        let ok: Bool = await withCheckedContinuation { cont in
            DispatchQueue.global(qos: .userInitiated).async {
                let proc = Process()
                proc.executableURL = URL(fileURLWithPath: "/usr/sbin/softwareupdate")
                proc.arguments = ["--install-rosetta", "--agree-to-license"]
                do {
                    try proc.run()
                    proc.waitUntilExit()
                    cont.resume(returning: proc.terminationStatus == 0)
                } catch {
                    cont.resume(returning: false)
                }
            }
        }
        checkRosettaStatus()
        if ok && !needsRosetta {
            statusText = "Rosetta 2 installed — ready to play!"
        } else {
            errorBanner = "Could not install Rosetta 2 automatically. Open Terminal and run: softwareupdate --install-rosetta --agree-to-license"
        }
    }

    private var pythonPathRoot: String {
        if let resPath = Bundle.main.resourcePath {
            let bundled = (resPath as NSString).appendingPathComponent("opengame")
            if FileManager.default.fileExists(atPath: bundled) {
                return resPath
            }
        }
        return FileManager.default.currentDirectoryPath
    }

    func appendLog(_ text: String) {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        if logOutput.isEmpty {
            logOutput = trimmed
        } else {
            let combined = logOutput + "\n" + trimmed
            if combined.count > 24000 {
                logOutput = String(combined.suffix(20000))
            } else {
                logOutput = combined
            }
        }
    }

    func handleStreamLine(_ line: String) {
        let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        if trimmed.first == "{",
           let data = trimmed.data(using: .utf8),
           let ev = try? JSONDecoder().decode(StreamEvent.self, from: data),
           let kind = ev.opengame_event {
            if kind == "progress" {
                if let p = ev.percent {
                    progressPercent = p
                }
                if let msg = ev.message {
                    statusText = msg
                    appendLog("[\(Int(ev.percent ?? 0))%] \(msg)")
                }
                return
            } else if kind == "log", let msg = ev.message {
                appendLog(msg)
                return
            }
        }
        appendLog(trimmed)
    }

    func runCLI(_ args: [String], trackProgress: Bool = false) async throws -> String {
        let py = pythonExecutable
        let pyPath = pythonPathRoot

        if trackProgress {
            progressPercent = 0.0
        }

        return try await withCheckedThrowingContinuation { continuation in
            DispatchQueue.global(qos: .userInitiated).async { [weak self] in
                let proc = Process()
                proc.executableURL = URL(fileURLWithPath: py)
                proc.arguments = ["-B", "-u", "-m", "opengame.cli"] + args

                var env = ProcessInfo.processInfo.environment
                let fm = FileManager.default
                let caKeys = [
                    "REQUESTS_CA_BUNDLE",
                    "CURL_CA_BUNDLE",
                    "SSL_CERT_FILE",
                    "PIP_CERT",
                    "AWS_CA_BUNDLE",
                    "GIT_SSL_CAINFO",
                    "NODE_EXTRA_CA_CERTS",
                    "GRPC_DEFAULT_SSL_ROOTS_FILE_PATH",
                    "npm_config_cafile",
                ]
                var hadStaleProxyCert = false
                for key in caKeys {
                    if let val = env[key], !val.isEmpty {
                        let name = URL(fileURLWithPath: val).lastPathComponent
                        if !fm.fileExists(atPath: val) || name.hasPrefix("proxy_cert_") {
                            env.removeValue(forKey: key)
                            hadStaleProxyCert = true
                        }
                    }
                }
                if hadStaleProxyCert {
                    for pkey in ["HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"] {
                        if let pval = env[pkey], pval.contains("127.0.0.1") || pval.contains("localhost") {
                            env.removeValue(forKey: pkey)
                        }
                    }
                }
                env.removeValue(forKey: "PYTHONHOME")
                env.removeValue(forKey: "PYTHONUSERBASE")
                if env["SSL_CERT_FILE"] == nil && fm.fileExists(atPath: "/etc/ssl/cert.pem") {
                    env["SSL_CERT_FILE"] = "/etc/ssl/cert.pem"
                }
                env["PYTHONPATH"] = pyPath
                env["PYTHONNOUSERSITE"] = "1"
                env["PYTHONUNBUFFERED"] = "1"
                env["PYTHONDONTWRITEBYTECODE"] = "1"
                proc.environment = env

                let outPipe = Pipe()
                let errPipe = Pipe()
                proc.standardOutput = outPipe
                proc.standardError = errPipe

                var stderrCollected = ""
                let errLock = NSLock()
                var lineBuffer = ""

                errPipe.fileHandleForReading.readabilityHandler = { handle in
                    let chunk = handle.availableData
                    guard !chunk.isEmpty, let str = String(data: chunk, encoding: .utf8) else { return }
                    errLock.lock()
                    stderrCollected += str
                    lineBuffer += str
                    let parts = lineBuffer.components(separatedBy: "\n")
                    lineBuffer = parts.last ?? ""
                    let completeLines = parts.dropLast()
                    errLock.unlock()

                    for ln in completeLines {
                        Task { @MainActor in
                            self?.handleStreamLine(ln)
                        }
                    }
                }

                do {
                    try proc.run()
                    let outData = outPipe.fileHandleForReading.readDataToEndOfFile()
                    proc.waitUntilExit()
                    errPipe.fileHandleForReading.readabilityHandler = nil

                    let remData = errPipe.fileHandleForReading.readDataToEndOfFile()
                    if !remData.isEmpty, let remStr = String(data: remData, encoding: .utf8) {
                        errLock.lock()
                        stderrCollected += remStr
                        lineBuffer += remStr
                        errLock.unlock()
                    }
                    if !lineBuffer.isEmpty {
                        let tail = lineBuffer
                        Task { @MainActor in
                            self?.handleStreamLine(tail)
                        }
                    }

                    let outStr = String(data: outData, encoding: .utf8) ?? ""
                    if proc.terminationStatus != 0 {
                        let msg = stderrCollected.isEmpty ? outStr : stderrCollected
                        let lastErrLine = msg
                            .components(separatedBy: "\n")
                            .reversed()
                            .first(where: { !$0.trimmingCharacters(in: .whitespaces).isEmpty && !$0.hasPrefix("{") })
                            ?? msg
                        continuation.resume(throwing: NSError(
                            domain: "OpenGame",
                            code: Int(proc.terminationStatus),
                            userInfo: [NSLocalizedDescriptionKey: lastErrLine]
                        ))
                    } else {
                        continuation.resume(returning: outStr)
                    }
                } catch {
                    errPipe.fileHandleForReading.readabilityHandler = nil
                    continuation.resume(throwing: error)
                }
            }
        }
    }

    func refreshAll() async {
        checkRosettaStatus()
        do {
            async let bTask = runCLI(["list"])
            async let rTask = runCLI(["runtimes"])
            async let cTask = runCLI(["catalog"])
            let (bJSON, rJSON, cJSON) = try await (bTask, rTask, cTask)

            let dec = JSONDecoder()
            bottles = try dec.decode([Bottle].self, from: Data(bJSON.utf8))
            runtimes = try dec.decode([RuntimeItem].self, from: Data(rJSON.utf8))
            stores = try dec.decode([StoreItem].self, from: Data(cJSON.utf8))
            errorBanner = nil

            for b in bottles {
                await scanApps(for: b.name)
            }
            await refreshAllGames()
        } catch {
            errorBanner = error.localizedDescription
            appendLog("Refresh error: \(error.localizedDescription)")
        }
    }

    func refreshAllGames() async {
        do {
            let out = try await runCLI(["all-games"])
            allGames = try JSONDecoder().decode([UnifiedGame].self, from: Data(out.utf8))
        } catch {
            appendLog("all-games failed: \(error.localizedDescription)")
        }
    }

    func isStoreInstalled(_ store: StoreItem) -> InstalledApp? {
        guard store.category != "Dependency", store.id != "vcrun2022" else {
            return nil
        }
        guard let b = bottles.first(where: { $0.name.lowercased() == store.default_bottle.lowercased() }),
              let apps = scannedApps[b.name] else {
            return nil
        }
        let targetName = store.name.lowercased()
        let targetID = store.id.lowercased()
        return apps.first(where: {
            let appLow = $0.name.lowercased()
            return appLow == targetName || ($0.kind == "store" && appLow.contains(targetID))
        })
    }

    func installRuntime(force: Bool = false) async {
        isBusy = true
        statusText = "Installing OpenGame Wine 11.0 + DXMT v0.80 + D3DMetal + MoltenVK..."
        defer {
            isBusy = false
            progressPercent = nil
        }
        do {
            var args = ["install-runtime"]
            if force { args.append("--force") }
            _ = try await runCLI(args, trackProgress: true)
            statusText = "Gaming Runtime ready"
            await refreshAll()
        } catch {
            errorBanner = error.localizedDescription
            statusText = "Runtime setup failed"
        }
    }

    func installOrLaunchStore(_ store: StoreItem, intoBottle: String? = nil) async {
        let targetBottle = (intoBottle?.isEmpty == false ? intoBottle! : store.default_bottle)
        if store.id != "vcrun2022",
           let existing = isStoreInstalled(store),
           intoBottle == nil,
           let b = bottles.first(where: { $0.name.lowercased() == store.default_bottle.lowercased() }) {
            selection = .bottle(b.name)
            await runApp(bottle: b.name, app: existing)
            return
        }

        let beforePIDs = Set(Self.realWineWindowPIDs())
        isBusy = true
        statusText = "Installing \(store.name) into '\(targetBottle)'..."
        defer {
            isBusy = false
            progressPercent = nil
        }
        do {
            if store.id != "vcrun2022" {
                watchAndActivateWineWindow(previousPIDs: beforePIDs, timeoutSeconds: 45.0)
            }
            let cmd = ["install-store", store.id, "--bottle", targetBottle]
            _ = try await runCLI(cmd, trackProgress: true)
            await refreshAll()
            selection = .bottle(targetBottle)
            statusText = "\(store.name) ready in bottle '\(targetBottle)'"
            if store.id != "vcrun2022" {
                watchAndActivateWineWindow(previousPIDs: beforePIDs)
            }
        } catch {
            errorBanner = error.localizedDescription
            statusText = "Failed setting up \(store.name)"
        }
    }

    func installUnlistedApp(
        installerPath: String,
        bottleName: String,
        createNewBottle: Bool,
        winver: String,
        backend: String
    ) async {
        let beforePIDs = Set(Self.realWineWindowPIDs())
        isBusy = true
        let label = URL(fileURLWithPath: installerPath).lastPathComponent
        statusText = "Installing \(label) into '\(bottleName)'..."
        defer {
            isBusy = false
            progressPercent = nil
        }
        do {
            if runtimes.isEmpty {
                _ = try await runCLI(["install-runtime"], trackProgress: true)
            }
            if createNewBottle {
                _ = try await runCLI(
                    ["init", bottleName, "--winver", winver, "--backend", backend, "--sync", "msync"],
                    trackProgress: true
                )
            }
            watchAndActivateWineWindow(previousPIDs: beforePIDs, timeoutSeconds: 45.0)
            _ = try await runCLI(["run", bottleName, installerPath, "--wait"], trackProgress: false)
            await refreshAll()
            selection = .bottle(bottleName)
            statusText = "Finished installing \(label)"
        } catch {
            errorBanner = error.localizedDescription
            statusText = "Installer failed"
        }
    }

    func openRunCommand(bottle: String, target: String = "") {
        runCommandBottleName = bottle
        runCommandTarget = target
        showingRunCommandSheet = true
    }

    func openGameSettings(bottle: String, app: InstalledApp) {
        gameSettingsTarget = GameSettingsSelection(bottle: bottle, app: app)
    }

    func fetchGameProfile(bottle: String, exePath: String) async -> GameProfileInfo? {
        do {
            let out = try await runCLI(["game-profile", bottle, exePath])
            return try JSONDecoder().decode(GameProfileInfo.self, from: Data(out.utf8))
        } catch {
            appendLog("game-profile failed: \(error.localizedDescription)")
            return nil
        }
    }

    func saveGameProfile(
        bottle: String,
        exePath: String,
        backend: String,
        argumentsText: String,
        avxChoice: String,
        metalHudChoice: String,
        dlssChoice: String,
        dllOverridesText: String,
        envVarsText: String
    ) async {
        do {
            var cmd = [
                "set-game-profile", bottle, exePath,
                "--backend", backend,
                "--avx", avxChoice,
                "--metal-hud", metalHudChoice,
                "--dlss", dlssChoice,
            ]
            for arg in Self.splitShellArgs(argumentsText) {
                cmd.append("--arg=\(arg)")
            }
            let dllPairs = dllOverridesText
                .split(whereSeparator: { $0.isWhitespace || $0 == ";" })
                .map(String.init)
                .filter { $0.contains("=") }
            for pair in dllPairs {
                cmd += ["--dll", pair]
            }
            let envPairs = envVarsText
                .split(whereSeparator: { $0.isNewline || $0 == ";" })
                .map { $0.trimmingCharacters(in: .whitespaces) }
                .filter { $0.contains("=") }
            for pair in envPairs {
                cmd += ["--env", pair]
            }
            _ = try await runCLI(cmd)
            statusText = "Saved per-game compatibility settings"
            await scanApps(for: bottle)
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func resetGameProfile(bottle: String, exePath: String) async {
        do {
            _ = try await runCLI(["set-game-profile", bottle, exePath, "--reset"])
            statusText = "Reset game to Smart Auto profile"
            await scanApps(for: bottle)
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func openUnlistedInstaller(bottle: String? = nil, installerPath: String = "") {
        unlistedPreselectedBottle = bottle
        unlistedPrefilledInstallerPath = installerPath
        showingUnlistedInstallSheet = true
    }

    func runCustomCommand(
        bottle: String,
        command: String,
        argumentsText: String,
        envVarsText: String,
        metalHUD: Bool,
        noAVX: Bool,
        saveLauncherName: String?
    ) async {
        statusText = "Running command in '\(bottle)'..."
        do {
            var cmd = ["run", bottle, command]
            if metalHUD { cmd.append("--metal-hud") }
            if noAVX { cmd.append("--no-avx") }
            if let launcher = saveLauncherName?.trimmingCharacters(in: .whitespacesAndNewlines),
               !launcher.isEmpty {
                cmd += ["--save-launcher", launcher]
            }
            let envPairs = envVarsText
                .split(whereSeparator: { $0.isWhitespace || $0 == ";" })
                .map(String.init)
                .filter { $0.contains("=") }
            for pair in envPairs {
                cmd += ["--env", pair]
            }
            let argTokens = Self.splitShellArgs(argumentsText)
            if !argTokens.isEmpty {
                cmd.append("--")
                cmd.append(contentsOf: argTokens)
            }
            let beforePIDs = Set(Self.realWineWindowPIDs())
            _ = try await runCLI(cmd)
            statusText = "Launched command in '\(bottle)'"
            watchAndActivateWineWindow(previousPIDs: beforePIDs)
            if saveLauncherName != nil {
                await scanApps(for: bottle)
            }
        } catch {
            errorBanner = error.localizedDescription
            statusText = "Run command failed"
        }
    }

    func createBottle(
        name: String,
        winver: String,
        backend: String,
        sync: String,
        runtimeName: String = ""
    ) async {
        isBusy = true
        statusText = "Creating bottle '\(name)'..."
        defer {
            isBusy = false
            progressPercent = nil
        }
        do {
            if runtimes.isEmpty {
                _ = try await runCLI(["install-runtime"], trackProgress: true)
            }
            var args = ["init", name, "--winver", winver, "--backend", backend, "--sync", sync]
            if !runtimeName.isEmpty {
                args += ["--runtime", runtimeName]
            }
            _ = try await runCLI(args, trackProgress: true)
            await refreshAll()
            selection = .bottle(name)
            statusText = "Created bottle '\(name)'"
        } catch {
            errorBanner = error.localizedDescription
            statusText = "Failed to create bottle"
        }
    }

    func restoreBottleArchive(archivePath: String, targetName: String) async {
        isBusy = true
        statusText = "Restoring bottle '\(targetName)'..."
        defer {
            isBusy = false
            progressPercent = nil
        }
        do {
            var args = ["restore", archivePath]
            if !targetName.trimmingCharacters(in: .whitespaces).isEmpty {
                args += ["--name", targetName.trimmingCharacters(in: .whitespaces)]
            }
            _ = try await runCLI(args, trackProgress: true)
            await refreshAll()
            if !targetName.isEmpty {
                selection = .bottle(targetName)
            }
            statusText = "Restored bottle from archive"
        } catch {
            errorBanner = error.localizedDescription
            statusText = "Archive restore failed"
        }
    }

    func renameBottle(_ oldName: String, to newName: String) async {
        do {
            _ = try await runCLI(["rename", oldName, newName])
            if selection == .bottle(oldName) {
                selection = .bottle(newName)
            }
            await refreshAll()
            statusText = "Renamed bottle to '\(newName)'"
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func cloneBottle(_ sourceName: String, to targetName: String) async {
        isBusy = true
        statusText = "Duplicating '\(sourceName)'..."
        defer { isBusy = false }
        do {
            _ = try await runCLI(["clone", sourceName, targetName])
            await refreshAll()
            selection = .bottle(targetName)
            statusText = "Duplicated '\(sourceName)' as '\(targetName)'"
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func exportBottleArchive(_ name: String) async {
        let panel = NSSavePanel()
        panel.title = "Export Bottle to Archive"
        panel.nameFieldStringValue = "\(name).ogbottle.zip"
        panel.allowedContentTypes = [.zip]
        guard panel.runModal() == .OK, let dest = panel.url else { return }

        isBusy = true
        statusText = "Exporting '\(name)'..."
        defer {
            isBusy = false
            progressPercent = nil
        }
        do {
            _ = try await runCLI(["export", name, dest.path], trackProgress: true)
            statusText = "Exported '\(name)' to \(dest.lastPathComponent)"
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func openBottleShell(_ name: String) async {
        do {
            _ = try await runCLI(["open-shell", name])
            statusText = "Opened Terminal shell for '\(name)'"
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func updateBottle(
        name: String,
        backend: String,
        sync: String,
        winver: String,
        runtimeName: String? = nil,
        metalHud: Bool,
        retina: Bool,
        avx: Bool,
        dlss: Bool,
        debugLog: Bool,
        virtualDesktop: Bool,
        preventAppNap: Bool = true,
        psControllerFix: Bool = false,
        description: String? = nil
    ) async {
        do {
            var args = [
                "config", name,
                "--backend", backend,
                "--sync", sync,
                "--winver", winver,
                "--metal-hud", metalHud ? "on" : "off",
                "--retina", retina ? "on" : "off",
                "--avx", avx ? "on" : "off",
                "--dlss", dlss ? "on" : "off",
                "--debug", debugLog ? "on" : "off",
                "--virtual-desktop", virtualDesktop ? "on" : "off",
                "--app-nap", preventAppNap ? "on" : "off",
                "--ps-controller-fix", psControllerFix ? "on" : "off",
            ]
            if let runtimeName {
                args += ["--runtime", runtimeName]
            }
            if let description {
                args += ["--description", description]
            }
            _ = try await runCLI(args)
            statusText = "Updated settings for '\(name)'"
            await refreshAll()
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func scanApps(for bottle: String) async {
        do {
            let out = try await runCLI(["scan-apps", bottle])
            let apps = try JSONDecoder().decode([InstalledApp].self, from: Data(out.utf8))
            scannedApps[bottle] = apps
        } catch {
            appendLog("Scan apps (\(bottle)): \(error.localizedDescription)")
        }
    }

    func runApp(bottle: String, app: InstalledApp) async {
        let launchKey = "\(bottle)::\(app.id)"
        guard !launchingKeys.contains(launchKey) else { return }
        launchingKeys.insert(launchKey)
        Task { [weak self] in
            try? await Task.sleep(nanoseconds: 2_500_000_000)
            self?.launchingKeys.remove(launchKey)
        }

        let beforePIDs = Set(Self.realWineWindowPIDs())
        statusText = "Launching \(app.name)..."
        appendLog("Launching \(app.name) (\(app.exe_path))")
        do {
            var cmd = ["run", bottle, app.exe_path]
            if let wdir = app.working_dir, !wdir.isEmpty {
                cmd += ["--workdir", wdir]
            }
            if !app.args.isEmpty {
                cmd.append("--")
                cmd.append(contentsOf: app.args)
            }
            _ = try await runCLI(cmd)
            statusText = "Running \(app.name)"
            watchAndActivateWineWindow(previousPIDs: beforePIDs)
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func runTarget(bottle: String, target: String, wait: Bool = false) async {
        let label = URL(fileURLWithPath: target).lastPathComponent
        let beforePIDs = Set(Self.realWineWindowPIDs())
        if wait {
            isBusy = true
            statusText = "Running \(label) in '\(bottle)' (complete installer window)..."
        } else {
            statusText = "Launching \(label)..."
        }
        defer {
            if wait {
                isBusy = false
                progressPercent = nil
            }
        }
        do {
            var cmd = ["run", bottle, target]
            if wait { cmd.append("--wait") }
            _ = try await runCLI(cmd)
            if wait {
                await scanApps(for: bottle)
                statusText = "Finished running \(label)"
            } else {
                watchAndActivateWineWindow(previousPIDs: beforePIDs)
            }
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func installVCRun(bottle: String) async {
        isBusy = true
        statusText = "Installing Visual C++ 2022 Redistributables into '\(bottle)'..."
        defer {
            isBusy = false
            progressPercent = nil
        }
        do {
            _ = try await runCLI(["install-vcrun", bottle], trackProgress: true)
            statusText = "Installed VC++ 2022 into '\(bottle)'"
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func repairBottle(_ bottle: String) async {
        isBusy = true
        statusText = "Repairing fonts, registry, Wine signatures, and clearing CEF caches..."
        defer { isBusy = false }
        do {
            _ = try await runCLI(["repair", bottle])
            statusText = "Repaired '\(bottle)' and verified Wine signatures"
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func clearShaderCache() async {
        isBusy = true
        statusText = "Clearing D3DMetal compiled shader cache..."
        defer { isBusy = false }
        do {
            let out = try await runCLI(["clear-shader-cache"])
            if let data = out.data(using: .utf8),
               let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let removed = obj["removed_entries"] as? Int {
                statusText = "Cleared \(removed) D3DMetal shader cache folder(s)"
            } else {
                statusText = "Cleared D3DMetal shader cache"
            }
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func runDiagnostics(fix: Bool = false) async -> DiagnosticsReport? {
        do {
            var cmd = ["diagnostics"]
            if fix { cmd.append("--fix") }
            let out = try await runCLI(cmd)
            let report = try JSONDecoder().decode(DiagnosticsReport.self, from: Data(out.utf8))
            if fix && !report.resigned_binaries.isEmpty {
                statusText = "Re-signed \(report.resigned_binaries.count) Wine loader binary(s) for MetalFX"
            }
            return report
        } catch {
            errorBanner = error.localizedDescription
            return nil
        }
    }

    func importGPTKDmg(_ dmgPath: String) async {
        isBusy = true
        statusText = "Importing Apple D3DMetal from GPTK disk image..."
        defer {
            isBusy = false
            progressPercent = nil
        }
        do {
            let out = try await runCLI(["import-gptk", dmgPath], trackProgress: true)
            await refreshAll()
            if let data = out.data(using: .utf8),
               let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let ver = obj["d3dmetal_version"] as? String {
                statusText = "Updated D3DMetal to \(ver)"
            } else {
                statusText = "Updated D3DMetal from GPTK .dmg"
            }
        } catch {
            errorBanner = error.localizedDescription
            statusText = "GPTK import failed"
        }
    }

    func checkEngineUpdates() async -> EngineUpdateReport? {
        do {
            let out = try await runCLI(["check-updates"])
            return try JSONDecoder().decode(EngineUpdateReport.self, from: Data(out.utf8))
        } catch {
            appendLog("check-updates failed: \(error.localizedDescription)")
            return nil
        }
    }

    func updateDXMT() async {
        isBusy = true
        statusText = "Updating DXMT Metal backend to latest release..."
        defer {
            isBusy = false
            progressPercent = nil
        }
        do {
            let out = try await runCLI(["update-dxmt"], trackProgress: true)
            await refreshAll()
            if let data = out.data(using: .utf8),
               let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let ver = obj["dxmt_version"] as? String {
                statusText = "Updated DXMT to \(ver)"
            } else {
                statusText = "Updated DXMT backend"
            }
        } catch {
            errorBanner = error.localizedDescription
            statusText = "DXMT update failed"
        }
    }

    func syncCompatFeeds() async -> CompatSyncReport? {
        isBusy = true
        statusText = "Syncing cloud game profiles and Mac anti-cheat database..."
        defer { isBusy = false }
        do {
            let out = try await runCLI(["sync-profiles"])
            let rep = try JSONDecoder().decode(CompatSyncReport.self, from: Data(out.utf8))
            statusText = "Synced \(rep.cloud_profiles.profiles_count) profiles & \(rep.anticheat_db.entries_count) anti-cheat entries"
            return rep
        } catch {
            errorBanner = error.localizedDescription
            statusText = "Compatibility sync failed"
            return nil
        }
    }

    func fetchRedists(bottle: String) async -> [RedistItem] {
        do {
            let out = try await runCLI(["redists", bottle])
            return try JSONDecoder().decode([RedistItem].self, from: Data(out.utf8))
        } catch {
            appendLog("redists failed: \(error.localizedDescription)")
            return []
        }
    }

    func installRedist(bottle: String, redistID: String, label: String) async {
        isBusy = true
        statusText = "Installing \(label) into '\(bottle)'..."
        defer {
            isBusy = false
            progressPercent = nil
        }
        do {
            _ = try await runCLI(["install-redist", bottle, redistID], trackProgress: true)
            statusText = "Installed \(label) into '\(bottle)'"
        } catch {
            errorBanner = error.localizedDescription
            statusText = "Failed to install \(label)"
        }
    }

    func rollbackDXMT() async {
        isBusy = true
        statusText = "Rolling back DXMT to previous backed-up version..."
        defer { isBusy = false }
        do {
            let out = try await runCLI(["rollback-dxmt"])
            await refreshAll()
            if let data = out.data(using: .utf8),
               let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let ver = obj["dxmt_version"] as? String {
                statusText = "Rolled back DXMT to \(ver)"
            } else {
                statusText = "Rolled back DXMT"
            }
        } catch {
            errorBanner = error.localizedDescription
            statusText = "DXMT rollback failed"
        }
    }

    func launchUnifiedGame(_ game: UnifiedGame) async {
        if let epicApp = game.epic_app_name, !epicApp.isEmpty {
            let beforePIDs = Set(Self.realWineWindowPIDs())
            statusText = "Launching \(game.name) via Epic..."
            do {
                _ = try await runCLI(["epic-launch", epicApp, "--bottle", game.bottle])
                statusText = "Running \(game.name)"
                watchAndActivateWineWindow(previousPIDs: beforePIDs)
            } catch {
                errorBanner = error.localizedDescription
            }
        } else {
            let app = InstalledApp(
                id: game.id,
                name: game.name,
                exe_path: game.exe_path,
                args: game.args,
                working_dir: game.working_dir,
                icon_png: game.icon_png,
                kind: "app",
                profile_badge: game.profile_badge,
                anticheat_status: game.anticheat_status,
                anticheat_badge: game.anticheat_badge,
                anticheat_summary: game.anticheat_summary
            )
            await runApp(bottle: game.bottle, app: app)
        }
    }

    func epicSyncSaves(appName: String, bottle: String, title: String, direction: String = "both", savePath: String? = nil) async {
        isBusy = true
        statusText = "Syncing Epic cloud saves for \(title)..."
        defer {
            isBusy = false
            progressPercent = nil
        }
        do {
            var cmd = ["epic-sync-saves", appName, "--bottle", bottle, "--direction", direction]
            if let sp = savePath, !sp.isEmpty {
                cmd += ["--save-path", sp]
            } else {
                cmd.append("--accept-path")
            }
            let out = try await runCLI(cmd, trackProgress: true)
            if let data = out.data(using: .utf8),
               let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let st = obj["status"] as? String {
                let reason = (obj["reason"] as? String) ?? ""
                switch st {
                case "downloaded":
                    statusText = "Downloaded cloud saves for \(title)"
                case "uploaded":
                    statusText = "Uploaded local saves for \(title)"
                case "up_to_date":
                    statusText = "Cloud saves for \(title) are already up to date"
                case "needs_save_path":
                    errorBanner = "Save path not set for \(title). \(reason)"
                    statusText = "Cloud save sync skipped — save path required"
                case "no_saves":
                    statusText = "No local or cloud saves found for \(title)"
                default:
                    statusText = "Cloud save sync skipped for \(title) (nothing transferred)"
                }
            } else {
                statusText = "Finished cloud save check for \(title)"
            }
        } catch {
            errorBanner = error.localizedDescription
            statusText = "Cloud save sync failed for \(title)"
        }
    }

    func epicVerifyRepair(appName: String, title: String, repair: Bool = true) async {
        isBusy = true
        statusText = repair ? "Verifying & repairing \(title)..." : "Verifying files for \(title)..."
        defer {
            isBusy = false
            progressPercent = nil
        }
        do {
            var cmd = ["epic-verify", appName]
            if repair { cmd.append("--repair") }
            let out = try await runCLI(cmd, trackProgress: true)
            if let data = out.data(using: .utf8),
               let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                let verified = (obj["verified"] as? Bool) ?? false
                let repaired = (obj["repaired"] as? Bool) ?? false
                let corrupted = (obj["corrupted_files"] as? Int) ?? 0
                let missing = (obj["missing_files"] as? Int) ?? 0
                if repaired {
                    statusText = "Repaired and verified \(title)"
                } else if verified {
                    statusText = "Verified \(title) — all files intact"
                } else {
                    errorBanner = "\(title) verification failed: \(corrupted) corrupted, \(missing) missing file(s)."
                    statusText = "Verification found damaged files in \(title)"
                }
            } else {
                statusText = "Finished verification for \(title)"
            }
        } catch {
            errorBanner = error.localizedDescription
            statusText = "Verification failed for \(title)"
        }
    }

    func epicMoveGame(appName: String, title: String, destDir: String) async {
        isBusy = true
        statusText = "Moving \(title) to \(URL(fileURLWithPath: destDir).lastPathComponent)..."
        defer {
            isBusy = false
            progressPercent = nil
        }
        do {
            _ = try await runCLI(["epic-move", appName, destDir], trackProgress: true)
            await refreshAll()
            statusText = "Moved \(title) safely"
        } catch {
            errorBanner = error.localizedDescription
            statusText = "Move failed for \(title)"
        }
    }

    func openLaunchLog(path: String, fallbackBottle: String) {
        let logURL = URL(fileURLWithPath: path)
        if FileManager.default.fileExists(atPath: logURL.path) {
            NSWorkspace.shared.open(logURL)
        } else if let b = bottles.first(where: { $0.name == fallbackBottle }) {
            openBottleLog(b)
        } else {
            statusText = "No launch log written yet for this game"
        }
    }

    func killBottle(_ bottle: String) async {
        do {
            _ = try await runCLI(["kill", bottle])
            statusText = "Stopped all Windows processes in '\(bottle)'"
            await refreshBottleStatuses()
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func rebootBottle(_ bottle: String) async {
        isBusy = true
        statusText = "Rebooting bottle '\(bottle)'..."
        defer { isBusy = false }
        do {
            _ = try await runCLI(["reboot", bottle])
            statusText = "Rebooted '\(bottle)'"
            await refreshBottleStatuses()
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func deleteBottle(_ bottle: String) async {
        do {
            _ = try await runCLI(["delete", bottle])
            if selection == .bottle(bottle) {
                selection = .install
            }
            await refreshAll()
            statusText = "Deleted bottle '\(bottle)'"
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func createWrapper(bottle: String, app: InstalledApp) async {
        do {
            var cmd = ["wrap", bottle, "--app-name", app.name, "--exe", app.exe_path]
            if !app.args.isEmpty {
                cmd.append("--")
                cmd.append(contentsOf: app.args)
            }
            let out = try await runCLI(cmd)
            if let data = out.data(using: .utf8),
               let obj = try? JSONSerialization.jsonObject(with: data) as? [String: String],
               let wrapperPath = obj["wrapper"] {
                statusText = "Saved \(app.name).app to ~/Applications/OpenGame"
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: wrapperPath)])
            }
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func openCDrive(_ bottle: Bottle) {
        guard let bpath = bottle.path else { return }
        let cDrive = (bpath as NSString).appendingPathComponent("drive_c")
        NSWorkspace.shared.open(URL(fileURLWithPath: cDrive))
    }

    func openBottleLog(_ bottle: Bottle) {
        guard let bpath = bottle.path else { return }
        let logFile = ((bpath as NSString).appendingPathComponent("Logs") as NSString).appendingPathComponent("wine.log")
        if FileManager.default.fileExists(atPath: logFile) {
            NSWorkspace.shared.open(URL(fileURLWithPath: logFile))
        } else {
            NSWorkspace.shared.open(URL(fileURLWithPath: bpath))
        }
    }
}
