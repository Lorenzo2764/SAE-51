"""Administration (intranet) : routeurs autorisés (les comptes clients viennent du service clientèle).

Ce service n'a PAS d'authentification applicative : il ne doit être joignable que depuis
l'intranet de l'opérateur (écoute sur 127.0.0.1, vhost Apache restreint par adresse IP, jamais
exposé par la redirection de ports du routeur FAI). Voir deploy/apache-admin.conf.

Lancement : uvicorn admin.main:app --host 127.0.0.1 --port 8002 --proxy-headers
"""
from pathlib import Path

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from commun import erreurs as erreurs_html
from commun import validation as v
from commun.config_routeur import config_par_defaut, deplacer_fichier, ecrire_fichier, generer_rsc, supprimer_fichier
from commun.db import Client, Routeur, session_bdd
from commun.ip_pool import attribuer
from commun.parametres import parametres
from commun.securite import EntetesSecurite, jeton_csrf, verifier_csrf

RACINE = Path(__file__).resolve().parent.parent
P = parametres()
PLAGE_TEXTE = f"{P.ip_fixe_debut} à {P.ip_fixe_fin}"

app = FastAPI(title="Administration", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(EntetesSecurite)
app.add_middleware(SessionMiddleware, secret_key=P.secret_session + "-admin", session_cookie="admin_session",
                   max_age=P.duree_session, same_site="strict", https_only=P.cookie_securise)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=P.hotes_autorises)
app.mount("/static", StaticFiles(directory=RACINE / "static"), name="static")
modeles = Jinja2Templates(directory=RACINE / "templates")
erreurs_html.installer(app, modeles, "admin")


def rendre(request: Request, gabarit: str, contexte: dict | None = None, statut: int = 200):
    contexte = dict(contexte or {})
    contexte["csrf_token"] = jeton_csrf(request)
    contexte["plage_ip_fixe"] = PLAGE_TEXTE
    contexte.setdefault("messages", request.session.pop("flash", []))
    return modeles.TemplateResponse(request, gabarit, contexte, status_code=statut)


def flash(request: Request, categorie: str, texte: str) -> None:
    request.session.setdefault("flash", []).append({"categorie": categorie, "texte": texte})


def _liste_routeurs(bdd: Session) -> list[dict]:
    lignes = bdd.execute(select(Routeur, Client).join(Client, Client.id == Routeur.id_client)
                         .order_by(Routeur.id)).all()
    return [{"id": r.id, "mac": r.mac, "ip_fixe": r.ip_fixe, "id_client": c.id, "client_nom": c.nom,
             "client_prenom": c.prenom, "client_email": c.email} for r, c in lignes]


def _clients_pour_liste(bdd: Session) -> list[dict]:
    """Clients proposés dans la liste déroulante (leurs comptes sont gérés ailleurs)."""
    clients = bdd.scalars(select(Client).order_by(Client.nom, Client.prenom)).all()
    return [{"id": c.id, "nom": c.nom, "prenom": c.prenom, "email": c.email} for c in clients]


def _nom_contrainte(e: IntegrityError) -> str:
    diag = getattr(e.orig, "diag", None)
    return (getattr(diag, "constraint_name", "") or "") if diag else ""


# ---------------------------------------------------------------- routeurs
@app.get("/")
def accueil():
    return RedirectResponse("/routeurs", status_code=303)


@app.get("/routeurs")
def page_routeurs(request: Request, bdd: Session = Depends(session_bdd)):
    return rendre(request, "admin/routeurs.html", {"page_active": "routeurs", "routeurs": _liste_routeurs(bdd),
                                                  "clients": _clients_pour_liste(bdd)})


def _valider_routeur(bdd: Session, mac: str, id_client: str,
                     routeur_id: int | None = None) -> tuple[dict, dict]:
    """Renvoie (valeurs normalisées, erreurs par champ)."""
    valeurs: dict = {}
    erreurs: dict[str, str] = {}
    for champ, fonction, args in (("mac", v.mac, (mac,)),):
        try:
            valeurs[champ] = fonction(*args)
        except v.ErreurSaisie as e:
            erreurs[champ] = str(e)
    client = bdd.get(Client, int(id_client)) if id_client.isdigit() else None
    if client is None:
        erreurs["id_client"] = "Choisissez un client."
    else:
        valeurs["id_client"] = client.id
    if "mac" in valeurs:
        autre = bdd.scalar(select(Routeur).where(Routeur.mac == valeurs["mac"], Routeur.id != (routeur_id or 0)))
        if autre:
            erreurs["mac"] = "Cette adresse MAC est déjà enregistrée."
    return valeurs, erreurs


def _erreur_integrite(e: IntegrityError) -> dict[str, str]:
    nom = _nom_contrainte(e)
    if "mac" in nom:
        return {"mac": "Cette adresse MAC est déjà enregistrée."}
    if "ip_fixe" in nom:
        return {"ip_fixe": "Cette adresse est déjà attribuée à un autre routeur."}
    raise e


