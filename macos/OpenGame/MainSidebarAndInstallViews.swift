import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct OpenGameSidebarView: View {
    @EnvironmentObject private var state: OpenGameState

    var body: some View {
        VStack(spacing: 0) {
            // Tactile Hardware Deck Header
            HStack(spacing: 9) {
                Image(nsImage: NSApp.applicationIconImage)
                    .resizable()
                    .interpolation(.high)
                    .aspectRatio(contentMode: .fit)
                    .frame(width: 30, height: 30)
                VStack(alignment: .leading, spacing: 0) {
                    Text("OPENGAME")
                        .font(.system(size: 12, weight: .black, design: .rounded))
                        .tracking(1.1)
                    Text("APPLE SILICON DECK")
                        .font(.system(size: 8.5, weight: .bold, design: .monospaced))
                        .foregroundStyle(.secondary)
                }
                Spacer()
            }
            .padding(.horizontal, 14)
            .padding(.top, 10)
            .padding(.bottom, 6)

            List(selection: $state.selection) {
                Section("ARCADE") {
                    HStack(spacing: 9) {
                        ZStack {
                            RoundedRectangle(cornerRadius: 6, style: .continuous)
                                .fill(Color.orange.opacity(0.18))
                                .frame(width: 24, height: 24)
                            Image(systemName: "square.stack.3d.up.fill")
                                .font(.system(size: 12, weight: .semibold))
                                .foregroundStyle(.orange)
                        }
                        Text("Launcher Shelf")
                            .fontWeight(.medium)
                    }
                    .padding(.vertical, 2)
                    .tag(SidebarSelection.install)

                    HStack(spacing: 9) {
                        ZStack {
                            RoundedRectangle(cornerRadius: 6, style: .continuous)
                                .fill(Color.blue.opacity(0.18))
                                .frame(width: 24, height: 24)
                            Image(systemName: "gamecontroller.fill")
                                .font(.system(size: 12, weight: .semibold))
                                .foregroundStyle(.blue)
                        }
                        Text("All Games")
                            .fontWeight(.medium)
                        Spacer()
                        if !state.allGames.isEmpty {
                            Text("\(state.allGames.count)")
                                .font(.system(size: 10, weight: .bold, design: .monospaced))
                                .padding(.horizontal, 6)
                                .padding(.vertical, 1.5)
                                .background(Color.primary.opacity(0.08), in: Capsule())
                                .foregroundStyle(.secondary)
                        }
                    }
                    .padding(.vertical, 2)
                    .tag(SidebarSelection.games)
                }

                Section("BOTTLES") {
                    if state.bottles.isEmpty {
                        Text("No bottles racked yet")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(state.bottles) { bottle in
                            BottleSidebarRow(bottle: bottle)
                                .tag(SidebarSelection.bottle(bottle.name))
                                .contextMenu {
                                    Button("Open C: Drive") {
                                        state.openCDrive(bottle)
                                    }
                                    Button("Run Command…") {
                                        state.openRunCommand(bottle: bottle.name)
                                    }
                                    Button("Install .EXE / .MSI into Bottle…") {
                                        state.openUnlistedInstaller(bottle: bottle.name)
                                    }
                                    Button("Open Bottle Terminal") {
                                        Task { await state.openBottleShell(bottle.name) }
                                    }
                                    Divider()
                                    Button("Duplicate Bottle…") {
                                        state.cloneTargetBottle = bottle.name
                                    }
                                    Button("Rename Bottle…") {
                                        state.renameTargetBottle = bottle.name
                                    }
                                    Button("Export Bottle Archive…") {
                                        Task { await state.exportBottleArchive(bottle.name) }
                                    }
                                    Divider()
                                    Button("Quit Running Apps") {
                                        Task { await state.killBottle(bottle.name) }
                                    }
                                    Button("Delete Bottle…", role: .destructive) {
                                        Task { await state.deleteBottle(bottle.name) }
                                    }
                                }
                        }
                    }
                }
            }
            .listStyle(.sidebar)

            Divider()

            // Hardware Engine Status Module
            HStack(spacing: 8) {
                Button {
                    state.showingNewBottleSheet = true
                } label: {
                    HStack(spacing: 4) {
                        Image(systemName: "plus")
                            .font(.system(size: 10, weight: .bold))
                        Text("Bottle")
                            .font(.system(size: 11, weight: .semibold))
                    }
                    .padding(.horizontal, 8)
                    .padding(.vertical, 4)
                    .background(.quaternary.opacity(0.6), in: Capsule())
                }
                .buttonStyle(.plain)
                .help("Create a New Bottle or Restore Archive")

                Spacer()

                Button {
                    state.showingEngineSheet = true
                } label: {
                    HStack(spacing: 5) {
                        Circle()
                            .fill(state.runtimes.isEmpty ? Color.orange : Color.green)
                            .shadow(color: (state.runtimes.isEmpty ? Color.orange : Color.green).opacity(0.7), radius: 3)
                            .frame(width: 6.5, height: 6.5)
                        Text(
                            (state.runtimes.first?.name.replacingOccurrences(of: "opengame-", with: "") ?? "NO ENGINE")
                                .uppercased()
                        )
                        .font(.system(size: 10, weight: .bold, design: .monospaced))
                        .foregroundStyle(.secondary)
                    }
                }
                .buttonStyle(.plain)
                .help("Inspect Wine / DXMT / D3DMetal Runtime")
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 9)
        }
    }
}

