#!/usr/bin/env bash
set -euo pipefail

REPO="simon-im-security/catfight"
INSTALL_DIR="${HOME}/.local/share/catfight"
BIN_DIR="${HOME}/.local/bin"
TARBALL_URL="https://github.com/${REPO}/archive/refs/heads/main.tar.gz"

echo "Installing catfight (Ubuntu / Linux / WSL2)..."

if ! command -v python3 >/dev/null 2>&1; then
    echo "Error: python3 (3.10+) is required." >&2
    exit 1
fi

if ! command -v curl >/dev/null 2>&1; then
    echo "Error: curl is required. Run: sudo apt-get install -y curl" >&2
    exit 1
fi

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TMP_DIR}"' EXIT

curl -fsSL "${TARBALL_URL}" | tar -xz -C "${TMP_DIR}"
EXTRACTED="$(find "${TMP_DIR}" -mindepth 1 -maxdepth 1 -type d | head -n 1)"

rm -rf "${INSTALL_DIR}"
mkdir -p "${INSTALL_DIR}" "${BIN_DIR}"
cp -R "${EXTRACTED}/." "${INSTALL_DIR}/"

cat <<EOF > "${BIN_DIR}/catfight"
#!/usr/bin/env bash
PYTHONPATH="${INSTALL_DIR}" exec python3 -m catfight "\$@"
EOF
chmod +x "${BIN_DIR}/catfight"

# Ensure ~/.local/bin is in PATH for bash/zsh
if [[ ":${PATH}:" != *":${BIN_DIR}:"* ]]; then
    for rc in "${HOME}/.bashrc" "${HOME}/.zshrc"; do
        if [[ -f "${rc}" ]] && ! grep -q '\.local/bin' "${rc}"; then
            echo 'export PATH="$HOME/.local/bin:$PATH"' >> "${rc}"
        fi
    done
    echo ""
    echo "Added ~/.local/bin to your shell PATH. Run:"
    echo "  export PATH=\"\$HOME/.local/bin:\$PATH\""
fi

echo ""
echo "Done! Run 'catfight' from any directory to get started."
