// swift-tools-version: 5.9
// Example companion package: how an Apple app uses apple/foundation-models-utilities with LUCIUS.
// Add this dependency in Xcode (File > Add Package Dependencies) or in your own Package.swift.
import PackageDescription
let package = Package(
    name: "LUCIUSAppleCompanion",
    dependencies: [
        .package(url: "https://github.com/apple/foundation-models-utilities", from: "1.0.0-beta6")
    ],
    targets: [
        .target(name: "LUCIUSAppleCompanion", dependencies: [
            .product(name: "FoundationModelsUtilities", package: "foundation-models-utilities")
        ])
    ]
)
