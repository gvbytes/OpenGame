import AppKit
import SwiftUI
import UniformTypeIdentifiers

// Create New Bottle or Restore from Archive sheet
struct NewBottleSheet: View {
    @EnvironmentObject private var state: OpenGameState
    @Environment(\.dismiss) private var dismiss

    enum Mode: String, CaseIterable {
        case create = "Create a New Bottle"
        case restore = "Restore from Archive"
    }

    @State private var mode: Mode = .create
    @State private var name: String = ""
    @State private var winver: String = "win10"
    @State private var backend: String = "auto"
    @State private var syncMode: String = "msync"
    @State private var archivePath: String = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text(mode == .create ? "Create a Bottle" : "Restore Bottle from Archive")
                .font(.title2.bold())

            Picker("", selection: $mode) {
                ForEach(Mode.allCases, id: \.self) { m in
                    Text(m.rawValue).tag(m)
                }
            }
            .pickerStyle(.segmented)

            if mode == .create {
                Form {
                    TextField("New Bottle Name:", text: $name)
                    Picker("New Bottle Type:", selection: $winver) {
                        Text("Windows 10 (64-bit)").tag("win10")
                        Text("Windows 11 (64-bit)").tag("win11")
                        Text("Windows 7 (64-bit)").tag("win7")
                    }
                    Picker("Graphics Backend:", selection: $backend) {
                        Text("Auto (DXMT + D3DMetal)").tag("auto")
                        Text("D3DMetal (Apple GPTK)").tag("d3dmetal")
                        Text("DXMT (Metal DirectX 10/11)").tag("dxmt")
                        Text("DXVK (Vulkan via MoltenVK)").tag("dxvk")
                        Text("Wine (WineD3D)").tag("wined3d")
                    }
                    Picker("Synchronization:", selection: $syncMode) {
                        Text("MSync (Mach Semaphore — Fastest)").tag("msync")
                        Text("ESync").tag("esync")
                        Text("Default").tag("none")
                    }
                }
                .formStyle(.grouped)
                Text("A bottle is a self-contained virtual Windows C: drive with isolated apps, registry, and settings.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                Form {
                    HStack {
                        TextField("Archive (.zip):", text: $archivePath)
                        Button("Browse…") {
                            let panel = NSOpenPanel()
                            panel.allowedContentTypes = [.zip]
                            panel.allowsMultipleSelection = false
                            if panel.runModal() == .OK, let u = panel.url {
                                archivePath = u.path
                                if name.isEmpty {
                                    name = u.deletingPathExtension().lastPathComponent
                                        .replacingOccurrences(of: ".ogbottle", with: "")
                                }
                            }
                        }
                    }
                    TextField("Bottle Name (optional):", text: $name)
                }
                .formStyle(.grouped)
            }

            HStack {
                Spacer()
                Button("Cancel") { dismiss() }
                if mode == .create {
                    Button("Create") {
                        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
                        guard !trimmed.isEmpty else { return }
                        dismiss()
                        Task { await state.createBottle(name: trimmed, winver: winver, backend: backend, sync: syncMode) }
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || state.isBusy)
                } else {
                    Button("Restore") {
                        dismiss()
                        Task { await state.restoreBottleArchive(archivePath: archivePath, targetName: name) }
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(archivePath.isEmpty || state.isBusy)
                }
            }
        }
        .padding(22)
        .frame(width: 480)
    }
}

// Run Command sheet
struct RunCommandSheet: View {
    @EnvironmentObject private var state: OpenGameState
    @Environment(\.dismiss) private var dismiss

    @State private var selectedBottle: String = ""
    @State private var command: String = ""
    @State private var arguments: String = ""
    @State private var envVarsText: String = ""
    @State private var metalHUD: Bool = false
    @State private var noAVX: Bool = false
    @State private var saveLauncher: Bool = false
    @State private var launcherName: String = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Run Command")
                .font(.title2.bold())

