// SPDX-License-Identifier: GPL-2.0-only
/* SMOKY OS : clavier Bluetooth Inateck KB01105 (0005:3373:7713), touches et pavé tactile.
 *
 * Son descripteur HID arrive coupé à 512 octets (taille maximale d'un attribut Bluetooth LE) au
 * milieu d'un élément : le noyau rejette l'appareil, ni les touches ni le pavé ne marchent.
 * Ce programme HID-BPF répare le descripteur avant que le pilote le lise (voir rdesc_tronque.h).
 *
 * Chargé par udev-hid-bpf (règle /usr/lib/udev/rules.d/82-smoky-inateck.rules) quand le clavier
 * se connecte. Autonome : pas besoin de vmlinux.h ni de libbpf-devel pour le compiler
 * (tools/build-hid-bpf.sh), les types viennent du noyau par CO-RE.
 * Pour l'enlever : supprimer la règle udev (ou débrancher le clavier), rien d'autre n'est touché.
 */
typedef unsigned char __u8;
typedef unsigned int __u32;
typedef int __s32;
typedef unsigned long long __u64;

#define SEC(name) __attribute__((section(name), used))
#define __ksym __attribute__((section(".ksyms")))
#define __weak __attribute__((weak))
#ifndef __always_inline
#define __always_inline inline __attribute__((always_inline))
#endif
#define __uint(name, val) int (*name)[val]
#define EINVAL 22

/* ---- types du noyau (relocalisés par nom grâce à preserve_access_index) ---- */
struct hid_device;

struct hid_bpf_ctx {
	struct hid_device *hid;
	__u32 allocated_size;
	union {
		__s32 retval;
		__s32 size;
	};
} __attribute__((preserve_access_index));

/* sous-ensemble de struct hid_bpf_ops : hid_id reste le premier champ (udev-hid-bpf l'écrit) */
struct hid_bpf_ops {
	int hid_id;
	__u32 flags;
	int (*hid_rdesc_fixup)(struct hid_bpf_ctx *ctx);
};

struct hid_bpf_probe_args {
	unsigned int hid;
	unsigned int rdesc_size;
	unsigned char rdesc[4096];
	int retval;
};

extern __u8 *hid_bpf_get_data(struct hid_bpf_ctx *ctx, unsigned int offset, const unsigned long __sz) __ksym;

/* ---- itérateur numérique (comme bpf_for de libbpf) ---- */
struct bpf_iter_num {
	__u64 __opaque[1];
} __attribute__((aligned(8)));
extern int bpf_iter_num_new(struct bpf_iter_num *it, int start, int end) __weak __ksym;
extern int *bpf_iter_num_next(struct bpf_iter_num *it) __weak __ksym;
extern void bpf_iter_num_destroy(struct bpf_iter_num *it) __weak __ksym;

#define bpf_for(i, start, end) for (							\
	struct bpf_iter_num ___it __attribute__((aligned(8),				\
						 cleanup(bpf_iter_num_destroy))),	\
	*___p __attribute__((unused)) = (						\
		bpf_iter_num_new(&___it, (start), (end)),				\
		(void)bpf_iter_num_destroy, (void *)0);					\
	({										\
		int *___t = bpf_iter_num_next(&___it);					\
		(___t && ((i) = *___t, (i) >= (start) && (i) < (end)));			\
	});										\
)

#include "rdesc_tronque.h"

/* ---- appareils concernés (métadonnées lues par udev-hid-bpf) ---- */
#define BUS_BLUETOOTH 0x05
#define HID_GROUP_ANY 0x0000
union {
	struct {
		__uint(name, 0);
		__uint(bus, BUS_BLUETOOTH);
		__uint(group, HID_GROUP_ANY);
		__uint(vid, 0x3373);
		__uint(pid, 0x7713);
	} _entry1;
} _device_ids SEC(".hid_bpf_config");

SEC("struct_ops/hid_rdesc_fixup")
int smoky_inateck_rdesc(unsigned long long *ctx)
{
	struct hid_bpf_ctx *hctx = (struct hid_bpf_ctx *)ctx[0];
	__u8 *data = hid_bpf_get_data(hctx, 0, RDESC_MAX);
	__s32 taille = hctx->size;
	int n;

	if (!data || taille <= 0 || taille > RDESC_MAX)
		return 0;
	n = inateck_mode_souris(data, (unsigned int)taille);
	if (n)
		return n;                        /* pavé de précision incomplet retiré : la souris prend le relais */
	return rdesc_reparer(data, (unsigned int)taille, 1);
}

SEC(".struct_ops.link")
struct hid_bpf_ops smoky_inateck = {
	.hid_rdesc_fixup = (void *)smoky_inateck_rdesc,
};

/* Se charge quand le descripteur est illisible pour le noyau (vu vide : 0 octet, comme sur le Z13)
 * ou fait la taille coupée (512 octets). Un futur micrologiciel au descripteur complet et lisible
 * n'est pas concerné ; et même chargé, le correctif ne modifie jamais un descripteur complet. */
SEC("syscall")
int probe(struct hid_bpf_probe_args *ctx)
{
	ctx->retval = (ctx->rdesc_size == 0 || ctx->rdesc_size == 512) ? 0 : -EINVAL;
	return 0;
}

char _license[] SEC("license") = "GPL";
