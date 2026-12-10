#!/bin/bash
set -euo pipefail

root=$(cd "$(dirname "$0")/../.." && pwd)
if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
    echo "CommerceOps desktop builds require an Apple Silicon Mac." >&2
    exit 1
fi

python_version=3.13.15
python_minor=3.13
release_dir="$root/dist/desktop"
mkdir -p "$release_dir"
stage=$(mktemp -d "$release_dir/.build.XXXXXX")
trap 'rm -rf "$stage"' EXIT
export UV_CACHE_DIR="${UV_CACHE_DIR:-$release_dir/.uv-cache}"

if ! interpreter=$(uv python find --managed-python --no-project "$python_version"); then
    uv python install "$python_version"
    interpreter=$(uv python find --managed-python --no-project "$python_version")
fi
python_root=$(cd "$(dirname "$interpreter")/.." && pwd)
model="$root/dist/models/multilingual-e5-small"
"$interpreter" "$root/scripts/prepare_embedding_model.py" "$model"

(
    cd "$root/apps/web"
    bun install --frozen-lockfile
    bun run build
)
UV_PROJECT_ENVIRONMENT="$stage/venv" uv sync --project "$root/backend" \
    --python "$interpreter" --locked --no-dev --link-mode copy

bundle="$stage/CommerceOps.app"
contents="$bundle/Contents"
resources="$contents/Resources"
stdlib="$resources/runtime/lib/python$python_minor"
mkdir -p "$contents/MacOS" "$resources/runtime/bin" "$stdlib"
cp "$root/apps/desktop/Info.plist" "$contents/Info.plist"
cp "$interpreter" "$resources/runtime/bin/python$python_minor"
if [[ -f "$python_root/LICENSE" ]]; then
    cp "$python_root/LICENSE" "$resources/runtime/LICENSE"
fi
/usr/bin/rsync -a --exclude=site-packages --exclude=__pycache__ \
    "$python_root/lib/python$python_minor/" "$stdlib/"
/usr/bin/rsync -a --exclude=__pycache__ --exclude='_virtualenv*' \
    "$stage/venv/lib/python$python_minor/site-packages/" "$stdlib/site-packages/"
/usr/bin/rsync -a --exclude=__pycache__ "$root/backend/app/" "$stdlib/site-packages/app/"
/usr/bin/ditto "$root/apps/web/dist" "$resources/web"
mkdir -p "$resources/models/multilingual-e5-small"
cp "$model/model_quantized.onnx" "$model/tokenizer.json" \
    "$root/apps/desktop/model-notices/LICENSE" "$root/apps/desktop/model-notices/NOTICE" \
    "$resources/models/multilingual-e5-small/"

export CLANG_MODULE_CACHE_PATH="$release_dir/.swift-cache"
xcrun swiftc -swift-version 6 -target arm64-apple-macos15.0 -O \
    "$root/apps/desktop/Sources/"*.swift -o "$contents/MacOS/CommerceOps"
mkdir "$stage/AppIcon.iconset"
xcrun swift "$root/apps/desktop/AppIcon.swift" "$stage/AppIcon.iconset"
/usr/bin/iconutil -c icns "$stage/AppIcon.iconset" -o "$resources/AppIcon.icns"
/usr/bin/plutil -lint "$contents/Info.plist"
/usr/bin/codesign --force --sign - "$bundle"
/usr/bin/codesign --verify --deep --strict "$bundle"

version=$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$contents/Info.plist")
archive="CommerceOps-$version-macOS-arm64.zip"
/usr/bin/ditto -c -k --keepParent "$bundle" "$stage/$archive"
rm -rf "$release_dir/CommerceOps.app"
mv "$bundle" "$release_dir/CommerceOps.app"
mv -f "$stage/$archive" "$release_dir/$archive"
printf 'Application: %s\nArchive: %s\n' "$release_dir/CommerceOps.app" "$release_dir/$archive"
