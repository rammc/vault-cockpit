// swift-tools-version:5.10
import PackageDescription

let package = Package(
    name: "VaultCockpit",
    platforms: [.macOS(.v14)],
    targets: [.executableTarget(name: "VaultCockpit", path: "Sources",
                                swiftSettings: [.enableUpcomingFeature("BareSlashRegexLiterals")]),
              .testTarget(name: "VaultCockpitTests", dependencies: ["VaultCockpit"], path: "Tests")]
)
