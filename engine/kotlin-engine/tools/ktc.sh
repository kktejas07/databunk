#!/usr/bin/env bash
# Compile Kotlin with the compiler bundled in Gradle (works offline).
# usage: ktc.sh <output-dir> <extra-classpath-or-""> <source files or dirs...>
set -euo pipefail
L=${GRADLE_LIB:-/opt/gradle-8.14.3/lib}
OUT=$1; EXTRA=$2; shift 2
CP=$(ls $L/kotlin-compiler-embeddable-*.jar $L/kotlin-stdlib-2*.jar $L/kotlin-script-runtime-*.jar \
        $L/kotlin-reflect-*.jar $L/kotlin-daemon-embeddable-*.jar $L/trove4j*.jar \
        $L/annotations-*.jar $L/kotlinx-coroutines-core-jvm*.jar | tr '\n' ':')
mkdir -p "$OUT"
java -cp "$CP" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler -no-stdlib -no-reflect \
  -jvm-target 17 -Werror \
  -cp "$L/kotlin-stdlib-2.0.21.jar${EXTRA:+:$EXTRA}" -d "$OUT" "$@" 2>&1 | { grep -v "Picked up" || true; }   # a compile error still fails the script