            Form {
                Picker("Use Bottle:", selection: $selectedBottle) {
                    ForEach(state.bottles) { b in
                        Text(b.name).tag(b.name)
                    }
                }

                HStack {
                    TextField("Command (.exe, .msi, winecfg, cmd...):", text: $command)
                    Button("Browse…") {
                        let panel = NSOpenPanel()
                        panel.allowedContentTypes = [
                            UTType(filenameExtension: "exe") ?? .data,
                            UTType(filenameExtension: "msi") ?? .data,
                            UTType(filenameExtension: "bat") ?? .data,
                            UTType(filenameExtension: "lnk") ?? .data,
                        ]
                        panel.allowsMultipleSelection = false
                        if panel.runModal() == .OK, let u = panel.url {
                            command = u.path
                            if launcherName.isEmpty {
                                launcherName = u.deletingPathExtension().lastPathComponent
                            }
                        }
                    }
                }

                TextField("Arguments (optional):", text: $arguments)
                TextField("Environment variables (e.g. DXMT_HUD=1 FOO=bar):", text: $envVarsText)

                Toggle("Metal Performance HUD", isOn: $metalHUD)
                Toggle("Don't advertise AVX capabilities", isOn: $noAVX)
                Toggle("Save Command as a Launcher (.app in ~/Applications/OpenGame)", isOn: $saveLauncher)
                if saveLauncher {
                    TextField("Launcher Name:", text: $launcherName)
                }
            }
            .formStyle(.grouped)

            HStack {
                Spacer()
                Button("Cancel") { dismiss() }
                Button("Run") {
                    let b = selectedBottle
                    let c = command.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !b.isEmpty, !c.isEmpty else { return }
                    let saveName = saveLauncher ? (launcherName.isEmpty ? URL(fileURLWithPath: c).deletingPathExtension().lastPathComponent : launcherName) : nil
                    dismiss()
                    Task {
                        await state.runCustomCommand(
                            bottle: b,
                            command: c,
                            argumentsText: arguments,
                            envVarsText: envVarsText,
                            metalHUD: metalHUD,
                            noAVX: noAVX,
                            saveLauncherName: saveName
                        )
                    }
                }
                .buttonStyle(.borderedProminent)
                .disabled(selectedBottle.isEmpty || command.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
        }
        .padding(22)
        .frame(width: 520)
        .onAppear {
            if !state.runCommandBottleName.isEmpty {
                selectedBottle = state.runCommandBottleName
            } else if case .bottle(let b) = state.selection {
                selectedBottle = b
            } else if let first = state.bottles.first {
                selectedBottle = first.name
            }
            if !state.runCommandTarget.isEmpty {
                command = state.runCommandTarget
                launcherName = URL(fileURLWithPath: state.runCommandTarget).deletingPathExtension().lastPathComponent
            }
        }
    }
}

// Install an unlisted application sheet
struct UnlistedInstallerSheet: View {
    @EnvironmentObject private var state: OpenGameState
    @Environment(\.dismiss) private var dismiss

    @State private var installerPath: String = ""
    @State private var useNewBottle: Bool = false
    @State private var existingBottle: String = ""
    @State private var newBottleName: String = ""
    @State private var winver: String = "win10"
    @State private var backend: String = "auto"

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Install an Unlisted Application")
                .font(.title2.bold())
            Text("Choose any Windows .exe or .msi setup file and select or create a bottle.")
                .font(.subheadline)
                .foregroundStyle(.secondary)

