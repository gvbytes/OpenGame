import AppKit
import SwiftUI

struct BottleWorkspaceView: View {
    @EnvironmentObject private var state: OpenGameState
    let bottle: Bottle

    @State private var filterText: String = ""
    @State private var controlPanelsExpanded: Bool = true
    @State private var isDropTargeted: Bool = false

    private var apps: [InstalledApp] {
        let all = state.scannedApps[bottle.name] ?? []
        let q = filterText.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if q.isEmpty { return all }
        return all.filter { $0.name.lowercased().contains(q) }
    }

    private var bottleAccent: Color {
        if let sid = PlatformArtwork.storeID(forBottleName: bottle.name) {
            return PlatformArtwork.accentColor(for: sid)
        }
        return .orange
    }

    var body: some View {
        HStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 22) {
                    // Tactile Bottle Deck Banner
                    HStack(spacing: 16) {
                        BottleEmblemView(bottleName: bottle.name, size: 52)
                            .shadow(color: bottleAccent.opacity(0.28), radius: 8, y: 3)

                        VStack(alignment: .leading, spacing: 5) {
                            HStack(spacing: 9) {
                                Text(bottle.name)
                                    .font(.system(size: 22, weight: .bold))
                                HStack(spacing: 5) {
                                    Circle()
                                        .fill(bottle.running ? Color.green : Color.secondary.opacity(0.5))
                                        .shadow(color: bottle.running ? .green.opacity(0.8) : .clear, radius: 3)
                                        .frame(width: 6.5, height: 6.5)
                                    Text(bottle.running ? "LIVE" : "STANDBY")
                                        .font(.system(size: 9.5, weight: .black, design: .monospaced))
                                }
                                .padding(.horizontal, 8)
                                .padding(.vertical, 3)
                                .background(
                                    (bottle.running ? Color.green : Color.secondary).opacity(0.14),
                                    in: Capsule()
                                )
                                .foregroundStyle(bottle.running ? Color.green : Color.secondary)
                            }

                            HStack(spacing: 6) {
                                DeckSpecChip(text: bottle.windows_version.uppercased())
                                DeckSpecChip(text: bottle.graphics_backend.uppercased())
                                DeckSpecChip(text: bottle.sync_mode.uppercased())
                                if bottle.metal_hud { DeckSpecChip(text: "METAL HUD") }
                                if bottle.enable_dlss { DeckSpecChip(text: "METALFX") }
                            }
                        }

                        Spacer()

                        HStack(spacing: 8) {
                            if bottle.running {
                                Button {
                                    Task { await state.killBottle(bottle.name) }
                                } label: {
                                    Label("Stop", systemImage: "stop.fill")
                                }
                                .buttonStyle(.bordered)
                                .tint(.red)
                                .controlSize(.small)
                                .help("Stop all Windows processes in this bottle")
                            }

                            Button {
                                state.openCDrive(bottle)
                            } label: {
                                Label("C: Drive", systemImage: "folder")
                            }
                            .buttonStyle(.bordered)
                            .controlSize(.small)

                            Button {
                                state.openUnlistedInstaller(bottle: bottle.name)
                            } label: {
                                Label("Install .EXE", systemImage: "plus")
                            }
                            .buttonStyle(.borderedProminent)
                            .controlSize(.small)
                        }
                    }
                    .padding(16)
                    .background(
                        ZStack(alignment: .topLeading) {
                            RoundedRectangle(cornerRadius: 15, style: .continuous)
                                .fill(.background.secondary)
                            RadialGradient(
                                colors: [bottleAccent.opacity(0.14), .clear],
                                center: .topLeading,
                                startRadius: 6,
                                endRadius: 240
                            )
                            .clipShape(RoundedRectangle(cornerRadius: 15, style: .continuous))
                        }
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 15, style: .continuous)
                            .stroke(
                                isDropTargeted ? Color.orange : bottleAccent.opacity(0.24),
                                lineWidth: isDropTargeted ? 2 : 1
                            )
                    )
                    .onDrop(of: [.fileURL], isTargeted: $isDropTargeted) { providers in
                        guard let p = providers.first else { return false }
                        p.loadItem(forTypeIdentifier: "public.file-url", options: nil) { item, _ in
                            guard let data = item as? Data,
                                  let url = URL(dataRepresentation: data, relativeTo: nil) else { return }
                            let ext = url.pathExtension.lowercased()
                            guard ext == "exe" || ext == "msi" else { return }
                            Task { @MainActor in
                                state.openUnlistedInstaller(bottle: bottle.name, installerPath: url.path)
                            }
                        }
                        return true
                    }

