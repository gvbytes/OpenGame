cask "opengame" do
  version "1.0.1"
  sha256 "ce5165a0e06994931404ffe201a7db1c8803b000465f690051268550c44c87b8"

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
