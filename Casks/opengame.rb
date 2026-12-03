cask "opengame" do
  version "1.0.1"
  sha256 "8e6d7b7efaa977587fbda195926ac7a76853c9af3478276f7b17b611c7409aa2"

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