                    // Installed Games & Launchers Shelf
                    HStack(spacing: 12) {
                        Text("INSTALLED TITLES & LAUNCHERS")
                            .font(.system(size: 11, weight: .black, design: .monospaced))
                            .foregroundStyle(.secondary)
                            .tracking(0.9)
                        Spacer()
                        HStack(spacing: 6) {
                            Image(systemName: "magnifyingglass")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            TextField("Filter bottle…", text: $filterText)
                                .textFieldStyle(.plain)
                                .font(.caption)
                                .frame(width: 150)
                        }
                        .padding(.horizontal, 9)
                        .padding(.vertical, 5)
                        .background(Color.primary.opacity(0.06), in: Capsule())

                        Button {
                            Task { await state.scanApps(for: bottle.name) }
                        } label: {
                            Image(systemName: "arrow.clockwise")
                        }
                        .buttonStyle(.borderless)
                        .help("Rescan bottle for installed games")
                    }

                    if apps.isEmpty {
                        VStack(spacing: 12) {
                            Image(systemName: "opticaldisc")
                                .font(.system(size: 34))
                                .foregroundStyle(.secondary)
                            Text("No executables indexed in this bottle yet.")
                                .font(.subheadline.weight(.medium))
                                .foregroundStyle(.secondary)
                            HStack(spacing: 10) {
                                Button("Install .EXE / .MSI…") {
                                    state.openUnlistedInstaller(bottle: bottle.name)
                                }
                                .buttonStyle(.borderedProminent)
                                Button("Run Command…") {
                                    state.openRunCommand(bottle: bottle.name)
                                }
                                .buttonStyle(.bordered)
                            }
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 34)
                        .background(.quaternary.opacity(0.20), in: RoundedRectangle(cornerRadius: 14))
                    } else {
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 128, maximum: 152), spacing: 14)], spacing: 14) {
                            ForEach(apps) { app in
                                ProgramIconTile(bottle: bottle, app: app)
                            }
                        }
                    }

                    Divider()

                    // Compact Workbench Switchboard
                    DisclosureGroup(isExpanded: $controlPanelsExpanded) {
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 155), spacing: 8)], spacing: 8) {
                            ForEach(ControlPanelTool.allTools) { tool in
                                ControlPanelTile(tool: tool) {
                                    Task { await state.runTarget(bottle: bottle.name, target: tool.command) }
                                }
                            }
                        }
                        .padding(.top, 10)
                    } label: {
                        Text("WINE WORKBENCH")
                            .font(.system(size: 11, weight: .black, design: .monospaced))
                            .foregroundStyle(.secondary)
                            .tracking(0.9)
                    }
                }
                .padding(22)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)

            if state.showInspector {
                Divider()
                BottleInspectorSidebar(bottle: bottle)
                    .frame(width: 288)
                    .background(.background)
            }
        }
        .navigationTitle(bottle.name)
        .task(id: bottle.name) {
            await state.scanApps(for: bottle.name)
        }
    }
}

private struct DeckSpecChip: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.system(size: 9.5, weight: .bold, design: .monospaced))
            .padding(.horizontal, 6.5)
            .padding(.vertical, 2)
            .background(Color.primary.opacity(0.07), in: RoundedRectangle(cornerRadius: 5, style: .continuous))
            .foregroundStyle(.secondary)
    }
}

private struct ProgramIconTile: View {
    @EnvironmentObject private var state: OpenGameState
    let bottle: Bottle
    let app: InstalledApp
    @State private var isHovered: Bool = false

    private var storeBrandOverride: NSImage? {
        guard app.kind == "store" else { return nil }
        if let sid = PlatformArtwork.storeID(forBottleName: app.name) ?? PlatformArtwork.storeID(forBottleName: bottle.name) {
            return PlatformArtwork.image(for: sid)
        }
        return nil
    }

