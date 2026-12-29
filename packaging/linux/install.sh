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

# Reject control characters and traversal before combining staging and target
# paths. A staged launcher must refer to the final prefix, never DESTDIR.
if [ -n "$DESTDIR" ]; then
    DATA_HOME="${XDG_DATA_HOME:-$PREFIX/share}"
else
    DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
fi
for directory in "$PREFIX" "$DATA_HOME" "${DESTDIR:-/}"; do
    case "$directory/" in
        *[[:cntrl:]]*|*/../*|*/./*) fail "unsafe installation path: $directory" ;;
        /*) ;;
        *) fail "use an absolute path: $directory" ;;
    esac
done

APP_DIR="$DESTDIR$PREFIX/share/mediatovideo-converter"
BIN_DIR="$DESTDIR$PREFIX/bin"
DATA_DIR="$DESTDIR$DATA_HOME"
APPLICATIONS_DIR="$DATA_DIR/applications"
ICON_FILE="$DATA_DIR/icons/hicolor/scalable/apps/$APPLICATION_ID.svg"
METAINFO_FILE="$DATA_DIR/metainfo/$APPLICATION_ID.metainfo.xml"
DESKTOP_FILE="$APPLICATIONS_DIR/$APPLICATION_ID.desktop"
WRAPPER="$BIN_DIR/$WRAPPER_NAME"
EXECUTABLE="$PREFIX/share/mediatovideo-converter/$APPLICATION_NAME"
ICON_SOURCE="$SCRIPT_DIR/share/icons/hicolor/scalable/apps/$APPLICATION_ID.svg"
METAINFO_SOURCE="$SCRIPT_DIR/share/metainfo/$APPLICATION_ID.metainfo.xml"
LAUNCHERS=("$WRAPPER" "$DESKTOP_FILE" "$ICON_FILE" "$METAINFO_FILE")

# Inside double quotes the shell only treats these four characters specially.
# Desktop Entry adds a separate backslash unescape pass and percent field codes.
SHELL_PATH=$(printf '%s' "$EXECUTABLE" | sed 's/["\\$`]/\\&/g')
DESKTOP_PATH=$(printf '%s' "$SHELL_PATH" | sed 's/\\/\\\\/g; s/%/%%/g')

refresh_caches() {
    [ -z "$DESTDIR" ] || return 0
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "$APPLICATIONS_DIR" >/dev/null 2>&1 || true
    fi
    if command -v gtk-update-icon-cache >/dev/null 2>&1 && [ -d "$DATA_DIR/icons/hicolor" ]; then
        gtk-update-icon-cache -f -t "$DATA_DIR/icons/hicolor" >/dev/null 2>&1 || true
    fi
}

# Avoid writing through a symlink placed in a package-owned subdirectory.
# The caller's HOME may itself be a link, as on some shared Linux systems.
check_destination() {
    local path="$1"
    while [ "$path" != "$HOME" ] && [ -n "$path" ]; do
        [ ! -L "$path" ] || fail "refusing to follow symbolic link: $path"
        path="${path%/*}"
    done
}

check_destination "$APP_DIR"
for file in "${LAUNCHERS[@]}"; do
    check_destination "$file"
done
if [ -e "$APP_DIR" ]; then
    marker="$APP_DIR/$INSTALL_MARKER"
    [ -f "$marker" ] && [ ! -L "$marker" ] && [ "$(cat "$marker")" = store-managed ] ||
        fail "refusing to replace or remove $APP_DIR without the installer marker"
elif [ "$UNINSTALL" -eq 1 ]; then
    printf '%s is not installed in %s\n' "$APPLICATION_NAME" "$APP_DIR"
    exit 0
fi

# Save the generated launcher files with each install so changes elsewhere in
# ~/.local are never silently overwritten or removed. Recognise the old 0.4.3
# installer by its recorded executable path and application identity.
owned_file() {
    local file="$1" backup="$APP_DIR/.installer-files/${1##*/}"
    [ -d "$APP_DIR" ] && [ -f "$file" ] || return 1
    if [ -d "$APP_DIR/.installer-files" ]; then
        cmp -s "$backup" "$file"
        return
    fi
    case "$file" in
        "$WRAPPER") grep -Fxq "exec \"$EXECUTABLE\" \"\$@\"" "$file" ;;
        "$DESKTOP_FILE") grep -Fxq "Exec=\"$EXECUTABLE\"" "$file" ;;
        "$ICON_FILE") cmp -s "$ICON_SOURCE" "$file" ;;
        "$METAINFO_FILE") grep -Fq "<id>$APPLICATION_ID</id>" "$file" ;;
    esac
}