            Form {
                HStack {
                    TextField("Installer (.exe / .msi):", text: $installerPath)
                    Button("Choose Installer…") {
                        let panel = NSOpenPanel()
                        panel.allowedContentTypes = [
                            UTType(filenameExtension: "exe") ?? .data,
                            UTType(filenameExtension: "msi") ?? .data,
                        ]
                        panel.allowsMultipleSelection = false
                        if panel.runModal() == .OK, let u = panel.url {
                            installerPath = u.path
                            if newBottleName.isEmpty {
                                newBottleName = u.deletingPathExtension().lastPathComponent
                                    .replacingOccurrences(of: "Setup", with: "")
                                    .replacingOccurrences(of: "Installer", with: "")
                                    .trimmingCharacters(in: .whitespacesAndNewlines)
                                if newBottleName.isEmpty { newBottleName = "CustomGame" }
                            }
                        }
                    }
                }

                Picker("Destination:", selection: $useNewBottle) {
                    Text("Existing Bottle").tag(false)
                    Text("Create New Bottle").tag(true)
                }
                .pickerStyle(.segmented)

                if !useNewBottle {
                    if state.bottles.isEmpty {
                        Text("No existing bottles — switch to 'Create New Bottle'.")
                            .font(.caption)
                            .foregroundStyle(.orange)
                    } else {
                        Picker("Select a Bottle:", selection: $existingBottle) {
                            ForEach(state.bottles) { b in
                                Text(b.name).tag(b.name)
                            }
                        }
                    }
                } else {
                    TextField("New Bottle Name:", text: $newBottleName)
                    Picker("Bottle Type:", selection: $winver) {
                        Text("Windows 10 (64-bit)").tag("win10")
                        Text("Windows 11 (64-bit)").tag("win11")
                        Text("Windows 7 (64-bit)").tag("win7")
                    }
                    Picker("Graphics:", selection: $backend) {
                        Text("Auto (DXMT + D3DMetal)").tag("auto")
                        Text("DXMT").tag("dxmt")
                        Text("D3DMetal").tag("d3dmetal")
                        Text("DXVK").tag("dxvk")
                        Text("Wine (WineD3D)").tag("wined3d")
                    }
                }
            }
            .formStyle(.grouped)

            HStack {
                Spacer()
                Button("Cancel") { dismiss() }
                Button("Install") {
                    let target = useNewBottle
                        ? newBottleName.trimmingCharacters(in: .whitespacesAndNewlines)
                        : existingBottle
                    guard !installerPath.isEmpty, !target.isEmpty else { return }
                    dismiss()
                    Task {
                        await state.installUnlistedApp(
                            installerPath: installerPath,
                            bottleName: target,
                            createNewBottle: useNewBottle,
                            winver: winver,
                            backend: backend
                        )
                    }
                }
                .buttonStyle(.borderedProminent)
                .disabled(
                    installerPath.isEmpty
                        || (useNewBottle ? newBottleName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty : existingBottle.isEmpty)
                        || state.isBusy
                )
            }
        }
        .padding(22)
        .frame(width: 520)
        .onAppear {
            if !state.unlistedPrefilledInstallerPath.isEmpty {
                installerPath = state.unlistedPrefilledInstallerPath
                let u = URL(fileURLWithPath: installerPath)
                if newBottleName.isEmpty {
                    newBottleName = u.deletingPathExtension().lastPathComponent
                        .replacingOccurrences(of: "Setup", with: "")
                        .replacingOccurrences(of: "Installer", with: "")
                        .trimmingCharacters(in: .whitespacesAndNewlines)
                    if newBottleName.isEmpty { newBottleName = "CustomGame" }
                }
                state.unlistedPrefilledInstallerPath = ""
            }
            if let pre = state.unlistedPreselectedBottle, !pre.isEmpty {
                useNewBottle = false
                existingBottle = pre
            } else if state.bottles.isEmpty {
                useNewBottle = true
            } else {
                useNewBottle = false
                if case .bottle(let cur) = state.selection {
                    existingBottle = cur
                } else if let first = state.bottles.first {
                    existingBottle = first.name
                }
            }
        }
    }
}

struct BottleNameActionSheet: View {
    @Environment(\.dismiss) private var dismiss
    let title: String
    let subtitle: String
    let confirmTitle: String
    @State private var inputName: String
    let onConfirm: (String) -> Void

    init(
        title: String,
        subtitle: String,
        confirmTitle: String,
        initialName: String,
        onConfirm: @escaping (String) -> Void
    ) {
        self.title = title
        self.subtitle = subtitle
        self.confirmTitle = confirmTitle
        self._inputName = State(initialValue: initialName)
        self.onConfirm = onConfirm
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(title).font(.headline)
            Text(subtitle).font(.caption).foregroundStyle(.secondary)
            TextField("Bottle Name", text: $inputName)
                .textFieldStyle(.roundedBorder)
            HStack {
                Spacer()
                Button("Cancel") { dismiss() }
                Button(confirmTitle) {
                    let trimmed = inputName.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !trimmed.isEmpty else { return }
                    dismiss()
                    onConfirm(trimmed)
                }
                .buttonStyle(.borderedProminent)
                .disabled(inputName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
        }
        .padding(20)
        .frame(width: 380)
    }
}

struct EngineManagerSheet: View {
    @EnvironmentObject private var state: OpenGameState
    @Environment(\.dismiss) private var dismiss

