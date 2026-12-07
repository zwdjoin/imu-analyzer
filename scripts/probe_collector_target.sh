#!/bin/sh
# Read-only target toolchain probe. It does not enumerate or open IIO devices.
set -u

section() {
    printf '\n== %s ==\n' "$1"
}

section "OS and architecture"
uname -a 2>&1 || true
if command -v getconf >/dev/null 2>&1; then
    printf 'word_bits: '
    getconf LONG_BIT 2>&1 || true
    printf 'libc_conf: '
    getconf GNU_LIBC_VERSION 2>&1 || true
fi
if [ -r /etc/os-release ]; then
    printf 'os_release:\n'
    sed -n '1,12p' /etc/os-release
fi

section "Python runtime"
if command -v python3 >/dev/null 2>&1; then
    python3 -c 'import platform, sys, sysconfig; print("version:", sys.version.replace("\n", " ")); print("machine:", platform.machine()); print("libc:", platform.libc_ver()); print("SOABI:", sysconfig.get_config_var("SOABI")); print("platform:", sysconfig.get_platform())' 2>&1 || true
else
    printf 'python3: not found\n'
fi

section "Native and ARM64 compiler commands"
for tool in cc gcc clang c++ g++ clang++ aarch64-linux-gnu-gcc aarch64-linux-gnu-g++ aarch64-linux-android-clang; do
    if command -v "$tool" >/dev/null 2>&1; then
        tool_path=$(command -v "$tool")
        printf '%s: %s\n' "$tool" "$tool_path"
        "$tool" --version 2>&1 | sed -n '1p' || true
    else
        printf '%s: not found\n' "$tool"
    fi
done

section "Dynamic linker and libc utilities"
for tool in ldd readelf; do
    if command -v "$tool" >/dev/null 2>&1; then
        printf '%s: %s\n' "$tool" "$(command -v "$tool")"
        if [ "$tool" = ldd ]; then
            ldd --version 2>&1 | sed -n '1p' || true
        elif command -v sh >/dev/null 2>&1; then
            readelf -l "$(command -v sh)" 2>&1 | sed -n '/Requesting program interpreter/p' || true
        fi
    else
        printf '%s: not found\n' "$tool"
    fi
done

printf '\nProbe complete. This reports userspace/toolchain facts only; it does not prove IIO device compatibility or buffer ownership.\n'