    var body: some View {
        VStack(spacing: 9) {
            ZStack(alignment: .bottomTrailing) {
                Group {
                    if let brandImg = storeBrandOverride {
                        Image(nsImage: brandImg)
                            .resizable()
                            .interpolation(.high)
                            .aspectRatio(contentMode: .fit)
                    } else if let pngPath = app.icon_png, let nsImg = NSImage(contentsOfFile: pngPath) {
                        Image(nsImage: nsImg)
                            .resizable()
                            .interpolation(.high)
                            .aspectRatio(contentMode: .fit)
                            .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                    } else {
                        ZStack {
                            RoundedRectangle(cornerRadius: 14, style: .continuous)
                                .fill(.quaternary)
                            Image(systemName: "gamecontroller.fill")
                                .font(.system(size: 26))
                                .foregroundStyle(.orange)
                        }
                    }
                }
                .frame(width: 58, height: 58)
                .shadow(color: .black.opacity(0.24), radius: 5, y: 2)

                if isHovered {
                    Image(systemName: "play.circle.fill")
                        .font(.system(size: 20))
                        .foregroundStyle(.white, Color.orange)
                        .shadow(radius: 3)
                        .offset(x: 5, y: 5)
                }
            }

            Text(app.name)
                .font(.caption.weight(.semibold))
                .multilineTextAlignment(.center)
                .lineLimit(2)
                .frame(height: 28, alignment: .top)

            if !app.profile_badge.isEmpty {
                Text(app.profile_badge.uppercased())
                    .font(.system(size: 9, weight: .bold, design: .monospaced))
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(
                        app.profile_badge.contains("Custom")
                            ? Color.orange.opacity(0.18)
                            : Color.primary.opacity(0.08),
                        in: Capsule()
                    )
                    .foregroundStyle(app.profile_badge.contains("Custom") ? Color.orange : Color.secondary)
            } else if app.kind == "store" {
                Text("LAUNCHER")
                    .font(.system(size: 9, weight: .bold, design: .monospaced))
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(Color.primary.opacity(0.06), in: Capsule())
                    .foregroundStyle(.tertiary)
            }

            if app.anticheat_status == "blocked" || app.anticheat_status == "warning" {
                let isBlocked = app.anticheat_status == "blocked"
                Text(app.anticheat_badge.isEmpty ? (isBlocked ? "AC BLOCKED" : "AC WARNING") : app.anticheat_badge)
                    .font(.system(size: 8.5, weight: .black, design: .monospaced))
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background((isBlocked ? Color.red : Color.orange).opacity(0.16), in: Capsule())
                    .foregroundStyle(isBlocked ? Color.red : Color.orange)
                    .help(app.anticheat_summary)
            }
        }
        .padding(.vertical, 12)
        .padding(.horizontal, 10)
        .frame(maxWidth: .infinity)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(.background.secondary)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(isHovered ? Color.orange.opacity(0.55) : Color.primary.opacity(0.08), lineWidth: 1)
        )
        .offset(y: isHovered ? -2 : 0)
        .animation(.easeOut(duration: 0.14), value: isHovered)
        .contentShape(Rectangle())
        .onHover { isHovered = $0 }
        .onTapGesture {
            Task { await state.runApp(bottle: bottle.name, app: app) }
        }
        .contextMenu {
            Button("Launch \(app.name)") {
                Task { await state.runApp(bottle: bottle.name, app: app) }
            }
            Button("Game Settings…") {
                state.openGameSettings(bottle: bottle.name, app: app)
            }
            Button("Run With Options…") {
                state.openRunCommand(bottle: bottle.name, target: app.exe_path)
            }
            Button("Create macOS .app Shortcut") {
                Task { await state.createWrapper(bottle: bottle.name, app: app) }
            }
            Divider()
            Button("Show Binary in Finder") {
                let url = URL(fileURLWithPath: app.exe_path)
                if FileManager.default.fileExists(atPath: url.path) {
                    NSWorkspace.shared.activateFileViewerSelecting([url])
                } else {
                    state.openCDrive(bottle)
                }
            }
        }
    }
}

private struct ControlPanelTool: Identifiable {
    var id: String { command }
    let title: String
    let command: String
    let symbol: String
    let tint: Color

