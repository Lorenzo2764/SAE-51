import re

from conftest import jeton


def test_plus_de_creation_de_compte(admin):
    """Les comptes clients sont gérés par le service clientèle : aucune route ne les crée."""
    assert admin.get("/clients").status_code == 404
    assert admin.post("/clients", data={"prenom": "A"}).status_code in (403, 404, 405)


def test_csrf_admin(admin):
    admin.get("/routeurs")
    assert admin.post("/routeurs", data={"mac": "08:00:27:aa:bb:01", "id_client": "1"}).status_code == 403
    assert admin.post("/routeurs/1/supprimer", data={}).status_code == 403


def test_creer_routeur_ecrit_le_fichier(admin, dossier_configs):
    t = jeton(admin, "/routeurs")
    r = admin.post("/routeurs", data={"csrf_token": t, "mac": "08-00-27-AA-BB-03", "attribuer_ip": "1", "id_client": "3"})
    assert r.status_code == 303
    assert (dossier_configs / "080027AABB03.rsc").exists()
    assert "08:00:27:aa:bb:03" in admin.get("/routeurs").text


def test_routeur_invalide_ou_doublon(admin, creer_routeur):
    creer_routeur("08:00:27:aa:bb:01", ip_fixe="203.0.113.20")
    t = jeton(admin, "/routeurs")
    for donnees, champ in ((dict(mac="08:00:27:aa:bb:01", id_client="1"), "mac"),
                           (dict(mac="zz", id_client="1"), "mac"),
                           (dict(mac="08:00:27:aa:bb:09", id_client="9999"), "id_client"),
                           (dict(mac="08:00:27:aa:bb:09", id_client=""), "id_client")):
        r = admin.post("/routeurs", data=dict(donnees, csrf_token=t))
        assert r.status_code == 422 and f'id="{champ}-erreur"' in r.text, (donnees, r.status_code)


def test_modifier_mac_deplace_le_fichier(admin, creer_routeur, dossier_configs):
    creer_routeur("08:00:27:aa:bb:01")
    from sqlalchemy import text
    from commun.db import moteur
    with moteur().connect() as c:
        i = c.execute(text("select id from provisioning")).scalar()
    t = jeton(admin, f"/routeurs/{i}/modifier")
    r = admin.post(f"/routeurs/{i}/modifier", data={"csrf_token": t, "mac": "08:00:27:aa:bb:77", "ip_fixe": "", "id_client": "2"})
    assert r.status_code == 303
    assert (dossier_configs / "080027AABB77.rsc").exists() and not (dossier_configs / "080027AABB01.rsc").exists()


def test_supprimer_routeur_supprime_fichier(admin, creer_routeur, dossier_configs):
    creer_routeur("08:00:27:aa:bb:01")
    from sqlalchemy import text
    from commun.db import moteur
    with moteur().connect() as c:
        i = c.execute(text("select id from provisioning")).scalar()
    t = jeton(admin, "/routeurs")
    assert admin.post(f"/routeurs/{i}/supprimer", data={"csrf_token": t}).status_code == 303
    assert not list(dossier_configs.glob("*.rsc"))
    assert admin.get(f"/routeurs/{i}/modifier").status_code == 404


def test_pages(admin):
    r = admin.get("/routeurs")
    assert r.status_code == 200 and "Intranet" in r.text and "/clients" not in r.text


def test_changement_de_mac_conserve_la_config_du_client(admin, portail, creer_routeur, dossier_configs):
    from conftest import connecter
    from sqlalchemy import text
    from commun.db import moteur
    creer_routeur("08:00:27:aa:bb:01", id_client=1)
    with moteur().connect() as c:
        i = c.execute(text("select id from provisioning")).scalar()
    connecter(portail)
    t = jeton(portail, f"/routeurs/{i}/configuration")
    portail.post(f"/routeurs/{i}/configuration", data={"csrf_token": t, "hostname": "maison-lea", "lan_cidr": "192.168.88.1/24",
                 "dhcp_actif": "1", "dhcp_debut": "192.168.88.10", "dhcp_fin": "192.168.88.20", "nat_actif": "1"})
    ta = jeton(admin, f"/routeurs/{i}/modifier")
    admin.post(f"/routeurs/{i}/modifier", data={"csrf_token": ta, "mac": "08:00:27:aa:bb:77", "ip_fixe": "", "id_client": "1"})
    nouveau = (dossier_configs / "080027AABB77.rsc").read_text()
    assert "name=maison-lea" in nouveau and "08:00:27:aa:bb:77" in nouveau and "aa:bb:01" not in nouveau


