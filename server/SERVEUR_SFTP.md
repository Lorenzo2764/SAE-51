# SAE-51 : serveur SFTP de provisioning

## 1. Rôle
Le serveur SFTP (192.168.0.4) distribue à chaque routeur client son fichier de configuration `.rsc`.
Le routeur ne reçoit que des fichiers générés par le serveur web.

```
Portail / admin web (192.168.0.3)  --écrit-->  /srv/provisioning/configs/<MAC>.rsc
        ^  rsync sur SSH (compte export), toutes les 30 s
Serveur SFTP (192.168.0.4)                     /srv/sftp/configs/<MAC>.rsc
        ^  SFTP (compte cpe), toutes les minutes
Routeur client  --> sftp.operateur.lab (203.0.113.1:22) --> routeur FAI --> 192.168.0.4:22
```

## 2. Prérequis
- Deux VM Ubuntu 24.04 : web (192.168.0.3) avec le portail installé, et SFTP.
- Routeur FAI allumé avec `routeros/ConfRouteurFAI.rsc` (passerelle 192.168.0.254, DHCP relay,
  redirection TCP 22 vers 192.168.0.4, redirection UDP 53 vers le DNS).
- DNS : `sftp.operateur.lab` pointe vers 203.0.113.1.
- La VM SFTP est sur le réseau interne privé.
- Le DHCP (Kea) fonctionne et la MAC du routeur client est enregistrée dans l'administration.

## 3. Installation
Le même script sert aux deux VM. Il faut commencer par la VM web.

| Étape | Machine | Commande |
|---|---|---|
| 1 | VM web | `sudo bash installer_sftp.sh web` |
| 2 | VM SFTP | `sudo bash installer_sftp.sh` |
| 3 | Routeur client | importer `routeur_client.rsc` |

Mots de passe demandés : `export` (étape 1, redemandé à l'étape 2) et `cpe` (étape 2).
Faire l'étape 2 depuis la console de la VM : le changement d'IP coupe une session SSH.
Le script peut être relancé ; le mot de passe `cpe` est alors redéfini.

### Options
| Variable | Défaut | Effet |
|---|---|---|
| `SANS_RESEAU=1` | non | garde la configuration réseau actuelle |
| `INTERFACE` | détectée (1re en*/eth*) | interface à configurer |
| `SFTP_IP`, `MASQUE`, `PASSERELLE` | 192.168.0.4, 24, 192.168.0.254 | adressage |
| `DNS_PAQUETS` | 1.1.1.1 | DNS utilisé par la VM |
| `WEB_IP`, `DOSSIER_WEB` | 192.168.0.3, /srv/provisioning/configs | source des fichiers |
| `NOM_SFTP`, `DNS_OPERATEUR` | sftp.operateur.lab, 203.0.113.1 | valeurs mises dans le routeur client |

Exemple : `sudo INTERFACE=ens18 bash installer_sftp.sh`

### Routeur client
Partir d'un routeur vierge (`/system reset-configuration no-defaults=yes`), mettre un mot de passe
admin, déposer `routeur_client.rsc` (glisser-déposer dans WinBox/WebFig), puis :

    /import file-name=routeur_client.rsc

Supprimer ensuite le fichier : `/file remove routeur_client.rsc`.

## 4. Ce que le script configure sur la VM SFTP
| Élément | Détail |
|---|---|
| `/etc/netplan/99-sae51.yaml` | IP fixe ; les anciens fichiers vont dans `/etc/netplan/sauvegarde-*` |
| `/etc/cloud/cloud.cfg.d/99-sae51-reseau.cfg` | empêche cloud-init de réécrire le réseau |
| paquets | openssh-server, rsync, sudo |
| compte `cpe` | routeurs clients : SFTP seul, lecture seule, sans shell |
| compte `provsync` | copie les fichiers ; clé SSH dans `/var/lib/provsync/.ssh` |
| `/srv/sftp` | root, 755 : racine du chroot |
| `/srv/sftp/configs` | provsync, 711 : lecture par nom exact, pas de listing |
| `/etc/ssh/sshd_config.d/10-provisioning.conf` | restrictions du compte `cpe` |
| `provsync.service` / `provsync.timer` | `rsync --delete` toutes les 30 s |

Sur la VM web : openssh-server, rsync et le compte `export`.

## 5. Fonctionnement du routeur client
- Le nom du fichier est la MAC d'ether1 sans `:`, en majuscules (`080027AABB01.rsc`).
- Le script `provisioning` s'exécute au démarrage puis chaque minute.
- Le fichier est importé s'il diffère du dernier importé, et une fois après chaque redémarrage.
- Une entrée DNS de type FWD garde `operateur.lab` résolu par le DNS de l'opérateur.

## 6. Vérifications
VM SFTP :

    ip a
    systemctl status ssh provsync.timer
    journalctl -u provsync -n 20
    ls -l /srv/sftp/configs

Test depuis une machine du réseau privé (remplacer le nom du fichier) :

    sftp cpe@192.168.0.4
    sftp> get /configs/080027AABB01.rsc

Routeur client :

    /ip dhcp-client print
    :put [:resolve sftp.operateur.lab]
    /system script run provisioning
    /log print where message~"provisioning"

## 7. Dépannage
| Symptôme | Cause probable |
|---|---|
| apt échoue | routeur FAI éteint, VM sur le mauvais réseau, mauvaise interface |
| « VM web injoignable » | étape 1 non faite, ou VM web éteinte |
| « première copie impossible » | `/srv/provisioning/configs` absent sur la VM web |
| Pas d'IP sur le routeur client | MAC non enregistrée, Kea ou relais DHCP arrêté |
| Nom non résolu | DNS arrêté ou redirection UDP 53 absente |
| Échec du téléchargement | mot de passe, redirection TCP 22, ou fichier `<MAC>.rsc` absent |
| Échec de l'import | lancer `/import file-name=recu.rsc` à la main pour lire l'erreur |

## 8. Sécurité et limites
- La MAC n'est pas un secret et le compte `cpe` est commun : un client qui devine la MAC d'un autre
  peut lire son fichier.
- Le mot de passe `cpe` est en clair dans le script du routeur client.
- Le routeur client ne vérifie pas la clé SSH du serveur.
- Le port 22 de la VM SFTP est accessible depuis le réseau clients, pour tous ses comptes :
  utiliser des mots de passe forts.
- Le script généré n'ajoute pas de pare-feu sur le routeur client.
- La redirection TCP 5432 du routeur FAI expose la base sans nécessité. La retirer :
  `/ip firewall nat remove [find comment="Redirection serveur BDD"]`
- Ne jamais publier `routeur_client.rsc` : l'ajouter au `.gitignore`.

## 9. Ce qui a été testé
Testé sur Ubuntu 24.04 en bac à sable, VM web et SFTP simulées sur une seule machine :
création des comptes, échange de clé, copie et suppression des fichiers, relance du script,
téléchargement par `cpe`, refus du listing, de l'écriture, de la suppression et du shell.

Non testé : configuration réseau (netplan), installation des paquets par le script, unités systemd
sous un vrai systemd, script RouterOS et traversée du routeur FAI.