for file in "${LAUNCHERS[@]}"; do
    if [ -e "$file" ] && ! owned_file "$file"; then
        fail "refusing to change an unrelated or modified file: $file"
    fi
done

if [ "$UNINSTALL" -eq 1 ]; then
    rm -f -- "${LAUNCHERS[@]}"
    rm -rf -- "$APP_DIR"
    refresh_caches
    printf 'Removed %s from %s\n' "$APPLICATION_NAME" "$APP_DIR"
    exit 0
fi

[ -d "$BUNDLE_SOURCE" ] && [ ! -L "$BUNDLE_SOURCE" ] || fail "extract the complete package first"
for file in "$BUNDLE_SOURCE/$APPLICATION_NAME" "$BUNDLE_SOURCE/_internal/STORE-MANAGED" \
            "$BUNDLE_SOURCE/LICENSE.txt" "$SCRIPT_DIR/$APPLICATION_ID.desktop" "$ICON_SOURCE" "$METAINFO_SOURCE"; do
    [ -f "$file" ] && [ ! -L "$file" ] || fail "missing or invalid package file: $file"
done
mkdir -p "$BIN_DIR" "$APPLICATIONS_DIR" "${ICON_FILE%/*}" "${METAINFO_FILE%/*}" "${APP_DIR%/*}"

# Finish copying and generating the replacement before moving a working copy.
STAGE=$(mktemp -d "${APP_DIR%/*}/.mediatovideo.XXXXXXXX")
cleanup() {
    if [ -d "$STAGE/old" ] && [ ! -e "$APP_DIR" ]; then
        mv -- "$STAGE/old" "$APP_DIR" || return 1
    fi
    rm -rf -- "$STAGE"
}
trap cleanup EXIT
NEW="$STAGE/new"
mkdir "$NEW"
cp -a "$BUNDLE_SOURCE/." "$NEW/"
chmod +x "$NEW/$APPLICATION_NAME"
printf 'store-managed\n' > "$NEW/$INSTALL_MARKER"
FILES="$NEW/.installer-files"
mkdir "$FILES"
printf '#!/bin/sh\nexec "%s" "$@"\n' "$SHELL_PATH" > "$FILES/$WRAPPER_NAME"
chmod 755 "$FILES/$WRAPPER_NAME"

while IFS= read -r line; do
    case "$line" in
        Exec=*) printf 'Exec="%s"\n' "$DESKTOP_PATH" ;;
        *) printf '%s\n' "$line" ;;
    esac
done < "$SCRIPT_DIR/$APPLICATION_ID.desktop" > "$FILES/${DESKTOP_FILE##*/}"
cp "$ICON_SOURCE" "$METAINFO_SOURCE" "$FILES/"
if [ -d "$APP_DIR" ]; then mv -- "$APP_DIR" "$STAGE/old"; fi
mv -- "$NEW" "$APP_DIR"
for file in "${LAUNCHERS[@]}"; do
    cp -p "$APP_DIR/.installer-files/${file##*/}" "$file"
done
refresh_caches

printf 'Installed %s %s\n  application: %s\n  command: %s\n  desktop entry: %s\n' \
    "$APPLICATION_NAME" "$PACKAGE_VERSION" "$APP_DIR" "$WRAPPER" "$DESKTOP_FILE"
printf 'To repair a damaged installation, run the installer again.\n'
