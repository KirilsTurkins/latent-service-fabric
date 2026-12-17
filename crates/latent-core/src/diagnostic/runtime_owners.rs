use crate::{activation_runtime::MAX_OWNER_SLOTS, ErrorDetail, Metadata};

/// The seven original activation ledger buckets at the instant retirement was
/// refused. Managed idle workers are already included in the task count.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RuntimeOwnerCounts([u16; 7]);

impl RuntimeOwnerCounts {
    pub const DETAIL_KIND: &'static str = "activation.runtime-owners.v1";
    const KEYS: [&'static str; 7] = [
        "tasks",
        "executors",
        "queued_work",
        "waits",
        "timers",
        "results",
        "native",
    ];

    /// Validate one original ledger snapshot within the runtime's slot limit.
    #[must_use]
    pub fn from_buckets(owners: [u32; 7]) -> Option<Self> {
        let total: u64 = owners.iter().copied().map(u64::from).sum();
        if !(1..=u64::from(MAX_OWNER_SLOTS)).contains(&total) {
            return None;
        }
        let mut counts = [0; 7];
        for (count, value) in counts.iter_mut().zip(owners) {
            *count = u16::try_from(value).ok()?;
        }
        Some(Self(counts))
    }

    #[must_use]
    pub const fn buckets(self) -> [u16; 7] {
        self.0
    }

    #[must_use]
    pub fn total(self) -> u64 {
        self.0.into_iter().map(u64::from).sum()
    }

    pub(super) fn detail(self) -> ErrorDetail {
        let fields: Metadata = Self::KEYS
            .into_iter()
            .zip(self.0)
            .map(|(key, value)| (key.to_owned(), value.to_string()))
            .collect();
        ErrorDetail {
            kind: Self::DETAIL_KIND.into(),
            fields,
        }
    }

    /// Retained errors can predate the optional detail. Accept only the
    /// complete, bounded original set, without accepting names or arbitrary text.
    #[must_use]
    pub fn from_detail(detail: &ErrorDetail) -> Option<Self> {
        if detail.kind != Self::DETAIL_KIND || detail.fields.len() != Self::KEYS.len() {
            return None;
        }
        let mut counts = [0; 7];
        for (count, key) in counts.iter_mut().zip(Self::KEYS) {
            let raw = detail.fields.get(key)?;
            if raw.is_empty()
                || raw.len() > 4
                || raw.len() > 1 && raw.starts_with('0')
                || !raw.bytes().all(|byte| byte.is_ascii_digit())
            {
                return None;
            }
            *count = raw.parse().ok()?;
        }
        Self::from_buckets(counts)
    }
}
