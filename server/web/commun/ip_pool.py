"""Pool d'adresses IP fixes : attribution automatique de la première adresse libre de la plage."""
from ipaddress import IPv4Address

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from commun.db import Routeur
from commun.parametres import parametres

ESSAIS = 5


def _utilisees(bdd: Session) -> set[str]:
    lignes = bdd.scalars(select(Routeur.ip_fixe).where(Routeur.ip_fixe.is_not(None))).all()
    return {str(ip).split("/")[0] for ip in lignes}


def prochaine_libre(bdd: Session) -> str | None:
    p = parametres()
    utilisees = _utilisees(bdd)
    ip = int(p.ip_fixe_debut)
    while ip <= int(p.ip_fixe_fin):
        candidate = str(IPv4Address(ip))
        if candidate not in utilisees:
            return candidate
        ip += 1
    return None


def attribuer(bdd: Session, routeur: Routeur) -> str | None:
    """Donne au routeur la première IP fixe libre ; None si le pool est épuisé.

    La contrainte UNIQUE de la base arbitre les attributions simultanées : en cas de conflit,
    on recalcule et on réessaie (le point de sauvegarde n'annule que cette tentative).
    """
    for _ in range(ESSAIS):
        candidate = prochaine_libre(bdd)
        if candidate is None:
            return None
        try:
            with bdd.begin_nested():
                routeur.ip_fixe = candidate
                bdd.flush()
            return candidate
        except IntegrityError:
            routeur.ip_fixe = None
    return None
