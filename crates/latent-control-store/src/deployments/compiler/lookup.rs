//! Small, bounded shortcuts for the immutable sorted route table. No routing
//! decision depends on hash stability, a hit or the absence of collisions.
use std::hash::{DefaultHasher, Hash, Hasher};
use std::num::NonZeroU32;

use super::{CompiledCatalog, RouteRow};

type Key<'a> = (&'a str, &'a str, &'a str);
const PROBES: usize = 6;
pub(super) const MINIMUM_ROUTES: usize = 64;

fn position(key: Key<'_>, count: usize) -> (usize, u16) {
    let mut hash = DefaultHasher::new();
    key.hash(&mut hash);
    let value = hash.finish();
    (value as usize % count, (value >> 48) as u16)
}

fn probes(start: usize, count: usize) -> impl Iterator<Item = usize> {
    (start..count).chain(0..start).take(PROBES)
}

impl CompiledCatalog {
    /// Build only after sorting and remapping every reused scope. Never carry
    /// offsets between generations, even when the underlying record is shared.
    pub(super) fn index_routes(&mut self) {
        let count = self.routes.len();
        if count < MINIMUM_ROUTES || count > u32::MAX as usize {
            return;
        }
        for index in 0..count {
            let (start, tag) = position(self.route_key(&self.routes[index]), count);
            for slot in probes(start, count) {
                let row = &mut self.routes[slot];
                if row.lookup.is_none() {
                    row.lookup = NonZeroU32::new((index + 1) as u32);
                    row.tag = tag;
                    break;
                }
            }
        }
    }

    pub(super) fn indexed_route(&self, key: Key<'_>) -> Option<&RouteRow> {
        let count = self.routes.len();
        if count < MINIMUM_ROUTES {
            return None;
        }
        let (start, tag) = position(key, count);
        for slot in probes(start, count) {
            let hint = &self.routes[slot];
            let index = hint.lookup?;
            if hint.tag == tag {
                let row = self.routes.get(index.get() as usize - 1)?;
                if self.route_key(row) == key {
                    return Some(row);
                }
            }
        }
        None
    }
}