    @State private var diagnostics: DiagnosticsReport? = nil
    @State private var updateInfo: EngineUpdateReport? = nil
    @State private var syncInfo: CompatSyncReport? = nil
    @State private var isCheckingHealth: Bool = false
    @State private var isCheckingUpdates: Bool = false

    private func formatBytes(_ bytes: Int64) -> String {
        ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file)
    }

    private var hasInvalidSignatures: Bool {
        diagnostics?.runtimes.contains(where: { !$0.signatures_valid }) ?? false
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text("OpenGame Gaming Engines")
                        .font(.title2.bold())
                    Text("Open-source Wine 11.0 + Compatibility Core + Dynamic DXMT + D3DMetal + MoltenVK")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Spacer()
                Button("Import GPTK .dmg…") {
                    let panel = NSOpenPanel()
                    panel.title = "Select Apple Game Porting Toolkit (.dmg)"
                    panel.allowedContentTypes = [UTType(filenameExtension: "dmg") ?? .diskImage]
                    panel.allowsMultipleSelection = false
                    if panel.runModal() == .OK, let u = panel.url {
                        Task {
                            await state.importGPTKDmg(u.path)
                            diagnostics = await state.runDiagnostics()
                        }
                    }
                }
                .buttonStyle(.bordered)
                .disabled(state.isBusy || state.runtimes.isEmpty)
                .help("Upgrade D3DMetal inside installed runtimes from an Apple Game Porting Toolkit .dmg")

                Button("Reinstall / Repair") {
                    Task {
                        await state.installRuntime(force: true)
                        diagnostics = await state.runDiagnostics()
                    }
                }
                .buttonStyle(.bordered)
                .disabled(state.isBusy)
            }

