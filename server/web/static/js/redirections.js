// Suppression immédiate d'une ligne de redirection, sans rechargement.
// Sans JavaScript, la case « Supprimer » reste utilisable (repli).
(function () {
  "use strict";
  var conteneur = document.querySelector(".redirections");
  if (!conteneur) return;

  function equiper(ligne) {
    var zone = ligne.querySelector(".ligne-redirection__suppr");
    if (!zone || zone.querySelector("button")) return;
    zone.textContent = "";
    var bouton = document.createElement("button");
    bouton.type = "button";
    bouton.className = "btn btn--secondaire btn--petit";
    bouton.textContent = "Supprimer";
    bouton.setAttribute("aria-label", "Supprimer cette redirection");
    zone.appendChild(bouton);
  }

  conteneur.querySelectorAll(".redirection").forEach(equiper);

  // Ajout immédiat : clone du modèle, sans rechargement.
  var modele = document.getElementById("modele-redirection");
  var ajout = document.querySelector('button[value="ajouter_ligne"]');
  var compteur = conteneur.querySelectorAll(".redirection").length;
  if (modele && ajout) {
    ajout.addEventListener("click", function (e) {
      e.preventDefault();
      var html = modele.innerHTML.split("__i__").join("n" + compteur++);
      var tmp = document.createElement("div");
      tmp.innerHTML = html;
      var ligne = tmp.querySelector(".redirection");
      if (!ligne) return;
      conteneur.appendChild(ligne);
      equiper(ligne);
      var premier = ligne.querySelector("input[type=text]");
      if (premier) premier.focus();
    });
  }

  conteneur.addEventListener("click", function (e) {
    var bouton = e.target.closest(".ligne-redirection__suppr button");
    if (!bouton) return;
    var ligne = bouton.closest(".redirection");
    if (ligne) ligne.remove();
  });
})();
