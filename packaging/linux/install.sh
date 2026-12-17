#!/usr/bin/env bash
# Install the paid Mediatovideo Converter package for the current user.
# The helper renders the @...@ placeholders when it stages the payload.
set -euo pipefail

APPLICATION_NAME="@APPLICATION_NAME@"
APPLICATION_ID="@APPLICATION_ID@"
WRAPPER_NAME="@WRAPPER_NAME@"
PACKAGE_VERSION="@VERSION@"
INSTALL_MARKER=".packaged-by-mediatovideo-installer"

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
BUNDLE_SOURCE="$SCRIPT_DIR/$APPLICATION_NAME"
PREFIX="${PREFIX:-$HOME/.local}"
DESTDIR="${DESTDIR:-}"
UNINSTALL=0

usage() {
    cat <<EOF
Usage: $0 [--prefix PATH] [--uninstall]

Installs $APPLICATION_NAME $PACKAGE_VERSION for the current user.
The default prefix is $HOME/.local. Set DESTDIR to stage a root filesystem.
EOF
}

fail() {
    printf 'error: %s\n' "$1" >&2
    exit 1
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --prefix)
            [ "$#" -ge 2 ] || fail "--prefix needs a directory"
            PREFIX="$2"
            shift 2
            ;;
        --prefix=*)
            PREFIX="${1#--prefix=}"
            shift
            ;;
        --uninstall)
            UNINSTALL=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            fail "unknown argument: $1"
            ;;
    esac
done

[ -n "$PREFIX" ] || fail "the install prefix is empty"
case "$PREFIX" in
    /*) ;;
    *) PREFIX="$HOME/$PREFIX" ;;
esac

APP_DIR="$DESTDIR$PREFIX/share/mediatovideo-converter"
BIN_DIR="$DESTDIR$PREFIX/bin"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
DATA_DIR="$DESTDIR$DATA_HOME"
APPLICATIONS_DIR="$DATA_DIR/applications"
ICON_FILE="$DATA_DIR/icons/hicolor/scalable/apps/$APPLICATION_ID.svg"
METAINFO_FILE="$DATA_DIR/metainfo/$APPLICATION_ID.metainfo.xml"
DESKTOP_FILE="$APPLICATIONS_DIR/$APPLICATION_ID.desktop"
EXECUTABLE="$APP_DIR/$APPLICATION_NAME"
WRAPPER="$BIN_DIR/$WRAPPER_NAME"

refresh_caches() {
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "$APPLICATIONS_DIR" >/dev/null 2>&1 || true
    fi
    if command -v gtk-update-icon-cache >/dev/null 2>&1 && [ -d "$DATA_DIR/icons/hicolor" ]; then
        gtk-update-icon-cache -f -t "$DATA_DIR/icons/hicolor" >/dev/null 2>&1 || true
    fi
}

if [ "$UNINSTALL" -eq 1 ]; then
    if [ ! -d "$APP_DIR" ]; then
        printf '%s is not installed in %s\n' "$APPLICATION_NAME" "$APP_DIR"
        exit 0
    fi
    if [ ! -f "$APP_DIR/$INSTALL_MARKER" ]; then
        fail "refusing to remove $APP_DIR without the installer marker"
    fi
    rm -rf "$APP_DIR"
    if [ -f "$WRAPPER" ] && grep -qF "$APP_DIR" "$WRAPPER"; then
        rm -f "$WRAPPER"
    fi
    rm -f "$DESKTOP_FILE" "$ICON_FILE" "$METAINFO_FILE"
    refresh_caches
    printf 'Removed %s %s from %s\n' "$APPLICATION_NAME" "$PACKAGE_VERSION" "$APP_DIR"
    exit 0
fi

[ -d "$BUNDLE_SOURCE" ] || fail "run this script from the extracted package folder"
[ -f "$SCRIPT_DIR/$APPLICATION_ID.desktop" ] || fail "the desktop entry is missing from the package"

mkdir -p "$BIN_DIR" "$APPLICATIONS_DIR"
mkdir -p "$(dirname "$ICON_FILE")" "$(dirname "$METAINFO_FILE")"
rm -rf "$APP_DIR"
mkdir -p "$APP_DIR"
cp -a "$BUNDLE_SOURCE/." "$APP_DIR/"
chmod +x "$EXECUTABLE"
printf 'store-managed\n' > "$APP_DIR/$INSTALL_MARKER"

cat > "$WRAPPER" <<EOF
#!/bin/sh
exec "$EXECUTABLE" "\$@"
EOF
chmod +x "$WRAPPER"

# Keep the shipped desktop entry as the single source and point Exec at this
# installation so sessions without ~/.local/bin on PATH can still launch it.
awk -v executable="$EXECUTABLE" '
    /^Exec=/ { print "Exec=\"" executable "\""; next }
    { print }
' "$SCRIPT_DIR/$APPLICATION_ID.desktop" > "$DESKTOP_FILE"
chmod 644 "$DESKTOP_FILE"
cp -f "$SCRIPT_DIR/share/icons/hicolor/scalable/apps/$APPLICATION_ID.svg" "$ICON_FILE"
cp -f "$SCRIPT_DIR/share/metainfo/$APPLICATION_ID.metainfo.xml" "$METAINFO_FILE"
refresh_caches

printf 'Installed %s %s\n  application: %s\n  command: %s\n  desktop entry: %s\n' \
    "$APPLICATION_NAME" "$PACKAGE_VERSION" "$APP_DIR" "$WRAPPER" "$DESKTOP_FILE"
printf 'This store-managed build does not repair itself; install a fresh package instead.\n'