            if state.runtimes.isEmpty {
                VStack(spacing: 10) {
                    Text("No gaming engines installed yet.")
                        .font(.headline)
                    Button("Download & Assemble Engines") {
                        Task {
                            await state.installRuntime()
                            diagnostics = await state.runDiagnostics()
                        }
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(state.isBusy)
                }
                .frame(maxWidth: .infinity)
                .padding(24)
            } else {
                List(state.runtimes) { rt in
                    VStack(alignment: .leading, spacing: 5) {
                        HStack {
                            Text(rt.name).font(.headline)
                            Text("v\(rt.version)")
                                .font(.caption.monospaced())
                                .foregroundStyle(.secondary)
                            Spacer()
                            if rt.supports_msync { EnginePill(text: "MSync") }
                            if rt.supports_dxmt {
                                EnginePill(text: rt.dxmt_version.map { "DXMT \($0)" } ?? "DXMT")
                            }
                            if rt.supports_d3dmetal {
                                EnginePill(text: rt.d3dmetal_version.map { "D3DMetal \($0)" } ?? "D3DMetal")
                            }
                            if rt.supports_dxvk { EnginePill(text: "DXVK") }
                        }
                        Text(rt.root)
                            .font(.caption2.monospaced())
                            .foregroundStyle(.secondary)
                    }
                    .padding(.vertical, 4)
                }
                .frame(minHeight: 115, maxHeight: 150)
            }

            // Dynamic Updates & Cloud Compatibility Sync
            GroupBox {
                VStack(alignment: .leading, spacing: 8) {
                    HStack(spacing: 8) {
                        Text("UPDATES & CLOUD COMPATIBILITY")
                            .font(.caption.weight(.bold))
                            .foregroundStyle(.secondary)
                        Spacer()
                        if updateInfo?.dxmt_update_available == true {
                            Button("Update DXMT (\(updateInfo?.latest_dxmt ?? "Latest"))") {
                                Task {
                                    await state.updateDXMT()
                                    updateInfo = await state.checkEngineUpdates()
                                    diagnostics = await state.runDiagnostics()
                                }
                            }
                            .buttonStyle(.borderedProminent)
                            .tint(.orange)
                            .controlSize(.small)
                            .disabled(state.isBusy)
                        } else {
                            Button("Hot-Update DXMT") {
                                Task {
                                    await state.updateDXMT()
                                    updateInfo = await state.checkEngineUpdates()
                                    diagnostics = await state.runDiagnostics()
                                }
                            }
                            .buttonStyle(.bordered)
                            .controlSize(.small)
                            .disabled(state.isBusy || state.runtimes.isEmpty)
                        }

                        if updateInfo?.dxmt_rollback_available == true {
                            Button("Rollback DXMT") {
                                Task {
                                    await state.rollbackDXMT()
                                    updateInfo = await state.checkEngineUpdates()
                                    diagnostics = await state.runDiagnostics()
                                }
                            }
                            .buttonStyle(.bordered)
                            .controlSize(.small)
                            .disabled(state.isBusy)
                            .help("Restore previous DXMT version from renderer/dxmt/wine.prev")
                        }

                        Button(isCheckingUpdates ? "Checking…" : "Check Updates") {
                            Task {
                                isCheckingUpdates = true
                                updateInfo = await state.checkEngineUpdates()
                                isCheckingUpdates = false
                            }
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                        .disabled(isCheckingUpdates || state.isBusy)

                        Button("Sync Cloud Profiles") {
                            Task {
                                syncInfo = await state.syncCompatFeeds()
                            }
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                        .disabled(state.isBusy)
                    }

                    HStack(spacing: 14) {
                        if let u = updateInfo {
                            Label(
                                u.dxmt_update_available
                                    ? "DXMT update available: \(u.installed_dxmt ?? "?") → \(u.latest_dxmt)"
                                    : "DXMT up to date (\(u.latest_dxmt))",
                                systemImage: u.dxmt_update_available ? "arrow.down.circle.fill" : "checkmark.circle.fill"
                            )
                            .foregroundStyle(u.dxmt_update_available ? .orange : .green)
                            Text("Latest Template: \(u.latest_template)")
                                .foregroundStyle(.secondary)
                        } else {
                            Text("Click Check Updates to query latest DXMT & Wine releases on GitHub.")
                                .foregroundStyle(.secondary)
                        }
                    }
                    .font(.caption)

                    if let s = syncInfo {
                        Text(
                            "Cloud sync complete — \(s.cloud_profiles.profiles_count) game profiles · \(s.anticheat_db.entries_count) Mac anti-cheat titles"
                        )
                        .font(.caption2.monospaced())
                        .foregroundStyle(.secondary)
                    }
                }
                .padding(4)
            }

            // System Health, Signatures & Cache Diagnostics
            GroupBox {
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        Text("SYSTEM HEALTH & METALFX CHECK")
                            .font(.caption.weight(.bold))
                            .foregroundStyle(.secondary)
                        Spacer()
                        if hasInvalidSignatures {
                            Button("Fix Wine Signatures") {
                                Task {
                                    isCheckingHealth = true
                                    diagnostics = await state.runDiagnostics(fix: true)
                                    isCheckingHealth = false
                                }
                            }
                            .buttonStyle(.borderedProminent)
                            .tint(.orange)
                            .controlSize(.small)
                            .disabled(isCheckingHealth || state.isBusy)
                        }
                        Button("Clear Shader Cache") {
                            Task {
                                await state.clearShaderCache()
                                diagnostics = await state.runDiagnostics()
                            }
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                        .disabled(isCheckingHealth || state.isBusy)

                        Button(isCheckingHealth ? "Checking…" : "Re-Check") {
                            Task {
                                isCheckingHealth = true
                                diagnostics = await state.runDiagnostics()
                                isCheckingHealth = false
                            }
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                        .disabled(isCheckingHealth)
                    }

                    if let d = diagnostics {
                        HStack(spacing: 14) {
                            Label(
                                "\(d.hardware.chip) (\(d.hardware.gpu_cores) GPU · \(d.hardware.ram_gb) GB)",
                                systemImage: "cpu"
                            )
                            Label(
                                d.rosetta_installed ? "Rosetta 2 OK" : "Rosetta Missing",
                                systemImage: d.rosetta_installed ? "checkmark.circle.fill" : "exclamationmark.triangle.fill"
                            )
                            .foregroundStyle(d.rosetta_installed ? .green : .orange)
                            Label(
                                d.app_nap_guard_available ? "App Nap Guard Ready" : "App Nap Guard Inactive",
                                systemImage: d.app_nap_guard_available ? "bolt.shield.fill" : "bolt.slash"
                            )
                            .foregroundStyle(d.app_nap_guard_available ? .green : .secondary)
                        }
                        .font(.caption)

                        HStack(spacing: 14) {
                            if d.runtimes.isEmpty {
                                Label("No Wine Runtime Installed", systemImage: "exclamationmark.triangle.fill")
                                    .foregroundStyle(.secondary)
                            } else {
                                Label(
                                    hasInvalidSignatures
                                        ? "Wine Loader Signature Invalid (MetalFX Degraded)"
                                        : "Wine Loader Signatures Valid (MetalFX Ready)",
                                    systemImage: hasInvalidSignatures ? "exclamationmark.shield.fill" : "checkmark.shield.fill"
                                )
                                .foregroundStyle(hasInvalidSignatures ? .orange : .green)
                            }

                            Label(
                                "D3DMetal Cache: \(formatBytes(d.d3dmetal_shader_cache.size_bytes)) (\(d.d3dmetal_shader_cache.entries))",
                                systemImage: "flame"
                            )
                            .foregroundStyle(.secondary)
                        }
                        .font(.caption)

                        if let nap = d.recent_app_nap_throttle_events, let evict = d.recent_gpu_memory_eviction_events {
                            Text("Last 30m macOS events — App Nap throttles: \(nap) · GPU memory evictions: \(evict)")
                                .font(.caption2.monospaced())
                                .foregroundStyle((nap > 0 || evict > 0) ? .orange : .secondary)
                        }
                    } else {
                        Text(isCheckingHealth ? "Running macOS diagnostics…" : "Click Re-Check to inspect Wine signatures and caches.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
                .padding(4)
            }

            HStack {
                Spacer()
                Button("Done") { dismiss() }
                    .buttonStyle(.borderedProminent)
            }
        }
        .padding(20)
        .frame(width: 720, height: 560)
        .task {
            isCheckingHealth = true
            diagnostics = await state.runDiagnostics()
            isCheckingHealth = false
        }
    }
}

private struct EnginePill: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.caption2.weight(.semibold))
            .padding(.horizontal, 6)
            .padding(.vertical, 2)
            .background(Color.blue.opacity(0.14), in: Capsule())
            .foregroundStyle(.blue)
    }
}

struct GameSettingsSheet: View {
    @EnvironmentObject private var state: OpenGameState
    @Environment(\.dismiss) private var dismiss