    static let allTools: [ControlPanelTool] = [
        ControlPanelTool(title: "Wine Configuration", command: "winecfg", symbol: "slider.horizontal.3", tint: .blue),
        ControlPanelTool(title: "Task Manager", command: "taskmgr", symbol: "cpu", tint: .green),
        ControlPanelTool(title: "Registry Editor", command: "regedit", symbol: "list.bullet.rectangle", tint: .orange),
        ControlPanelTool(title: "File Explorer", command: "explorer", symbol: "folder.fill", tint: .cyan),
        ControlPanelTool(title: "Command Prompt", command: "cmd", symbol: "terminal.fill", tint: .gray),
        ControlPanelTool(title: "DirectX Diagnostics", command: "dxdiag", symbol: "sparkles.tv", tint: .purple),
        ControlPanelTool(title: "Add/Remove Programs", command: "uninstaller", symbol: "trash.square", tint: .red),
    ]
}

private struct ControlPanelTile: View {
    let tool: ControlPanelTool
    let action: () -> Void
    @State private var isHovered: Bool = false

    var body: some View {
        HStack(spacing: 9) {
            ZStack {
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .fill(tool.tint.opacity(0.16))
                    .frame(width: 28, height: 28)
                Image(systemName: tool.symbol)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(tool.tint)
            }
            Text(tool.title)
                .font(.caption.weight(.medium))
                .lineLimit(1)
            Spacer(minLength: 2)
        }
        .padding(.horizontal, 9)
        .padding(.vertical, 7)
        .background(
            RoundedRectangle(cornerRadius: 9, style: .continuous)
                .fill(isHovered ? Color.primary.opacity(0.08) : Color.primary.opacity(0.035))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 9, style: .continuous)
                .stroke(Color.primary.opacity(isHovered ? 0.16 : 0.06), lineWidth: 1)
        )
        .contentShape(Rectangle())
        .onHover { isHovered = $0 }
        .onTapGesture(perform: action)
    }
}

// Right-Side Bottle Inspector
private struct BottleInspectorSidebar: View {
    @EnvironmentObject private var state: OpenGameState
    let bottle: Bottle

    @State private var winver: String = "win10"
    @State private var backend: String = "auto"
    @State private var syncMode: String = "msync"
    @State private var runtimeName: String = ""
    @State private var retinaMode: Bool = false
    @State private var enableDLSS: Bool = false
    @State private var advertiseAVX: Bool = true
    @State private var metalHUD: Bool = false
    @State private var debugLogging: Bool = false
    @State private var virtualDesktop: Bool = false
    @State private var preventAppNap: Bool = true
    @State private var psControllerFix: Bool = false
    @State private var descriptionText: String = ""
    @State private var isSyncingFromBottle: Bool = true

    private func loadFromBottle() {
        isSyncingFromBottle = true
        winver = bottle.windows_version
        backend = bottle.graphics_backend
        syncMode = bottle.sync_mode
        runtimeName = bottle.runtime_name ?? ""
        retinaMode = bottle.retina_mode
        enableDLSS = bottle.enable_dlss
        advertiseAVX = bottle.advertise_avx
        metalHUD = bottle.metal_hud
        debugLogging = bottle.debug_logging
        virtualDesktop = bottle.virtual_desktop
        preventAppNap = bottle.prevent_app_nap
        psControllerFix = bottle.playstation_controller_fix
        descriptionText = bottle.description
        DispatchQueue.main.async {
            isSyncingFromBottle = false
        }
    }

