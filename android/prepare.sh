#!/usr/bin/env bash
# Makes what the Gradle build needs and nobody publishes, in wheels/:
#   pydantic-core for Android (PyPI has none) and its hashes, and the licence texts that are in no Python package.
# Needs Rust with the targets aarch64-linux-android and x86_64-linux-android, Python 3.13, maturin 1.17.1, curl, unzip and
# ANDROID_NDK_HOME (r28 or later: 16 KB pages). MAVEN_URL replaces Maven Central if that refuses.
set -euo pipefail
cd "$(dirname "$0")"

VERSION=2.50.5          # the one that pydantic in requirements.txt asks for
RPDS=2026.12.2          # as in requirements.txt; only its licences are collected here
PYTHON=3.13.16          # the one that Chaquopy puts into the app
CHAQUOPY=17.2.0
API=24
PYPI=https://files.pythonhosted.org/packages
GITHUB=https://raw.githubusercontent.com
TARGET=${MAVEN_URL:-https://repo.maven.apache.org/maven2}/com/chaquo/python/target/$PYTHON-0/target-$PYTHON-0

out=$PWD/wheels work=$PWD/build/wheels
tools=$(echo "${ANDROID_NDK_HOME:?}"/toolchains/llvm/prebuilt/*/bin)
crates=${CARGO_HOME:-$HOME/.cargo}
mkdir -p "$out" "$work"

fetch() {  # FILE SHA256 URL
  [ -f "$work/$1" ] || curl -fsSL --retry 5 -o "$work/$1" "$3"
  echo "$2  $work/$1" | sha256sum -c --quiet
}
fetch pydantic.tgz 1e740886083ff95530d694e6a3f09ed914bcf92a496d16acd307c6c3484fc36d \
  $PYPI/fb/63/0ceb815a7762576027ce388544c573d440574f95afb1302a2496b96db548/pydantic_core-$VERSION.tar.gz
fetch rpds.tgz 25ef24f80492d603a231817ccbbb31c89807cc871b4cc092f326eb16d2682f81 \
  $PYPI/df/04/a77c9b884034402146cfca306ee4d350f2d42551f21a4b8a31a51755f740/rpds_py-$RPDS.tar.gz
fetch arm64-v8a.zip fae8cfd4d3910b6f978b22279fe820c0c6ba49d0ea20f7b106aa6130f1c8f355 "$TARGET-arm64-v8a.zip"
fetch x86_64.zip 77a6a3325aff0a171c36c11c8c3b2204a53783a3d42c29cff10a5ddecee5bfb6 "$TARGET-x86_64.zip"
fetch stdlib.zip 68e3f71e6e2f2a2febb22f2d3575657787b3dd94f07d2c6f3780461babbcbf58 "$TARGET-stdlib.zip"
fetch python.rst 952ac05720d7f1dcb63589b35eb0931b1442eb250230a4ad31198eddf0ad6abc $GITHUB/python/cpython/v$PYTHON/Doc/license.rst
fetch chaquopy.txt 345a9fdfeed355d37b18569ef277ba56eb0ab7c0b17a08a90163ce8d33d2b862 $GITHUB/chaquo/chaquopy/$CHAQUOPY/LICENSE.txt
rm -rf "$work/pydantic" "$work/rpds" "$out"
mkdir -p "$work/pydantic" "$work/rpds" "$out"
tar -C "$work/pydantic" --strip-components 1 -xzf "$work/pydantic.tgz"
tar -C "$work/rpds" --strip-components 1 -xzf "$work/rpds.tgz"
# maturin's list of components would put this computer's folders into the wheel, and so into the app.
printf '\n[tool.maturin.sbom]\nrust = false\nauditwheel = false\n' >> "$work/pydantic/pyproject.toml"

export SOURCE_DATE_EPOCH=1767225600 CARGO_TARGET_DIR=$work/target ANDROID_API_LEVEL=$API
export PYO3_CROSS=1 PYO3_CROSS_PYTHON_VERSION=3.13 PYO3_CROSS_LIB_DIR=$work/python
for abi in arm64-v8a:aarch64 x86_64:x86_64; do
  triple=${abi#*:}-linux-android abi=${abi%:*}
  # Android needs the link to the app's own libpython; pyo3 takes its settings from the sysconfig file.
  rm -rf "$PYO3_CROSS_LIB_DIR"
  unzip -qoj "$work/stdlib.zip" "_sysconfigdata__android_$triple.py" -d "$PYO3_CROSS_LIB_DIR"
  unzip -qoj "$work/$abi.zip" "jniLibs/$abi/libpython3.13.so" -d "$PYO3_CROSS_LIB_DIR"
  rust=CARGO_TARGET_$(tr a-z- A-Z_ <<< "$triple") cc=$tools/$triple$API-clang
  flags="-Clink-arg=-Wl,-z,max-page-size=16384 -Clink-arg=-Wl,-z,common-page-size=16384 -Clink-arg=-Wl,--no-undefined"
  flags+=" -Clink-arg=-Wl,--build-id=sha1 --remap-path-prefix=$crates=/cargo --remap-path-prefix=$work=/src"
  env "${rust}_LINKER=$cc" "${rust}_AR=$tools/llvm-ar" "${rust}_RUSTFLAGS=$flags" \
      "CC_${triple//-/_}=$cc" "AR_${triple//-/_}=$tools/llvm-ar" \
      maturin build --release --locked --strip --manifest-path "$work/pydantic/Cargo.toml" --target "$triple" -i python3.13 --out "$out"

  unzip -qoj "$out"/*"${abi//-/_}.whl" '*.so' -d "$work/check-$abi"
  if "$tools/llvm-readelf" -lW "$work/check-$abi"/*.so | awk '$1 == "LOAD" && $NF != "0x4000"' | grep .; then
    echo "$abi: not aligned to 16 KB pages"; exit 1
  fi
  if grep -aqF -e "$crates" -e "$PWD" "$work/check-$abi"/*.so; then echo "$abi: holds a folder of this computer"; exit 1; fi
done
{
  echo "pydantic-core==$VERSION \\"
  (cd "$out" && sha256sum -- *.whl) | awk '{print "    --hash=sha256:" $1}' | sed '$!s/$/ \\/'
} > "$out/pydantic-core.txt"

shopt -s nullglob
{
  echo "AndroidX, Kotlin, kotlinx.coroutines, JSpecify: Apache License 2.0, as above. SQLite: public domain. liblzma: 0BSD."
  echo "bzip2, copyright 1996-2019 Julian Seward: bzip2 licence, https://sourceware.org/bzip2/."
  printf '\n== Chaquopy\n\n'; cat "$work/chaquopy.txt"
  printf '\n== Python, with OpenSSL and other libraries\n\n'; cat "$work/python.rst"
  for package in pydantic rpds; do
    cargo tree --locked -e normal,no-proc-macro --target aarch64-linux-android --prefix none -f '{p}|{l}' --no-dedupe \
      --manifest-path "$work/$package/Cargo.toml"
  done | sort -u | grep -v "($work" | while IFS='|' read -r crate licence; do
    printf '\n== %s, in Rust: %s\n\n' "$crate" "$licence"
    folder=("$crates"/registry/src/*/"${crate/ v/-}")
    texts=("${folder[0]}"/LICEN[CS]E*MIT* "${folder[0]}"/{LICEN[CS]E,COPYING}*)  # one of the licences it offers is enough
    [ ${#texts[@]} = 0 ] || cat "${texts[0]}"
  done
} > "$out/licences.txt"
