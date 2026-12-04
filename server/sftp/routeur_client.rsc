# Configuration de depart du routeur client (ether1 = vers le FAI, ether2 = LAN).
# CONTIENT UN MOT DE PASSE : ne pas publier sur GitHub.
:if ([:len [/ip dhcp-client find interface=ether1]] = 0) do={
    /ip dhcp-client add interface=ether1 disabled=no
}
# operateur.lab reste resolu par le DNS de l'operateur, quels que soient les DNS du client
/ip dns static remove [find comment="bootstrap"]
/ip dns static add type=FWD name=operateur.lab match-subdomain=yes forward-to=203.0.113.1 comment="bootstrap"
/system scheduler remove [find name="provisioning"]
/system script remove [find name="provisioning"]

/system script add name=provisioning source={
    :global provDernier
    :local mdp "12345678"
    :local serveur "sftp.operateur.lab"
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