struct BottleEmblemView: View {
    let bottleName: String
    var size: CGFloat = 26

    var body: some View {
        if let storeID = PlatformArtwork.storeID(forBottleName: bottleName),
           let img = PlatformArtwork.image(for: storeID) {
            Image(nsImage: img)
                .resizable()
                .interpolation(.high)
                .aspectRatio(contentMode: .fit)
                .frame(width: size, height: size)
        } else {
            ZStack {
                RoundedRectangle(cornerRadius: size * 0.24, style: .continuous)
                    .fill(
                        LinearGradient(
                            colors: [
                                Color(red: 0.98, green: 0.62, blue: 0.16).opacity(0.24),
                                Color(red: 0.85, green: 0.34, blue: 0.12).opacity(0.18),
                            ],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: size * 0.24, style: .continuous)
                            .stroke(Color.orange.opacity(0.35), lineWidth: 1)
                    )
                    .frame(width: size, height: size)
                Image(systemName: "waterbottle.fill")
                    .font(.system(size: size * 0.48, weight: .semibold))
                    .foregroundStyle(Color.orange)
            }
        }
    }
}

private struct BottleSidebarRow: View {
    let bottle: Bottle

    var body: some View {
        HStack(spacing: 9) {
            BottleEmblemView(bottleName: bottle.name, size: 26)

            VStack(alignment: .leading, spacing: 1.5) {
                HStack(spacing: 5) {
                    Text(bottle.name)
                        .font(.subheadline.weight(.medium))
                        .lineLimit(1)
                    if bottle.running {
                        Circle()
                            .fill(Color.green)
                            .shadow(color: .green.opacity(0.8), radius: 3)
                            .frame(width: 6, height: 6)
                    }
                }
                Text("\(winLabel(bottle.windows_version)) · \(bottle.graphics_backend.uppercased())")
                    .font(.system(size: 9.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
        }
        .padding(.vertical, 2)
    }

    private func winLabel(_ v: String) -> String {
        switch v {
        case "win11": return "WIN11"
        case "win10": return "WIN10"
        case "win7": return "WIN7"
        default: return v.uppercased()
        }
    }
}

struct InstallPackageView: View {
    @EnvironmentObject private var state: OpenGameState
    @State private var searchText: String = ""
    @State private var selectedStore: StoreItem? = nil
    @State private var isDropTargeted: Bool = false

    private var launcherStores: [StoreItem] {
        filteredStores.filter { $0.category != "Dependency" }
    }

    private var dependencyStores: [StoreItem] {
        filteredStores.filter { $0.category == "Dependency" }
    }

    private var filteredStores: [StoreItem] {
        let q = searchText.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if q.isEmpty { return state.stores }
        return state.stores.filter {
            $0.name.lowercased().contains(q)
                || $0.subtitle.lowercased().contains(q)
                || $0.description.lowercased().contains(q)
                || $0.category.lowercased().contains(q)
        }
    }

    var body: some View {
        if let store = selectedStore {
            PackageDetailView(store: store) {
                selectedStore = nil
            }
        } else {
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    // Interactive Cartridge / Setup Drop Bay
                    HStack(spacing: 18) {
                        ZStack {
                            RoundedRectangle(cornerRadius: 14, style: .continuous)
                                .fill(isDropTargeted ? Color.orange.opacity(0.24) : Color.primary.opacity(0.06))
                                .frame(width: 54, height: 54)
                            Image(systemName: isDropTargeted ? "arrow.down.doc.fill" : "opticaldisc.fill")
                                .font(.system(size: 25, weight: .semibold))
                                .foregroundStyle(
                                    LinearGradient(
                                        colors: [.orange, .pink],
                                        startPoint: .topLeading,
                                        endPoint: .bottomTrailing
                                    )
                                )
                        }

                        VStack(alignment: .leading, spacing: 4) {
                            HStack(spacing: 8) {
                                Text("DROP ANY WINDOWS .EXE OR .MSI")
                                    .font(.system(size: 11, weight: .black, design: .monospaced))
                                    .foregroundStyle(.orange)
                                    .tracking(0.8)
                                Text("SMART AUTO-BACKEND")
                                    .font(.system(size: 9.5, weight: .bold, design: .monospaced))
                                    .padding(.horizontal, 6)
                                    .padding(.vertical, 2)
                                    .background(Color.primary.opacity(0.08), in: Capsule())
                                    .foregroundStyle(.secondary)
                            }
                            Text("Drag a standalone game installer, repack, or mod setup straight onto this bay — or rack an official PC storefront below.")
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                        }

                        Spacer(minLength: 12)

                        Button {
                            state.openUnlistedInstaller(bottle: nil)
                        } label: {
                            HStack(spacing: 6) {
                                Image(systemName: "folder.badge.plus")
                                Text("Pick .EXE / .MSI")
                                    .fontWeight(.semibold)
                            }
                            .padding(.horizontal, 14)
                            .padding(.vertical, 9)
                            .background(
                                LinearGradient(
                                    colors: [
                                        Color(red: 1.0, green: 0.48, blue: 0.12),
                                        Color(red: 0.90, green: 0.25, blue: 0.32),
                                    ],
                                    startPoint: .topLeading,
                                    endPoint: .bottomTrailing
                                ),
                                in: RoundedRectangle(cornerRadius: 10, style: .continuous)
                            )
                            .foregroundStyle(.white)
                        }
                        .buttonStyle(.plain)
                        .disabled(state.isBusy)
                    }
                    .padding(18)
                    .background(
                        ZStack {
                            RoundedRectangle(cornerRadius: 16, style: .continuous)
                                .fill(.background.secondary)
                            RoundedRectangle(cornerRadius: 16, style: .continuous)
                                .strokeBorder(
                                    isDropTargeted ? Color.orange : Color.primary.opacity(0.14),
                                    style: StrokeStyle(lineWidth: isDropTargeted ? 2 : 1.2, dash: [7, 5])
                                )
                        }
                    )
                    .onDrop(of: [.fileURL], isTargeted: $isDropTargeted) { providers in
                        handleDroppedInstaller(providers)
                    }

                    if state.needsRosetta {
                        HStack(spacing: 12) {
                            Image(systemName: "arrow.triangle.2.circlepath.circle.fill")
                                .font(.title2)
                                .foregroundStyle(.orange)
                            VStack(alignment: .leading, spacing: 2) {
                                Text("One-Time Apple Rosetta 2 Setup")
                                    .font(.headline)
                                Text("Required on Apple Silicon to run Windows PC games. Install once with one click — no Terminal needed.")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Spacer()
                            Button("Install Rosetta 2") {
                                Task { await state.installRosetta() }
                            }
                            .buttonStyle(.borderedProminent)
                            .tint(.orange)
                            .disabled(state.isBusy)
                        }
                        .padding(14)
                        .background(Color.orange.opacity(0.12), in: RoundedRectangle(cornerRadius: 12))
                    }

                    if state.runtimes.isEmpty {
                        HStack(spacing: 12) {
                            Image(systemName: "sparkles")
                                .font(.title2)
                                .foregroundStyle(.orange)
                            VStack(alignment: .leading, spacing: 2) {
                                Text("Zero-Config Gaming Engine")
                                    .font(.headline)
                                Text("No manual Wine setup needed — click Install on Steam or Epic Games and OpenGame will download & configure everything automatically.")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Spacer()
                            Button("Pre-Install Engine") {
                                Task { await state.installRuntime() }
                            }
                            .buttonStyle(.borderedProminent)
                            .tint(.orange)
                            .disabled(state.isBusy)
                        }
                        .padding(14)
                        .background(Color.orange.opacity(0.12), in: RoundedRectangle(cornerRadius: 12))
                    }

                    // Section Bar + Instant Filter
                    HStack(spacing: 12) {
                        HStack(spacing: 7) {
                            Text("PC STOREFRONTS")
                                .font(.system(size: 12, weight: .black, design: .monospaced))
                                .tracking(1.0)
                            Text("\(launcherStores.count)")
                                .font(.system(size: 10, weight: .bold, design: .monospaced))
                                .padding(.horizontal, 6)
                                .padding(.vertical, 2)
                                .background(Color.primary.opacity(0.08), in: Capsule())
                                .foregroundStyle(.secondary)
                        }

                        Spacer()

                        HStack(spacing: 7) {
                            Image(systemName: "magnifyingglass")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            TextField("Filter launchers or runtimes…", text: $searchText)
                                .textFieldStyle(.plain)
                                .font(.subheadline)
                                .frame(width: 210)
                            if !searchText.isEmpty {
                                Button {
                                    searchText = ""
                                } label: {
                                    Image(systemName: "xmark.circle.fill")
                                        .foregroundStyle(.secondary)
                                }
                                .buttonStyle(.plain)
                            }
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(Color.primary.opacity(0.06), in: Capsule())
                    }

                    if filteredStores.isEmpty {
                        VStack(spacing: 12) {
                            Text("Nothing matched \"\(searchText)\"")
                                .font(.headline)
                                .foregroundStyle(.secondary)
                            Button("Install a custom .exe / .msi instead") {
                                state.openUnlistedInstaller(bottle: nil)
                            }
                            .buttonStyle(.bordered)
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 36)
                    } else {
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 290), spacing: 14)], spacing: 14) {
                            ForEach(launcherStores) { store in
                                PlatformLauncherCard(
                                    store: store,
                                    installedApp: state.isStoreInstalled(store),
                                    onInspect: { selectedStore = store },
                                    onQuickAction: { Task { await state.installOrLaunchStore(store) } }
                                )
                            }
                        }

                        if !dependencyStores.isEmpty {
                            VStack(alignment: .leading, spacing: 10) {
                                Text("CORE RUNTIMES")
                                    .font(.system(size: 11, weight: .black, design: .monospaced))
                                    .foregroundStyle(.secondary)
                                    .tracking(1.0)
                                    .padding(.top, 4)

                                ForEach(dependencyStores) { dep in
                                    RuntimeStripRow(
                                        store: dep,
                                        onInspect: { selectedStore = dep },
                                        onInstall: { selectedStore = dep }
                                    )
                                }
                            }
                        }
                    }
                }
                .padding(24)
            }
            .navigationTitle("Launcher Shelf")
        }
    }

