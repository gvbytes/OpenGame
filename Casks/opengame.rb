cask "opengame" do
  version "1.1.0"
  sha256 "2be19ac957e87ec7f3c4dd077c4a89fbe445168f7c57c99c41e5a445cac4948c"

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
