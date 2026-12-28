#!/usr/bin/env bash
# Compile the engine and run its JVM tests with the compiler bundled in Gradle. GRADLE_LIB points at Gradle's lib folder.
set -euo pipefail
cd "$(dirname "$0")/.."
export GRADLE_LIB=${GRADLE_LIB:-/opt/gradle-8.14.3/lib}
OUT=$(mktemp -d)
bash tools/ktc.sh "$OUT/main" "" src/commonMain src/jvmMain
bash tools/ktc.sh "$OUT/test" "$OUT/main" src/jvmTest
CP="$OUT/test:$OUT/main:$(ls "$GRADLE_LIB"/kotlin-stdlib-2*.jar "$GRADLE_LIB"/kotlinx-coroutines-core-jvm*.jar | tr '\n' ':')"
java -cp "$CP" com.axiss.migration.engine.test.TestMainKt