    private func handleDroppedInstaller(_ providers: [NSItemProvider]) -> Bool {
        guard let provider = providers.first(where: { $0.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) }) else {
            return false
        }
        provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { item, _ in
            guard let data = item as? Data,
                  let url = URL(dataRepresentation: data, relativeTo: nil) else { return }
            let ext = url.pathExtension.lowercased()
            guard ext == "exe" || ext == "msi" else { return }
            Task { @MainActor in
                state.openUnlistedInstaller(bottle: nil, installerPath: url.path)
            }
        }
        return true
    }
}

private struct PlatformLauncherCard: View {
    let store: StoreItem
    let installedApp: InstalledApp?
    let onInspect: () -> Void
    let onQuickAction: () -> Void

    @State private var isHovered: Bool = false

    private var accent: Color {
        PlatformArtwork.accentColor(for: store.id)
    }

    private var isInstalled: Bool {
        installedApp != nil
    }

    private var isBeta: Bool {
        store.rating.lowercased().contains("beta")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 13) {
            HStack(alignment: .top, spacing: 13) {
                StoreIconBadge(storeID: store.id, size: 52)
                    .shadow(color: accent.opacity(isHovered ? 0.35 : 0.14), radius: isHovered ? 10 : 4, y: 3)

                VStack(alignment: .leading, spacing: 3) {
                    HStack(spacing: 6) {
                        Text(store.name)
                            .font(.system(size: 15.5, weight: .bold))
                            .lineLimit(1)
                        if isBeta {
                            Text("BETA")
                                .font(.system(size: 8.5, weight: .black, design: .monospaced))
                                .foregroundStyle(.orange)
                                .padding(.horizontal, 5.5)
                                .padding(.vertical, 2)
                                .background(Color.orange.opacity(0.14), in: Capsule())
                                .overlay(Capsule().stroke(Color.orange.opacity(0.42), lineWidth: 0.8))
                                .help("In Development — experimental support")
                        }
                        if isInstalled {
                            Circle()
                                .fill(Color.green)
                                .shadow(color: .green.opacity(0.8), radius: 3)
                                .frame(width: 6.5, height: 6.5)
                                .help("Installed & Ready")
                        }
                    }
                    Text(store.subtitle)
                        .font(.system(size: 11.5, weight: .medium))
                        .foregroundStyle(.secondary)
                        .lineLimit(1)

                    HStack(spacing: 5) {
                        Text(store.graphics_backend.uppercased())
                        Text("·")
                        Text(store.sync_mode.uppercased())
                    }
                    .font(.system(size: 9.5, weight: .bold, design: .monospaced))
                    .foregroundStyle(accent.opacity(0.95))
                    .padding(.top, 1)
                }

                Spacer(minLength: 4)

                Button {
                    onInspect()
                } label: {
                    Image(systemName: "slider.horizontal.3")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(.secondary)
                        .padding(6)
                        .background(Color.primary.opacity(0.06), in: Circle())
                }
                .buttonStyle(.plain)
                .help("Configure bottle & install options")
            }

            HStack {
                if isInstalled {
                    Text(isBeta ? "IN DEVELOPMENT · \(store.default_bottle.uppercased())" : "BOTTLE: \(store.default_bottle.uppercased())")
                        .font(.system(size: 9.5, weight: .bold, design: .monospaced))
                        .foregroundStyle(isBeta ? AnyShapeStyle(Color.orange.opacity(0.9)) : AnyShapeStyle(.secondary))
                } else if isBeta {
                    Text("IN DEVELOPMENT · EXPERIMENTAL")
                        .font(.system(size: 9.5, weight: .bold, design: .monospaced))
                        .foregroundStyle(Color.orange.opacity(0.88))
                } else {
                    Text("VERIFIED · AUTO-SETUP")
                        .font(.system(size: 9.5, weight: .semibold, design: .monospaced))
                        .foregroundStyle(.green.opacity(0.9))
                }

                Spacer()

                if isInstalled {
                    Button(action: onQuickAction) {
                        HStack(spacing: 5) {
                            Image(systemName: "play.fill")
                                .font(.system(size: 9.5, weight: .bold))
                            Text("Launch")
                                .font(.system(size: 12, weight: .bold))
                        }
                        .padding(.horizontal, 13)
                        .padding(.vertical, 5.5)
                        .background(accent.opacity(0.20), in: Capsule())
                        .overlay(Capsule().stroke(accent.opacity(0.55), lineWidth: 1))
                        .foregroundStyle(.primary)
                    }
                    .buttonStyle(.plain)
                } else {
                    Button(action: onQuickAction) {
                        HStack(spacing: 5) {
                            Image(systemName: "arrow.down")
                                .font(.system(size: 10, weight: .bold))
                            Text("Install")
                                .font(.system(size: 12, weight: .semibold))
                        }
                        .padding(.horizontal, 13)
                        .padding(.vertical, 5.5)
                        .background(Color.primary.opacity(isHovered ? 0.14 : 0.08), in: Capsule())
                        .overlay(Capsule().stroke(Color.primary.opacity(0.16), lineWidth: 1))
                    }
                    .buttonStyle(.plain)
                }
            }
        }
        .padding(15)
        .background(
            ZStack(alignment: .topLeading) {
                RoundedRectangle(cornerRadius: 15, style: .continuous)
                    .fill(.background.secondary)

                // Subtle authentic brand corner aura
                RadialGradient(
                    colors: [accent.opacity(isHovered ? 0.16 : 0.08), .clear],
                    center: .topLeading,
                    startRadius: 4,
                    endRadius: 170
                )
                .clipShape(RoundedRectangle(cornerRadius: 15, style: .continuous))
            }
        )
        .overlay(
            RoundedRectangle(cornerRadius: 15, style: .continuous)
                .stroke(isHovered ? accent.opacity(0.48) : Color.primary.opacity(0.09), lineWidth: 1)
        )
        .offset(y: isHovered ? -1.5 : 0)
        .animation(.easeOut(duration: 0.15), value: isHovered)
        .contentShape(Rectangle())
        .onHover { isHovered = $0 }
        .onTapGesture(perform: onInspect)
    }
}