def _ip_de(mac):
    from sqlalchemy import text
    from commun.db import moteur
    with moteur().connect() as c:
        return c.execute(text("select host(ip_fixe) from provisioning where mac=:m"), {"m": mac}).scalar()


def _id_de(mac):
    from sqlalchemy import text
    from commun.db import moteur
    with moteur().connect() as c:
        return c.execute(text("select id from provisioning where mac=:m"), {"m": mac}).scalar()


def test_attribution_automatique_a_la_creation(admin):
    t = jeton(admin, "/routeurs")
    for n, attendu in (("01", "203.0.113.10"), ("02", "203.0.113.11")):
        admin.post("/routeurs", data={"csrf_token": t, "mac": f"08:00:27:aa:bb:{n}", "attribuer_ip": "1", "id_client": "1"})
        assert _ip_de(f"08:00:27:aa:bb:{n}") == attendu
    admin.post("/routeurs", data={"csrf_token": t, "mac": "08:00:27:aa:bb:03", "id_client": "1"})
    assert _ip_de("08:00:27:aa:bb:03") is None


def test_attribuer_et_liberer_depuis_admin(admin, creer_routeur):
    creer_routeur("08:00:27:aa:bb:01", ip_fixe="203.0.113.10")      # occupe la première adresse
    creer_routeur("08:00:27:aa:bb:02")
    i = _id_de("08:00:27:aa:bb:02")
    t = jeton(admin, f"/routeurs/{i}/modifier")
    assert admin.post(f"/routeurs/{i}/ip-fixe/attribuer", data={"csrf_token": t}).status_code == 303
    assert _ip_de("08:00:27:aa:bb:02") == "203.0.113.11"
    admin.post(f"/routeurs/{i}/ip-fixe/attribuer", data={"csrf_token": t})        # déjà attribuée : inchangée
    assert _ip_de("08:00:27:aa:bb:02") == "203.0.113.11"
    assert admin.post(f"/routeurs/{i}/ip-fixe/liberer", data={"csrf_token": t}).status_code == 303
    assert _ip_de("08:00:27:aa:bb:02") is None
    assert admin.post(f"/routeurs/{i}/ip-fixe/attribuer", data={}).status_code == 403   # CSRF


def test_modifier_ne_touche_pas_a_l_ip(admin, creer_routeur):
    creer_routeur("08:00:27:aa:bb:01", ip_fixe="203.0.113.40")
    i = _id_de("08:00:27:aa:bb:01")
    t = jeton(admin, f"/routeurs/{i}/modifier")
    admin.post(f"/routeurs/{i}/modifier", data={"csrf_token": t, "mac": "08:00:27:aa:bb:01", "ip_fixe": "203.0.113.50", "id_client": "2"})
    assert _ip_de("08:00:27:aa:bb:01") == "203.0.113.40"


def test_pool_epuise(admin, creer_routeur):
    from sqlalchemy import text
    from commun.db import moteur
    creer_routeur("08:00:27:aa:bb:01")
    i = _id_de("08:00:27:aa:bb:01")
    with moteur().begin() as c:     # remplit tout le pool avec des routeurs fictifs
        for n in range(10, 100):
            c.execute(text("INSERT INTO provisioning (mac, ip_fixe, id_client) VALUES (:m, :ip, 1)"),
                      {"m": f"02:00:00:00:00:{n:02x}", "ip": f"203.0.113.{n}"})
    t = jeton(admin, f"/routeurs/{i}/modifier")
    admin.post(f"/routeurs/{i}/ip-fixe/attribuer", data={"csrf_token": t})
    assert _ip_de("08:00:27:aa:bb:01") is None
    assert "Aucune adresse IP fixe" in admin.get(f"/routeurs/{i}/modifier").text