    let target: GameSettingsSelection

    @State private var info: GameProfileInfo? = nil
    @State private var backend: String = "auto"
    @State private var argumentsText: String = ""
    @State private var avxChoice: String = "default"
    @State private var metalHudChoice: String = "default"
    @State private var dlssChoice: String = "default"
    @State private var dllOverridesText: String = ""
    @State private var envVarsText: String = ""
    @State private var isLoading: Bool = true

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 12) {
                Image(systemName: "slider.horizontal.3")
                    .font(.title2)
                    .foregroundStyle(Color.accentColor)
                VStack(alignment: .leading, spacing: 2) {
                    Text("Game Compatibility Settings — \(target.app.name)")
                        .font(.title3.bold())
                    Text(target.app.exe_path)
                        .font(.caption2.monospaced())
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                }
                Spacer()
            }

            if let info {
                HStack(spacing: 10) {
                    Image(systemName: info.source == "custom" ? "wrench.and.screwdriver.fill" : "sparkles")
                        .foregroundStyle(info.source == "custom" ? .orange : .blue)
                    VStack(alignment: .leading, spacing: 2) {
                        HStack(spacing: 6) {
                            Text(info.matched_title ?? "\(info.engine) (\(info.arch))")
                                .font(.subheadline.weight(.semibold))
                            EnginePill(text: info.effective_backend.uppercased())
                            EnginePill(text: "Gameplay: \(info.mac_rating)")
                            if info.source == "custom" {
                                EnginePill(text: "Custom Override")
                            }
                        }
                        Text(info.auto_reason)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                }
                .padding(10)
                .background(Color.accentColor.opacity(0.08), in: RoundedRectangle(cornerRadius: 10, style: .continuous))

                if info.anticheat_status != "clear" && !info.anticheat_summary.isEmpty {
                    let isBlocked = info.anticheat_status == "blocked"
                    let isSupported = info.anticheat_status == "supported"
                    let bannerTint: Color = isBlocked ? .red : (isSupported ? .green : .orange)
                    HStack(alignment: .top, spacing: 10) {
                        Image(systemName: isBlocked ? "xmark.shield.fill" : (isSupported ? "checkmark.shield.fill" : "exclamationmark.shield.fill"))
                            .foregroundStyle(bannerTint)
                        VStack(alignment: .leading, spacing: 2) {
                            HStack(spacing: 6) {
                                Text(info.anticheat_engines.isEmpty ? "Anti-Cheat Check" : info.anticheat_engines.joined(separator: ", "))
                                    .font(.caption.weight(.bold))
                                    .foregroundStyle(bannerTint)
                                if let cloud = info.cloud_alternative {
                                    Text("Cloud Option: \(cloud)")
                                        .font(.caption2.weight(.semibold))
                                        .padding(.horizontal, 6)
                                        .padding(.vertical, 1.5)
                                        .background(bannerTint.opacity(0.15), in: Capsule())
                                        .foregroundStyle(bannerTint)
                                }
                            }
                            Text(info.anticheat_summary)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        Spacer()
                    }
                    .padding(10)
                    .background(bannerTint.opacity(0.10), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                }
            }

            Form {
                Picker("Graphics Backend:", selection: $backend) {
                    Text("Smart Auto (\(info?.auto_backend.uppercased() ?? "Recommended"))").tag("auto")
                    Text("D3DMetal (DirectX 12 / UE5)").tag("d3dmetal")
                    Text("DXMT (DirectX 10/11 High-FPS Metal)").tag("dxmt")
                    Text("DXVK (DirectX 9 / 32-bit Vulkan)").tag("dxvk")
                    Text("WineD3D (Compatibility Fallback)").tag("wined3d")
                }

                TextField("Extra Launch Flags (e.g. -dx11 -nohmd):", text: $argumentsText)

                Picker("Rosetta AVX Instructions:", selection: $avxChoice) {
                    Text("Smart / Bottle Default").tag("default")
                    Text("Enabled (Modern DX12 / Sony Ports)").tag("on")
                    Text("Disabled (Fix CryEngine / Legacy Crashes)").tag("off")
                }

                Picker("Metal Performance HUD:", selection: $metalHudChoice) {
                    Text("Bottle Default").tag("default")
                    Text("Show FPS Overlay").tag("on")
                    Text("Hidden").tag("off")
                }

                Picker("MetalFX / DLSS Upscaling:", selection: $dlssChoice) {
                    Text("Smart / Bottle Default").tag("default")
                    Text("Enabled").tag("on")
                    Text("Disabled").tag("off")
                }

                TextField("DLL Overrides (e.g. dinput8=n,b;winhttp=n,b):", text: $dllOverridesText)
                TextField("Environment Variables (e.g. DXMT_CONFIG=d3d11.maxFrameRate=120):", text: $envVarsText)
            }
            .disabled(isLoading)

            HStack {
                if info?.user_override != nil {
                    Button("Reset to Smart Auto") {
                        dismiss()
                        Task {
                            await state.resetGameProfile(bottle: target.bottle, exePath: target.app.exe_path)
                        }
                    }
                }
                Spacer()
                Button("Cancel") { dismiss() }
                    .keyboardShortcut(.cancelAction)
                Button("Save Settings") {
                    let b = backend
                    let args = argumentsText
                    let avx = avxChoice
                    let hud = metalHudChoice
                    let dlss = dlssChoice
                    let dlls = dllOverridesText
                    let envs = envVarsText
                    dismiss()
                    Task {
                        await state.saveGameProfile(
                            bottle: target.bottle,
                            exePath: target.app.exe_path,
                            backend: b,
                            argumentsText: args,
                            avxChoice: avx,
                            metalHudChoice: hud,
                            dlssChoice: dlss,
                            dllOverridesText: dlls,
                            envVarsText: envs
                        )
                    }
                }
                .buttonStyle(.borderedProminent)
                .keyboardShortcut(.defaultAction)
            }
        }
        .padding(22)
        .frame(width: 580)
        .task {
            let loaded = await state.fetchGameProfile(bottle: target.bottle, exePath: target.app.exe_path)
            info = loaded
            if let ov = loaded?.user_override {
                backend = ov.graphics_backend ?? "auto"
                argumentsText = (ov.extra_args ?? []).joined(separator: " ")
                if let a = ov.advertise_avx { avxChoice = a ? "on" : "off" }
                if let h = ov.metal_hud { metalHudChoice = h ? "on" : "off" }
                if let d = ov.enable_dlss { dlssChoice = d ? "on" : "off" }
                if let dllMap = ov.dll_overrides {
                    dllOverridesText = dllMap.sorted(by: { $0.key < $1.key }).map { "\($0.key)=\($0.value)" }.joined(separator: ";")
                }
                if let envMap = ov.env {
                    envVarsText = envMap.sorted(by: { $0.key < $1.key }).map { "\($0.key)=\($0.value)" }.joined(separator: ";")
                }
            } else if let loaded {
                argumentsText = loaded.extra_args.joined(separator: " ")
                dllOverridesText = loaded.dll_overrides.sorted(by: { $0.key < $1.key }).map { "\($0.key)=\($0.value)" }.joined(separator: ";")
                envVarsText = loaded.env.sorted(by: { $0.key < $1.key }).map { "\($0.key)=\($0.value)" }.joined(separator: ";")
            }
            isLoading = false
        }
    }
}

struct RedistManagerSheet: View {
    @EnvironmentObject private var state: OpenGameState
    @Environment(\.dismiss) private var dismiss

