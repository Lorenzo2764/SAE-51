# =============================================================================
# Configuration minimale du routeur client (ether1 = vers le FAI, ether2 = LAN)
# AVANT import : remplacer CHANGE_MOI par le mot de passe du compte cpe.
# CONTIENT UN MOT DE PASSE : ne pas publier rempli sur GitHub.
#
# Fonctionnement :
#   - au bail DHCP sur ether1, puis toutes les 10 min, le script "provisioning" s'exécute
#   - il ne contacte le serveur SFTP que si le client DHCP d'ether1 est "bound"
#   - après un import réussi, il crée le fichier provisioning-ok.txt : c'est la mémoire
#     du routeur (conservée au redémarrage). Tant qu'il existe, plus rien n'est téléchargé.
#   - pour refaire le provisioning : /file remove provisioning-ok.txt
# =============================================================================

:if ([:len [/ip dhcp-client find interface=ether1]] = 0) do={
    /ip dhcp-client add interface=ether1 disabled=no
}
# Dès l'obtention du bail, lance le provisioning sans attendre le prochain passage
/ip dhcp-client set [find interface=ether1] script=":if (\$bound = 1) do={ :execute script=\"/system script run provisioning\" }"

# operateur.lab reste résolu par le DNS de l'opérateur, quels que soient les DNS du client
/ip dns static remove [find comment="bootstrap"]
/ip dns static add type=FWD name=operateur.lab match-subdomain=yes forward-to=203.0.113.1 comment="bootstrap"

/system scheduler remove [find name="provisioning"]
/system script remove [find name="provisioning"]

/system script add name=provisioning source={
    :local mdp "CHANGE_MOI"
    :local serveur "provisioning.operateur.lab"
    :local drapeau "provisioning-ok.txt"

    :local client [/ip dhcp-client find interface=ether1]
    :local etat "absent"
    :if ([:len $client] > 0) do={ :set etat [/ip dhcp-client get $client status] }

    :if ([:len [/file find name=$drapeau]] > 0) do={
        # Configuration déjà reçue : rien à faire
    } else={
        :if ([:len [/system script job find where script="provisioning"]] > 1) do={
            # Une autre exécution est déjà en cours (bail DHCP + planificateur)
        } else={
            :if ($etat != "bound") do={
                :log info ("provisioning : pas de bail DHCP sur ether1 (" . $etat . "), nouvel essai dans 10 min")
            } else={
                :local mac [/interface ethernet get [find default-name=ether1] mac-address]
                :local nom ""
                :for i from=0 to=([:len $mac] - 1) do={
                    :local c [:pick $mac $i ($i + 1)]
                    :if ($c != ":") do={ :set nom ($nom . $c) }
                }
                :local url ("sftp://" . $serveur . "/configs/" . $nom . ".rsc")
                :do {
                    /tool fetch url=$url user=cpe password=$mdp dst-path="recu.rsc"
                    :delay 1s
                    /import file-name=recu.rsc
                    /file add name=$drapeau contents=("configuration " . $nom . " recue le " . [/system clock get date] . " " . [/system clock get time])
                    :log info "provisioning : configuration appliquee"
                } on-error={
                    :log warning "provisioning : echec du telechargement ou de l'import, nouvel essai dans 10 min"
                }
                :do { /file remove [find name="recu.rsc"] } on-error={}
            }
        }
    }
}

/system scheduler add name=provisioning start-time=startup interval=10m on-event="/system script run provisioning"
