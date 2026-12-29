// SPDX-License-Identifier: GPL-3.0-or-later
// Is something of Phoenix's still there? For what oncord keeps longer than the frame or the click it came from.

// A handle is {entity id u64, Weak<entity ref counts>, ...}, as after the App in a view's cx. The counts
// belong to the App: strong and weak, a lock, then the slots (capacity, pointer, length). A slot is 16 bytes:
// how many hold the entity, then the generation it is for. A pointer into an entity is good while that says so.
// Only reads that can't crash, a few system calls each: not for every view of a frame.
#ifndef ONCORD_ENTITY_H
#define ONCORD_ENTITY_H

struct entity {
    uint64_t id, counts;
};

static __attribute__((unused)) int entity_alive(const void *handle) {
    struct entity e;
    memcpy(&e, handle, sizeof e);
    uint64_t c[6], slot[2], at_ = e.id >> 32;
    if (!e.id || !e.counts || (e.counts & 7) || e.counts == ~(uint64_t)7) return 0;
    if (!mem_read(c, (const void *)(uintptr_t)e.counts, sizeof c)) return 0;
    if (!c[0] || c[0] >> 40 || !c[1] || c[1] >> 40 || !c[4] || (c[4] & 7) || c[5] <= at_ || c[5] >> 28) return 0;
    if (!mem_read(slot, (const void *)(uintptr_t)(c[4] + 16 * at_), sizeof slot)) return 0;
    return slot[0] && !(slot[0] >> 40) && (uint32_t)slot[1] == (uint32_t)e.id;
}

#endif