    let bottleName: String
    @State private var items: [RedistItem] = []
    @State private var isLoading: Bool = true

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Dependencies & Redistributables — \(bottleName)")
                        .font(.title3.bold())
                    Text("Official Windows game prerequisites installed cleanly without external winetricks.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Spacer()
            }

            if isLoading {
                HStack {
                    Spacer()
                    ProgressView("Inspecting bottle dependencies…")
                    Spacer()
                }
                .padding(28)
            } else {
                List(items) { item in
                    HStack(spacing: 12) {
                        Image(systemName: item.installed ? "checkmark.circle.fill" : "shippingbox.fill")
                            .font(.title3)
                            .foregroundStyle(item.installed ? .green : (item.id == "gaming_essentials" ? .orange : .blue))
                            .frame(width: 24)

                        VStack(alignment: .leading, spacing: 2) {
                            HStack(spacing: 6) {
                                Text(item.name)
                                    .font(.subheadline.weight(.semibold))
                                Text(item.category.uppercased())
                                    .font(.system(size: 8.5, weight: .bold, design: .monospaced))
                                    .padding(.horizontal, 5)
                                    .padding(.vertical, 1.5)
                                    .background(Color.primary.opacity(0.08), in: Capsule())
                                    .foregroundStyle(.secondary)
                                if item.download_mb > 0 {
                                    Text("~\(item.download_mb) MB")
                                        .font(.caption2.monospaced())
                                        .foregroundStyle(.secondary)
                                }
                            }
                            Text(item.description)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }

                        Spacer()

                        Button(item.installed ? "Reinstall" : "Install") {
                            Task {
                                await state.installRedist(bottle: bottleName, redistID: item.id, label: item.name)
                                items = await state.fetchRedists(bottle: bottleName)
                            }
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                        .disabled(state.isBusy)
                    }
                    .padding(.vertical, 4)
                }
                .frame(minHeight: 300)
            }

            HStack {
                Spacer()
                Button("Done") { dismiss() }
                    .buttonStyle(.borderedProminent)
            }
        }
        .padding(20)
        .frame(width: 650, height: 470)
        .task {
            items = await state.fetchRedists(bottle: bottleName)
            isLoading = false
        }
    }
}