    private func pushUpdate() {
        guard !isSyncingFromBottle else { return }
        let expectedRT = bottle.runtime_name ?? ""
        if winver == bottle.windows_version,
           backend == bottle.graphics_backend,
           syncMode == bottle.sync_mode,
           runtimeName == expectedRT,
           retinaMode == bottle.retina_mode,
           enableDLSS == bottle.enable_dlss,
           advertiseAVX == bottle.advertise_avx,
           metalHUD == bottle.metal_hud,
           debugLogging == bottle.debug_logging,
           virtualDesktop == bottle.virtual_desktop,
           preventAppNap == bottle.prevent_app_nap,
           psControllerFix == bottle.playstation_controller_fix,
           descriptionText == bottle.description
        {
            return
        }
        let curBackend = backend
        let curSync = syncMode
        let curWin = winver
        let curRT: String? = (runtimeName != expectedRT) ? runtimeName : nil
        let curRetina = retinaMode
        let curDLSS = enableDLSS
        let curAVX = advertiseAVX
        let curHUD = metalHUD
        let curDebug = debugLogging
        let curVirtualDesktop = virtualDesktop
        let curAppNap = preventAppNap
        let curPSFix = psControllerFix
        let curDesc = descriptionText
        Task {
            await state.updateBottle(
                name: bottle.name,
                backend: curBackend,
                sync: curSync,
                winver: curWin,
                runtimeName: curRT,
                metalHud: curHUD,
                retina: curRetina,
                avx: curAVX,
                dlss: curDLSS,
                debugLog: curDebug,
                virtualDesktop: curVirtualDesktop,
                preventAppNap: curAppNap,
                psControllerFix: curPSFix,
                description: curDesc
            )
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                // BOTTLE DETAILS
                VStack(alignment: .leading, spacing: 10) {
                    Text("BOTTLE DETAILS")
                        .font(.caption.weight(.bold))
                        .foregroundStyle(.secondary)

                    HStack {
                        Text("Bottle Type:")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        Spacer()
                        Picker("", selection: $winver) {
                            Text("Windows 10 (64-bit)").tag("win10")
                            Text("Windows 11 (64-bit)").tag("win11")
                            Text("Windows 7 (64-bit)").tag("win7")
                        }
                        .labelsHidden()
                        .controlSize(.small)
                        .onChange(of: winver) { _, _ in pushUpdate() }
                    }

                    if !state.runtimes.isEmpty {
                        HStack {
                            Text("Engine:")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            Spacer()
                            Picker("", selection: $runtimeName) {
                                Text("Auto (\(state.runtimes.first?.name.replacingOccurrences(of: "opengame-", with: "") ?? "Default"))")
                                    .tag("")
                                ForEach(state.runtimes) { rt in
                                    Text(rt.name.replacingOccurrences(of: "opengame-", with: "")).tag(rt.name)
                                }
                            }
                            .labelsHidden()
                            .controlSize(.small)
                            .onChange(of: runtimeName) { _, _ in pushUpdate() }
                        }
                    }

                    HStack {
                        Text("Status:")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        Spacer()
                        HStack(spacing: 4) {
                            Circle()
                                .fill(bottle.running ? Color.green : Color.secondary.opacity(0.5))
                                .frame(width: 6, height: 6)
                            Text(bottle.running ? "Running" : "Idle")
                                .font(.caption.weight(.medium))
                        }
                    }

                    VStack(alignment: .leading, spacing: 4) {
                        Text("Description")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        TextField("Enter a description for this bottle", text: $descriptionText)
                            .textFieldStyle(.roundedBorder)
                            .controlSize(.small)
                            .onSubmit { pushUpdate() }
                    }
                }

                Divider()

                // ADVANCED SETTINGS
                VStack(alignment: .leading, spacing: 11) {
                    Text("ADVANCED SETTINGS")
                        .font(.caption.weight(.bold))
                        .foregroundStyle(.secondary)

                    HStack {
                        Text("Graphics")
                            .font(.subheadline)
                        Spacer()
                        Picker("", selection: $backend) {
                            Text("Auto").tag("auto")
                            Text("D3DMetal").tag("d3dmetal")
                            Text("DXMT").tag("dxmt")
                            Text("DXVK").tag("dxvk")
                            Text("Wine").tag("wined3d")
                        }
                        .labelsHidden()
                        .frame(width: 120)
                        .onChange(of: backend) { _, _ in pushUpdate() }
                    }

                    HStack {
                        Text("Sync")
                            .font(.subheadline)
                        Spacer()
                        Picker("", selection: $syncMode) {
                            Text("MSync").tag("msync")
                            Text("ESync").tag("esync")
                            Text("Default").tag("none")
                        }
                        .labelsHidden()
                        .frame(width: 120)
                        .onChange(of: syncMode) { _, _ in pushUpdate() }
                    }

                    Toggle("High Resolution Mode", isOn: $retinaMode)
                        .onChange(of: retinaMode) { _, _ in pushUpdate() }
                    Toggle("DLSS / MetalFX", isOn: $enableDLSS)
                        .onChange(of: enableDLSS) { _, _ in pushUpdate() }
                    Toggle("Advertise AVX", isOn: $advertiseAVX)
                        .onChange(of: advertiseAVX) { _, _ in pushUpdate() }
                    Toggle("Metal Performance HUD", isOn: $metalHUD)
                        .onChange(of: metalHUD) { _, _ in pushUpdate() }
                    Toggle("Prevent App Nap", isOn: $preventAppNap)
                        .onChange(of: preventAppNap) { _, _ in pushUpdate() }
                        .help("Keep macOS from throttling long Wine game sessions into App Nap")
                    Toggle("PlayStation XInput Fix", isOn: $psControllerFix)
                        .onChange(of: psControllerFix) { _, _ in pushUpdate() }
                        .help("Route DualShock 4 / DualSense through SDL to XInput (DisableHidraw)")
                    Toggle("Wine Debug Logging", isOn: $debugLogging)
                        .onChange(of: debugLogging) { _, _ in pushUpdate() }
                    Toggle("Virtual Desktop", isOn: $virtualDesktop)
                        .onChange(of: virtualDesktop) { _, _ in pushUpdate() }
                }

                Divider()

                // BOTTLE ACTIONS
                VStack(alignment: .leading, spacing: 6) {
                    Text("BOTTLE ACTIONS")
                        .font(.caption.weight(.bold))
                        .foregroundStyle(.secondary)
                        .padding(.bottom, 2)

                    InspectorActionButton(title: "Bring App Window to Front", icon: "macwindow.on.rectangle") {
                        if !state.focusRunningWineWindow() {
                            state.statusText = "No active Windows app window found"
                        }
                    }
                    InspectorActionButton(title: "Install Application into Bottle", icon: "square.and.arrow.down") {
                        state.openUnlistedInstaller(bottle: bottle.name)
                    }
                    InspectorActionButton(title: "Run Command…", icon: "terminal") {
                        state.openRunCommand(bottle: bottle.name)
                    }
                    InspectorActionButton(title: "Open C: Drive", icon: "folder") {
                        state.openCDrive(bottle)
                    }
                    InspectorActionButton(title: "Open Shell", icon: "applescript") {
                        Task { await state.openBottleShell(bottle.name) }
                    }
                    InspectorActionButton(title: "Dependencies & Redistributables…", icon: "wrench.and.screwdriver") {
                        state.redistSheetBottle = bottle.name
                    }
                    InspectorActionButton(title: "Repair & Clear Web Caches", icon: "bandage") {
                        Task { await state.repairBottle(bottle.name) }
                    }
                    InspectorActionButton(title: "Clear D3DMetal Shader Cache", icon: "flame") {
                        Task { await state.clearShaderCache() }
                    }
                    InspectorActionButton(title: "Simulate Reboot", icon: "arrow.triangle.2.circlepath") {
                        Task { await state.rebootBottle(bottle.name) }
                    }
                    InspectorActionButton(title: "Export Bottle to Archive…", icon: "archivebox") {
                        Task { await state.exportBottleArchive(bottle.name) }
                    }
                    InspectorActionButton(title: "Quit All Applications", icon: "xmark.circle") {
                        Task { await state.killBottle(bottle.name) }
                    }
                    InspectorActionButton(title: "Delete Bottle", icon: "trash", role: .destructive) {
                        Task { await state.deleteBottle(bottle.name) }
                    }
                }
            }
            .padding(16)
        }
        .onAppear { loadFromBottle() }
        .onChange(of: bottle) { _, _ in loadFromBottle() }
    }
}

private struct InspectorActionButton: View {
    let title: String
    let icon: String
    var role: ButtonRole? = nil
    let action: () -> Void

    var body: some View {
        Button(role: role, action: action) {
            HStack(spacing: 8) {
                Image(systemName: icon)
                    .frame(width: 16)
                Text(title)
                    .font(.subheadline)
                Spacer()
            }
            .padding(.vertical, 5)
            .padding(.horizontal, 8)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .foregroundStyle(role == .destructive ? .red : .primary)
        .background(.quaternary.opacity(0.28), in: RoundedRectangle(cornerRadius: 7))
    }
}
