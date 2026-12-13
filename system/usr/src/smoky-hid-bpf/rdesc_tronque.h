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

/* Renvoie la nouvelle taille si le descripteur est réparé (et l'écrit si ecrire), 0 s'il est complet. */
static __always_inline int rdesc_reparer(unsigned char *d, unsigned int taille, int ecrire)
{
	unsigned int i = 0, fin = 0, prof = 0, prof_fin = 0, suivant, t, k, idx;
	int n;
	unsigned char b;

	if (taille == 0 || taille > RDESC_MAX)
		return 0;

	BOUCLE(n, RDESC_MAX) {
		if (i >= taille || i > RDESC_MAX - 1)
			break;
		b = d[i & (RDESC_MAX - 1)];
		if (b == 0xFE) {                       /* élément long : FE, longueur, étiquette, données */
			if (i + 1 >= taille || i + 1 > RDESC_MAX - 1)
				break;
			suivant = i + 3 + d[(i + 1) & (RDESC_MAX - 1)];
		} else {                               /* élément court : 0, 1, 2 ou 4 octets de données */
			t = b & 3;
			suivant = i + 1 + (t == 3 ? 4 : t);
		}
		if (suivant > taille)                  /* élément coupé : on s'arrête avant lui */
			break;
		if ((b & 0xFC) == 0xA0) {              /* Collection */
			if (prof < PROFONDEUR_MAX)
				prof++;
		} else if ((b & 0xFC) == 0xC0) {       /* End Collection */
			if (prof > 0)
				prof--;
		}
		i = suivant;
		fin = i;
		prof_fin = prof;
	}

	if (fin == taille)                             /* complet : on n'y touche pas */
		return 0;
	if (fin + prof_fin > RDESC_MAX)
		return 0;
	if (ecrire) {
		for (k = 0; k < PROFONDEUR_MAX; k++) {
			if (k >= prof_fin)
				break;
			idx = fin + k;
			if (idx > RDESC_MAX - 1)
				break;
			d[idx] = 0xC0;
		}
	}
	return (int)(fin + prof_fin);
}

#endif