private struct RuntimeStripRow: View {
    let store: StoreItem
    let onInspect: () -> Void
    let onInstall: () -> Void

    var body: some View {
        HStack(spacing: 14) {
            StoreIconBadge(storeID: store.id, size: 40)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 8) {
                    Text(store.name)
                        .font(.subheadline.weight(.bold))
                    Text("x64 + x86")
                        .font(.system(size: 9.5, weight: .bold, design: .monospaced))
                        .padding(.horizontal, 6)
                        .padding(.vertical, 1.5)
                        .background(Color.purple.opacity(0.16), in: Capsule())
                        .foregroundStyle(.purple)
                }
                Text(store.description)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            Spacer()
            Button("Install into Bottle…", action: onInstall)
                .buttonStyle(.bordered)
                .controlSize(.small)
        }
        .padding(12)
        .background(.background.secondary, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .stroke(Color.primary.opacity(0.08), lineWidth: 1)
        )
        .contentShape(Rectangle())
        .onTapGesture(perform: onInspect)
    }
}

private struct PackageDetailView: View {
    @EnvironmentObject private var state: OpenGameState
    let store: StoreItem
    let onBack: () -> Void

    @State private var selectedBottleChoice: String = "__default__"

    private var accent: Color {
        PlatformArtwork.accentColor(for: store.id)
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                Button(action: onBack) {
                    HStack(spacing: 5) {
                        Image(systemName: "chevron.left")
                        Text("Back to Launcher Shelf")
                    }
                    .font(.subheadline.weight(.medium))
                }
                .buttonStyle(.plain)
                .foregroundStyle(accent)

                HStack(alignment: .center, spacing: 18) {
                    StoreIconBadge(storeID: store.id, size: 72)
                        .shadow(color: accent.opacity(0.3), radius: 12, y: 4)

                    VStack(alignment: .leading, spacing: 5) {
                        HStack(spacing: 10) {
                            Text(store.name)
                                .font(.system(size: 26, weight: .bold))
                            Text("\(store.graphics_backend.uppercased()) · \(store.sync_mode.uppercased())")
                                .font(.system(size: 10.5, weight: .bold, design: .monospaced))
                                .padding(.horizontal, 8)
                                .padding(.vertical, 3)
                                .background(accent.opacity(0.16), in: Capsule())
                                .foregroundStyle(accent)
                        }
                        Text(store.subtitle)
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()

                    Button {
                        let target: String? = (selectedBottleChoice == "__default__") ? nil : selectedBottleChoice
                        Task { await state.installOrLaunchStore(store, intoBottle: target) }
                    } label: {
                        let canLaunchExisting =
                            store.category != "Dependency"
                            && state.isStoreInstalled(store) != nil
                            && selectedBottleChoice == "__default__"
                        Label(
                            canLaunchExisting
                                ? "Launch \(store.name)"
                                : "Install \(store.name)",
                            systemImage: canLaunchExisting
                                ? "play.fill"
                                : "arrow.down.circle.fill"
                        )
                        .frame(minWidth: 140)
                    }
                    .buttonStyle(.borderedProminent)
                    .controlSize(.large)
                    .disabled(state.isBusy)
                }
                .padding(20)
                .background(
                    ZStack(alignment: .topLeading) {
                        RoundedRectangle(cornerRadius: 16, style: .continuous)
                            .fill(.background.secondary)
                        RadialGradient(
                            colors: [accent.opacity(0.15), .clear],
                            center: .topLeading,
                            startRadius: 8,
                            endRadius: 260
                        )
                        .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                    }
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .stroke(accent.opacity(0.25), lineWidth: 1)
                )

                GroupBox("Bottle & Pipeline Configuration") {
                    VStack(alignment: .leading, spacing: 12) {
                        HStack {
                            Text("Installer Package:")
                                .frame(width: 140, alignment: .trailing)
                                .foregroundStyle(.secondary)
                            Text(store.installer_filename)
                                .font(.system(.body, design: .monospaced))
                            Spacer()
                        }
                        HStack {
                            Text("Target Bottle:")
                                .frame(width: 140, alignment: .trailing)
                                .foregroundStyle(.secondary)
                            Picker("", selection: $selectedBottleChoice) {
                                Text("Dedicated Bottle: \"\(store.default_bottle)\" (Win10 x64)")
                                    .tag("__default__")
                                if !state.bottles.isEmpty {
                                    Divider()
                                    ForEach(state.bottles) { b in
                                        Text("Existing Bottle: \(b.name)").tag(b.name)
                                    }
                                }
                            }
                            .labelsHidden()
                            .frame(maxWidth: 380)
                            Spacer()
                        }
                        HStack {
                            Text("Game Profiles:")
                                .frame(width: 140, alignment: .trailing)
                                .foregroundStyle(.secondary)
                            Text("Smart per-game D3DMetal / DXMT / DXVK auto-switching active")
                            Spacer()
                        }
                    }
                    .padding(8)
                }

                GroupBox("Overview") {
                    Text(store.description)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(8)
                }

                if !store.notes.isEmpty {
                    GroupBox("Compatibility Notes") {
                        Text(store.notes)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(8)
                    }
                }
            }
            .padding(24)
        }
        .navigationTitle(store.name)
    }
}

