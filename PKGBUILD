# Maintainer: shakeel-777
# FaceLock — face unlock for GNOME/GDM

pkgname=facelock-git
pkgver=r19.9d96d1c
pkgrel=1
pkgdesc="Face unlock for GNOME/GDM: ArcFace recognition, PAM, lock screen, sudo, app lock"
arch=('x86_64')
url="https://github.com/shakeel-777/facelock"
license=('MIT')
depends=('python' 'opencv' 'cmake' 'base-devel')
optdepends=('zenity: PIN dialog for app lock')
source=("${pkgname}::git+${url}.git")
sha256sums=('SKIP')

pkgver() {
    cd "${srcdir}/${pkgname}"
    printf "r%s.%s" "$(git rev-list --count HEAD)" "$(git rev-parse --short HEAD)"
}

package() {
    cd "${srcdir}/${pkgname}"

    install -d "${pkgdir}/opt/facelock"

    # Install Python source files
    for f in *.py *.sh; do
        [ -f "$f" ] && install -m755 "$f" "${pkgdir}/opt/facelock/"
    done

    # Install config files (not writable — user copies to ~/.config)
    install -m644 pam-gdm-password.snippet "${pkgdir}/opt/facelock/"
    install -m644 README.md "${pkgdir}/opt/facelock/"

    # Systemd user service
    install -d "${pkgdir}/usr/lib/systemd/user"
    cat > "${pkgdir}/usr/lib/systemd/user/facelock-watcher.service" << EOF
[Unit]
Description=FaceLock lock-screen watcher

[Service]
ExecStart=/opt/facelock/facelock_watcher.sh
Restart=on-failure
RestartSec=2

[Install]
WantedBy=default.target
EOF

    # Symlink CLI tools
    install -d "${pkgdir}/usr/bin"
    ln -s /opt/facelock/enroll.py "${pkgdir}/usr/bin/facelock-enroll"
    ln -s /opt/facelock/verify.py "${pkgdir}/usr/bin/facelock-verify"
    ln -s /opt/facelock/doctor.py "${pkgdir}/usr/bin/facelock-doctor"
    ln -s /opt/facelock/facelock_app.sh "${pkgdir}/usr/bin/facelock-app"
    ln -s /opt/facelock/facelock_lock_all.sh "${pkgdir}/usr/bin/facelock-lock-all"
}
