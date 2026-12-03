cask "opengame" do
  version "1.0.4"
  sha256 "01e0df84d4404a041a37b7e068cd82e77fc7c5cd73c0ddeef011a9529b93b794"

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
