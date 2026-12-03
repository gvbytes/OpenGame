cask "opengame" do
  version "1.0.0"
  sha256 "64b682b3e20f85485fbbc154ecf9de2014c4fc8f0dd31e76b1e9df80a954369b"

  url "https://github.com/gvbytes/OpenGame/releases/download/v#{version}/OpenGame-macOS-arm64.dmg"
  name "OpenGame"
  desc "Open-source Windows gaming launcher and Wine bottle manager for Apple Silicon"
  homepage "https://github.com/gvbytes/OpenGame"

  depends_on macos: ">= :sonoma"
  depends_on arch: :arm64

  app "OpenGame.app"

  postflight do
    system_command "/usr/bin/xattr",
                   args: ["-cr", "#{appdir}/OpenGame.app"]
  end

  zap trash: [
    "~/Library/Application Support/OpenGame",
    "~/Library/Caches/OpenGame",
  ]
end
