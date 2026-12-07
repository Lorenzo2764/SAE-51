#!/usr/bin/env bash
# =============================================================================
# SAE-51 : passage du serveur SFTP en "dépôt direct" par le serveur web
#
# A lancer UNE FOIS sur la VM SFTP (192.168.0.4) déjà installée avec installer_sftp.sh :
#   sudo bash migrer_depot_direct.sh "ssh-ed25519 AAAA... root@web"
# L'argument est la clé publique générée sur le serveur web (voir la documentation).
#
# Effets :
#   - arrête et supprime la synchronisation rsync (provsync.timer / provsync.service)
#   - supprime le compte provsync et sa clé
#   - crée le compte "depot" (clé seulement, depuis le serveur web seulement,
#     SFTP seul, enfermé dans /srv/sftp) qui écrit dans /srv/sftp/configs
#   - garde les fichiers déjà présents et le compte cpe tel quel
# Relançable sans risque.
# =============================================================================
set -euo pipefail

WEB_IP="${WEB_IP:-192.168.0.3}"
RACINE=/srv/sftp
CLE_WEB="${1:-}"

info()   { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
erreur() { printf '\033[1;31mERREUR : %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || erreur "lance ce script avec sudo."
[ -d "$RACINE/configs" ] || erreur "$RACINE/configs absent : installer_sftp.sh n'a pas été lancé ici."
[[ "$CLE_WEB" =~ ^ssh-(ed25519|rsa)\ [A-Za-z0-9+/=]+(\ [^\"]*)?$ ]] \
    || erreur "donne la clé publique du serveur web entre guillemets (contenu de /root/.ssh/depot_sftp.pub)."

# ---------------------------------------------------------------- 1. fin de la synchro
info "Arrêt de la synchronisation rsync"
systemctl disable --now provsync.timer 2>/dev/null || true
systemctl stop provsync.service 2>/dev/null || true
rm -f /etc/systemd/system/provsync.timer /etc/systemd/system/provsync.service
systemctl daemon-reload
systemctl reset-failed provsync.service provsync.timer 2>/dev/null || true

# ---------------------------------------------------------------- 2. compte depot
info "Compte depot (écriture par le serveur web)"
id depot >/dev/null 2>&1 \
    || useradd --system --create-home --home-dir /var/lib/depot --shell /usr/sbin/nologin depot
passwd -l depot >/dev/null                       # aucun mot de passe : clé uniquement
install -d -o depot -g depot -m 700 /var/lib/depot/.ssh
# from= : la clé n'est acceptée que depuis le serveur web ; restrict : ni shell, ni tunnel
printf 'from="%s",restrict %s\n' "$WEB_IP" "$CLE_WEB" > /var/lib/depot/.ssh/authorized_keys
chown depot:depot /var/lib/depot/.ssh/authorized_keys
chmod 600 /var/lib/depot/.ssh/authorized_keys

# ---------------------------------------------------------------- 3. dossier
info "Dossier $RACINE/configs : propriétaire depot"
chown root:root "$RACINE"; chmod 755 "$RACINE"   # racine du chroot : root obligatoire
chown -R depot:depot "$RACINE/configs"
chmod 711 "$RACINE/configs"                      # cpe lit un fichier de nom connu, sans lister
find "$RACINE/configs" -type f -exec chmod 644 {} +

# ---------------------------------------------------------------- 4. SSH
info "Serveur SSH : règles des comptes cpe et depot"
cat > /etc/ssh/sshd_config.d/10-provisioning.conf <<CONF
# Routeurs clients : lecture seule, mot de passe
Match User cpe
    ChrootDirectory $RACINE
    ForceCommand internal-sftp -R
    PasswordAuthentication yes
    AllowTcpForwarding no
    AllowAgentForwarding no
    X11Forwarding no
    PermitTunnel no

# Serveur web : dépôt des fichiers, clé uniquement
Match User depot
    ChrootDirectory $RACINE
    ForceCommand internal-sftp -d /configs
    AuthenticationMethods publickey
    PasswordAuthentication no
    AllowTcpForwarding no
    AllowAgentForwarding no
    X11Forwarding no
    PermitTunnel no
CONF
mkdir -p /run/sshd
sshd -t || erreur "configuration SSH invalide."
systemctl reload ssh 2>/dev/null || systemctl restart ssh

# ---------------------------------------------------------------- 5. ancien compte
if id provsync >/dev/null 2>&1; then
    info "Suppression du compte provsync et de sa clé"
    userdel -r provsync 2>/dev/null || userdel provsync
fi

info "Terminé. Fichiers présents :"
ls -l "$RACINE/configs"
echo "Suite : configurer le montage sur le serveur web (voir la documentation)."
