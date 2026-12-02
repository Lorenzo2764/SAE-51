#!/usr/bin/env bash
# =============================================================================
# SAE-51 : installation complete du serveur SFTP (Ubuntu 24.04)
#
#   sudo bash installer_sftp.sh web      sur la VM web  192.168.0.3 (a faire en 1er)
#   sudo bash installer_sftp.sh          sur la VM SFTP 192.168.0.4
#
# Relancable sans risque. Aucun mot de passe n'est ecrit dans ce fichier.
# Options (variables d'environnement) :
#   SANS_RESEAU=1   ne pas toucher a la configuration reseau
#   INTERFACE=...   interface reseau a configurer (detectee sinon)
#   CPE_MDP=...     mot de passe du compte cpe (demande sinon)
# =============================================================================
set -euo pipefail

# ---------------------------------------------------------------- parametres
SFTP_IP="${SFTP_IP:-192.168.0.4}"
MASQUE="${MASQUE:-24}"
PASSERELLE="${PASSERELLE:-192.168.0.254}"
DNS_PAQUETS="${DNS_PAQUETS:-1.1.1.1}"          # pour apt uniquement
WEB_IP="${WEB_IP:-192.168.0.3}"
DOSSIER_WEB="${DOSSIER_WEB:-/srv/provisioning/configs}"
NOM_SFTP="${NOM_SFTP:-sftp.operateur.lab}"
DNS_OPERATEUR="${DNS_OPERATEUR:-203.0.113.1}"
RACINE=/srv/sftp
CLE=/var/lib/provsync/.ssh/id_ed25519

