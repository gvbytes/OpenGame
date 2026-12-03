cask "opengame" do
  version "1.0.5"
  sha256 "d78b4034d28673e9abf304ae78c0fc854b01262087c70cab92ecd846ba966f00"

  url "https://github.com/gvbytes/OpenGame/releases/download/v#{version}/OpenGame-macOS-arm64.dmg"
  name "OpenGame"
  desc "Open-source Windows gaming launcher and Wine bottle manager for Apple Silicon"
  homepage "https://github.com/gvbytes/OpenGame"

  depends_on macos: :sonoma
  depends_on arch: :arm64

  app "OpenGame.app"

  postflight_steps do
    run "/usr/bin/xattr", args: ["-cr", "{{appdir}}/OpenGame.app"]
  end

  zap trash: [
    "~/Library/Application Support/OpenGame",
    "~/Library/Caches/OpenGame",
  ]
end
