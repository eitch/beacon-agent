#!/bin/bash -e
SOURCE_DIR="$(cd ${0%/*} ; pwd)"

PACKAGE_NAME="beacon-agent"
PROGRAM_NAME="beacon_agent"
MODULE_NAME="beacon_agent"
DIST="${SOURCE_DIR}/dist"
TARGET="${DIST}/${PACKAGE_NAME}"
DATE="$(date +"%Y-%m-%d %H:%M:%S")"
# shellcheck disable=SC2002
VERSION="$(grep "AGENT_VERSION=" "${SOURCE_DIR}/beacon_agent/__init__.py" | tr -d '"' | tr -d , | cut -d '=' -f 2)"

echo "INFO: Building package ${PACKAGE_NAME} with version ${VERSION}"

echo -e "INFO: Cleaning build..."
rm -rf "${DIST}"
mkdir -p "${TARGET}"

# copy files
echo -e "INFO: Copying files..."
mkdir -p "${TARGET}/usr/share/doc/${PACKAGE_NAME}/"
mkdir -p "${TARGET}/usr/share/${PACKAGE_NAME}/"
mkdir -p "${TARGET}/usr/share/man/man1/"
mkdir -p "${TARGET}/usr/bin/"
mkdir -p "${TARGET}/usr/lib/systemd/system"
mkdir -p "${TARGET}/usr/lib/python3/dist-packages/${PROGRAM_NAME}/"
cp -r DEBIAN "${TARGET}/DEBIAN"
cp SYSTEMD/* "${TARGET}/usr/lib/systemd/system/"
cp "beacon_agent_main.py" "${TARGET}/usr/bin/${PACKAGE_NAME}"
cp -r "${MODULE_NAME}" "${TARGET}/usr/lib/python3/dist-packages/"

sed -i "s/__VERSION__/${VERSION}/" "${TARGET}/DEBIAN/control"
sed -i "s/__VERSION__/${VERSION}/" "${TARGET}/usr/lib/systemd/system/${PACKAGE_NAME}.service"
find "${TARGET}" -type d -name '__pycache__' -exec rm -rf {} +

# generate man pages
echo -e "INFO: Generating man pages..."
gzip --best -n -c CHANGELOG > "${TARGET}/usr/share/doc/${PACKAGE_NAME}/changelog.gz"
cp LICENSE "${TARGET}/usr/share/doc/${PACKAGE_NAME}/copyright"
cat MANPAGE | sed "s/__VERSION__/${VERSION}/" | sed "s/__DATE__/${DATE}/" | gzip --best -n > "${TARGET}/usr/share/man/man1/${PACKAGE_NAME}.1.gz"

# copy example config
cp "${SOURCE_DIR}/example_config.json" "${TARGET}/usr/share/doc/${PACKAGE_NAME}"
cp "${SOURCE_DIR}/example_config.json" "${TARGET}/usr/share/${PACKAGE_NAME}/"

# fix permissions
echo -e "INFO: Setting permissions..."
find "${TARGET}/" -type d -exec chmod 0755 {} +
find "${TARGET}/" -type f -exec chmod 0644 {} +
for script in preinst postinst prerm postrm; do
  if [ -f "${TARGET}/DEBIAN/${script}" ]; then
    chmod 0755 "${TARGET}/DEBIAN/${script}"
  fi
done
chmod 0755 "${TARGET}/usr/bin/"*

# now build package
echo -e "INFO: Now building package..."
cd "${DIST}"
dpkg-deb -Zgzip --root-owner-group --build ${PACKAGE_NAME}
mv "${PACKAGE_NAME}.deb" "${PACKAGE_NAME}-${VERSION}.deb"

# and validate the package
PACKAGE_PATH="${DIST}/${PACKAGE_NAME}-${VERSION}.deb"
if command -v lintian > /dev/null 2>&1; then
  echo -e "INFO: Now running lintian..."
  lintian --fail-on error,warning -i "${PACKAGE_PATH}"
else
  if ! command -v docker > /dev/null 2>&1; then
    echo "ERROR: lintian is not installed and Docker is not available; cannot validate Debian package." >&2
    exit 1
  fi

  echo -e "INFO: lintian not installed; running it in a Debian Docker container..."
  docker run --rm --volume "${PACKAGE_PATH}:/package.deb:ro" debian:stable-slim \
    sh -ec 'apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends lintian && lintian --fail-on error,warning -i /package.deb'
fi

echo "INFO: Successfully built ${PACKAGE_NAME}-${VERSION}.deb"
exit 0