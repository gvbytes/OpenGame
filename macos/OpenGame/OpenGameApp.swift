import AppKit
import SwiftUI

@main
struct OpenGameApp: App {
    @StateObject private var state = OpenGameState()

    var body: some Scene {
        WindowGroup("OpenGame") {
            ContentView()
                .environmentObject(state)
                .frame(minWidth: 960, minHeight: 620)
                .task {
                    await state.refreshAll()
                }
        }
        .defaultSize(width: 1140, height: 760)
        .commands {
            CommandGroup(replacing: .newItem) {
                Button("New Bottle…") {
                    state.showingNewBottleSheet = true
                }
                .keyboardShortcut("n", modifiers: .command)

                Button("Install Application…") {
                    state.selection = .install
                }
                .keyboardShortcut("i", modifiers: .command)
            }
        }
    }
}

struct ContentView: View {
    @EnvironmentObject private var state: OpenGameState
    @State private var showingActivityPopover: Bool = false

    private var selectedBottle: Bottle? {
        if case .bottle(let name) = state.selection {
            return state.bottles.first(where: { $0.name == name })
        }
        return nil
    }

    var body: some View {
        VStack(spacing: 0) {
            if let err = state.errorBanner {
                HStack(spacing: 10) {
                    Image(systemName: "exclamationmark.triangle.fill")
                    Text(err)
                        .lineLimit(2)
                    Spacer()
                    Button("Dismiss") { state.errorBanner = nil }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 8)
                .background(Color.red.opacity(0.9))
                .foregroundStyle(.white)
            }

            NavigationSplitView {
                OpenGameSidebarView()
                    .navigationSplitViewColumnWidth(min: 220, ideal: 245, max: 300)
            } detail: {
                Group {
                    switch state.selection {
                    case .install, .none:
                        InstallPackageView()
                    case .games:
                        AllGamesLibraryView()
                    case .bottle(let name):
                        if let bottle = state.bottles.first(where: { $0.name == name }) {
                            BottleWorkspaceView(bottle: bottle)
                        } else {
                            InstallPackageView()
                        }
                    }
                }
                .toolbar {
                    ToolbarItemGroup(placement: .primaryAction) {
                        Button {
                            if let b = selectedBottle ?? state.bottles.first {
                                state.openRunCommand(bottle: b.name)
                            }
                        } label: {
                            Label("Run Command", systemImage: "terminal")
                        }
                        .disabled(state.bottles.isEmpty)
                        .help("Run a Windows command or executable inside a bottle")

                        Button {
                            state.selection = .install
                        } label: {
                            Label("Install", systemImage: "plus.app")
                        }
                        .help("Install Windows applications")

                        Button {
                            showingActivityPopover.toggle()
                        } label: {
                            if state.isBusy {
                                ProgressView()
                                    .controlSize(.small)
                            } else {
                                Label("Tasks & Log", systemImage: "list.bullet.rectangle")
                            }
                        }
                        .popover(isPresented: $showingActivityPopover, arrowEdge: .bottom) {
                            ActivityLogPopover()
                                .environmentObject(state)
                        }

                        if selectedBottle != nil {
                            Button {
                                state.showInspector.toggle()
                            } label: {
                                Label("Inspector", systemImage: "sidebar.right")
                            }
                            .help("Toggle Bottle Inspector")
                        }

                        Button {
                            Task { await state.refreshAll() }
                        } label: {
                            Label("Refresh", systemImage: "arrow.clockwise")
                        }
                        .disabled(state.isBusy)
                    }
                }
            }

            // Minimal native status bar (clean, zero wasted bottom console area)
            Divider()
            HStack(spacing: 10) {
                Circle()
                    .fill(state.isBusy ? Color.orange : Color.green)
                    .frame(width: 7, height: 7)
                Text(state.statusText)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                Spacer()
                if let pct = state.progressPercent {
                    ProgressView(value: pct, total: 100.0)
                        .frame(width: 160)
                        .controlSize(.small)
                    Text("\(Int(pct))%")
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                }
                Button("Activity Log") {
                    showingActivityPopover.toggle()
                }
                .buttonStyle(.borderless)
                .font(.caption)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 6)
            .background(.bar)
        }
        .sheet(isPresented: $state.showingNewBottleSheet) {
            NewBottleSheet().environmentObject(state)
        }
        .sheet(isPresented: $state.showingRunCommandSheet) {
            RunCommandSheet().environmentObject(state)
        }
        .sheet(isPresented: $state.showingUnlistedInstallSheet) {
            UnlistedInstallerSheet().environmentObject(state)
        }
        .sheet(isPresented: $state.showingEngineSheet) {
            EngineManagerSheet().environmentObject(state)
        }
        .sheet(item: $state.gameSettingsTarget) { target in
            GameSettingsSheet(target: target).environmentObject(state)
        }
        .sheet(
            isPresented: Binding(
                get: { state.redistSheetBottle != nil },
                set: { if !$0 { state.redistSheetBottle = nil } }
            )
        ) {
            if let bname = state.redistSheetBottle {
                RedistManagerSheet(bottleName: bname).environmentObject(state)
            }
        }
        .sheet(
            isPresented: Binding(
                get: { state.renameTargetBottle != nil },
                set: { if !$0 { state.renameTargetBottle = nil } }
            )
        ) {
            if let oldName = state.renameTargetBottle {
                BottleNameActionSheet(
                    title: "Rename Bottle",
                    subtitle: "Rename '\(oldName)' (active bottle processes will be stopped first).",
                    confirmTitle: "Rename",
                    initialName: oldName
                ) { newName in
                    Task { await state.renameBottle(oldName, to: newName) }
                }
            }
        }
        .sheet(
            isPresented: Binding(
                get: { state.cloneTargetBottle != nil },
                set: { if !$0 { state.cloneTargetBottle = nil } }
            )
        ) {
            if let srcName = state.cloneTargetBottle {
                BottleNameActionSheet(
                    title: "Duplicate Bottle",
                    subtitle: "Create a full copy of '\(srcName)'.",
                    confirmTitle: "Duplicate",
                    initialName: "\(srcName) Copy"
                ) { targetName in
                    Task { await state.cloneBottle(srcName, to: targetName) }
                }
            }
        }
    }
}

private struct ActivityLogPopover: View {
    @EnvironmentObject private var state: OpenGameState

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Activity & Engine Log")
                    .font(.headline)
                Spacer()
                Button("Clear") { state.logOutput = "" }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
            }
            ScrollView {
                Text(state.logOutput.isEmpty ? "No recent activity." : state.logOutput)
                    .font(.system(.caption, design: .monospaced))
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .textSelection(.enabled)
            }
            .padding(8)
            .background(Color(NSColor.textBackgroundColor), in: RoundedRectangle(cornerRadius: 8))
        }
        .padding(14)
        .frame(width: 480, height: 280)
    }
}
