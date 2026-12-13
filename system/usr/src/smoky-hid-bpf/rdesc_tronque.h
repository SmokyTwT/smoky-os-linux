/* SPDX-License-Identifier: GPL-2.0-only */
/* SMOKY OS : réparer un descripteur HID coupé net.
 *
 * Certains claviers Bluetooth basse consommation (Inateck KB01105 : clavier + pavé tactile) ont une
 * « report map » plus longue que 512 octets, la taille maximale d'un attribut GATT : elle arrive
 * coupée au milieu d'un élément et le noyau refuse tout l'appareil
 *   « hid-multitouch 0005:3373:7713: item fetching failed at offset 509/512 », erreur -22.
 *
 * Réparation : on garde tous les éléments complets, on retire l'élément coupé, et on referme les
 * collections restées ouvertes (0xC0 = End Collection). Le clavier (au début du descripteur)
 * redevient utilisable ; ce qui manquait après la coupure reste perdu.
 * Un descripteur complet n'est jamais modifié (on renvoie 0).
 *
 * Ce fichier sert deux fois : dans le programme HID-BPF (cible bpf) et dans les tests (gcc).
 */
#ifndef SMOKY_RDESC_TRONQUE_H
#define SMOKY_RDESC_TRONQUE_H

#define RDESC_MAX 4096        /* HID_MAX_DESCRIPTOR_SIZE */
#define PROFONDEUR_MAX 32     /* collections imbriquées que l'on sait refermer */

#ifdef __bpf__
/* boucle vérifiable : itérateur numérique ouvert (bpf_for de libbpf) */
#define BOUCLE(n, max) bpf_for(n, 0, max)
#else
#define BOUCLE(n, max) for ((n) = 0; (n) < (max); (n)++)
#endif

/* Renvoie la nouvelle taille si le descripteur est réparé (et l'écrit si ecrire), 0 s'il est complet.
 *
 * Forme choisie pour le vérificateur du noyau : une seule boucle sur les octets (n vient de l'itérateur,
 * donc d[n] est toujours dans les bornes), avec un compteur « reste » d'octets à sauter. Aucun index
 * calculé à partir du contenu : le vérificateur converge en quelques passages.
 */
static __always_inline int rdesc_reparer(unsigned char *d, unsigned int taille, int ecrire)
{
	unsigned int reste = 0, lire_longueur = 0, prof = 0, debut = 0, prof_debut = 0, k, idx;
	int n;
	unsigned char b, t;

	if (taille == 0 || taille > RDESC_MAX)
		return 0;

	BOUCLE(n, RDESC_MAX) {
		if ((unsigned int)n >= taille)
			break;
		b = d[n];
		if (lire_longueur) {                   /* 2e octet d'un élément long : sa longueur */
			lire_longueur = 0;
			reste = 1 + b;                 /* étiquette + données */
			continue;
		}
		if (reste) {                           /* octet de données de l'élément en cours */
			reste--;
			continue;
		}
		/* préfixe d'un nouvel élément */
		debut = n;
		prof_debut = prof;
		if (b == 0xFE) {
			lire_longueur = 1;
			continue;
		}
		t = b & 3;
		reste = t == 3 ? 4 : t;
		if ((b & 0xFC) == 0xA0) {              /* Collection */
			if (prof < PROFONDEUR_MAX)
				prof++;
		} else if ((b & 0xFC) == 0xC0) {       /* End Collection */
			if (prof > 0)
				prof--;
		}
	}

	if (!reste && !lire_longueur)                  /* dernier élément complet : on n'y touche pas */
		return 0;
	/* le dernier élément (à « debut ») est coupé : on le retire et on referme les collections */
	if (debut + prof_debut > RDESC_MAX)
		return 0;
	if (ecrire) {
		for (k = 0; k < PROFONDEUR_MAX; k++) {
			if (k >= prof_debut)
				break;
			idx = debut + k;
			if (idx > RDESC_MAX - 1)
				break;
			d[idx] = 0xC0;
		}
	}
	return (int)(debut + prof_debut);
}

#endif
