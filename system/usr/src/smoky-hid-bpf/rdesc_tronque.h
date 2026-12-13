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
/* cache une valeur au compilateur : il ne peut plus supprimer le masque qui suit (le vérificateur en a besoin) */
#define OPAQUE(x) asm volatile("" : "+r"(x))
#else
#define BOUCLE(n, max) for ((n) = 0; (n) < (max); (n)++)
#define OPAQUE(x) do { } while (0)
#endif

/* État de lecture rangé en mémoire globale (volatile) : relu à chaque octet, il est « inconnu mais
 * borné » pour le vérificateur du noyau, qui n'a donc pas à suivre chaque combinaison de valeurs
 * (sinon la vérification dépasse le million d'instructions). Un seul clavier : pas de concurrence. */
static volatile struct {
	unsigned int reste, lire_longueur, prof, debut, prof_debut;
} rdesc_etat;

/* Renvoie la nouvelle taille si le descripteur est réparé (et l'écrit si ecrire), 0 s'il est complet.
 * Une seule boucle sur les octets : n vient de l'itérateur, donc d[n] est toujours dans les bornes.
 */
static __always_inline int rdesc_reparer(unsigned char *d, unsigned int taille, int ecrire)
{
	unsigned int reste, prof, debut, prof_debut, fin, t;
	int n;
	unsigned char b;

	if (taille == 0 || taille > RDESC_MAX)
		return 0;
	rdesc_etat.reste = 0;
	rdesc_etat.lire_longueur = 0;
	rdesc_etat.prof = 0;
	rdesc_etat.debut = 0;
	rdesc_etat.prof_debut = 0;

	BOUCLE(n, RDESC_MAX) {
		if ((unsigned int)n >= taille)
			break;
		b = d[n];
		if (rdesc_etat.lire_longueur) {        /* 2e octet d'un élément long : sa longueur */
			rdesc_etat.lire_longueur = 0;
			rdesc_etat.reste = 1 + b;      /* étiquette + données */
			continue;
		}
		reste = rdesc_etat.reste;
		if (reste) {                           /* octet de données de l'élément en cours */
			rdesc_etat.reste = reste - 1;
			continue;
		}
		/* préfixe d'un nouvel élément */
		prof = rdesc_etat.prof;
		rdesc_etat.debut = n;
		rdesc_etat.prof_debut = prof;
		if (b == 0xFE) {
			rdesc_etat.lire_longueur = 1;
			continue;
		}
		t = b & 3;
		rdesc_etat.reste = t == 3 ? 4 : t;
		if ((b & 0xFC) == 0xA0) {              /* Collection */
			if (prof < PROFONDEUR_MAX)
				rdesc_etat.prof = prof + 1;
		} else if ((b & 0xFC) == 0xC0) {       /* End Collection */
			if (prof > 0)
				rdesc_etat.prof = prof - 1;
		}
	}

	if (!rdesc_etat.reste && !rdesc_etat.lire_longueur)
		return 0;                              /* dernier élément complet : on n'y touche pas */
	/* le dernier élément (à « debut ») est coupé : on le retire et on referme les collections */
	debut = rdesc_etat.debut;
	prof_debut = rdesc_etat.prof_debut;
	if (debut > RDESC_MAX || prof_debut > PROFONDEUR_MAX)
		return 0;
	fin = debut + prof_debut;
	if (fin > RDESC_MAX)
		return 0;
	if (ecrire) {
		/* d[n] avec n venant de l'itérateur : la position de la coupure n'est que comparée */
		BOUCLE(n, RDESC_MAX) {
			if ((unsigned int)n >= fin)
				break;
			if ((unsigned int)n >= debut)
				d[n] = 0xC0;
		}
	}
	return (int)fin;
}

/* Inateck KB01105 : son pavé tactile « de précision » (Windows, 4 doigts) commence à l'octet 231 et
 * sa fin est perdue dans la coupure (nombre de doigts, réglage du mode tactile) : inutilisable.
 * Le descripteur décrit aussi une souris complète (rapport 2 : boutons, X/Y, molette), le mode dans
 * lequel le pavé démarre tant qu'on ne le bascule pas en tactile. On coupe donc juste avant le pavé
 * de précision : clavier, touches multimédia et souris restent, tous complets.
 * Renvoie 231 si la signature est exactement là, 0 sinon (autre clavier, autre micrologiciel). */
#define INATECK_PAVE 231
static __always_inline int inateck_mode_souris(const unsigned char *d, unsigned int taille)
{
	if (taille < INATECK_PAVE + 8 || taille > RDESC_MAX)
		return 0;
	if (d[INATECK_PAVE] != 0x05 || d[INATECK_PAVE + 1] != 0x0D ||      /* Usage Page (Digitizer) */
	    d[INATECK_PAVE + 2] != 0x09 || d[INATECK_PAVE + 3] != 0x05 ||  /* Usage (Touch Pad) */
	    d[INATECK_PAVE + 4] != 0xA1 || d[INATECK_PAVE + 5] != 0x01 ||  /* Collection (Application) */
	    d[INATECK_PAVE + 6] != 0x85 || d[INATECK_PAVE + 7] != 0x06)    /* Report ID 6 */
		return 0;
	if (d[162] != 0x05 || d[163] != 0x01 || d[164] != 0x09 || d[165] != 0x02)  /* la souris est bien là */
		return 0;
	return INATECK_PAVE;
}

#endif