info()   { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
erreur() { printf '\033[1;31mERREUR : %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || erreur "lance ce script avec sudo."

paquets() {   # n'appelle apt que s'il manque quelque chose
    local manquants=() p
    for p in "$@"; do
        dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q "ok installed" || manquants+=("$p")
    done
    [ "${#manquants[@]}" -eq 0 ] && return 0
    info "Installation de : ${manquants[*]}"
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y "${manquants[@]}"
}

# ================================================================ VM web
preparer_web() {
    paquets openssh-server rsync
    info "Compte export (lecture des configurations)"
    id export >/dev/null 2>&1 || useradd --create-home --shell /bin/bash export
    echo "Choisis le mot de passe du compte export (demande ensuite sur la VM SFTP) :"
    passwd export
    systemctl enable --now ssh
    [ -d "$DOSSIER_WEB" ] || echo "ATTENTION : $DOSSIER_WEB n'existe pas encore. Installe le serveur web."
    info "VM web prete. Lance maintenant le script sur la VM SFTP."
}

# ================================================================ VM SFTP
configurer_reseau() {
    [ "${SANS_RESEAU:-0}" = 1 ] && return 0
    local itf="${INTERFACE:-}"
    [ -n "$itf" ] || itf=$(ip -o link show | awk -F': ' '$2 ~ /^(en|eth)/ {print $2; exit}')
    [ -n "$itf" ] || erreur "interface reseau introuvable, precise INTERFACE=..."

    info "Reseau : $itf en $SFTP_IP/$MASQUE, passerelle $PASSERELLE"
    echo "La VM doit etre sur le reseau interne et le routeur FAI allume."
    echo "En SSH, la connexion sera coupee : utilise la console de la VM."
    local rep; read -r -p "Appliquer cette configuration ? [o/N] " rep
    [ "$rep" = o ] || erreur "annule. Relance avec SANS_RESEAU=1 pour garder le reseau actuel."

    # Les anciens fichiers netplan sont mis de cote, sinon leurs reglages s'ajoutent
    local sauvegarde f
    sauvegarde="/etc/netplan/sauvegarde-$(date +%Y%m%d-%H%M%S)"
    mkdir -p "$sauvegarde"
    for f in /etc/netplan/*.yaml; do [ -e "$f" ] && mv "$f" "$sauvegarde/"; done
    if [ -d /etc/cloud/cloud.cfg.d ]; then
        echo "network: {config: disabled}" > /etc/cloud/cloud.cfg.d/99-sae51-reseau.cfg
    fi
    cat > /etc/netplan/99-sae51.yaml <<CONF
network:
  version: 2
  ethernets:
    $itf:
      dhcp4: false
      addresses: [$SFTP_IP/$MASQUE]
      routes:
        - to: default
          via: $PASSERELLE
      nameservers:
        addresses: [$DNS_PAQUETS]
CONF
    chmod 600 /etc/netplan/99-sae51.yaml
    netplan apply
    sleep 5
}

demander_mdp() {
    if [ -z "${CPE_MDP:-}" ]; then
        local confirmation
        read -r -s -p "Mot de passe du compte cpe (routeurs clients) : " CPE_MDP; echo
        read -r -s -p "Confirmation : " confirmation; echo
        [ "$CPE_MDP" = "$confirmation" ] || erreur "les deux saisies different."
    fi
    # Jeu de caracteres limite : le mot de passe est recopie dans un script RouterOS
    [[ "$CPE_MDP" =~ ^[A-Za-z0-9_.-]{8,64}$ ]] \
        || erreur "8 a 64 caracteres parmi : lettres, chiffres, _ . -"
}

configurer_comptes() {
    info "Comptes et dossiers"
    id cpe >/dev/null 2>&1 || useradd --no-create-home --home-dir / --shell /usr/sbin/nologin cpe
    id provsync >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/provsync --shell /usr/sbin/nologin provsync
    echo "cpe:$CPE_MDP" | chpasswd
    # La racine du chroot appartient a root. configs en 0711 : cpe lit un fichier dont
    # il connait le nom mais ne peut pas lister le dossier.
    install -d -o root -g root -m 755 "$RACINE"
    install -d -o provsync -g provsync -m 711 "$RACINE/configs"
    install -d -o provsync -g provsync -m 700 /var/lib/provsync/.ssh
}

configurer_ssh() {
    info "Serveur SSH : cpe limite au SFTP en lecture seule"
    cat > /etc/ssh/sshd_config.d/10-provisioning.conf <<CONF
Match User cpe
    ChrootDirectory $RACINE
    ForceCommand internal-sftp -R
    PasswordAuthentication yes
    AllowTcpForwarding no
    AllowAgentForwarding no
    X11Forwarding no
    PermitTunnel no
CONF
    mkdir -p /run/sshd
    sshd -t || erreur "configuration SSH invalide."
    systemctl enable ssh
    systemctl restart ssh
}

configurer_synchro() {
    info "Synchronisation depuis la VM web ($WEB_IP)"
    [ -f "$CLE" ] || sudo -H -u provsync ssh-keygen -q -t ed25519 -N '' -f "$CLE"
    local essai=(sudo -H -u provsync ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=accept-new "export@$WEB_IP" true)
    if ! "${essai[@]}" 2>/dev/null; then
        echo "Mot de passe du compte export de la VM web :"
        sudo -H -u provsync ssh-copy-id -i "$CLE.pub" -o StrictHostKeyChecking=accept-new "export@$WEB_IP" \
            || erreur "VM web injoignable. As-tu lance 'installer_sftp.sh web' dessus ?"
    fi

    cat > /etc/systemd/system/provsync.service <<CONF
[Unit]
Description=Copie des configurations depuis la VM web
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=provsync
ExecStart=/usr/bin/rsync -rt --delete --chmod=F644 --include=[!.]*.rsc --exclude=* -e "ssh -o BatchMode=yes -o ConnectTimeout=10" export@$WEB_IP:$DOSSIER_WEB/ $RACINE/configs/
CONF
    cat > /etc/systemd/system/provsync.timer <<'CONF'
[Unit]
Description=Synchronisation des configurations toutes les 30 s

[Timer]
OnBootSec=20s
OnUnitActiveSec=30s
AccuracySec=1s

[Install]
WantedBy=timers.target
CONF
    systemctl daemon-reload
    systemctl enable --now provsync.timer
    systemctl start provsync.service \
        || erreur "premiere copie impossible : verifie que $DOSSIER_WEB existe sur la VM web (journalctl -u provsync)."
}

generer_routeur_client() {
    local sortie="$PWD/routeur_client.rsc"
    info "Generation de $sortie"
    ( umask 077; {
        cat <<CONF
# Configuration de depart du routeur client (ether1 = vers le FAI, ether2 = LAN).
# CONTIENT UN MOT DE PASSE : ne pas publier sur GitHub.
:if ([:len [/ip dhcp-client find interface=ether1]] = 0) do={
    /ip dhcp-client add interface=ether1 disabled=no
}
# operateur.lab reste resolu par le DNS de l'operateur, quels que soient les DNS du client
/ip dns static remove [find comment="bootstrap"]
/ip dns static add type=FWD name=operateur.lab match-subdomain=yes forward-to=$DNS_OPERATEUR comment="bootstrap"
/system scheduler remove [find name="provisioning"]
/system script remove [find name="provisioning"]

/system script add name=provisioning source={
    :global provDernier
    :local mdp "$CPE_MDP"
    :local serveur "$NOM_SFTP"
CONF
        cat <<'CONF'
    :local mac [/interface ethernet get [find default-name=ether1] mac-address]
    :local nom ""
    :for i from=0 to=([:len $mac] - 1) do={
        :local c [:pick $mac $i ($i + 1)]
        :if ($c != ":") do={ :set nom ($nom . $c) }
    }
    :local source ("sftp://" . $serveur . "/configs/" . $nom . ".rsc")
    :do {
        /tool fetch url=$source user=cpe password=$mdp dst-path="recu.rsc"
        :delay 2s
        :local contenu [/file get [find name="recu.rsc"] contents]
        :if ([:len $contenu] > 0 && $contenu != $provDernier) do={
            /import file-name=recu.rsc
            :set provDernier $contenu
            :log info "provisioning : configuration appliquee"
        }
    } on-error={ :log warning "provisioning : echec du telechargement ou de l'import" }
}

/system scheduler add name=provisioning start-time=startup interval=1m on-event="/system script run provisioning"
CONF
    } > "$sortie" )
    chmod 600 "$sortie"
    [ -n "${SUDO_USER:-}" ] && chown "$SUDO_USER" "$sortie"
    return 0
}

installer_sftp() {
    configurer_reseau
    paquets openssh-server rsync sudo
    demander_mdp
    configurer_comptes
    configurer_ssh
    generer_routeur_client
    configurer_synchro
    info "Termine. Fichiers disponibles :"
    ls -l "$RACINE/configs"
    echo "Reste a faire : importer routeur_client.rsc dans le routeur client."
}

case "${1:-sftp}" in
    sftp) installer_sftp ;;
    web)  preparer_web ;;
    *)    erreur "usage : sudo bash installer_sftp.sh [sftp|web]" ;;
esac