struct StoreIconBadge: View {
    let storeID: String
    var size: CGFloat = 48

    var body: some View {
        if let nsImg = PlatformArtwork.image(for: storeID) {
            Image(nsImage: nsImg)
                .resizable()
                .interpolation(.high)
                .aspectRatio(contentMode: .fit)
                .frame(width: size, height: size)
        } else {
            ZStack {
                RoundedRectangle(cornerRadius: size * 0.225, style: .continuous)
                    .fill(Color.secondary.opacity(0.2))
                    .frame(width: size, height: size)
                Image(systemName: "app.fill")
                    .font(.system(size: size * 0.44, weight: .semibold))
                    .foregroundStyle(.primary)
            }
        }
    }
}

struct AllGamesLibraryView: View {
    @EnvironmentObject private var state: OpenGameState
    @State private var searchText: String = ""
    @State private var sourceFilter: String = "all"

    private var filteredGames: [UnifiedGame] {
        let q = searchText.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return state.allGames.filter { game in
            let matchesSource = (sourceFilter == "all") || (game.source == sourceFilter)
            let matchesQuery = q.isEmpty
                || game.name.lowercased().contains(q)
                || game.bottle.lowercased().contains(q)
            return matchesSource && matchesQuery
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                HStack(spacing: 12) {
                    VStack(alignment: .leading, spacing: 3) {
                        Text("ALL INSTALLED GAMES")
                            .font(.system(size: 12, weight: .black, design: .monospaced))
                            .tracking(1.0)
                        Text("Launch, tune settings, verify Epic files, sync cloud saves, and inspect logs from one shelf.")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()

                    Picker("", selection: $sourceFilter) {
                        Text("All (\(state.allGames.count))").tag("all")
                        Text("Steam").tag("steam")
                        Text("Epic").tag("epic")
                        Text("Standalone").tag("bottle")
                    }
                    .pickerStyle(.segmented)
                    .frame(width: 280)

                    HStack(spacing: 6) {
                        Image(systemName: "magnifyingglass")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        TextField("Filter games…", text: $searchText)
                            .textFieldStyle(.plain)
                            .font(.subheadline)
                            .frame(width: 150)
                    }
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5)
                    .background(Color.primary.opacity(0.06), in: Capsule())
                }

                if filteredGames.isEmpty {
                    VStack(spacing: 12) {
                        Image(systemName: "gamecontroller")
                            .font(.system(size: 38))
                            .foregroundStyle(.secondary)
                        Text(state.allGames.isEmpty ? "No games installed yet" : "No games match your filter")
                            .font(.headline)
                            .foregroundStyle(.secondary)
                        Text("Install Steam or Epic Games from the Launcher Shelf, or drop a Windows .exe installer into any bottle.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        Button("Open Launcher Shelf") {
                            state.selection = .install
                        }
                        .buttonStyle(.borderedProminent)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 48)
                    .background(.background.secondary, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                } else {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 300), spacing: 14)], spacing: 14) {
                        ForEach(filteredGames) { game in
                            UnifiedGameCard(game: game)
                        }
                    }
                }
            }
            .padding(24)
        }
        .navigationTitle("All Games")
        .task {
            await state.refreshAllGames()
        }
    }
}

