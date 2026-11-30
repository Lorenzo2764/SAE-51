09/11/2026

Sous docker (images à préciser encore)


Architecture complète:

Base de données PostgreSQL : routeurs autorisés (MAC, nom, paramètres de config).

Serveur web FastAPI/SQLAlchemy : gère les routeurs en base et génère les .rsc via formulaire.

Kea : DHCP, lit les réservations en base.

Serveur DNS : résout provisioning.operateur.lab vers le serveur SFTP. Kea l’annonce aux clients dans les options DHCP (option 6), donc le CPE n’a aucune IP en dur dans sa conf minimale.

Serveur SFTP : sert les .rsc via un volume partagé avec le serveur web. (Vol partagé ? A voir avec le prof)

Routeur de collecte : relais DHCP entre le CPE et Kea.

CPE : conf minimale (client DHCP, nom DNS du serveur, clé SFTP).


10/11/2026

EN FAIT NON

On part sur des VM avec plus ou moins la même architecture

Question pour le prof (Comment sont retrouvés les fichiers de conf ? La déduction par la MAC est-elle bonne ? Risque de sécu ?)

MDP des rôles contenus en var d'env ?


11/11/2026

La BDD est presque prête, tous les fichiers de conf et dump SQL sont déposés. Il manque cependant les triggers à faire avec Kea pour l'autorisation DHCP

DNS prêt bien qu'il pourrait être poussé si on a le temps (Faire un 2e DNS qui en sera un de récursion pour permettre en théorie d'aller résoudre des noms d'autres domaines)


18/11/2026 - 20/11/2026

Le DNS a été modifié pour qu'il sert au public et non au réseau interne.

Le routeur FAI a été créé avec 3 interfaces: une pour le réseau privé contenant les serveurs, une contenant l'IP publique sur laquelle le routeur client sera rattaché et une d'administration (réseau privé hôte).

Deux particularités sur le routeur: le DHCP-relay et la redirection de port pour le DNS et SFTP.

Conf du DHCP fonctionnelle bien que limitée au lab (un seul pool utilisant des adresses IP de documentation)

Tables de Kea importées sur la BDD et trigger de la BDD fait.

DHCP ET BDD FONCTIONNELS AVEC OU SANS IP FIXE, AUTH PAR MAC FONCTIONNELLE ÉGALEMENT (Si la mac n'est pas renseigné, on a pas d'IP).

Reste serveur web et sftp à faire puis le routeur client


25/10/2026 - 27/10/2026

Création du serveur web et ajout des hash dans la BDD pour permettre au clients de se connecter via https://portail.operateur.lab

Le site admin permettant d'ajouter les routeurs est accessible depuis l'intranet uniquement sur le port 8443.

Server sous apache via deux vhosts écoutant sur les ports 8000 (port 443 redirigé sur lui via routeur) et 8443 puis redirigant sur les services de fastapi en localhost.

Formulaire permettant de générer des confs pour routerOS (limitation à préciser dans le rapport). L'IP fixe peut être changé n'importe comment mais faut partir du principe que c'est facturé derrière.
