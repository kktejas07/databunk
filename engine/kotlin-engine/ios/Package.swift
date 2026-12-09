// swift-tools-version:5.9
// UNVERIFIED: never compiled (no Swift toolchain in the build sandbox). Run `swift test` on a Mac first.
import PackageDescription

let package = Package(
    name: "MigrationCore",
    platforms: [.iOS(.v16), .macOS(.v13)],
    products: [.library(name: "MigrationCore", targets: ["MigrationCore"])],
    targets: [
        .target(name: "MigrationCore"),
        .testTarget(name: "MigrationCoreTests", dependencies: ["MigrationCore"], resources: [.copy("Resources/vectors.json")]),
    ]
)