private struct UnifiedGameCard: View {
    @EnvironmentObject private var state: OpenGameState
    let game: UnifiedGame
    @State private var isHovered: Bool = false

    private var sourceLabel: String {
        switch game.source {
        case "steam": return "STEAM"
        case "epic": return "EPIC"
        default: return "STANDALONE"
        }
    }

    private var asInstalledApp: InstalledApp {
        InstalledApp(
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
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .top, spacing: 12) {
                Group {
                    if let pngPath = game.icon_png, let nsImg = NSImage(contentsOfFile: pngPath) {
                        Image(nsImage: nsImg)
                            .resizable()
                            .interpolation(.high)
                            .aspectRatio(contentMode: .fit)
                            .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                    } else {
                        ZStack {
                            RoundedRectangle(cornerRadius: 10, style: .continuous)
                                .fill(Color.primary.opacity(0.08))
                            Image(systemName: "gamecontroller.fill")
                                .font(.system(size: 22))
                                .foregroundStyle(.orange)
                        }
                    }
                }
                .frame(width: 48, height: 48)

                VStack(alignment: .leading, spacing: 3) {
                    Text(game.name)
                        .font(.subheadline.weight(.bold))
                        .lineLimit(1)
                    HStack(spacing: 5) {
                        Text(sourceLabel)
                            .font(.system(size: 9, weight: .black, design: .monospaced))
                            .padding(.horizontal, 5)
                            .padding(.vertical, 1.5)
                            .background(Color.blue.opacity(0.14), in: Capsule())
                            .foregroundStyle(.blue)
                        Text(game.bottle)
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                        if !game.profile_badge.isEmpty {
                            Text(game.profile_badge.uppercased())
                                .font(.system(size: 9, weight: .bold, design: .monospaced))
                                .padding(.horizontal, 5)
                                .padding(.vertical, 1.5)
                                .background(Color.primary.opacity(0.08), in: Capsule())
                                .foregroundStyle(.secondary)
                        }
                    }
                    if game.anticheat_status == "blocked" || game.anticheat_status == "warning" {
                        let isBlocked = game.anticheat_status == "blocked"
                        Text(game.anticheat_badge.isEmpty ? (isBlocked ? "AC BLOCKED" : "AC OFFLINE ONLY") : game.anticheat_badge)
                            .font(.system(size: 8.5, weight: .black, design: .monospaced))
                            .padding(.horizontal, 6)
                            .padding(.vertical, 1.5)
                            .background((isBlocked ? Color.red : Color.orange).opacity(0.15), in: Capsule())
                            .foregroundStyle(isBlocked ? Color.red : Color.orange)
                            .help(game.anticheat_summary)
                    }
                }
                Spacer(minLength: 4)
            }

            HStack(spacing: 8) {
                Button {
                    Task { await state.launchUnifiedGame(game) }
                } label: {
                    Label("Play", systemImage: "play.fill")
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.small)
                .disabled(state.isBusy)

                Button {
                    state.openGameSettings(bottle: game.bottle, app: asInstalledApp)
                } label: {
                    Label("Settings", systemImage: "slider.horizontal.3")
                }
                .buttonStyle(.bordered)
                .controlSize(.small)

                Spacer()

                Menu {
                    Button {
                        state.openLaunchLog(path: game.log_path, fallbackBottle: game.bottle)
                    } label: {
                        Label("View Launch Log", systemImage: "doc.text.magnifyingglass")
                    }

                    if let epicApp = game.epic_app_name, !epicApp.isEmpty {
                        Divider()
                        Button {
                            Task { await state.epicSyncSaves(appName: epicApp, bottle: game.bottle, title: game.name) }
                        } label: {
                            Label("Sync Epic Cloud Saves", systemImage: "icloud.and.arrow.up")
                        }
                        Button {
                            Task { await state.epicVerifyRepair(appName: epicApp, title: game.name, repair: true) }
                        } label: {
                            Label("Verify & Repair Files", systemImage: "checkmark.shield")
                        }
                        Button {
                            let panel = NSOpenPanel()
                            panel.title = "Choose Destination Folder for \(game.name)"
                            panel.canChooseFiles = false
                            panel.canChooseDirectories = true
                            panel.allowsMultipleSelection = false
                            if panel.runModal() == .OK, let u = panel.url {
                                Task { await state.epicMoveGame(appName: epicApp, title: game.name, destDir: u.path) }
                            }
                        } label: {
                            Label("Move Game Folder…", systemImage: "folder.badge.gearshape")
                        }
                    }

                    Divider()
                    Button {
                        Task { await state.createWrapper(bottle: game.bottle, app: asInstalledApp) }
                    } label: {
                        Label("Create macOS .app Shortcut", systemImage: "app.badge")
                    }
                } label: {
                    Image(systemName: "ellipsis.circle")
                        .font(.system(size: 14))
                }
                .menuStyle(.borderlessButton)
                .frame(width: 24)
                .disabled(state.isBusy)
            }
        }
        .padding(14)
        .background(.background.secondary, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(isHovered ? Color.orange.opacity(0.45) : Color.primary.opacity(0.08), lineWidth: 1)
        )
        .onHover { isHovered = $0 }
    }
}