@app.post("/routeurs", dependencies=[Depends(verifier_csrf)])
def creer_routeur(request: Request, mac: str = Form(""), attribuer_ip: str = Form(""), id_client: str = Form(""),
                  bdd: Session = Depends(session_bdd)):
    def echec(erreurs):
        flash(request, "erreur", "Le routeur n'a pas été enregistré : corrigez les champs signalés.")
        return rendre(request, "admin/routeurs.html", {
            "page_active": "routeurs", "routeurs": _liste_routeurs(bdd), "clients": _clients_pour_liste(bdd),
            "formulaire": {"mac": mac, "attribuer_ip": bool(attribuer_ip), "id_client": id_client}, "erreurs": erreurs}, 422)

    valeurs, erreurs = _valider_routeur(bdd, mac, id_client)
    if erreurs:
        return echec(erreurs)
    routeur = Routeur(mac=valeurs["mac"], id_client=valeurs["id_client"])
    pool_vide = False
    try:
        bdd.add(routeur)
        bdd.flush()
        if attribuer_ip:
            pool_vide = attribuer(bdd, routeur) is None
        # Fichier par défaut : le routeur doit trouver sa configuration dès son premier démarrage.
        ecrire_fichier(routeur.mac, generer_rsc(routeur.mac, config_par_defaut(routeur.mac)))
        bdd.commit()
    except IntegrityError as e:
        bdd.rollback()
        return echec(_erreur_integrite(e))
    except OSError:
        bdd.rollback()
        raise HTTPException(status_code=500, detail="Impossible d'écrire le fichier de configuration.") from None
    flash(request, "succes", f"Le routeur {routeur.mac} a été enregistré.")
    if pool_vide:
        flash(request, "erreur", "Aucune IP fixe disponible : le routeur est enregistré en adressage dynamique.")
    return RedirectResponse("/routeurs", status_code=303)


def _routeur(bdd: Session, identifiant: int) -> Routeur:
    routeur = bdd.get(Routeur, identifiant)
    if routeur is None:
        raise HTTPException(status_code=404, detail="Routeur introuvable.")
    return routeur


@app.get("/routeurs/{identifiant}/modifier")
def page_modifier(identifiant: int, request: Request, bdd: Session = Depends(session_bdd)):
    r = _routeur(bdd, identifiant)
    return rendre(request, "admin/routeur_modifier.html", {
        "page_active": "routeurs", "clients": _clients_pour_liste(bdd),
        "routeur": {"id": r.id, "mac": r.mac, "ip_fixe": r.ip_fixe, "id_client": r.id_client}})


@app.post("/routeurs/{identifiant}/modifier", dependencies=[Depends(verifier_csrf)])
def modifier_routeur(identifiant: int, request: Request, mac: str = Form(""),
                     id_client: str = Form(""), bdd: Session = Depends(session_bdd)):
    routeur = _routeur(bdd, identifiant)
    ancienne_mac = routeur.mac

    def echec(erreurs):
        flash(request, "erreur", "Le routeur n'a pas été modifié : corrigez les champs signalés.")
        return rendre(request, "admin/routeur_modifier.html", {
            "page_active": "routeurs", "clients": _clients_pour_liste(bdd), "erreurs": erreurs,
            "routeur": {"id": routeur.id, "mac": mac, "ip_fixe": routeur.ip_fixe, "id_client": id_client}}, 422)

    valeurs, erreurs = _valider_routeur(bdd, mac, id_client, routeur_id=routeur.id)
    if erreurs:
        return echec(erreurs)
    try:
        routeur.mac, routeur.id_client = valeurs["mac"], valeurs["id_client"]
        bdd.flush()
        if ancienne_mac != valeurs["mac"]:
            deplacer_fichier(ancienne_mac, valeurs["mac"])   # le fichier suit la nouvelle MAC
        bdd.commit()
    except IntegrityError as e:
        bdd.rollback()
        return echec(_erreur_integrite(e))
    except OSError:
        bdd.rollback()
        raise HTTPException(status_code=500, detail="Impossible d'écrire le fichier de configuration.") from None
    flash(request, "succes", "Routeur modifié.")
    return RedirectResponse("/routeurs", status_code=303)


@app.post("/routeurs/{identifiant}/ip-fixe/attribuer", dependencies=[Depends(verifier_csrf)])
def obtenir_ip_fixe(identifiant: int, request: Request, bdd: Session = Depends(session_bdd)):
    routeur = _routeur(bdd, identifiant)
    if routeur.ip_fixe:
        flash(request, "info", f"Ce routeur a déjà une IP fixe : {routeur.ip_fixe}.")
    else:
        ip = attribuer(bdd, routeur)
        if ip is None:
            bdd.rollback()
            flash(request, "erreur", "Aucune adresse IP fixe n'est disponible dans la plage.")
        else:
            bdd.commit()
            flash(request, "succes", f"Adresse IP fixe attribuée : {ip}.")
    return RedirectResponse(f"/routeurs/{identifiant}/modifier", status_code=303)


@app.post("/routeurs/{identifiant}/ip-fixe/liberer", dependencies=[Depends(verifier_csrf)])
def liberer_ip_fixe(identifiant: int, request: Request, bdd: Session = Depends(session_bdd)):
    routeur = _routeur(bdd, identifiant)
    if routeur.ip_fixe:
        routeur.ip_fixe = None
        bdd.commit()
        flash(request, "succes", "Adresse IP fixe libérée.")
    return RedirectResponse(f"/routeurs/{identifiant}/modifier", status_code=303)


@app.post("/routeurs/{identifiant}/supprimer", dependencies=[Depends(verifier_csrf)])
def supprimer_routeur(identifiant: int, request: Request, bdd: Session = Depends(session_bdd)):
    routeur = _routeur(bdd, identifiant)
    mac = routeur.mac
    bdd.delete(routeur)       
    bdd.commit()
    supprimer_fichier(mac)
    flash(request, "succes", f"Le routeur {mac} a été retiré.")
    return RedirectResponse("/routeurs", status_code=303)
