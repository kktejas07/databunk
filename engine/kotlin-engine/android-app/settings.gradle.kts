pluginManagement { repositories { google(); mavenCentral(); gradlePluginPortal() } }
dependencyResolutionManagement { repositories { google(); mavenCentral() } }
rootProject.name = "axiss-migration-android"
include(":app")
// The engine sources are included directly so there is one copy of the code.
